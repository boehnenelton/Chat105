#!/usr/bin/env python3
"""
End-to-end integration tests for Chat105 Jobs Tab, Lib_PY/Job, pure 105a Profile Ledger,
and native JobConductor.
"""
from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

CHAT105_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = CHAT105_ROOT / "lib"

for p in (
    str(CHAT105_ROOT),
    str(LIB_DIR),
    str(LIB_DIR / "Core"),
    str(LIB_DIR / "Job"),
    str(LIB_DIR / "AI_Core"),
    str(LIB_DIR / "AI_Extensions"),
):
    if p not in sys.path:
        sys.path.insert(0, p)

import app as chat105_app  # noqa: E402
from lib_bejson_Core_bejson_validator import validate_bejson  # noqa: E402
from job_conductor import JobConductor  # noqa: E402


class TestChat105JobManagerCoordinator(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.ledger_path = self.tmp_dir / "profile_ledger.105a.bejson"
        self.jobs_root = self.tmp_dir / "jobs_root"

        self._orig_coord = chat105_app.job_conductor

        def _mock_exec_factory(profile_key, profile_dict, session_id):
            def _exec(pkg):
                t = pkg.get("task") or {}
                return (
                    f"# {t.get('task_name')}\n\n"
                    f"Executed cleanly by specialist profile {profile_key} on isolated session {session_id}. "
                    f"Verified output meets standard gate criteria with sufficient detail."
                )
            return _exec

        self.test_coord = JobConductor(
            jobs_root=self.jobs_root,
            profiles_dir=chat105_app.PROFILES_DIR,
            ledger_path=self.ledger_path,
            ai_executor_factory=_mock_exec_factory,
        )

        chat105_app.job_conductor = self.test_coord
        self.client = chat105_app.app.test_client()

    def tearDown(self) -> None:
        self.test_coord.stop_conductor()
        chat105_app.job_conductor = self._orig_coord
        self._tmp.cleanup()

    def test_index_renders_jobs_tab_and_view(self) -> None:
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn('data-view="jobs"', html)
        self.assertIn('id="viewJobs"', html)
        self.assertIn("loadJobsView", html)

    def test_profile_ledger_is_valid_105a_and_routes_specialists(self) -> None:
        doc = json.loads(self.ledger_path.read_text(encoding="utf-8"))
        self.assertEqual(doc.get("Format_Version"), "105a")
        res = validate_bejson(doc)
        self.assertTrue(res.valid, f"profile_ledger.105a.bejson invalid: {res.errors}")

        r = self.client.get("/api/jobs/ledger")
        self.assertEqual(r.status_code, 200)
        entries = r.get_json()["entries"]
        self.assertGreaterEqual(len(entries), 10)

        # Specialist routing via ledger tags
        p_diag, reason_diag = self.test_coord.pick_profile_for_task(
            {"task_name": "Build Flowchart", "task_description": "Create architecture diagrammer chart"}
        )
        self.assertEqual(p_diag, "diagrammer", f"Expected diagrammer, got {p_diag} ({reason_diag})")

        # Explicit task_context pin overrides tag match
        p_pin, reason_pin = self.test_coord.pick_profile_for_task(
            {"task_name": "Audit Routes", "task_description": "Check endpoints", "task_context": ["profile:code_sentinel"]}
        )
        self.assertEqual(p_pin, "code_sentinel")
        self.assertEqual(reason_pin, "pinned_in_task_context")

        # Update ledger entry via API
        r = self.client.post(
            "/api/jobs/ledger/update",
            json={"profile_key": "diagrammer", "priority": 2, "domain_tags": "diagram|flowchart|svg"},
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["entry"]["priority"], 2)

    def test_job_create_step_killswitch_and_gate_fail(self) -> None:
        # Create job via API
        r = self.client.post(
            "/api/jobs",
            json={
                "title": "Flask Security Pass",
                "tasks": [
                    {"name": "Inspect Flask Routes", "description": "Analyze flask endpoints and inputs"},
                    {"name": "Draw Architecture Diagram", "description": "Create diagrammer overview"},
                ],
            },
        )
        self.assertEqual(r.status_code, 200)
        job = r.get_json()["job"]
        slug = job["slug"]
        self.assertEqual(job["total_tasks"], 2)
        self.assertTrue(job["valid"])

        # Native HALT mode blocks step
        self.test_coord.set_run_mode("HALT", "test halt")
        r = self.client.post(f"/api/jobs/{slug}/step", json={"routing_mode": "auto-ledger"})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.get_json()["outcome"], "MODE_HALT")

        # Restore RUN and step task 1
        self.test_coord.set_run_mode("RUN", "resume")
        r = self.client.post(f"/api/jobs/{slug}/step", json={"routing_mode": "auto-ledger", "gate_profile": "standard"})
        self.assertEqual(r.status_code, 200)
        step1 = r.get_json()
        self.assertTrue(step1["ok"])
        self.assertTrue(step1["passed"])
        self.assertFalse(step1["job_complete"])
        self.assertIn("job:", step1["session_id"])

        # Gate failure test (placeholder text rejected by standard gate)
        fail_res = self.test_coord.step_job(
            slug,
            gate_profile="standard",
            executor_override=lambda pkg: "TODO placeholder output",
        )
        self.assertTrue(fail_res["ok"])
        self.assertEqual(fail_res["outcome"], "GATE_FAILED")
        self.assertFalse(fail_res["passed"])

    def test_conductor_runs_multi_task_job_to_completion(self) -> None:
        job = self.test_coord.create_job(
            "JobConductor Demo",
            [
                {"name": "Schema Design", "description": "Design bejson 105 schema"},
                {"name": "Diagram Render", "description": "Generate diagrammer chart"},
            ],
        )
        slug = job["slug"]

        st0 = self.test_coord.start_conductor(
            slug, interval_sec=0.05, max_ticks=5, routing_mode="auto-ledger", gate_profile="standard"
        )
        self.assertTrue(st0["running"])

        # Wait up to 5s for background thread to complete both tasks
        deadline = time.time() + 5.0
        while time.time() < deadline:
            st = self.test_coord.conductor_status()
            if not st["running"]:
                break
            time.sleep(0.05)

        st = self.test_coord.conductor_status()
        self.assertFalse(st["running"])
        self.assertEqual(st["ticks_run"], 2)
        self.assertEqual(st["last_outcome"], "OK")

        detail = self.test_coord.inspect_job(slug)
        self.assertEqual(detail["completed_tasks"], 2)
        self.assertEqual(detail["pending_tasks"], 0)


    def test_red_team_hardening_regressions(self) -> None:
        # 1. Profile path traversal rejected everywhere
        with self.assertRaises(ValueError):
            self.test_coord._load_profile_dict("../bejson_project")
        r = self.client.post("/api/jobs/ledger/update", json={"profile_key": "../evil", "priority": 1})
        self.assertEqual(r.status_code, 400)

        # 2. Duplicate slug protection & numeric bounds
        r = self.client.post("/api/jobs", json={"title": "Dup Test", "tasks": [{"name": "T1", "description": "D1"}]})
        self.assertEqual(r.status_code, 200)
        slug = r.get_json()["job"]["slug"]
        r_dup = self.client.post("/api/jobs", json={"title": "Dup Test", "tasks": [{"name": "T1", "description": "D1"}]})
        self.assertEqual(r_dup.status_code, 409)

        # Unbounded interval / max_ticks rejected at API layer
        r_fast = self.client.post(f"/api/jobs/{slug}/auto/start", json={"interval_sec": 0.05, "max_ticks": 5})
        self.assertEqual(r_fast.status_code, 400)
        r_huge = self.client.post(f"/api/jobs/{slug}/auto/start", json={"interval_sec": 5, "max_ticks": 500})
        self.assertEqual(r_huge.status_code, 400)

        # 3. Concurrent step mutex returns 409 STEP_IN_PROGRESS
        self.assertTrue(self.test_coord._step_lock.acquire(blocking=False))
        try:
            r_busy = self.client.post(f"/api/jobs/{slug}/step", json={"routing_mode": "auto-ledger"})
            self.assertEqual(r_busy.status_code, 409)
            self.assertEqual(r_busy.get_json()["outcome"], "STEP_IN_PROGRESS")
        finally:
            self.test_coord._step_lock.release()

        # 4. Pulsator routes and tab are removed
        self.assertEqual(self.client.get("/api/pulsator/status").status_code, 404)
        html = self.client.get("/").get_data(as_text=True)
        self.assertNotIn('id="viewPulse"', html)


if __name__ == "__main__":
    unittest.main()
