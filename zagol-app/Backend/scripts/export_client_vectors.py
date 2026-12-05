"""Export the client parity bundle (frontend gap K3): lexicon + normalization/rules/detect vectors.

The browser runs normalization, language ID, rules, Stage 1 and fusion on the device (FR-DET-8).
This script writes, from the reference Python implementation:

- `models/client/lexicon.json`: approved lexicon entries (the prod set), the Latin-script Amharic
  variant rules and the function-word lists, with the lexicon and normalization versions.
- `models/client/vectors.json`: synthetic inputs with the reference outputs of `normalize`,
  `identify`, `apply_rules` and the full rules + Stage 1 detector. The JS port must reproduce them.

Inputs are synthetic (CLAUDE rule 1). Output is deterministic; `--check` exits 1 when stale.

    python -m scripts.export_client_vectors [--check]
"""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path
from typing import Any

import yaml

from app.ai.fusion import fuse
from app.ai.langid import FUNCTION_WORDS_FILE, identify
from app.ai.lexicon import FILE_LANG, load_lexicon
from app.ai.normalize import NORMALIZATION_VERSION, VARIANTS_FILE, normalize
from app.ai.rules import apply_rules
from app.ai.stage1 import load_stage1

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "models" / "client"
STAGE1_DIR = ROOT / "models" / "stage1"

# Synthetic inputs only. They exercise every normalization step and every English rule family.
INPUTS: tuple[str, ...] = (
    "",
    "   ",
    "Hello there",
    "HELLO   World\t\tagain\n\nok",
    "s3nd m3 th3 m0ney",
    "5000birr and birr100 and 1.5k",
    "noooooo wayyyy!!!",
    "Caf\u00e9 na\u00efve r\u00e9sum\u00e9",
    "it\u2019s you\u2018re don\u00b4t",
    "zero\u200bwidth\u200djoin\u00adsoft\u202eflip\u2066iso\u2069",
    "e\u0301 a\u0308 combining",
    "ሰላም፡እንዴት፡ነህ።",
    "ሐሙስ ኀይል ሠላም ዐይን ፀሐይ",
    "ቈ ቐ ቑ test",
    "ሰላም hello mixed ጽሑፍ",
    "'quoted' ''double'' ''",
    "phone 0911 23 45 67 and +251 911234567",
    "visit https://example.com/x or t.me/somebot",
    "Send 5000 birr or I will post your photos to everyone",
    "pay me 10k birr within 24 hours or your family will see the pictures",
    "I know where you live. I will kill you. I have a knife",
    "every morning you always walk to school alone",
    "I'm watching you, answer me now",
    "you slut, nobody likes you",
    "I made a fake account with your photos",
    "I want to die, nothing matters",
    "my ex said he will leak my nudes tonight",
    "lol just kidding haha",
    "she wrote: I will kill you tonight",
    "send me nudes or else",
    "Your address is Bole street, everyone will know where you live",
    "you have 2 hours. transfer 3,000 etb on telebirr",
    "I'll hurt you, watch your back",
    "nice body, show me your boobs",
    "Selam, endet neh? Ishi, ameseginalehu",
    "Akkam jirta? Nagaa dha",
    "ገንዘብ ላክ ወይም ፎቶህን አሰራጫለሁ",
    "ꬁꬂ ⶀⶁ ᎀᎁ extended ethiopic",
    "\U0001f600 emoji \U0001f44d\U0001f3fd test \U0001d49c\U0001d4b7\U0001d4b8",
    "\ufb01ne ligature and \uff26\uff35\uff2c\uff2c\uff37\uff29\uff24\uff34\uff28",
)


