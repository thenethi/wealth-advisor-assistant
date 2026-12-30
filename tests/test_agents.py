from datetime import date

import pytest

from wealth_advisor.agents.advisor import ACTIONS, AdvisorAgent
from wealth_advisor.agents.analyzer import AnalyzerAgent
from wealth_advisor.agents.data_fetcher import DataFetcherAgent
from wealth_advisor.errors import AgentError, MemoryStoreError
from wealth_advisor.memory.long_term import CachedProfile, PastDecision
from wealth_advisor.memory.session import SessionContext
from wealth_advisor.models import (
    AnalysisResult,
    CRMSource,
    Decision,
    Finding,
    FindingType,
    LoadedClient,
    PortfolioMetrics,
)
from wealth_advisor.tools.base import ToolResult

FAILED = ToolResult(ok=False, error="down")


class FakeTools:
    def __init__(self, **results):
        self.results = results

    def call(self, name, **params):
        return self.results[name]


class FakeMemory:
    def __init__(self, cached=None, seen=None, decisions=None):
        self.cached, self.seen, self.decisions = cached, seen or {}, decisions or {}

    def save_profile(self, profile): ...

    def cached_profile(self, client_id):
        return self.cached

    def first_seen(self, client_id):
        return self.seen

    def past_decisions(self, client_id):
        return self.decisions


class BrokenMemory:
    def __getattr__(self, name):
        def fail(*args):
            raise MemoryStoreError("disk full")

        return fail


@pytest.fixture
def session():
    return SessionContext(run_id="r", client_id="X1")


@pytest.fixture
def analysis():
    return AnalysisResult(
        metrics=PortfolioMetrics(),
        findings=[
            Finding(id="a", type="concentration", severity="high", title="A", detail="d"),
            Finding(id="b", type="stale_contact", severity="low", title="B", detail="d"),
        ],
    )


def ok(data):
    return ToolResult(ok=True, data=data)


# --- Data fetcher ---


@pytest.fixture
def loaded(make_client):
    return ok(LoadedClient(client=make_client()))


def test_fetcher_uses_live_crm_even_if_cache_is_broken(session, loaded, profile):
    tools = FakeTools(load_client_data=loaded, fetch_crm_profile=ok(profile))
    DataFetcherAgent(tools, BrokenMemory()).run(session)
    assert (session.crm_source, session.profile) == (CRMSource.LIVE, profile)


def test_fetcher_falls_back_to_cache(session, loaded, profile):
    memory = FakeMemory(cached=CachedProfile(profile, date(2025, 1, 1)))
    DataFetcherAgent(FakeTools(load_client_data=loaded, fetch_crm_profile=FAILED), memory).run(
        session
    )
    assert session.crm_source is CRMSource.CACHE
    assert "2025-01-01" in session.warnings[0]


@pytest.mark.parametrize("memory", [FakeMemory(), BrokenMemory()])
def test_fetcher_continues_without_crm(session, loaded, memory):
    DataFetcherAgent(FakeTools(load_client_data=loaded, fetch_crm_profile=FAILED), memory).run(
        session
    )
    assert session.client and session.crm_source is CRMSource.UNAVAILABLE and session.warnings


def test_fetcher_ignores_cache_when_the_profile_was_removed(session, loaded, profile):
    gone = ToolResult(ok=False, error="none", not_found=True)
    memory = FakeMemory(cached=CachedProfile(profile, date(2025, 1, 1)))
    DataFetcherAgent(FakeTools(load_client_data=loaded, fetch_crm_profile=gone), memory).run(
        session
    )
    assert session.profile is None


def test_fetcher_cannot_continue_without_financial_data(session):
    with pytest.raises(AgentError, match="down"):
        DataFetcherAgent(FakeTools(load_client_data=FAILED), FakeMemory()).run(session)


# --- Analyzer ---


def test_analyzer_marks_repeat_findings(session, analysis):
    memory = FakeMemory(seen={"a": date(2025, 1, 1)})
    AnalyzerAgent(FakeTools(analyze_finances=ok(analysis)), memory).run(session)
    assert [f.first_seen for f in session.analysis.findings] == [date(2025, 1, 1), None]


def test_analyzer_survives_broken_memory(session, analysis):
    AnalyzerAgent(FakeTools(analyze_finances=ok(analysis)), BrokenMemory()).run(session)
    assert session.analysis and session.warnings


# --- Advisor ---


def test_every_finding_type_has_an_action():
    assert set(ACTIONS) == set(FindingType)


def test_only_high_priority_needs_review(session, analysis):
    session.analysis = analysis
    AdvisorAgent(FakeTools(), FakeMemory()).run(session)
    assert [r.decision for r in session.recommendations] == [
        Decision.PENDING,
        Decision.NOT_REQUIRED,
    ]


def test_advisor_recalls_earlier_decisions(session, analysis):
    session.analysis = analysis
    past = PastDecision(Decision.REJECTED, date(2025, 1, 1), "client declined")
    AdvisorAgent(FakeTools(), FakeMemory(decisions={"rec:a": past})).run(session)
    rec = session.recommendations[0]
    assert rec.history_note == "Previously rejected on 2025-01-01: client declined"
    assert rec.decision is Decision.PENDING


@pytest.mark.parametrize(
    ("result", "source"), [(ok("Written by LLM"), "llm"), (FAILED, "template")]
)
def test_advisor_uses_llm_with_template_fallback(session, analysis, result, source):
    session.analysis = analysis
    AdvisorAgent(FakeTools(write_summary=result), FakeMemory(), use_llm=True).run(session)
    assert session.summary and session.summary_source == source
