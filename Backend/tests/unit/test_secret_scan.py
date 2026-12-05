"""The repository secret scanner reports secret locations without echoing values."""

from __future__ import annotations

from scripts.check_secrets import scan_content


def test_secret_scanner_detects_private_key_marker() -> None:
    content = b"header\n-----BEGIN " + b"PRIVATE KEY-----\nplaceholder\n"

    assert scan_content(content) == [("private-key", 2)]
