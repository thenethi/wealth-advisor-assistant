"""Portfolio and cash-flow metrics."""

from collections import defaultdict
from collections.abc import Iterable
from datetime import date, timedelta
from statistics import mean

from wealth_advisor.models import AssetClass, ClientData, PortfolioMetrics, Transaction

Month = tuple[int, int]

# Moving money between accounts is neither income nor spending.
NON_CASH_FLOW = frozenset({"transfer", "investment"})

# A client whose first transaction is this early in a month has data for the whole month.
_MONTH_START_GRACE_DAY = 7


def is_cash_flow(transaction: Transaction) -> bool:
    return transaction.category.lower() not in NON_CASH_FLOW


def complete_months(client: ClientData) -> list[Month]:
    """Calendar months fully covered by the data, oldest first.

    Calendar months are used rather than 30-day windows because rent and salaries are
    monthly: a 30-day window can contain two rent payments, or none.
    """
    if not client.transactions:
        return []
    first = client.transactions[0].date
    year, month = first.year, first.month
    if first.day > _MONTH_START_GRACE_DAY:
        year, month = _next_month(year, month)
    months = []
    while _last_day(year, month) <= client.as_of:
        months.append((year, month))
        year, month = _next_month(year, month)
    return months


def monthly_totals(
    transactions: Iterable[Transaction], months: Iterable[Month]
) -> tuple[list[float], list[float]]:
    """Return (income, spending) per month, both as positive numbers."""
    income: dict[Month, float] = defaultdict(float)
    spending: dict[Month, float] = defaultdict(float)
    for t in transactions:
        if is_cash_flow(t):
            bucket = income if t.amount > 0 else spending
            bucket[(t.date.year, t.date.month)] += abs(t.amount)
    months = list(months)
    return [income[m] for m in months], [spending[m] for m in months]


def compute_metrics(client: ClientData) -> PortfolioMetrics:
    total = sum(h.value for h in client.holdings)
    by_class: dict[str, float] = defaultdict(float)
    for holding in client.holdings:
        by_class[holding.asset_class.value] += holding.value

    metrics = PortfolioMetrics(total_value=round(total, 2))
    if total > 0:
        metrics.allocation_pct = {k: round(v / total * 100, 1) for k, v in sorted(by_class.items())}

    recent = complete_months(client)[-3:]
    if recent:
        income, spending = monthly_totals(client.transactions, recent)
        metrics.avg_monthly_income = round(mean(income), 2)
        metrics.avg_monthly_spending = round(mean(spending), 2)
        if client.holdings and client.holdings_complete and metrics.avg_monthly_spending > 0:
            cash = by_class[AssetClass.CASH.value]
            metrics.months_of_cash = round(cash / metrics.avg_monthly_spending, 1)
    return metrics


def _next_month(year: int, month: int) -> Month:
    return (year + 1, 1) if month == 12 else (year, month + 1)


def _last_day(year: int, month: int) -> date:
    return date(*_next_month(year, month), 1) - timedelta(days=1)
