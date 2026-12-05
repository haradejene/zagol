"""Court-ready PDF rendering, in memory only (ARCHITECTURE 5, SRS FR-EVD-7, NFR-LOC-2).

Input: the server-signed manifest plus plaintext she decrypted on her device for the items she
chooses to include. HTML is built in memory (every value escaped), rendered by WeasyPrint to a
bytes object, and returned. Nothing touches disk, DB, cache, queue or logs except the PDF's
SHA-256. Fonts: Noto Sans Ethiopic for Ge'ez, Noto Sans for Latin (installed in the image).
"""

from __future__ import annotations

import base64
import html
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import segno

from app.core.ethiopian_calendar import to_ethiopian
from app.core.i18n import Lang, TemplateCatalog
from app.core.time import ensure_utc
from app.vault.verify import VerifyReport

FONT_STACK = '"Noto Sans Ethiopic", "Noto Sans", "DejaVu Sans", sans-serif'
CSS = f"""
@page {{ size: A4; margin: 18mm 16mm 20mm 16mm;
  @bottom-right {{ content: "$page " counter(page) " / " counter(pages); font-size: 8pt; }}
  @bottom-left {{ content: "$code"; font-size: 8pt; }} }}
body {{ font-family: {FONT_STACK}; font-size: 10pt; line-height: 1.45; color: #111; }}
h1 {{ font-size: 22pt; margin: 0 0 4mm 0; }}
h2 {{ font-size: 14pt; margin: 8mm 0 3mm 0; border-bottom: 1px solid #999; }}
h3 {{ font-size: 11pt; margin: 5mm 0 2mm 0; }}
.cover {{ page-break-after: always; }}
.muted {{ color: #555; font-size: 9pt; }}
.code {{ font-family: "DejaVu Sans Mono", monospace; font-size: 16pt; letter-spacing: 1px; }}
.hash {{ font-family: "DejaVu Sans Mono", monospace; font-size: 7pt; word-break: break-all; }}
.bad {{ color: #a00; font-weight: bold; }}
.ok {{ color: #060; font-weight: bold; }}
.label {{ border: 1px solid #c90; background: #fff8e6; padding: 2mm; }}
table {{ border-collapse: collapse; width: 100%; font-size: 8.5pt; }}
th, td {{ border: 1px solid #bbb; padding: 1.2mm; vertical-align: top; text-align: left; }}
.content {{ white-space: pre-wrap; border-left: 3px solid #ccc; padding-left: 3mm; }}
.item {{ page-break-inside: avoid; }}
img.evidence {{ max-width: 100%; max-height: 120mm; }}
.page {{ page-break-before: always; }}
"""


@dataclass(frozen=True, slots=True)
class RenderItem:
    seq: int
    text: str | None = None
    image_png: bytes | None = None


def _e(value: object) -> str:
    return html.escape(str(value), quote=True)


def _dates(iso: str | None) -> tuple[str, str]:
    if not iso:
        return "-", "-"
    dt = ensure_utc(datetime.fromisoformat(iso.replace("Z", "+00:00")))
    eth = to_ethiopian(dt.date())
    return dt.strftime("%Y-%m-%d %H:%M UTC"), f"{eth.isoformat()} ({dt.strftime('%H:%M')} UTC)"


