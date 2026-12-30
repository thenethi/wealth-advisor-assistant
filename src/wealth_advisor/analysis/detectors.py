"""Anomaly, trend and risk checks.

Each check takes a `CheckInput` and returns findings. If it lacks the data to reach a
conclusion it raises `NotEnoughData`, which is reported as a skipped check.
"""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from statistics import median

from wealth_advisor.analysis.config import AnalysisConfig
from wealth_advisor.analysis.metrics import complete_months, compute_metrics, monthly_totals
from wealth_advisor.models import (
    AnalysisResult,
    AssetClass,
    ClientData,
    CRMProfile,
    Finding,
    FindingType,
    PortfolioMetrics,
    Severity,
    SkippedCheck,
    Transaction,
)

# Scales the median absolute deviation to match a standard deviation for normal data.
_MAD_TO_SIGMA = 1.4826
# Fixed amounts such as rent have zero deviation, so give them a minimum spread.
_MIN_SPREAD_RATIO = 0.05


class NotEnoughData(Exception):
    """The check cannot reach a conclusion with the data available."""


@dataclass(frozen=True)
class CheckInput:
    client: ClientData
    metrics: PortfolioMetrics
    profile: CRMProfile | None
    config: AnalysisConfig

    def recent(self) -> list[Transaction]:
        cutoff = self.client.as_of - timedelta(days=self.config.lookback_days)
        return [t for t in self.client.transactions if t.date > cutoff]

    def money(self, amount: float) -> str:
        return f"{abs(amount):,.2f} {self.client.currency}"


Check = Callable[[CheckInput], list[Finding]]


def check_transaction_amounts(data: CheckInput) -> list[Finding]:
    """Compare each amount with others of the same category and direction.

    Uses the median and median absolute deviation because, unlike the mean and standard
    deviation, they are not dragged upwards by the outlier being looked for.
    """
    if not data.client.transactions:
        raise NotEnoughData("No transactions")
    cfg = data.config
    groups: dict[tuple[str, bool], list[Transaction]] = defaultdict(list)
    for t in data.client.transactions:
        groups[(t.category.lower(), t.amount > 0)].append(t)

    findings = []
    for t in data.recent():
        group = groups[(t.category.lower(), t.amount > 0)]
        others = [abs(o.amount) for o in group if o.id != t.id]
        amount = abs(t.amount)
        if len(others) < cfg.min_history:
            findings += _large_without_history(data, t, others)
            continue
        middle = median(others)
        spread = max(
            _MAD_TO_SIGMA * median(abs(o - middle) for o in others), _MIN_SPREAD_RATIO * middle
        )
        if spread == 0:
            continue
        score, ratio = (amount - middle) / spread, amount / middle
        if score < cfg.robust_z_threshold or ratio < cfg.min_ratio_to_median:
            continue
        findings.append(
            Finding(
                id=f"{FindingType.UNUSUAL_AMOUNT}:{t.id}",
                type=FindingType.UNUSUAL_AMOUNT,
                severity=Severity.HIGH if ratio >= cfg.high_ratio_to_median else Severity.MEDIUM,
                title=f"Unusual {t.category} transaction of {data.money(amount)}",
                detail=f"'{t.description}' on {t.date} is {ratio:.1f}x the typical "
                f"{data.money(middle)} for this category.",
                evidence={
                    "transaction_id": t.id,
                    "amount": t.amount,
                    "category_median": round(middle, 2),
                    "robust_z": round(score, 1),
                    "compared_with": len(others),
                },
            )
        )
    return findings


def _large_without_history(data: CheckInput, t: Transaction, others: list[float]) -> list[Finding]:
    """With little history, flag only what is big and unlike the few examples there are."""
    largest = max(others, default=0.0)
    if abs(t.amount) < data.config.min_ratio_to_median * largest:
        return []
    total = data.metrics.total_value
    share = abs(t.amount) / total * 100 if total > 0 else 0.0
    if share < data.config.large_unseen_pct:
        return []
    known = f"far above the {len(others)} similar seen" if others else "the first of its kind"
    direction = "received" if t.amount > 0 else "sent"
    return [
        Finding(
            id=f"{FindingType.LARGE_UNSEEN}:{t.id}",
            type=FindingType.LARGE_UNSEEN,
            severity=Severity.HIGH,
            title=f"Large {t.category} of {data.money(t.amount)} {direction}",
            detail=f"'{t.description}' on {t.date} equals {share:.1f}% of the portfolio "
            f"and is {known}.",
            evidence={
                "transaction_id": t.id,
                "amount": t.amount,
                "portfolio_pct": round(share, 1),
                "compared_with": len(others),
            },
        )
    ]


