"""Turns findings into recommendations and a short briefing."""

import logging

from wealth_advisor.agents.base import Agent
from wealth_advisor.errors import AgentError, MemoryStoreError
from wealth_advisor.memory.long_term import LongTermMemory, PastDecision
from wealth_advisor.memory.session import SessionContext
from wealth_advisor.models import (
    AnalysisResult,
    Decision,
    Finding,
    FindingType,
    Recommendation,
    Severity,
)
from wealth_advisor.observability import get_logger, log_event
from wealth_advisor.tools.base import ToolExecutor

logger = get_logger("advisor")

ACTIONS: dict[FindingType, str] = {
    FindingType.UNUSUAL_AMOUNT: "Confirm this transaction with the client.",
    FindingType.LARGE_UNSEEN: "Confirm the purpose and counterparty of this transaction with the "
    "client before any further large transfers.",
    FindingType.POSSIBLE_DUPLICATE: "Ask the client whether both payments were intended, and "
    "dispute one if not.",
    FindingType.UNFAMILIAR_COUNTRY: "Check that the client recognises this transaction.",
    FindingType.SPENDING_TREND: "Ask the client whether the higher spending is temporary, and "
    "update the financial plan if not.",
    FindingType.NEGATIVE_CASH_FLOW: "Review the client's budget and withdrawal plan.",
    FindingType.ALLOCATION_DRIFT: "Discuss rebalancing towards the range for the client's risk "
    "profile, or reassess the profile if circumstances have changed.",
    FindingType.CONCENTRATION: "Discuss reducing this position gradually, taking tax into account.",
    FindingType.LOW_LIQUIDITY: "Discuss building up the client's cash reserve.",
    FindingType.STALE_CONTACT: "Schedule a check-in with the client.",
}


class AdvisorAgent(Agent):
    """High-priority recommendations start as pending and need a human decision."""

    name = "advisor"
    required_tools = ("write_summary",)

    def __init__(self, tools: ToolExecutor, memory: LongTermMemory, use_llm: bool = False) -> None:
        super().__init__(tools)
        self._memory = memory
        self._use_llm = use_llm

    def run(self, session: SessionContext) -> None:
        if session.analysis is None:
            raise AgentError("Nothing to advise on: analysis is missing")
        past = self._past_decisions(session)
        session.recommendations = [
            _recommend(finding, past.get(_recommendation_id(finding)))
            for finding in session.analysis.findings
        ]
        session.summary, session.summary_source = self._summarise(session)

    def _past_decisions(self, session: SessionContext) -> dict[str, PastDecision]:
        try:
            return self._memory.past_decisions(session.client_id)
        except MemoryStoreError as exc:
            session.warnings.append("Earlier reviewer decisions could not be loaded.")
            log_event(logger, "decisions_unavailable", logging.WARNING, error=str(exc))
            return {}

    def _summarise(self, session: SessionContext) -> tuple[str, str]:
        findings = session.analysis.findings
        if self._use_llm and findings:
            result = self._tools.call(
                "write_summary", facts=[f"{f.severity}: {f.title}. {f.detail}" for f in findings]
            )
            if result.ok:
                return result.data, "llm"
            session.warnings.append(f"LLM summary not used: {result.error}")
        return template_summary(session.analysis), "template"


def _recommendation_id(finding: Finding) -> str:
    return f"rec:{finding.id}"


def _recommend(finding: Finding, past: PastDecision | None) -> Recommendation:
    needs_review = finding.severity is Severity.HIGH
    history = None
    if past is not None:
        history = f"Previously {past.decision} on {past.decided_on}"
        history += f": {past.note}" if past.note else ""
    return Recommendation(
        id=_recommendation_id(finding),
        finding_id=finding.id,
        priority=finding.severity,
        action=ACTIONS[finding.type],
        rationale=f"{finding.title}. {finding.detail}",
        decision=Decision.PENDING if needs_review else Decision.NOT_REQUIRED,
        history_note=history,
    )


def template_summary(analysis: AnalysisResult) -> str:
    skipped = len(analysis.skipped_checks)
    suffix = f" {skipped} check(s) could not run." if skipped else ""
    if not analysis.findings:
        return f"No issues found by the checks that ran.{suffix}"
    high = sum(f.severity is Severity.HIGH for f in analysis.findings)
    top = analysis.findings[0]
    return (
        f"{len(analysis.findings)} finding(s), {high} high priority. "
        f"Most important: {top.title}.{suffix}"
    )