def build_html(
    manifest: dict[str, Any],
    report: VerifyReport,
    code: str,
    items: Sequence[RenderItem],
    *,
    templates: TemplateCatalog,
    lang: Lang,
    verify_url: str,
) -> str:
    def t(key: str, **kw: object) -> str:
        return templates.get("packs", key, lang, **kw).text

    qr = segno.make(verify_url or f"zagol-verify:{code}", error="m")
    qr_uri = qr.svg_data_uri(scale=4)
    greg, eth = _dates(manifest.get("issued_at"))
    entries: list[dict[str, Any]] = list(manifest.get("items", []))
    by_seq = {i.seq: i for i in items}
    css = CSS.replace("$page", t("page")).replace("$code", _e(code))
    out: list[str] = [f"<!DOCTYPE html><html lang='{_e(lang)}'><head><meta charset='utf-8'>",
                      f"<style>{css}</style></head><body>"]  # fmt: skip

    # Cover
    out += [
        "<section class='cover'>",
        f"<h1>{_e(t('title'))}</h1><p>{_e(t('subtitle'))}</p>",
        "<table>",
        f"<tr><th>{_e(t('case_ref'))}</th><td>{_e(str(manifest.get('case_id', ''))[:8])}</td></tr>",
        f"<tr><th>{_e(t('issued'))}</th><td>{_e(t('gregorian'))}: {_e(greg)}<br>"
        f"{_e(t('ethiopian'))}: {_e(eth)}</td></tr>",
        f"<tr><th>{_e(t('items_count'))}</th><td>{len(entries)}</td></tr>",
        "</table>",
        f"<h2>{_e(t('verification_code'))}</h2><p class='code'>{_e(code)}</p>",
        f"<img src='{qr_uri}' alt='QR' width='150' height='150'>",
        f"<p class='muted'>{_e(t('how_to_verify'))}</p>",
        "</section>",
    ]

    # Integrity
    out.append(f"<h2>{_e(t('integrity_title'))}</h2>")
    if report.valid:
        out.append(f"<p class='ok'>{_e(t('integrity_ok'))}</p>")
    else:
        reason = report.reason or ("signature" if not report.signature_valid else "receipts")
        broken = t("integrity_broken", reason=reason, seq=report.broken_seq or "-")
        out.append(f"<p class='bad'>{_e(broken)}</p>")
    out += [
        f"<p>{_e(t('signer'))}: <span class='hash'>{_e(report.signer_key_id)}</span><br>",
        f"{_e(t('final_hash'))}: <span class='hash'>{_e(manifest.get('final_chain_hash', ''))}"
        "</span></p>",
    ]

    # AI severity summary (suggestion)
    risk = manifest.get("risk") or {}
    counts = Counter(str(e.get("severity", "none")) for e in entries)
    out += [
        f"<h2>{_e(t('ai_title'))}</h2>",
        f"<p class='label'>{_e(t('ai_body', band=risk.get('band', '-'), score=risk.get('score', '-')))}"  # noqa: E501
        "</p>",
        f"<p>{_e(t('severity_counts'))}: "
        + ", ".join(f"{_e(k)}: {v}" for k, v in sorted(counts.items()))
        + "</p>",
    ]

    # Item list
    out += [
        f"<h2 class='page'>{_e(t('list_title'))}</h2><table><tr>",
        f"<th>{_e(t('col_seq'))}</th><th>{_e(t('col_time'))}</th>",
        f"<th>{_e(t('col_category'))}</th><th>{_e(t('col_severity'))}</th>",
        f"<th>{_e(t('col_hash'))}</th></tr>",
    ]
    for e in entries:
        g, et = _dates(e.get("captured_at"))
        out.append(
            f"<tr><td>{_e(e.get('seq'))}</td><td>{_e(g)}<br><span class='muted'>"
            f"{_e(t('ethiopian'))}: {_e(et)}</span></td><td>{_e(e.get('category', ''))}</td>"
            f"<td>{_e(e.get('severity', ''))}</td><td class='hash'>{_e(e.get('item_hash', ''))}"
            "</td></tr>"
        )
    out.append("</table>")

    # Items (content she chose to include)
    out.append(f"<h2 class='page'>{_e(t('items_title'))}</h2>")
    for e in entries:
        seq = int(e.get("seq", 0))
        g, et = _dates(e.get("captured_at"))
        out.append(f"<div class='item'><h3>{_e(t('col_seq'))} {seq} &middot; {_e(g)} &middot; "
                   f"{_e(et)}</h3>")  # fmt: skip
        it = by_seq.get(seq)
        if it is None or (it.text is None and it.image_png is None):
            out.append(f"<p class='muted'>{_e(t('item_not_included'))}</p>")
        if it is not None and it.text:
            out.append(f"<div class='content'>{_e(it.text)}</div>")
        if it is not None and it.image_png:
            data = base64.b64encode(it.image_png).decode()
            out.append(f"<img class='evidence' src='data:image/png;base64,{data}' alt=''>")
        out.append(f"<p class='hash'>{_e(e.get('item_hash', ''))}</p></div>")

    # Timeline
    out += [f"<h2 class='page'>{_e(t('timeline_title'))}</h2>", "<table>"]
    for e in sorted(entries, key=lambda x: str(x.get("captured_at", ""))):
        g, et = _dates(e.get("captured_at"))
        out.append(f"<tr><td>{_e(g)}<br><span class='muted'>{_e(et)}</span></td>"
                   f"<td>{_e(e.get('category', ''))} ({_e(e.get('severity', ''))})</td>"
                   f"<td>{_e(t('col_seq'))} {_e(e.get('seq'))}</td></tr>")  # fmt: skip
    out.append("</table>")

    # Reporting options + disclaimer
    out += [
        f"<h2 class='page'>{_e(t('options_title'))}</h2>",
        f"<p>{_e(t('options_intro'))}</p><ul>",
        *(f"<li>{_e(t(k))}</li>" for k in ("option_police", "option_helpline", "option_legal",
                                            "option_platform")),
        f"</ul><p class='muted'>{_e(t('legal_review_pending'))}</p>",
        f"<h2>{_e(t('disclaimer_title'))}</h2><p>{_e(t('disclaimer'))}</p>",
        f"<p class='muted'>{_e(t('legal_review_pending'))}</p>",
        "</body></html>",
    ]  # fmt: skip
    return "".join(out)


def render_pdf(html_doc: str) -> bytes:
    """HTML -> PDF bytes in memory (WeasyPrint is imported lazily: it needs Pango)."""
    from weasyprint import HTML

    pdf = HTML(string=html_doc, base_url=None).write_pdf()
    if not isinstance(pdf, bytes):  # pragma: no cover - write_pdf() without target returns bytes
        raise TypeError("weasyprint returned no bytes")
    return pdf
