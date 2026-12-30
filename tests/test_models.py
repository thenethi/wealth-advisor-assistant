import pytest
from pydantic import ValidationError

from wealth_advisor.models import Holding, Severity, Transaction


@pytest.mark.parametrize("amount", [float("nan"), float("inf")])
def test_non_finite_amounts_are_rejected(amount):
    with pytest.raises(ValidationError):
        Transaction(id="1", date="2025-01-01", amount=amount, category="x")


def test_negative_holding_is_rejected():
    with pytest.raises(ValidationError):
        Holding(symbol="A", asset_class="equity", value=-1)


def test_numeric_ids_are_accepted():
    assert Transaction(id=7, date="2025-01-01", amount=1, category="x").id == "7"


def test_severity_ranks_in_order():
    assert Severity.LOW.rank < Severity.MEDIUM.rank < Severity.HIGH.rank