def check_duplicates(data: CheckInput) -> list[Finding]:
    """Same payee and amount within a day, under different transaction ids."""
    if not data.client.transactions:
        raise NotEnoughData("No transactions")
    findings = []
    previous: dict[tuple[str, float], Transaction] = {}
    for t in data.recent():
        if t.amount >= 0 or not t.description:
            continue
        key = (t.description.lower(), t.amount)
        earlier = previous.get(key)
        previous[key] = t
        if earlier and (t.date - earlier.date).days <= data.config.duplicate_window_days:
            findings.append(
                Finding(
                    id=f"{FindingType.POSSIBLE_DUPLICATE}:{t.id}",
                    type=FindingType.POSSIBLE_DUPLICATE,
                    severity=Severity.MEDIUM,
                    title=f"Possible duplicate payment of {data.money(t.amount)}",
                    detail=f"'{t.description}' was charged on {earlier.date} and {t.date}.",
                    evidence={"transaction_ids": [earlier.id, t.id], "amount": t.amount},
                )
            )
    return findings


def check_countries(data: CheckInput) -> list[Finding]:
    """First spending in a country that is neither home nor seen before."""
    if data.profile is None or not data.profile.home_country:
        raise NotEnoughData("Home country is unknown")
    recent_ids = {t.id for t in data.recent()}
    seen = {data.profile.home_country.upper()}
    findings = []
    for t in data.client.transactions:
        if t.amount >= 0 or not t.country or abs(t.amount) < data.config.min_foreign_amount:
            continue
        country = t.country.upper()
        if country not in seen and t.id in recent_ids:
            findings.append(
                Finding(
                    id=f"{FindingType.UNFAMILIAR_COUNTRY}:{t.id}",
                    type=FindingType.UNFAMILIAR_COUNTRY,
                    severity=Severity.MEDIUM,
                    title=f"First transaction in {country}",
                    detail=f"'{t.description}' for {data.money(t.amount)} on {t.date} is the "
                    f"client's first in {country}.",
                    evidence={"transaction_id": t.id, "country": country, "amount": t.amount},
                )
            )
        seen.add(country)
    return findings


def check_spending_trend(data: CheckInput) -> list[Finding]:
    """Compare the last complete month with the median of the months before it."""
    needed = data.config.trend_baseline_months + 1
    months = complete_months(data.client)[-needed:]
    if len(months) < needed:
        raise NotEnoughData(f"Needs {needed} complete months, has {len(months)}")
    _, spending = monthly_totals(data.client.transactions, months)
    *earlier, latest = spending
    baseline = median(earlier)
    if baseline <= 0:
        raise NotEnoughData("No earlier spending to compare with")
    increase = (latest / baseline - 1) * 100
    if increase < data.config.trend_increase_pct:
        return []
    label = f"{months[-1][0]}-{months[-1][1]:02d}"
    return [
        Finding(
            id=f"{FindingType.SPENDING_TREND}:{label}",
            type=FindingType.SPENDING_TREND,
            severity=Severity.MEDIUM,
            title=f"Spending rose {increase:.0f}% in {label}",
            detail=f"Spending was {data.money(latest)}, against a typical {data.money(baseline)} "
            f"over the previous {len(earlier)} months.",
            evidence={
                "month": label,
                "spending": round(latest, 2),
                "baseline": round(baseline, 2),
                "increase_pct": round(increase, 1),
            },
        )
    ]


def check_cash_flow(data: CheckInput) -> list[Finding]:
    income, spending = data.metrics.avg_monthly_income, data.metrics.avg_monthly_spending
    if income is None or spending is None:
        raise NotEnoughData("No complete month of transactions")
    if spending <= income:
        return []
    return [
        Finding(
            id=FindingType.NEGATIVE_CASH_FLOW,
            type=FindingType.NEGATIVE_CASH_FLOW,
            severity=Severity.MEDIUM,
            title=f"Spending exceeds income by {data.money(spending - income)} a month",
            detail=f"Recent months average {data.money(spending)} out and {data.money(income)} in.",
            evidence={"avg_monthly_income": income, "avg_monthly_spending": spending},
        )
    ]


