"""Every threshold used by the analysis, in one place."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from wealth_advisor.models import RiskProfile


def _growth_bands() -> dict[RiskProfile, tuple[float, float]]:
    return {
        RiskProfile.CONSERVATIVE: (15.0, 40.0),
        RiskProfile.MODERATE: (40.0, 65.0),
        RiskProfile.AGGRESSIVE: (65.0, 95.0),
    }


@dataclass(frozen=True)
class AnalysisConfig:
    """Illustrative defaults. A real firm would set these with its compliance team."""

    lookback_days: int = 90
    """Only transactions this recent are flagged; older ones still form the baseline."""

    min_history: int = 6
    """Comparable transactions needed before an amount can be called unusual."""
    robust_z_threshold: float = 3.5
    min_ratio_to_median: float = 2.0
    """Stops trivial differences being flagged when a category barely varies."""
    high_ratio_to_median: float = 5.0

    large_unseen_pct: float = 5.0
    """Percent of portfolio value that makes a transaction with little history notable."""
    duplicate_window_days: int = 1
    min_foreign_amount: float = 100.0

    trend_baseline_months: int = 3
    trend_increase_pct: float = 30.0

    growth_bands: Mapping[RiskProfile, tuple[float, float]] = field(default_factory=_growth_bands)
    """Allowed percent of the portfolio in equities plus alternatives."""
    high_drift_points: float = 15.0
    concentration_pct: float = 25.0
    """Applies to single securities; diversified funds and cash are exempt."""
    high_concentration_pct: float = 40.0
    min_months_of_cash: float = 3.0
    stale_contact_days: int = 180
