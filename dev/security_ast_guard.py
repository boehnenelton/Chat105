#!/usr/bin/env python3
"""
Script:          security_ast_guard.py
Family:          Chat105
Module Purpose:  Stdlib Python AST + Multi-Format Secret Leakage Guard for pre-commit
                 and pre-push Git hooks (POL_03_1A). Blocks hardcoded API keys, tokens,
                 private keys, weak default credentials, and forbidden secret files from
                 reaching GitHub.
Version:         1.0.0
Release_Version: 320
Date:            2026-12-24
Author:          Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
License:         PolyForm-Noncommercial-1.0.0
"""
from __future__ import annotations

import argparse
import ast
import logging
import math
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

logging.basicConfig(
    level=logging.INFO,
    format="[%(levelname)s] [security_ast_guard] %(message)s",
)
_LOGGER = logging.getLogger("security_ast_guard")

SCRIPT_PATH = Path(__file__).resolve()
REPO_ROOT = SCRIPT_PATH.parent.parent

ALLOW_MARKER = "security-guard: allow"

FORBIDDEN_FILE_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("SEC_FORBIDDEN_SECUREENV", re.compile(r"(^|/)secureenv[^/]*\.json$", re.IGNORECASE)),
    ("SEC_FORBIDDEN_DOTENV", re.compile(r"(^|/)\.env(\.[^/]+)?$", re.IGNORECASE)),
    ("SEC_FORBIDDEN_PRIVKEY_FILE", re.compile(r"(^|/)(id_rsa|id_ed25519|id_ecdsa|.*\.(pem|key|p12|pfx))$", re.IGNORECASE)),
    ("SEC_FORBIDDEN_TELEMETRY_SNAP", re.compile(r"(^|/)data/telemetry/snapshots/[^/]+\.json$", re.IGNORECASE)),
)