def check_allocation(data: CheckInput) -> list[Finding]:
    """Compare growth assets (equities and alternatives) with the client's risk profile."""
    _require_holdings(data)
    if data.profile is None or data.profile.risk_profile is None:
        raise NotEnoughData("Risk profile is unknown")
    risk = data.profile.risk_profile
    low, high = data.config.growth_bands[risk]
    allocation = data.metrics.allocation_pct
    growth = round(
        allocation.get(AssetClass.EQUITY, 0.0) + allocation.get(AssetClass.ALTERNATIVE, 0.0), 1
    )
    drift = max(low - growth, growth - high)
    if drift <= 0:
        return []
    side = "above" if growth > high else "below"
    return [
        Finding(
            id=f"{FindingType.ALLOCATION_DRIFT}:{side}",
            type=FindingType.ALLOCATION_DRIFT,
            severity=Severity.HIGH if drift >= data.config.high_drift_points else Severity.MEDIUM,
            title=f"Growth assets are {side} the {risk} range",
            detail=f"Equities and alternatives make up {growth}% of the portfolio; the {risk} "
            f"range is {low:.0f}-{high:.0f}%.",
            evidence={
                "growth_pct": growth,
                "range_pct": [low, high],
                "risk_profile": risk.value,
                "drift_points": round(drift, 1),
            },
        )
    ]


def check_concentration(data: CheckInput) -> list[Finding]:
    _require_holdings(data)
    by_symbol: dict[str, float] = defaultdict(float)
    for holding in data.client.holdings:
        if holding.asset_class is not AssetClass.CASH and not holding.diversified:
            by_symbol[holding.symbol] += holding.value
    findings = []
    for symbol, value in by_symbol.items():
        share = value / data.metrics.total_value * 100
        if share <= data.config.concentration_pct:
            continue
        high = share >= data.config.high_concentration_pct
        findings.append(
            Finding(
                id=f"{FindingType.CONCENTRATION}:{symbol}",
                type=FindingType.CONCENTRATION,
                severity=Severity.HIGH if high else Severity.MEDIUM,
                title=f"{symbol} is {share:.1f}% of the portfolio",
                detail=f"The guideline maximum for one holding is "
                f"{data.config.concentration_pct:.0f}%.",
                evidence={"symbol": symbol, "portfolio_pct": round(share, 1)},
            )
        )
    return findings


def check_liquidity(data: CheckInput) -> list[Finding]:
    _require_holdings(data)
    months = data.metrics.months_of_cash
    if months is None:
        raise NotEnoughData("Monthly spending is unknown")
    if months >= data.config.min_months_of_cash:
        return []
    return [
        Finding(
            id=FindingType.LOW_LIQUIDITY,
            type=FindingType.LOW_LIQUIDITY,
            severity=Severity.HIGH if months < 1 else Severity.MEDIUM,
            title=f"Cash covers only {months} months of spending",
            detail=f"The guideline is at least {data.config.min_months_of_cash:.0f} months.",
            evidence={"months_of_cash": months},
        )
    ]


def check_contact(data: CheckInput) -> list[Finding]:
    if data.profile is None or data.profile.last_contact is None:
        raise NotEnoughData("Last contact date is unknown")
    days = (data.client.as_of - data.profile.last_contact).days
    if days <= data.config.stale_contact_days:
        return []
    return [
        Finding(
            id=FindingType.STALE_CONTACT,
            type=FindingType.STALE_CONTACT,
            severity=Severity.LOW,
            title=f"No client contact for {days} days",
            detail=f"The last recorded contact was on {data.profile.last_contact}.",
            evidence={"days_since_contact": days},
        )
    ]


def _require_holdings(data: CheckInput) -> None:
    if not data.client.holdings_complete:
        raise NotEnoughData("Some holdings could not be read, so totals are unreliable")
    if data.metrics.total_value <= 0:
        raise NotEnoughData("No portfolio holdings")


DEFAULT_CHECKS: dict[str, Check] = {
    "transaction_amounts": check_transaction_amounts,
    "duplicate_payments": check_duplicates,
    "unfamiliar_countries": check_countries,
    "spending_trend": check_spending_trend,
    "cash_flow": check_cash_flow,
    "allocation": check_allocation,
    "concentration": check_concentration,
    "liquidity": check_liquidity,
    "client_contact": check_contact,
}


def analyze(
    client: ClientData,
    profile: CRMProfile | None = None,
    config: AnalysisConfig | None = None,
    checks: dict[str, Check] | None = None,
) -> AnalysisResult:
    """Run every check. One failing check never prevents the others from running."""
    metrics = compute_metrics(client)
    data = CheckInput(client, metrics, profile, config or AnalysisConfig())
    findings: list[Finding] = []
    skipped: list[SkippedCheck] = []
    for name, check in (DEFAULT_CHECKS if checks is None else checks).items():
        try:
            findings += check(data)
        except NotEnoughData as exc:
            skipped.append(SkippedCheck(check=name, reason=str(exc)))
        except Exception as exc:
            skipped.append(SkippedCheck(check=name, reason=f"Check failed: {type(exc).__name__}"))
    findings.sort(key=lambda f: -f.severity.rank)
    return AnalysisResult(metrics=metrics, findings=findings, skipped_checks=skipped)
