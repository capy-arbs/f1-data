"""Point system normalization for cross-era comparisons."""

from config import POINT_SYSTEMS


def normalize_points(position: int | None, target_system: str = "2010-present") -> float:
    """Calculate points for a finish position under a given system."""
    if position is None:
        return 0.0
    system = POINT_SYSTEMS.get(target_system, POINT_SYSTEMS["2010-present"])
    return float(system.get(position, 0))
