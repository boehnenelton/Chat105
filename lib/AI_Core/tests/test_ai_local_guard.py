"""
Library:         test_ai_local_guard.py
Family:          AI_Core
Module Purpose:  Tests for lib_bejson_AI_Core_local_guard: loopback bind, Host/Origin guard, SSRF-safe fetch, redaction,
                 filename/path confinement, capped log. Uses loopback sockets only (no outbound network).
Version:         1.0.0
Release_Version: 310
Date:            2026-11-27
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
Format_Creator:  Elton Boehnen
RELATIONAL_ID:   5d0c7a52-9f0e-4b5e-8f0b-2f7a3c1d9e64
"""
from __future__ import annotations

import http.server
import os
import socketserver
import stat
import sys
import tempfile
import threading
import unittest
import urllib.error
from pathlib import Path

_AI_DIR = Path(__file__).resolve().parent.parent
if str(_AI_DIR) not in sys.path:
    sys.path.insert(0, str(_AI_DIR))

import lib_bejson_AI_Core_local_guard as guard  # noqa: E402


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        if self.path == "/redirect-ftp":
            self.send_response(302)
            self.send_header("Location", "ftp://example.com/x")
            self.end_headers()
            return
        body = b"hello-from-loopback"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # silence
        return


class LoopbackAndRequestGuardTests(unittest.TestCase):
    def test_hostname_and_loopback(self):
        self.assertEqual(guard.hostname_of("LocalHost:5050"), "localhost")
        self.assertEqual(guard.hostname_of("[::1]:5050"), "::1")
        for ok in ("127.0.0.1", "localhost", "127.0.0.1:5050", "[::1]:8", "127.5.5.5"):
            self.assertTrue(guard.is_loopback_host(ok), ok)
        for bad in ("0.0.0.0", "::", "", "192.168.1.5", "evil.example", "localhost.evil.example", "127.0.0.1.evil.io"):
            self.assertFalse(guard.is_loopback_host(bad), bad)

    def test_enforce_loopback_bind(self):
        self.assertEqual(guard.enforce_loopback_bind("127.0.0.1"), "127.0.0.1")
        for bad in ("0.0.0.0", "::", "10.0.0.2", ""):
            with self.assertRaises(guard.LocalGuardError):
                guard.enforce_loopback_bind(bad)

    def test_check_local_request(self):
        chk = guard.check_local_request
        self.assertIsNone(chk("GET", "localhost:5050"))
        self.assertIsNone(chk("POST", "localhost:5050", "http://localhost:5050"))
        self.assertIsNone(chk("POST", "127.0.0.1:5050", "http://127.0.0.1:5050", "same-origin"))
        self.assertIsNotNone(chk("GET", "evil.example"), "DNS-rebinding Host must be refused even for GET")
        self.assertIsNotNone(chk("POST", "localhost:5050", "http://evil.example"))
        self.assertIsNotNone(chk("POST", "localhost:5050", "http://localhost:3000"), "other local port is a different origin")
        self.assertIsNotNone(chk("POST", "localhost:5050", "null"))
        self.assertIsNotNone(chk("POST", "localhost:5050", None, "cross-site"))
        self.assertIsNone(chk("GET", "localhost:5050", None, "cross-site"))

    def test_flask_guard_integration(self):
        try:
            from flask import Flask, jsonify, request
        except ImportError:
            self.skipTest("Flask not installed")
        flask_app = Flask(__name__)

        @flask_app.route("/api/x", methods=["GET", "POST"])
        def _x():
            return jsonify({"ok": True})

        guard.install_flask_guard(flask_app, request, jsonify)
        guard.install_flask_guard(flask_app, request, jsonify)  # idempotent
        client = flask_app.test_client()
        self.assertEqual(client.get("/api/x").status_code, 200)
        response = client.get("/api/x")
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(client.post("/api/x", json={}, headers={"Origin": "http://evil.example"}).status_code, 403)
        self.assertEqual(client.get("/api/x", headers={"Host": "evil.example"}).status_code, 403)
        self.assertEqual(flask_app.config["MAX_CONTENT_LENGTH"], guard.DEFAULT_MAX_CONTENT_LENGTH)


class SafeFetchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        socketserver.TCPServer.allow_reuse_address = True
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_public_address_classification(self):
        for ok in ("8.8.8.8", "1.1.1.1", "2606:4700:4700::1111"):
            self.assertTrue(guard.is_public_address(ok), ok)
        for bad in ("127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.0.9", "169.254.169.254", "100.64.0.1",
                    "0.0.0.0", "::1", "fe80::1", "fc00::1", "::ffff:127.0.0.1", "224.0.0.1", "not-an-ip"):
            self.assertFalse(guard.is_public_address(bad), bad)

    def test_validate_fetch_url(self):
        guard.validate_fetch_url("https://example.com/a")
        for bad in ("ftp://example.com", "file:///etc/passwd", "javascript:alert(1)", "http://", "http://user:pw@example.com/",
                    "http://127.0.0.1/", "http://169.254.169.254/latest/meta-data", "http://[::1]/", "http://10.0.0.1:80/", "http://x:notaport/"):
            with self.assertRaises(guard.LocalGuardError, msg=bad):
                guard.validate_fetch_url(bad)
        guard.validate_fetch_url("http://127.0.0.1:8/", allow_private=True)

    def test_loopback_blocked_at_connect_time_even_by_hostname(self):
        for url in (f"http://127.0.0.1:{self.port}/", f"http://localhost:{self.port}/"):
            with self.assertRaises(guard.LocalGuardError, msg=url):
                guard.safe_fetch_text(url)

    def test_allow_private_opt_in_fetches_and_caps(self):
        text_value, content_type = guard.safe_fetch_text(f"http://127.0.0.1:{self.port}/", allow_private=True)
        self.assertEqual(text_value, "hello-from-loopback")
        self.assertTrue(content_type.startswith("text/plain"))
        capped, _ = guard.safe_fetch_text(f"http://127.0.0.1:{self.port}/", allow_private=True, max_bytes=5)
        self.assertEqual(capped, "hello")

    def test_non_http_redirect_blocked(self):
        with self.assertRaises((guard.LocalGuardError, urllib.error.URLError)):
            guard.safe_fetch_text(f"http://127.0.0.1:{self.port}/redirect-ftp", allow_private=True)


class RedactionTests(unittest.TestCase):
    def test_redact_secrets(self):
        samples = {
            "AIzaSyDUMMYKEY12345678901234567890abc": "AIza",
            "sk-abcdefghijklmnopqrstuvwxyz123456": "sk-abc",
            "gsk_abcdefghijklmnop12345678": "gsk_",
            "ghp_abcdefghijklmnopqrstuvwxyz0123": "ghp_",
            "Bearer abcdefghijklmnopqrstuvwxyz": "abcdefghijklmnopqrstuvwxyz",
        }
        for secret, marker in samples.items():
            cleaned = guard.redact_secrets(f"error calling {secret} failed")
            self.assertNotIn(marker, cleaned.replace("Bearer [REDACTED_TOKEN]", ""), secret)
        self.assertNotIn("hunter2secret", guard.redact_secrets("https://x/y?key=hunter2secret&a=1"))
        self.assertTrue(guard.redact_secrets("x" * 5000).endswith("[truncated]"))

    def test_redact_structure(self):
        out = guard.redact_structure({"api_key": "abc", "nested": {"Authorization": "Bearer zzzzzzzzzzzzzzzzzzzz", "ok": "fine"},
                                      "list": ["AIzaSyDUMMYKEY12345678901234567890abc"], "n": 3})
        self.assertEqual(out["api_key"], "[REDACTED]")
        self.assertEqual(out["nested"]["Authorization"], "[REDACTED]")
        self.assertEqual(out["nested"]["ok"], "fine")
        self.assertNotIn("AIza", out["list"][0])
        self.assertEqual(out["n"], 3)


class FilenameAndPathTests(unittest.TestCase):
    def test_validate_simple_filename(self):
        self.assertEqual(guard.validate_simple_filename("a_b-1.105.bejson", required_suffix=".105.bejson"), "a_b-1.105.bejson")
        for bad in ("../x.105.bejson", "a/b.105.bejson", "a\\b.105.bejson", ".hidden.105.bejson", "a..b.105.bejson",
                    "", None, 5, "x" * 200 + ".105.bejson", "no_suffix.txt"):
            with self.assertRaises(guard.LocalGuardError, msg=str(bad)):
                guard.validate_simple_filename(bad, required_suffix=".105.bejson")

    def test_slugify(self):
        self.assertEqual(guard.slugify_filename_stem("My Cool/Profile!"), "my_cool_profile")
        self.assertEqual(guard.slugify_filename_stem("///"), "item")
        self.assertEqual(guard.slugify_filename_stem("../../etc"), "etc")

    def test_safe_child_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(guard.safe_child_path(tmp, "ok.txt"), Path(tmp).resolve() / "ok.txt")
            with self.assertRaises(guard.LocalGuardError):
                guard.safe_child_path(tmp, "../escape.txt")


class CappedLogTests(unittest.TestCase):
    def test_append_rotate_and_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "sub" / "debug.log"
            guard.append_capped_log(log_file, "one", max_bytes=10)
            guard.append_capped_log(log_file, "two-two-two", max_bytes=10)
            guard.append_capped_log(log_file, "three", max_bytes=10)
            self.assertTrue(log_file.with_name("debug.log.1").exists())
            self.assertEqual(log_file.read_text().strip(), "three")
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(log_file.stat().st_mode) & 0o077, 0)


if __name__ == "__main__":
    unittest.main()
