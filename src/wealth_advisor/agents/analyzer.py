"""Finds anomalies, trends and risk signals."""

import logging

from wealth_advisor.agents.base import Agent
from wealth_advisor.errors import AgentError, MemoryStoreError
from wealth_advisor.memory.long_term import LongTermMemory
from wealth_advisor.memory.session import SessionContext
from wealth_advisor.observability import get_logger, log_event
from wealth_advisor.tools.base import ToolExecutor

logger = get_logger("analyzer")


class AnalyzerAgent(Agent):
    name = "analyzer"
    required_tools = ("analyze_finances",)

    def __init__(self, tools: ToolExecutor, memory: LongTermMemory) -> None:
        super().__init__(tools)
        self._memory = memory

    def run(self, session: SessionContext) -> None:
        result = self._tools.call(
            "analyze_finances", client=session.client, profile=session.profile
        )
        if not result.ok:
            raise AgentError(result.error)
        session.analysis = result.data
        self._mark_repeats(session)
        for finding in session.analysis.findings:
            log_event(
                logger, "finding", type=finding.type.value, severity=finding.severity.value,
                repeat=finding.first_seen is not None,
            )  # fmt: skip
        for skipped in session.analysis.skipped_checks:
            log_event(logger, "check_skipped", check=skipped.check, reason=skipped.reason)

    def _mark_repeats(self, session: SessionContext) -> None:
        try:
            first_seen = self._memory.first_seen(session.client_id)
        except MemoryStoreError as exc:
            session.warnings.append("History unavailable; repeat findings are not marked.")
            log_event(logger, "history_unavailable", logging.WARNING, error=str(exc))
            return
        for finding in session.analysis.findings:
            finding.first_seen = first_seen.get(finding.id)
