import json
from datetime import date

import pytest

from wealth_advisor.errors import NotFoundError, ToolError, TransientToolError
from wealth_advisor.tools.client_data import ClientDataTool, ClientQuery
from wealth_advisor.tools.crm import CRMMode, CRMProfileTool, MockCRMClient

TX = {"id": "1", "date": "2025-06-01", "amount": -5, "category": "food"}
CASH = {"symbol": "CASH", "asset_class": "cash", "value": 10}
QUERY = ClientQuery(client_id="A")


@pytest.fixture
def load(tmp_path):
    def run(**client):
        path = tmp_path / "clients.json"
        path.write_text(json.dumps({"clients": [{"client_id": "A", **client}]}))
        return ClientDataTool(path).run(QUERY)

    return run


def test_clean_client_has_no_issues(load):
    loaded = load(as_of="2025-06-30", holdings=[CASH], transactions=[TX])
    assert loaded.issues == [] and loaded.client.holdings_complete


def test_bad_rows_are_skipped_and_reported(load):
    loaded = load(as_of="2025-06-30", holdings=[CASH], transactions=[TX, {**TX, "amount": "x"}, 7])
    assert len(loaded.client.transactions) == 1
    assert [i.field for i in loaded.issues] == ["transactions[1]", "transactions[2]"]
    assert loaded.client.holdings_complete


def test_unreadable_holding_marks_holdings_incomplete(load):
    loaded = load(as_of="2025-06-30", holdings=[CASH, {"symbol": "B"}], transactions=[])
    assert not loaded.client.holdings_complete


def test_repeated_ids_and_future_rows_are_dropped(load):
    future = {**TX, "id": "2", "date": "2025-07-01"}
    loaded = load(as_of="2025-06-30", holdings=[CASH], transactions=[TX, TX, future])
    assert [t.id for t in loaded.client.transactions] == ["1"]
    assert len(loaded.issues) == 2


def test_as_of_falls_back_to_latest_transaction(load):
    assert load(holdings=[CASH], transactions=[TX]).client.as_of == date(2025, 6, 1)


def test_no_date_at_all_is_an_error(load):
    with pytest.raises(ToolError):
        load()


def test_unknown_client(tmp_path):
    path = tmp_path / "clients.json"
    path.write_text('{"clients": []}')
    with pytest.raises(NotFoundError):
        ClientDataTool(path).run(QUERY)


@pytest.mark.parametrize("content", [None, "{broken", "[]", '{"clients": 5}'])
def test_unusable_file_is_a_tool_error(tmp_path, content):
    path = tmp_path / "clients.json"
    if content is not None:
        path.write_text(content)
    with pytest.raises(ToolError):
        ClientDataTool(path).run(QUERY)


@pytest.fixture
def crm_file(tmp_path):
    path = tmp_path / "crm.json"
    path.write_text('{"profiles": [{"client_id": "A", "risk_profile": "moderate"},'
                    ' {"client_id": "B", "risk_profile": "yolo"}]}')  # fmt: skip
    return path


def test_flaky_crm_recovers(crm_file):
    tool = CRMProfileTool(MockCRMClient(crm_file, CRMMode.FLAKY))
    for _ in range(MockCRMClient.FLAKY_FAILURES):
        with pytest.raises(TransientToolError):
            tool.run(QUERY)
    assert tool.run(QUERY).risk_profile == "moderate"


def test_crm_missing_and_invalid_profiles(crm_file):
    tool = CRMProfileTool(MockCRMClient(crm_file))
    with pytest.raises(NotFoundError):
        tool.run(ClientQuery(client_id="Z"))
    with pytest.raises(ToolError, match="invalid profile"):
        tool.run(ClientQuery(client_id="B"))