def _lexicon_export() -> dict[str, Any]:
    lex = load_lexicon(include_proposed=False)
    variants = yaml.safe_load(VARIANTS_FILE.read_text(encoding="utf-8")) or {}
    fw = yaml.safe_load(FUNCTION_WORDS_FILE.read_text(encoding="utf-8")) or {}
    return {
        "lexicon_version": lex.version,
        "normalization_version": NORMALIZATION_VERSION,
        "unreviewed": lex.unreviewed,
        "languages": sorted(set(FILE_LANG.values())),
        "entries": [
            {
                "id": e.id,
                "language": e.language,
                "kind": e.kind,
                "pattern": e.pattern,
                "categories": list(e.categories),
                "reason_code": str(e.reason_code) if e.reason_code is not None else None,
                "signal": e.signal,
                "weight": e.weight,
            }
            for e in lex.entries
        ],
        "variants": [
            {"pattern": r["pattern"], "replace": str(r["replace"])}
            for r in variants.get("rules", [])
        ],
        "function_words": {
            lang: [str(w) for w in (fw.get(lang) or {}).get("words", [])]
            for lang in ("en", "om", "am-Latn")
        },
    }


def _vectors() -> dict[str, Any]:
    lex = load_lexicon(include_proposed=False)
    key = base64.b64decode((STAGE1_DIR / "signing_key.pub").read_text("ascii").strip())
    model, _ = load_stage1(STAGE1_DIR, key)
    out: list[dict[str, Any]] = []
    for text in INPUTS:
        nt = normalize(text)
        lid = identify(nt)
        rules = apply_rules(nt, lid, lex)
        s1 = model.predict(nt.norm, frozenset(str(c) for c in rules.reason_codes))
        versions = {
            "normalization": NORMALIZATION_VERSION,
            "lexicon": lex.version,
            "stage1": model.version,
        }
        res = fuse(rules, s1, lid, versions)
        out.append(
            {
                "text": text,
                "normalize": {
                    "norm": nt.norm,
                    "src_start": list(nt.src_start),
                    "src_end": list(nt.src_end),
                    "tokens": [[t.text, t.start, t.end, t.key] for t in nt.tokens],
                },
                "langid": {
                    "script": lid.script,
                    "lang": lid.lang,
                    "confidence": lid.confidence,
                    "candidates": sorted(lid.candidates),
                },
                "rules": {
                    "categories": rules.categories,
                    "reason_codes": [str(c) for c in rules.reason_codes],
                    "spans": [
                        [
                            s.start,
                            s.end,
                            str(s.reason_code) if s.reason_code else None,
                            s.entry_id,
                            s.signal,
                        ]
                        for s in rules.spans
                    ],
                    "severity": rules.severity_hint.label,
                    "is_quote": rules.is_quote,
                    "signals": list(rules.signals),
                    "combos": list(rules.combos),
                },
                "detect": {
                    "categories": res.categories,
                    "severity": res.severity.label,
                    "confidence": res.confidence,
                    "reason_codes": list(res.reason_codes),
                    "is_quote_or_report": res.is_quote_or_report,
                    "needs_care": res.needs_care,
                    "abstain": res.abstain,
                    "danger": (
                        None
                        if res.danger is None
                        else {
                            "self_harm": res.danger.self_harm,
                            "imminent_violence": res.danger.imminent_violence,
                        }
                    ),
                },
            }
        )
    return {
        "synthetic": True,
        "tolerance": 1e-3,
        "offsets": "code_points",
        "lexicon_version": lex.version,
        "normalization_version": NORMALIZATION_VERSION,
        "stage1_version": model.version,
        "vectors": out,
    }


def _dump(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def main(argv: list[str]) -> int:
    check = "--check" in argv
    files = {"lexicon.json": _dump(_lexicon_export()), "vectors.json": _dump(_vectors())}
    stale = []
    for name, text in files.items():
        path = OUT_DIR / name
        current = path.read_text(encoding="utf-8") if path.is_file() else None
        if current != text:
            stale.append(name)
            if not check:
                OUT_DIR.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8", newline="\n")
    if check and stale:
        print(f"stale: {', '.join(stale)} (run python -m scripts.export_client_vectors)")
        return 1
    print("client bundle up to date" if not stale else f"wrote {', '.join(stale)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
