"""Privacy canary: unique markers planted in content fields, then searched for in every sink.

Plan 000 §6. Each slice registers its content flows in `flows.py` and, as storage arrives,
its sinks (DB dump, Redis, MinIO, job payloads, tmp dir) in `sinks.py`.
"""

from __future__ import annotations

import base64
import urllib.parse
import uuid
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Canaries:
    """One run's markers. `message` is message content; the rest are PII-shaped variants."""

    run: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    @property
    def message(self) -> str:
        return f"ZGCANARY-{self.run}"

    @property
    def phone(self) -> str:
        digits = str(int(self.run[:8], 16) % 10**8).zfill(8)
        return f"+2519{digits}"

    @property
    def email(self) -> str:
        return f"zgcanary{self.run}@example.com"

    @property
    def url(self) -> str:
        return f"https://zgcanary-{self.run}.example/x"

    @property
    def handle(self) -> str:
        return f"@zgcanary{self.run}"

    @property
    def geez(self) -> str:
        return f"ሰላም ZGCANARY-{self.run} ጽሑፍ"

    def all(self) -> dict[str, str]:
        return {
            "message": self.message,
            "phone": self.phone,
            "email": self.email,
            "url": self.url,
            "handle": self.handle,
            "geez": self.geez,
        }

    def needles(self) -> dict[str, str]:
        """Every searchable form: plain, lowercase, base64, hex and URL-encoded."""
        out: dict[str, str] = {}
        for name, value in self.all().items():
            core = self.run if name == "geez" else value  # Ge'ez form: look for the run id too
            raw = core.encode()
            out[f"{name}"] = core
            out[f"{name}:lower"] = core.lower()
            out[f"{name}:b64"] = base64.b64encode(raw).decode().rstrip("=")
            out[f"{name}:hex"] = raw.hex()
            out[f"{name}:url"] = urllib.parse.quote(core)
        return out


@dataclass(frozen=True)
class Hit:
    sink: str
    needle: str


def scan(sinks: dict[str, str], canaries: Canaries) -> list[Hit]:
    hits: list[Hit] = []
    needles = canaries.needles()
    for sink, text in sinks.items():
        hay = text.lower()
        for name, needle in needles.items():
            if needle and needle.lower() in hay:
                hits.append(Hit(sink, name))
    return hits
