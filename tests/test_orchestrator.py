"""End-to-end tests on the sample data, plus failure injection."""

from pathlib import Path

import pytest

from wealth_advisor.app import Settings, build_orchestrator
from wealth_advisor.errors import AgentError
from wealth_advisor.models import CRMSource, Decision, FindingType, RunStatus
from wealth_advisor.orchestrator import Orchestrator
from wealth_advisor.review import FixedReviewer
from wealth_advisor.tools.crm import CRMMode

DATA = Path(__file__).parent.parent / "data"
APPROVE = FixedReviewer(Decision.APPROVED)


@pytest.fixture
def run(tmp_path):
    def execute(client_id, reviewer=APPROVE, mode=CRMMode.OK, **overrides):
        settings = Settings(
            **{
                "clients_file": DATA / "clients.json",
                "crm_file": DATA / "crm_profiles.json",
                "database": tmp_path / "memory.db",
                "crm_mode": mode,
                "retry_backoff_seconds": 0,
                **overrides,
            }
        )
        return build_orchestrator(settings, reviewer).run(client_id)

    return execute


def steps(report):
    return [s.step for s in report.steps]


def test_risky_client_goes_through_review(run):
    report = run("C001")
    assert report.status is RunStatus.COMPLETED
    assert steps(report) == ["fetch", "analyze", "advise", "review"]
    assert {
        FindingType.LARGE_UNSEEN,
        FindingType.UNUSUAL_AMOUNT,
        FindingType.POSSIBLE_DUPLICATE,
        FindingType.UNFAMILIAR_COUNTRY,
        FindingType.ALLOCATION_DRIFT,
        FindingType.CONCENTRATION,
        FindingType.STALE_CONTACT,
    } <= {f.type for f in report.findings}


def test_healthy_client_is_quiet_and_skips_review(run):
    report = run("C002")
    assert (report.status, report.findings) == (RunStatus.COMPLETED, [])
    assert steps(report) == ["fetch", "analyze", "advise"]


def test_messy_client_raises_no_false_alarms(run):
    report = run("C003")
    assert report.status is RunStatus.COMPLETED_WITH_WARNINGS
    assert report.findings == []
    assert len(report.data_issues) == 5 and report.skipped_checks


def test_client_with_rising_spending(run):
    assert {f.type for f in run("C005").findings} == {
        FindingType.LOW_LIQUIDITY,
        FindingType.SPENDING_TREND,
    }


def test_unknown_client_fails_cleanly(run):
    report = run("C999")
    assert report.status is RunStatus.FAILED
    assert "C999" in report.summary


def test_flaky_crm_recovers(run):
    assert run("C002", mode=CRMMode.FLAKY).crm_source is CRMSource.LIVE


def test_crm_outage_uses_cache_only_if_there_is_one(run):
    assert run("C002", mode=CRMMode.DOWN).crm_source is CRMSource.UNAVAILABLE
    run("C002")
    assert run("C002", mode=CRMMode.DOWN).crm_source is CRMSource.CACHE


def test_deferred_review_is_never_treated_as_approval(run):
    report = run("C001", FixedReviewer(Decision.PENDING))
    assert report.status is RunStatus.PENDING_REVIEW


def test_crashing_reviewer_leaves_items_pending(run):
    class Crash:
        def review(self, recommendation):
            raise RuntimeError

    assert run("C001", Crash()).status is RunStatus.PENDING_REVIEW


def test_memory_carries_over_between_runs(run):
    run("C001", FixedReviewer(Decision.REJECTED, "client declined"))
    second = run("C001")
    assert all(f.first_seen for f in second.findings)
    assert "client declined" in second.recommendations[0].history_note


def test_broken_memory_does_not_stop_the_run(run, tmp_path):
    (tmp_path / "bad.db").write_bytes(b"not a database" * 100)
    report = run("C001", database=tmp_path / "bad.db")
    assert report.findings and report.status is RunStatus.COMPLETED_WITH_WARNINGS


class StubAgent:
    def __init__(self, error=None):
        self.error = error

    def run(self, session):
        if self.error:
            raise self.error


@pytest.mark.parametrize(
    ("error", "message"),
    [(AgentError("no data"), "no data"), (TypeError("bug"), "TypeError"), (None, "without")],
)
def test_failing_agents_always_end_in_a_report(error, message):
    agent = StubAgent(error)
    report = Orchestrator(agent, agent, agent, APPROVE, memory=None).run("X")
    assert report.status is RunStatus.FAILED and message in report.summary
