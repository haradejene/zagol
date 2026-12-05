"""Pile-on mode (AI_SPEC section 17): cluster and rank many comments so she never reads them all.

normalize -> rules + Stage 1 per comment (`Detector.detect`) -> 64-bit SimHash over char 3-grams of
the normalized text -> greedy clustering (Hamming <= 3 to a cluster's representative) -> rank by
`severity * log(1 + size)` (ties: larger first) -> top N `{rep_redacted_text, count, categories,
severity}` + counts for a neutral template summary. Everything stays in memory; nothing is stored.
Stage 2 on representatives is not used (optional in the spec; it would need consent).
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from app.ai.detect import Detector
from app.ai.fusion import DetectResult
from app.ai.normalize import normalize
from app.ai.reasons import Severity
from app.ai.redaction import redact

MAX_COMMENTS: Final = 500
HAMMING_MAX: Final = 3
BITS: Final = 64
MASK: Final = (1 << BITS) - 1


def simhash(norm: str, n: int = 3) -> int:
    """64-bit SimHash: each char n-gram (blake2b-64) votes on every bit."""
    padded = f" {norm} "
    grams = [padded[i : i + n] for i in range(max(1, len(padded) - n + 1))]
    votes = [0] * BITS
    for g in grams:
        h = int.from_bytes(hashlib.blake2b(g.encode(), digest_size=8).digest(), "big")
        for b in range(BITS):
            votes[b] += 1 if (h >> b) & 1 else -1
    return sum(1 << b for b in range(BITS) if votes[b] > 0) & MASK


def hamming(a: int, b: int) -> int:
    return (a ^ b).bit_count()


@dataclass(frozen=True, slots=True)
class Cluster:
    rep_redacted_text: str
    count: int
    categories: tuple[str, ...]
    severity: Severity
    score: float


@dataclass(frozen=True, slots=True)
class PileOnResult:
    total: int
    near_identical: int  # comments in clusters of size > 1
    threats: int  # comments at severity high or critical
    cluster_count: int
    clusters: tuple[Cluster, ...]  # top N, ranked


@dataclass
class _Acc:
    rep: int  # index of the representative comment
    sig: int
    members: list[int]


def cluster_comments(
    comments: Sequence[str], detector: Detector, *, top_n: int = 10
) -> PileOnResult:
    if len(comments) > MAX_COMMENTS:
        raise ValueError(f"at most {MAX_COMMENTS} comments")
    results: list[DetectResult] = [detector.detect(c) for c in comments]
    accs: list[_Acc] = []
    for idx, text in enumerate(comments):
        sig = simhash(normalize(text).norm)
        for acc in accs:
            if hamming(acc.sig, sig) <= HAMMING_MAX:
                acc.members.append(idx)
                # The most severe member represents the cluster.
                if results[idx].severity > results[acc.rep].severity:
                    acc.rep = idx
                break
        else:
            accs.append(_Acc(idx, sig, [idx]))

    clusters: list[Cluster] = []
    for acc in accs:
        sev = max(results[i].severity for i in acc.members)
        cats = sorted(
            {c for i in acc.members for c, v in results[i].categories.items() if v >= 0.5}
        )
        clusters.append(
            Cluster(
                rep_redacted_text=redact(comments[acc.rep]).redacted,
                count=len(acc.members),
                categories=tuple(cats),
                severity=sev,
                score=round(int(sev) * math.log1p(len(acc.members)), 4),
            )
        )
    clusters.sort(key=lambda c: (-c.score, -int(c.severity), -c.count))
    return PileOnResult(
        total=len(comments),
        near_identical=sum(len(a.members) for a in accs if len(a.members) > 1),
        threats=sum(1 for r in results if r.severity >= Severity.HIGH),
        cluster_count=len(accs),
        clusters=tuple(clusters[:top_n]),
    )
