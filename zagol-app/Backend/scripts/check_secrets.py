"""Scan tracked and non-ignored working-tree files for high-confidence secret formats."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[bytes]], ...] = (
    ("private-key", re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("aws-access-key", re.compile(rb"\bAKIA[0-9A-Z]{16}\b")),
    (
        "github-token",
        re.compile(rb"\b(?:gh[pousr]_[A-Za-z0-9_]{36,}|github_pat_[A-Za-z0-9_]{20,})\b"),
    ),
    ("google-api-key", re.compile(rb"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("stripe-live-key", re.compile(rb"\b(?:sk|rk)_live_[A-Za-z0-9]{20,}\b")),
)


def scan_content(content: bytes) -> list[tuple[str, int]]:
    findings: list[tuple[str, int]] = []
    for name, pattern in SECRET_PATTERNS:
        for match in pattern.finditer(content):
            line = content.count(b"\n", 0, match.start()) + 1
            findings.append((name, line))
    return findings


def scan_repository(root: Path) -> list[str]:
    """Use a fixed, shell-free git command to enumerate repository files."""
    git = shutil.which("git")
    if git is None:
        raise RuntimeError("git is required to scan repository files")
    result = subprocess.run(  # noqa: S603
        [git, "-C", str(root), "ls-files", "-co", "--exclude-standard", "-z"],
        check=True,
        capture_output=True,
    )
    findings: list[str] = []
    for raw_path in result.stdout.split(b"\0"):
        if not raw_path:
            continue
        rel_path = Path(os.fsdecode(raw_path))
        if rel_path.name == ".env" or (
            rel_path.name.startswith(".env.") and rel_path.name != ".env.example"
        ):
            findings.append(f"{rel_path}:1: environment-file")
            continue
        path = root / rel_path
        if not path.is_file():
            continue
        content = path.read_bytes()
        if b"\0" in content:
            continue
        findings.extend(f"{rel_path}:{line}:{name}" for name, line in scan_content(content))
    return findings


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    findings = scan_repository(root)
    if findings:
        print("Potential secrets detected (values are intentionally not printed):")
        for finding in findings:
            print(f"  {finding}")
        return 1
    print("Secret scan passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
