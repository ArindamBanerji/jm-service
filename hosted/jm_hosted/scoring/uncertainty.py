"""Decision uncertainty derived from the distances at issuance."""
from collections.abc import Iterable
from math import fsum, isfinite

# Stable JSON/SQL ordering when legacy distances and newly issued scores coexist.
PRECISION = 12


def uncertainty_score(distances: Iterable[float]) -> float:
    """Minimum / mean distance. Equal distances tie at one, including all-zero ties."""
    values = tuple(distances)
    if not values or any(x < 0 or not isfinite(x) for x in values):
        raise ValueError("Expected finite nonnegative scoring distances")
    peak = max(values)
    if peak == 0:
        return 1.0
    # Scaling before summation also handles very large or subnormal finite inputs.
    ratio = (min(values) / peak) * len(values) / fsum(x / peak for x in values)
    return round(min(1.0, ratio), PRECISION)
