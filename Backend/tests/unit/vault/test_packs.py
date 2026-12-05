"""S6 unit tests: manifest signing, verification codes, tamper detection, HTML and PDF rendering.

PDF tests need WeasyPrint (Pango) and Noto fonts: they run in the Docker image
(`docker compose --profile dev run --rm api pytest tests/unit/vault/test_packs.py`) and skip on
hosts without them. Synthetic data only.
"""

from __future__ import annotations

import copy
import hashlib
import io
import os
import tempfile
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from nacl.signing import SigningKey

from app.core.ethiopian_calendar import to_ethiopian
from app.core.i18n import TemplateCatalog
from app.db.models import ChainReceipt, EvidenceItem
from app.vault.chain import compute_chain_hash, genesis_hash
from app.vault.crypto import key_id_for
from app.vault.packs import build_manifest, normalise_code, sign_manifest, verification_code
from app.vault.receipts import issue_receipt
from app.vault.render import RenderItem, build_html
from app.vault.verify import verify_manifest

KEY = SigningKey(b"\x07" * 32)
VK = bytes(KEY.verify_key)
KID = key_id_for(VK)
CASE = uuid.UUID("01900000-0000-7000-8000-000000000abc")
T0 = datetime(2026, 11, 20, 9, 30, tzinfo=UTC)
AMHARIC = "ሰላም፣ ይህ የሙከራ ማስፈራሪያ መልእክት ነው። ገንዘብ ላኪ"  # synthetic
TIGRINYA = "ሰላም እዚ ናይ ፈተነ ጽሑፍ እዩ"  # synthetic


def _case(n: int = 3) -> tuple[list[EvidenceItem], list[ChainReceipt]]:
    items, receipts, prev = [], [], genesis_hash(CASE)
    for seq in range(1, n + 1):
        ih = hashlib.sha256(f"synthetic item {seq}".encode()).hexdigest()
        at = T0 + timedelta(hours=seq)
        ch = compute_chain_hash(prev, ih, at)
        items.append(EvidenceItem(
            id=uuid.uuid4(), case_id=CASE, seq=seq, captured_at=at, category="threat",
            severity="high" if seq == n else "medium", reason_codes=["PAYMENT_DEMAND"],
            item_hash=ih, prev_chain_hash=prev, chain_hash=ch,
        ))  # fmt: skip
        rc = issue_receipt(KEY, case_id=CASE, seq=seq, chain_hash=ch,
                           received_at=at + timedelta(seconds=5))  # fmt: skip
        receipts.append(ChainReceipt(seq=seq, chain_hash=ch, received_at=rc.received_at,
                                     signature=rc.signature, key_id=rc.key_id))  # fmt: skip
        prev = ch
    return items, receipts


def _signed(n: int = 3) -> tuple[dict[str, Any], bytes, str]:
    items, receipts = _case(n)
    m = build_manifest(case_id=CASE, genesis_hash=genesis_hash(CASE), items=items,
                       receipts=receipts, key_id=KID, issued_at=T0 + timedelta(days=1))  # fmt: skip
    sig, code = sign_manifest(KEY, m)
    return m, sig, code


def test_manifest_is_metadata_only_and_verifies() -> None:
    m, sig, code = _signed()
    assert m["item_count"] == 3
    assert m["final_chain_hash"] == m["items"][-1]["chain_hash"]
    assert m["risk"]["suggestion"] is True
    assert "synthetic item" not in str(m)  # hashes only, never content
    r = verify_manifest(m, sig, VK)
    assert r.valid
    assert r.code == code
    assert r.signer_key_id == KID


def test_code_format_check_char_and_typos() -> None:
    _m, sig, code = _signed()
    assert len(code) == 21
    assert code.count("-") == 4
    assert normalise_code(code.lower()) == code
    assert normalise_code(code.replace("-", "")) == code
    swapped = code[:-1] + ("0" if code[-1] != "0" else "1")
    assert normalise_code(swapped) is None  # check character catches a typo
    assert normalise_code("not-a-code") is None
    assert verification_code("a" * 64, sig) != verification_code("b" * 64, sig)


@pytest.mark.parametrize(
    ("mutate", "sig_ok", "chain_ok", "seq"),
    [
        (lambda m: m["items"][1].__setitem__("item_hash", "f" * 64), False, False, 2),
        (lambda m: m["items"].pop(1), False, False, 2),  # removed item
        (lambda m: m["items"].pop(), False, False, 3),  # removed last item
        (lambda m: m["items"].reverse(), False, False, 1),
        (lambda m: m["items"][0].__setitem__("captured_at", "2026-11-20T09:31:00.000Z"),
         False, False, 1),
        (lambda m: m.__setitem__("issued_at", "2027-01-01T00:00:00.000Z"), False, True, None),
        (lambda m: m["risk"].__setitem__("band", "low"), False, True, None),
    ],
)  # fmt: skip
def test_tampering_is_detected(mutate: Any, sig_ok: bool, chain_ok: bool, seq: int | None) -> None:
    m, sig, _ = _signed()
    t = copy.deepcopy(m)
    mutate(t)
    r = verify_manifest(t, sig, VK)
    assert r.valid is False
    assert r.signature_valid is sig_ok
    assert r.chain_valid is chain_ok
    assert r.broken_seq == seq