HIGH_CONFIDENCE_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("SEC_GOOGLE_API_KEY", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b")),
    ("SEC_GEMINI_OAUTH_KEY", re.compile(r"\bAQ\.[A-Za-z0-9_-]{24,}\b")),
    ("SEC_GITHUB_PAT", re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{22,})\b")),
    ("SEC_OPENAI_OR_ANTHROPIC_KEY", re.compile(r"\b(sk-ant-[A-Za-z0-9_-]{20,}|sk-(?:proj-)?[A-Za-z0-9_-]{28,})\b")),
    ("SEC_AWS_ACCESS_KEY", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("SEC_SLACK_TOKEN", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{12,}\b")),
    ("SEC_PRIVATE_KEY_BLOCK", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----")),
    ("SEC_WEAK_DEFAULT_CRED", re.compile(r"\badmin\s*:\s*changeme\b", re.IGNORECASE)),
)

SECRET_VAR_NAME_RE = re.compile(
    r"(^|_)(api_?key|secret|token|password|passwd|pwd|private_?key|access_?key|client_?secret|auth_?token|bearer_?token)($|_)",
    re.IGNORECASE,
)

PLACEHOLDER_SUBSTRINGS = (
    "fake_key",
    "test_key",
    "dummy",
    "placeholder",
    "redacted",
    "example",
    "your_api_key",
    "your-api-key",
    "changeme_in_env",
    "aiza...",
    "sk-test",
    "00000000",
    "xxxxxxxx",
)

SKIP_EXTENSIONS = frozenset({
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf",
    ".zip", ".tar", ".gz", ".woff", ".woff2", ".ttf", ".pyc", ".db",
})


@dataclass
class SecurityFinding:
    rule_id: str
    file_path: str
    line: int
    message: str
    masked_preview: str = ""


def _mask_secret(value: str) -> str:
    clean = str(value or "").strip()
    if len(clean) <= 8:
        return "***"
    return f"{clean[:4]}***{clean[-2:]}"


def _shannon_entropy(text: str) -> float:
    if not text:
        return 0.0
    counts: Dict[str, int] = {}
    for ch in text:
        counts[ch] = counts.get(ch, 0) + 1
    length = float(len(text))
    return -sum((c / length) * math.log2(c / length) for c in counts.values())


TEST_SYNTHETIC_SUBSTRINGS = (
    "abcdefgh",
    "123456789",
    "012345678",
)


def _is_placeholder(value: str, *, is_test: bool = False) -> bool:
    low = value.strip().lower()
    if not low or len(low) < 8:
        return True
    if any(tok in low for tok in PLACEHOLDER_SUBSTRINGS):
        return True
    if is_test and any(tok in low for tok in TEST_SYNTHETIC_SUBSTRINGS):
        return True
    if low.startswith(("http://", "https://", "/", "./", "env:", "$", "{", "<")):
        return True
    if " " in low and "-----begin" not in low:
        return True
    return False


def _is_test_file(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/").lower()
    parts = norm.split("/")
    name = parts[-1] if parts else ""
    return "tests" in parts or name.startswith("test_") or name.endswith("_test.py")


class _PythonSecretASTVisitor(ast.NodeVisitor):
    """AST visitor detecting hardcoded secrets in assignments, dicts, and keyword args."""

    def __init__(self, rel_path: str, source_lines: List[str]) -> None:
        self.rel_path = rel_path
        self.source_lines = source_lines
        self.is_test = _is_test_file(rel_path)
        self.findings: List[SecurityFinding] = []

    def _line_allowed(self, lineno: int) -> bool:
        if 1 <= lineno <= len(self.source_lines):
            return ALLOW_MARKER in self.source_lines[lineno - 1]
        return False

    def _check_string_value(self, value: str, lineno: int, var_hint: str = "") -> None:
        if not value or self._line_allowed(lineno):
            return

        # 1. High-confidence secret token patterns anywhere in AST string literals
        for rule_id, pattern in HIGH_CONFIDENCE_PATTERNS:
            m = pattern.search(value)
            if m:
                matched = m.group(0)
                if self.is_test and _is_placeholder(matched, is_test=True):
                    continue
                self.findings.append(
                    SecurityFinding(
                        rule_id=rule_id,
                        file_path=self.rel_path,
                        line=lineno,
                        message=f"Hardcoded secret pattern matched ({rule_id})",
                        masked_preview=_mask_secret(matched),
                    )
                )
                return

        # 2. Secret-named assignment / dict key / kwarg with high-entropy literal
        if var_hint and SECRET_VAR_NAME_RE.search(var_hint):
            if _is_placeholder(value):
                return
            if self.is_test and len(value) < 28:
                return
            if len(value) >= 16 and _shannon_entropy(value) >= 3.5:
                self.findings.append(
                    SecurityFinding(
                        rule_id="SEC_AST_HARDCODED_SECRET_LITERAL",
                        file_path=self.rel_path,
                        line=lineno,
                        message=f"High-entropy literal assigned to secret identifier '{var_hint}'",
                        masked_preview=_mask_secret(value),
                    )
                )

    def _extract_target_name(self, target: ast.AST) -> str:
        if isinstance(target, ast.Name):
            return target.id
        if isinstance(target, ast.Attribute):
            return target.attr
        if isinstance(target, ast.Subscript):
            sl = target.slice
            if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
                return sl.value
        return ""

    def visit_Assign(self, node: ast.Assign) -> None:
        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            for tgt in node.targets:
                name = self._extract_target_name(tgt)
                self._check_string_value(node.value.value, node.lineno, var_hint=name)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if node.value is not None and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            name = self._extract_target_name(node.target)
            self._check_string_value(node.value.value, node.lineno, var_hint=name)
        self.generic_visit(node)

    def visit_Dict(self, node: ast.Dict) -> None:
        for k, v in zip(node.keys, node.values):
            if (
                isinstance(k, ast.Constant)
                and isinstance(k.value, str)
                and isinstance(v, ast.Constant)
                and isinstance(v.value, str)
            ):
                self._check_string_value(v.value, getattr(v, "lineno", node.lineno), var_hint=k.value)
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        for kw in node.keywords:
            if kw.arg and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                self._check_string_value(kw.value.value, getattr(kw.value, "lineno", node.lineno), var_hint=kw.arg)
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str):
            self._check_string_value(node.value, getattr(node, "lineno", 1))
        self.generic_visit(node)


def scan_file_content(rel_path: str, content: str) -> List[SecurityFinding]:
    """Scan a single file's path and content using Python AST (for .py) or line scanning."""
    findings: List[SecurityFinding] = []
    norm_rel = rel_path.replace("\\", "/")

    for rule_id, pat in FORBIDDEN_FILE_PATTERNS:
        if pat.search(norm_rel):
            findings.append(
                SecurityFinding(
                    rule_id=rule_id,
                    file_path=norm_rel,
                    line=0,
                    message=f"Forbidden secret/snapshot file staged or tracked: {norm_rel}",
                )
            )
            return findings

    suffix = Path(norm_rel).suffix.lower()
    if suffix in SKIP_EXTENSIONS:
        return findings

    lines = content.splitlines()
    if suffix == ".py":
        try:
            tree = ast.parse(content, filename=norm_rel)
            visitor = _PythonSecretASTVisitor(norm_rel, lines)
            visitor.visit(tree)
            # Deduplicate findings at same (rule_id, line)
            seen = set()
            for f in visitor.findings:
                key = (f.rule_id, f.line)
                if key not in seen:
                    seen.add(key)
                    findings.append(f)
            return findings
        except SyntaxError as exc:
            _LOGGER.warning("AST parse failed for %s (%s); falling back to line scan.", norm_rel, exc)

    is_test = _is_test_file(norm_rel)
    for idx, line in enumerate(lines, start=1):
        if ALLOW_MARKER in line:
            continue
        for rule_id, pattern in HIGH_CONFIDENCE_PATTERNS:
            m = pattern.search(line)
            if m:
                matched = m.group(0)
                if is_test and _is_placeholder(matched, is_test=True):
                    continue
                findings.append(
                    SecurityFinding(
                        rule_id=rule_id,
                        file_path=norm_rel,
                        line=idx,
                        message=f"Secret pattern matched ({rule_id})",
                        masked_preview=_mask_secret(matched),
                    )
                )
    return findings


def _git_output(repo_root: Path, args: Sequence[str]) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo_root), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        return ""
    return res.stdout


def get_staged_files(repo_root: Path) -> List[str]:
    out = _git_output(repo_root, ["diff", "--cached", "--name-only", "--diff-filter=ACMR"])
    return [line.strip() for line in out.splitlines() if line.strip()]


def get_tracked_files(repo_root: Path) -> List[str]:
    out = _git_output(repo_root, ["ls-files"])
    return [line.strip() for line in out.splitlines() if line.strip()]


def read_staged_blob(repo_root: Path, rel_path: str) -> Optional[str]:
    res = subprocess.run(
        ["git", "-C", str(repo_root), "show", f":{rel_path}"],
        capture_output=True,
        check=False,
    )
    if res.returncode != 0:
        return None
    try:
        return res.stdout.decode("utf-8", errors="ignore")
    except Exception as exc:
        _LOGGER.warning("Unable to decode staged blob %s: %s", rel_path, exc)
        return None


def scan_paths(repo_root: Path, rel_paths: Iterable[str], *, staged: bool = False) -> List[SecurityFinding]:
    all_findings: List[SecurityFinding] = []
    for rel in rel_paths:
        if staged:
            text = read_staged_blob(repo_root, rel)
        else:
            fp = repo_root / rel
            if not fp.is_file():
                continue
            try:
                text = fp.read_text(encoding="utf-8", errors="ignore")
            except OSError as exc:
                _LOGGER.warning("Unable to read %s: %s", rel, exc)
                continue
        if text is None:
            continue
        all_findings.extend(scan_file_content(rel, text))
    return all_findings


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Chat105 Security AST Secret Leakage Guard")
    parser.add_argument("--repo", type=Path, default=REPO_ROOT, help="Target git repository root")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--staged", action="store_true", help="Scan staged git index blobs (pre-commit)")
    mode.add_argument("--tracked", action="store_true", help="Scan all git-tracked files (pre-push / audit)")
    parser.add_argument("files", nargs="*", help="Explicit relative file paths to scan")
    args = parser.parse_args(argv)

    repo = args.repo.resolve()
    if args.files:
        targets = list(args.files)
        findings = scan_paths(repo, targets, staged=False)
    elif args.staged:
        targets = get_staged_files(repo)
        findings = scan_paths(repo, targets, staged=True)
    else:
        targets = get_tracked_files(repo)
        findings = scan_paths(repo, targets, staged=False)

    if findings:
        _LOGGER.error("BLOCKED: %d security finding(s) detected across %d file(s):", len(findings), len(targets))
        for f in findings:
            loc = f"{f.file_path}:{f.line}" if f.line else f.file_path
            prev = f" [{f.masked_preview}]" if f.masked_preview else ""
            _LOGGER.error("  [%s] %s -- %s%s", f.rule_id, loc, f.message, prev)
        _LOGGER.error("Remove the secret or annotate legitimate test fixtures with '# %s'.", ALLOW_MARKER)
        return 1

    _LOGGER.info("PASS: 0 secret leakage findings across %d file(s).", len(targets))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
