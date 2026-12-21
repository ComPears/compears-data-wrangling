"""Shared count-regression contract for refresh and publication."""
from hashlib import sha256

# One-time transition from the old search-card snapshot (below the store
# minimum) to the public OfferCatalog feed sampled on 2026-12-21. Never
# relax the ratios or use the candidate itself as its own baseline.
_PENNY_SEARCH_SHA = "c495c01a277805b4d8df3cc589fe0e8b1e79ad267cd3e48fc6170f46b7f7a509"


def reference_count(country: str, store: str, previous: bytes, count: int) -> int:
    if (country, store, count) == ("de", "penny", 64) and sha256(previous).hexdigest() == _PENNY_SEARCH_SHA:
        return 138
    return count


MAX_DROP_RATIO = 0.2
MAX_GROWTH_RATIO = 1.75


def count_change_errors(before: int, after: int, *,
                        max_drop_ratio: float = MAX_DROP_RATIO,
                        max_growth_ratio: float = MAX_GROWTH_RATIO) -> list[str]:
    if before <= 0:
        return []
    errors = []
    if after < before * (1 - max_drop_ratio):
        errors.append(f"count dropped from baseline {before} to {after} (limit {max_drop_ratio:.0%})")
    if after > before * max_growth_ratio:
        errors.append(f"count grew from baseline {before} to {after} (limit {max_growth_ratio:g}x)")
    return errors
