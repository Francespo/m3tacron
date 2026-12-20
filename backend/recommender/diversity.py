"""Diversity helpers: Jaccard distance and MMR selection for loadouts."""
from __future__ import annotations

import hashlib
from typing import Any, Callable, Sequence, TypeVar

T = TypeVar("T")


def jaccard(a: frozenset[str] | set[str], b: frozenset[str] | set[str]) -> float:
    """Jaccard similarity; two empty sets are considered identical (1.0)."""
    if not a and not b:
        return 1.0
    union = a | b
    if not union:
        return 1.0
    return len(a & b) / len(union)


def normalize_scores(scores: Sequence[float]) -> list[float]:
    if not scores:
        return []
    low = min(scores)
    high = max(scores)
    if high == low:
        return [1.0 for _ in scores]
    span = high - low
    return [(s - low) / span for s in scores]


def _tie_key(signature: str, seed: int) -> str:
    if not seed:
        return signature
    return hashlib.sha1(f"{seed}|{signature}".encode("utf-8")).hexdigest()


def select_mmr(
    candidates: Sequence[T],
    *,
    count: int,
    score_fn: Callable[[T], float],
    set_fn: Callable[[T], frozenset[str]],
    signature_fn: Callable[[T], str],
    lambda_: float = 0.72,
    tag_threshold: float = 0.5,
    seed: int = 0,
    extra_tie_fn: Callable[[T], tuple[Any, ...]] | None = None,
) -> list[tuple[T, str, float]]:
    """Select up to ``count`` items with deterministic MMR.

    Returns ``[(item, diversity_tag, norm_score), ...]`` in selection order.
    """
    if count <= 0 or not candidates:
        return []
    scores = [float(score_fn(c)) for c in candidates]
    normed = normalize_scores(scores)
    prepared = list(zip(candidates, normed))
    remaining = list(prepared)
    selected: list[tuple[T, float]] = []

    for _ in range(min(count, len(remaining))):
        best_idx = -1
        best_key: tuple[Any, ...] | None = None
        for idx, (item, norm) in enumerate(remaining):
            if selected:
                redundancy = max(jaccard(set_fn(item), set_fn(prev)) for prev, _ in selected)
            else:
                redundancy = 0.0
            mmr = lambda_ * norm - (1.0 - lambda_) * redundancy
            extra = extra_tie_fn(item) if extra_tie_fn is not None else ()
            key = (
                round(mmr, 12),
                round(norm, 12),
                *extra,
                _tie_key(signature_fn(item), seed),
            )
            if best_key is None or key > best_key:
                best_key = key
                best_idx = idx
        item, norm = remaining.pop(best_idx)
        selected.append((item, norm))

    tagged: list[tuple[T, str, float]] = []
    for idx, (item, norm) in enumerate(selected):
        if idx == 0:
            tag = "primary"
        else:
            max_sim = max(
                jaccard(set_fn(item), set_fn(prev))
                for prev, _ in selected[:idx]
            )
            tag = "variant" if max_sim > tag_threshold else "alternative"
        tagged.append((item, tag, norm))
    return tagged
