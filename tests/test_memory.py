from datetime import UTC, date, datetime

import pytest

from wealth_advisor.errors import MemoryStoreError
from wealth_advisor.memory.long_term import SQLiteMemory
from wealth_advisor.models import AdvisoryReport, Finding, Recommendation


def report(run_id, day, decision, note=None):
    finding = Finding(id="f", type="concentration", severity="high", title="t", detail="d")
    rec = Recommendation(
        id="rec:f", finding_id="f", priority="high", action="a", rationale="r",
        decision=decision, reviewer_note=note,
    )  # fmt: skip
    return AdvisoryReport(
        run_id=run_id, client_id="X1", generated_at=datetime(2025, 6, day, tzinfo=UTC),
        status="completed", summary=run_id, summary_source="template", crm_source="live",
        findings=[finding], recommendations=[rec],
    )  # fmt: skip


@pytest.fixture
def memory(tmp_path):
    return SQLiteMemory(tmp_path / "state" / "memory.db")


def test_profile_cache_round_trip(memory, profile):
    assert memory.cached_profile("X1") is None
    memory.save_profile(profile)
    memory.save_profile(profile)
    assert memory.cached_profile("X1").profile == profile


def test_first_seen_and_latest_decision(memory):
    memory.save_report(report("r1", 1, "rejected", "client declined"))
    memory.save_report(report("r2", 2, "approved"))
    memory.save_report(report("r3", 3, "pending"))
    assert memory.first_seen("X1") == {"f": date(2025, 6, 1)}
    latest = memory.past_decisions("X1")["rec:f"]
    assert (latest.decision, latest.decided_on) == ("approved", date(2025, 6, 2))
    assert [r.run_id for r in memory.history("X1", limit=2)] == ["r3", "r2"]


def test_clients_are_isolated(memory):
    memory.save_report(report("r1", 1, "approved"))
    assert memory.first_seen("OTHER") == {} and memory.history("OTHER") == []


def test_corrupt_database_raises_a_domain_error(tmp_path):
    path = tmp_path / "memory.db"
    path.write_bytes(b"this is not a database" * 100)
    with pytest.raises(MemoryStoreError):
        SQLiteMemory(path).history("X1")
