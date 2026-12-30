from datetime import date

import pytest

from wealth_advisor.models import ClientData, CRMProfile, Holding, Transaction

AS_OF = date(2025, 6, 30)


@pytest.fixture
def make_client():
    """Build a client; transactions are (iso_date, amount, category, extra fields) tuples."""

    def build(transactions=(), holdings=(), **fields) -> ClientData:
        rows = [
            Transaction(id=f"T{i}", date=day, amount=amount, category=category, **extra)
            for i, (day, amount, category, extra) in enumerate(transactions)
        ]
        return ClientData(
            client_id="X1",
            as_of=fields.pop("as_of", AS_OF),
            transactions=sorted(rows, key=lambda t: t.date),
            holdings=[
                Holding(symbol=s, asset_class=c, value=v, diversified=s.startswith("FUND"))
                for s, c, v in holdings
            ],
            **fields,
        )

    return build


@pytest.fixture
def profile() -> CRMProfile:
    return CRMProfile(
        client_id="X1", risk_profile="moderate", home_country="US", last_contact=date(2025, 6, 1)
    )
