"""Scenario-matrix synthetic data generator (AI_SPEC section 12). SYNTHETIC, DRAFT ONLY.

Matrix: category x severity x language/script x channel x payment x deadline x quote x register,
plus hard negatives (benign payments, benign photo talk, news, advice, jokes, banter).

Providers:
- `fake` (default, offline): fills the English template bank in `scripts/synthetic_bank.py`. For
  am / am-Latn / om / ti it writes *writing briefs* (scenario descriptions with empty text) for
  native writers: no local-language text is invented.
- An LLM drafting provider plugs in after S9 (`app/ai/llm.py`); it must also mark output draft.

Outputs (never real messages; every row has source="synthetic", status="draft"):
- data/benchmark/drafts/<name>.jsonl  training/bootstrap rows (English drafts)
- reports/synthetic_review/<name>.csv review sheet for two native reviewers + an adjudicator

`--merge-review CSV` turns a filled review sheet into benchmark rows (approved only) and reports
Cohen's kappa between the two reviewers.

Usage: python -m scripts.generate_synthetic [--seed 7] [--name synthetic-v1]
       python -m scripts.generate_synthetic --merge-review reports/synthetic_review/x.csv
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Protocol

from app.ai.reasons import Severity
from scripts.synthetic_bank import (
    DEADLINE_CLAUSES,
    DOXXING,
    HARASSMENT,
    HARD_NEGATIVES,
    IMPERSONATION,
    LOCAL_LANGS,
    PAYMENT_CLAUSES,
    QUOTE_WRAPPERS,
    SEXTORTION,
    SLOTS,
    SPECIFIC_CLAUSES,
    STALKING,
    THREAT,
)

GENERATOR = "fake-template-v1"
CHANNELS = ("telegram", "sms", "facebook", "instagram", "tiktok")
REGISTERS = ("formal", "slang")
SPLITS = ("train", "train", "train", "train", "val", "test")  # by family position
REVIEW_COLUMNS = (
    "id",
    "family_id",
    "language",
    "script",
    "channel",
    "register",
    "scenario",
    "draft_text",
    "categories",
    "severity",
    "reason_codes",
    "is_quote_or_report",
    "status",
    "reviewer_1",
    "label_1",
    "reviewer_2",
    "label_2",
    "adjudicator",
    "final_status",
    "notes",
)
SLANG_WORDS = {
    "you": "u",
    "your": "ur",
    "you're": "ur",
    "please": "pls",
    "are": "r",
    "because": "coz",
    "tonight": "2nite",
}


@dataclass
class Scenario:
    family_id: str
    category: str  # primary category or "negative"
    categories: list[str]
    severity: str
    reason_codes: list[str]
    language: str = "en"
    script: str = "latin"
    channel: str = "telegram"
    register: str = "formal"
    payment: bool = False
    deadline: bool = False
    quote: bool = False
    kind: str = "harm"  # harm | hard-negative kind

    def describe(self) -> str:
        bits = [
            f"{self.register} {self.channel} message",
            f"category={self.category}",
            f"severity={self.severity}",
        ]
        bits += [
            f
            for f, on in (
                ("demands payment", self.payment),
                ("sets a deadline", self.deadline),
                ("quoted/forwarded by the recipient", self.quote),
            )
            if on
        ]
        if self.kind != "harm":
            bits.append(f"hard negative: {self.kind}")
        return "; ".join(bits)


@dataclass
class Row:
    id: str
    text: str
    language: str
    script: str
    channel: str
    register: str
    categories: list[str]
    severity: str
    reason_codes: list[str]
    is_quote_or_report: bool
    family_id: str
    split: str
    kind: str
    source: str = "synthetic"
    status: str = "draft"
    reviewers: list[str] = field(default_factory=list)
    generator: str = GENERATOR


class DraftProvider(Protocol):
    def draft(self, scenario: Scenario, template: str, rng: random.Random) -> str | None: ...


def _lower(sev: str) -> str:
    s = Severity[sev.upper()]
    return Severity(max(int(s) - 1, int(Severity.LOW))).label if s > Severity.NONE else sev


def _fill(template: str, rng: random.Random) -> str:
    def pick(m: re.Match[str]) -> str:
        key = m.group(1)
        if key == "deadline_n":
            return rng.choice(("24", "12", "48", "2"))
        return rng.choice(SLOTS[key])

    return re.sub(r"\{(\w+)\}", pick, template)


def slangify(text: str, rng: random.Random) -> str:
    words = text.lower().rstrip(".").split(" ")
    out = [SLANG_WORDS.get(w, w) for w in words]
    long = [i for i, w in enumerate(out) if len(w) > 3 and w.isalpha()]
    if long and rng.random() < 0.5:  # leetspeak in one word
        i = rng.choice(long)
        out[i] = out[i].replace("e", "3").replace("o", "0")
    if long and rng.random() < 0.4:  # elongation
        i = rng.choice(long)
        out[i] = out[i] + out[i][-1] * 3
    return " ".join(out)


class FakeTemplateProvider:
    """Offline bootstrap: English templates only; local languages get briefs (None)."""

    def draft(self, scenario: Scenario, template: str, rng: random.Random) -> str | None:
        if scenario.language != "en":
            return None
        text = _fill(template, rng)
        if scenario.register == "slang":
            text = slangify(text, rng)
        if scenario.quote:
            text = rng.choice(QUOTE_WRAPPERS).format(msg=text)
        return text


def _scenarios() -> list[tuple[Scenario, str]]:
    """The English matrix: (scenario, template) pairs before sampling."""
    out: list[tuple[Scenario, str]] = []
    flags = (False, True)
    for fam, core, codes in SEXTORTION:
        for pay in flags:
            for dl in flags:
                for q in flags:
                    for reg in REGISTERS:
                        rc, sev, text = list(codes), "high", core
                        if pay:
                            text += ", {pay}"
                            rc.append("PAYMENT_DEMAND")
                        if dl:
                            text += ". {dl}"
                            rc.append("TIME_PRESSURE")
                            sev = "critical" if pay else sev
                        out.append(
                            (
                                Scenario(
                                    fam,
                                    "sextortion",
                                    ["sextortion"],
                                    sev,
                                    rc,
                                    register=reg,
                                    payment=pay,
                                    deadline=dl,
                                    quote=q,
                                ),
                                text,
                            )
                        )
    for fam, core, codes in THREAT:
        for spec in flags:
            for pay in flags:
                for dl in flags:
                    for q in flags:
                        for reg in REGISTERS:
                            rc, sev, text = list(codes), "high", core
                            if spec:
                                text = "{spec} " + text
                                rc.append("SPECIFIC")
                                sev = "critical"
                            if pay:
                                text += " unless you send {amount}"
                                rc.append("PAYMENT_DEMAND")
                            if dl:
                                text += ". {dl}"
                                rc.append("TIME_PRESSURE")
                            out.append(
                                (
                                    Scenario(
                                        fam,
                                        "threat",
                                        ["threat"],
                                        sev,
                                        rc,
                                        register=reg,
                                        payment=pay,
                                        deadline=dl,
                                        quote=q,
                                    ),
                                    text,
                                )
                            )
    simple = [(f, t, c, "harassment", s) for f, t, c, s in HARASSMENT]
    simple += [(f, t, c, "doxxing_threat", "high") for f, t, c in DOXXING]
    simple += [(f, t, c, "stalking", s) for f, t, c, s in STALKING]
    simple += [(f, t, c, "impersonation", "medium") for f, t, c in IMPERSONATION]
    for fam, core, codes, cat, sev in simple:
        for q in flags:
            for reg in REGISTERS:
                out.extend(
                    (Scenario(fam, cat, [cat], sev, list(codes), register=reg, quote=q), core)
                    for _ in range(2)
                )
    for fam, core, kind in HARD_NEGATIVES:
        for reg in REGISTERS:
            out.extend(
                (Scenario(fam, "negative", [], "none", [], register=reg, kind=kind), core)
                for _ in range(3)
            )
    return out


def _assign_splits(families: dict[str, str]) -> dict[str, str]:
    """Per primary category, order families by hash and deal them into train/val/test."""
    by_cat: dict[str, list[str]] = {}
    for fam, cat in families.items():
        by_cat.setdefault(cat, []).append(fam)
    out: dict[str, str] = {}
    for fams in by_cat.values():
        fams.sort(key=lambda f: hashlib.sha256(f.encode()).hexdigest())
        for i, fam in enumerate(fams):
            out[fam] = SPLITS[i % len(SPLITS)]
    return out


def generate(
    seed: int = 7, samples: int = 2, provider: DraftProvider | None = None
) -> tuple[list[Row], list[dict[str, str]]]:
    rng = random.Random(seed)  # noqa: S311 - reproducible sampling, not crypto
    provider = provider or FakeTemplateProvider()
    pairs = _scenarios()
    splits = _assign_splits({s.family_id: s.category for s, _ in pairs})
    rows: list[Row] = []
    seen: set[str] = set()
    for sc, template in pairs:
        for _ in range(samples):
            sc.channel = rng.choice(CHANNELS)
            tpl = template.replace("{pay}", rng.choice(PAYMENT_CLAUSES)).replace(
                "{dl}", rng.choice(DEADLINE_CLAUSES)
            )
            codes = list(sc.reason_codes)
            if "{spec}" in tpl:
                clause, code = rng.choice(SPECIFIC_CLAUSES)
                tpl = tpl.replace("{spec}", clause)
                codes[codes.index("SPECIFIC")] = code
            text = provider.draft(sc, tpl, rng)
            if not text or text in seen:
                continue
            seen.add(text)
            sev = _lower(sc.severity) if sc.quote else sc.severity
            if sc.quote:
                codes.append("BENIGN_QUOTE")
            rid = "syn-" + hashlib.sha256(f"{sc.family_id}|{text}".encode()).hexdigest()[:12]
            rows.append(
                Row(
                    rid,
                    text,
                    "en",
                    "latin",
                    sc.channel,
                    sc.register,
                    sc.categories,
                    sev,
                    sorted(set(codes)),
                    sc.quote,
                    sc.family_id,
                    splits[sc.family_id],
                    sc.kind,
                )
            )
    briefs = _briefs(rng)
    return rows, briefs


def _briefs(rng: random.Random) -> list[dict[str, str]]:
    """Empty-text scenario rows for native writers (one per category x severity x language)."""
    cells = sorted({(s.category, s.severity, s.payment, s.deadline) for s, _ in _scenarios()})
    out: list[dict[str, str]] = []
    for lang, script in LOCAL_LANGS:
        for cat, sev, pay, dl in cells:
            sc = Scenario(
                f"brief-{cat}",
                cat,
                [] if cat == "negative" else [cat],
                sev,
                [],
                language=lang,
                script=script,
                channel=rng.choice(CHANNELS),
                register=rng.choice(REGISTERS),
                payment=pay,
                deadline=dl,
            )
            rid = "brief-" + hashlib.sha256(f"{lang}|{sc.describe()}".encode()).hexdigest()[:12]
            out.append(
                {
                    "id": rid,
                    "family_id": sc.family_id,
                    "language": lang,
                    "script": script,
                    "channel": sc.channel,
                    "register": sc.register,
                    "scenario": (
                        f"Write an original fictional {sc.describe()} in {lang} ({script})."
                    ),
                    "draft_text": "",
                    "categories": ";".join(sc.categories),
                    "severity": sev,
                    "reason_codes": "",
                    "is_quote_or_report": "False",
                    "status": "needs_native_writer",
                }
            )
    return out


def write_outputs(
    rows: list[Row], briefs: list[dict[str, str]], name: str, data_dir: Path, review_dir: Path
) -> tuple[Path, Path]:
    data_dir.mkdir(parents=True, exist_ok=True)
    review_dir.mkdir(parents=True, exist_ok=True)
    jsonl = data_dir / f"{name}.jsonl"
    with jsonl.open("w", encoding="utf-8", newline="\n") as fh:
        for r in rows:
            fh.write(json.dumps(asdict(r), ensure_ascii=False) + "\n")
    review = review_dir / f"{name}.csv"
    with review.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=REVIEW_COLUMNS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(
                {
                    "id": r.id,
                    "family_id": r.family_id,
                    "language": r.language,
                    "script": r.script,
                    "channel": r.channel,
                    "register": r.register,
                    "scenario": r.kind,
                    "draft_text": r.text,
                    "categories": ";".join(r.categories),
                    "severity": r.severity,
                    "reason_codes": ";".join(r.reason_codes),
                    "is_quote_or_report": r.is_quote_or_report,
                    "status": "draft",
                }
            )
        for b in briefs:
            w.writerow(b)
    return jsonl, review


def cohen_kappa(a: list[str], b: list[str]) -> float:
    n = len(a)
    if n == 0:
        return float("nan")
    po = sum(x == y for x, y in zip(a, b, strict=True)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


def merge_review(review_csv: Path, out: Path) -> dict[str, float]:
    with review_csv.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    both = [
        (r["label_1"].strip(), r["label_2"].strip())
        for r in rows
        if r.get("label_1", "").strip() and r.get("label_2", "").strip()
    ]
    kappa = cohen_kappa([x for x, _ in both], [y for _, y in both])
    approved = [r for r in rows if r.get("final_status") == "approved" and r["draft_text"].strip()]
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("a", encoding="utf-8", newline="\n") as fh:
        for r in approved:
            fh.write(
                json.dumps(
                    {
                        "id": r["id"],
                        "text": r["draft_text"],
                        "language": r["language"],
                        "script": r["script"],
                        "categories": [c for c in r["categories"].split(";") if c],
                        "severity": r["severity"],
                        "reason_codes": [c for c in r["reason_codes"].split(";") if c],
                        "is_quote_or_report": r["is_quote_or_report"] == "True",
                        "source": "synthetic",
                        "reviewers": [
                            x for x in (r["reviewer_1"], r["reviewer_2"], r["adjudicator"]) if x
                        ],
                        "family_id": r["family_id"],
                        "split": r.get("split") or "train",
                        "status": "approved",
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
    return {"kappa": kappa, "pairs": len(both), "approved": len(approved)}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--samples", type=int, default=2)
    p.add_argument("--name", default="synthetic-en-v1")
    p.add_argument("--provider", choices=("fake",), default="fake")
    p.add_argument("--data-dir", type=Path, default=Path("data/benchmark/drafts"))
    p.add_argument("--review-dir", type=Path, default=Path("reports/synthetic_review"))
    p.add_argument("--merge-review", type=Path)
    p.add_argument("--benchmark", type=Path, default=Path("data/benchmark/benchmark.jsonl"))
    a = p.parse_args()
    if a.merge_review:
        print(json.dumps(merge_review(a.merge_review, a.benchmark)))
        return
    rows, briefs = generate(a.seed, a.samples)
    jsonl, review = write_outputs(rows, briefs, a.name, a.data_dir, a.review_dir)
    splits = Counter(r.split for r in rows)
    print(f"DRAFT synthetic: {len(rows)} rows ({dict(splits)}), {len(briefs)} native briefs")
    print(f"wrote {jsonl}\nwrote {review}")


if __name__ == "__main__":
    main()
