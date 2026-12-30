from datetime import date

import pytest

from wealth_advisor.analysis.detectors import DEFAULT_CHECKS, analyze
from wealth_advisor.analysis.metrics import complete_months, compute_metrics
from wealth_advisor.models import FindingType as F
from wealth_advisor.models import Severity

BALANCED = [("FUND-EQ", "equity", 50000), ("FUND-B", "bond", 30000), ("CASH", "cash", 20000)]


def types(result):
    return [f.type for f in result.findings]


def skipped(result):
    return {s.check for s in result.skipped_checks}


def monthly(amount, category, months=range(1, 7), day=2):
    return [(f"2025-{m:02d}-{day:02d}", amount, category, {}) for m in months]


def weekly_food(amounts):
    return [(f"2025-06-{i + 1:02d}", -a, "food", {}) for i, a in enumerate(amounts)]


# --- Metrics ---


def test_partial_months_are_excluded(make_client):
    client = make_client(
        [("2025-03-15", -1, "x", {}), ("2025-06-10", -1, "x", {})], as_of=date(2025, 6, 20)
    )
    assert complete_months(client) == [(2025, 4), (2025, 5)]


def test_transfers_are_not_income_or_spending(make_client):
    rows = monthly(5000, "salary") + monthly(-1000, "rent") + monthly(-9000, "transfer")
    metrics = compute_metrics(make_client(rows, BALANCED))
    assert (metrics.avg_monthly_income, metrics.avg_monthly_spending) == (5000, 1000)
    assert metrics.months_of_cash == 20


# --- Transactions ---


def test_outlier_is_found_and_normal_variation_is_not(make_client):
    result = analyze(make_client(weekly_food([50, 55, 60, 45, 52, 58, 400]), BALANCED))
    unusual = [f for f in result.findings if f.type is F.UNUSUAL_AMOUNT]
    assert [f.evidence["transaction_id"] for f in unusual] == ["T6"]
    assert unusual[0].severity is Severity.HIGH


def test_identical_history_does_not_divide_by_zero(make_client):
    result = analyze(make_client(weekly_food([50] * 7 + [52]), BALANCED))
    assert F.UNUSUAL_AMOUNT not in types(result)


def test_all_zero_amounts_are_harmless(make_client):
    result = analyze(make_client(weekly_food([0] * 8), BALANCED))
    assert "transaction_amounts" not in skipped(result)


def test_old_outliers_are_not_reported_again(make_client):
    rows = weekly_food([50, 55, 60, 45, 52, 58]) + [("2025-01-05", -400, "food", {})]
    assert F.UNUSUAL_AMOUNT not in types(analyze(make_client(rows, BALANCED)))


def test_large_first_transfer_is_flagged(make_client):
    result = analyze(make_client([("2025-06-10", -10000, "transfer", {})], BALANCED))
    assert F.LARGE_UNSEEN in types(result)


def test_regular_salary_with_little_history_is_not_flagged(make_client):
    result = analyze(make_client(monthly(8000, "salary", range(3, 7)), BALANCED))
    assert F.LARGE_UNSEEN not in types(result)


@pytest.mark.parametrize(("second_day", "expected"), [("11", True), ("13", False)])
def test_duplicates_depend_on_the_window(make_client, second_day, expected):
    shop = {"description": "Shop"}
    rows = [("2025-06-10", -20, "food", shop), (f"2025-06-{second_day}", -20, "food", shop)]
    assert (F.POSSIBLE_DUPLICATE in types(analyze(make_client(rows)))) is expected


def test_only_the_first_transaction_in_a_country_is_flagged(make_client, profile):
    rows = [
        ("2025-06-10", -500, "travel", {"country": "PT"}),
        ("2025-06-12", -500, "travel", {"country": "PT"}),
        ("2025-06-13", -500, "travel", {"country": "US"}),
    ]
    result = analyze(make_client(rows, BALANCED), profile)
    assert types(result).count(F.UNFAMILIAR_COUNTRY) == 1


# --- Trends ---


def test_spending_increase_is_flagged(make_client):
    rows = monthly(-1000, "rent") + [("2025-06-15", -500, "repairs", {})]
    result = analyze(make_client(rows, BALANCED))
    trend = next(f for f in result.findings if f.type is F.SPENDING_TREND)
    assert trend.evidence["increase_pct"] == 50


def test_steady_spending_is_not_flagged(make_client):
    result = analyze(make_client(monthly(-1000, "rent"), BALANCED))
    assert F.SPENDING_TREND not in types(result)
    assert F.NEGATIVE_CASH_FLOW in types(result)


# --- Portfolio ---


@pytest.mark.parametrize(
    ("equity", "severity"), [(65, None), (70, Severity.MEDIUM), (80, Severity.HIGH), (39, "medium")]
)
def test_allocation_band(make_client, profile, equity, severity):
    holdings = [("FUND-EQ", "equity", equity), ("FUND-B", "bond", 100 - equity)]
    found = [f for f in analyze(make_client([], holdings), profile).findings
             if f.type is F.ALLOCATION_DRIFT]  # fmt: skip
    assert [f.severity for f in found] == ([severity] if severity else [])


def test_concentration_ignores_funds_and_cash_and_merges_lots(make_client):
    holdings = [("ACME", "equity", 15), ("ACME", "equity", 15), ("FUND-B", "bond", 35),
                ("CASH", "cash", 35)]  # fmt: skip
    found = [f for f in analyze(make_client([], holdings)).findings if f.type is F.CONCENTRATION]
    assert [f.evidence["symbol"] for f in found] == ["ACME"]


def test_unreadable_holdings_skip_portfolio_checks(make_client, profile):
    """A lost cash row must not turn into a false 'no cash' alarm."""
    client = make_client(monthly(-1000, "rent"), [("ACME", "bond", 100)], holdings_complete=False)
    result = analyze(client, profile)
    assert {"allocation", "concentration", "liquidity"} <= skipped(result)
    assert F.LOW_LIQUIDITY not in types(result)


# --- Robustness ---


def test_empty_client_skips_checks_instead_of_looking_healthy(make_client):
    result = analyze(make_client())
    assert result.findings == []
    assert skipped(result) == set(DEFAULT_CHECKS)


def test_one_broken_check_does_not_stop_the_others(make_client):
    def broken(_):
        raise ZeroDivisionError

    checks = {"broken": broken, "amounts": DEFAULT_CHECKS["transaction_amounts"]}
    client = make_client([("2025-06-10", -10000, "transfer", {})], BALANCED)
    result = analyze(client, checks=checks)
    assert types(result) == [F.LARGE_UNSEEN]
    assert result.skipped_checks[0].reason == "Check failed: ZeroDivisionError"


def test_findings_are_sorted_by_severity(make_client, profile):
    rows = [("2025-06-10", -10000, "transfer", {}), ("2025-06-10", -500, "x", {"country": "PT"})]
    ranks = [f.severity.rank for f in analyze(make_client(rows, BALANCED), profile).findings]
    assert ranks == sorted(ranks, reverse=True) and len(ranks) >= 2