def test_removed_item_with_consistent_rewrite_still_fails_signature() -> None:
    """An attacker who removes the last item and fixes count + final hash cannot re-sign."""
    m, sig, _ = _signed()
    t = copy.deepcopy(m)
    t["items"].pop()
    t["item_count"] = 2
    t["final_chain_hash"] = t["items"][-1]["chain_hash"]
    r = verify_manifest(t, sig, VK)
    assert r.chain_valid is True
    assert r.signature_valid is False
    assert r.valid is False


def test_wrong_key_and_forged_receipt() -> None:
    m, sig, _ = _signed()
    other = bytes(SigningKey(b"\x09" * 32).verify_key)
    assert verify_manifest(m, sig, other).signature_valid is False
    t = copy.deepcopy(m)
    t["items"][0]["receipt_sig"] = "00" * 64
    assert verify_manifest(t, sig, VK).receipts_valid is False
    assert verify_manifest({"kind": "x"}, sig, VK).reason == "malformed_manifest"


def test_empty_case_manifest() -> None:
    m, sig, _ = _signed(0)
    assert m["final_chain_hash"] == genesis_hash(CASE)
    assert verify_manifest(m, sig, VK).valid


def _html(items: list[RenderItem]) -> str:
    m, sig, code = _signed()
    return build_html(m, verify_manifest(m, sig, VK), code, items, templates=TemplateCatalog(),
                      lang="en", verify_url="")  # fmt: skip


def test_html_has_required_sections_and_escapes_content() -> None:
    doc = _html([RenderItem(1, text=AMHARIC), RenderItem(2, text="<script>alert(1)</script>")])
    for needle in ("Evidence pack", "Verification code", "Integrity check", "AI suggestion",
                   "Item list", "Timeline", "Reporting options", "7711", "991",
                   "+251 11 550 8394", "pending legal review", "Ethiopian calendar",
                   to_ethiopian(T0.date()).isoformat(), AMHARIC, "data:image/svg+xml"):  # fmt: skip
        assert needle in doc, needle
    assert "<script>" not in doc
    assert "&lt;script&gt;" in doc


def test_html_escapes_untrusted_image_urls() -> None:
    probe = '<img src="http://127.0.0.1:8080/internal" onerror="alert(1)">'
    doc = _html([RenderItem(1, text=probe)])

    assert probe not in doc
    assert "&lt;img src=&quot;http://127.0.0.1:8080/internal&quot;" in doc
    assert "Content not included" in doc  # manifest items 2 and 3 were not supplied


def _weasyprint_ok() -> bool:
    try:
        import weasyprint  # noqa: F401
    except (ImportError, OSError):
        return False
    return True


needs_pdf = pytest.mark.skipif(
    not _weasyprint_ok(), reason="WeasyPrint/Pango not available (runs in the Docker image)"
)


@needs_pdf
@pytest.mark.performance
def test_pdf_renders_geez_in_memory_and_writes_nothing(
    record_property: Callable[[str, object], None],
) -> None:
    from pypdf import PdfReader

    from app.vault.render import render_pdf

    tmp = tempfile.gettempdir()
    before = set(os.listdir(tmp))
    doc = _html([RenderItem(1, text=AMHARIC), RenderItem(2, text=TIGRINYA),
                 RenderItem(3, text="Send 5000 birr tonight (synthetic)")])  # fmt: skip
    started = time.perf_counter()
    pdf = render_pdf(doc)
    latency_ms = (time.perf_counter() - started) * 1000
    record_property("pack_pdf_render_latency_ms", round(latency_ms, 2))
    assert set(os.listdir(tmp)) == before  # nothing written to disk
    assert pdf.startswith(b"%PDF-")
    reader = PdfReader(io.BytesIO(pdf))
    assert len(reader.pages) >= 5
    text = "".join(p.extract_text() or "" for p in reader.pages).replace("\x00", "")
    squashed = "".join(text.split())
    for phrase in (AMHARIC, TIGRINYA):
        assert "".join(phrase.split()) in squashed, phrase  # Ge'ez survives in the text layer
    assert "Evidence pack" in text
    assert "Reporting options" in text
    # Sample artifact for manual viewing (reports/ is git-ignored; synthetic content only).
    out = Path("reports/packs/sample-evidence-pack.pdf")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(pdf)
