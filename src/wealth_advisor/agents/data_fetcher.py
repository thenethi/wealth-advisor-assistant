"""Collects everything the other agents need."""

import logging

from wealth_advisor.agents.base import Agent
from wealth_advisor.errors import AgentError, MemoryStoreError
from wealth_advisor.memory.long_term import LongTermMemory
from wealth_advisor.memory.session import SessionContext
from wealth_advisor.models import CRMSource
from wealth_advisor.observability import get_logger, log_event
from wealth_advisor.tools.base import ToolExecutor

logger = get_logger("data_fetcher")


class DataFetcherAgent(Agent):
    """Financial data is essential. CRM data is not, so it falls back to cache, then to none."""

    name = "data_fetcher"
    required_tools = ("load_client_data", "fetch_crm_profile")

    def __init__(self, tools: ToolExecutor, memory: LongTermMemory) -> None:
        super().__init__(tools)
        self._memory = memory

    def run(self, session: SessionContext) -> None:
        loaded = self._tools.call("load_client_data", client_id=session.client_id)
        if not loaded.ok:
            raise AgentError(loaded.error)
        session.client = loaded.data.client
        session.data_issues = loaded.data.issues
        self._fetch_profile(session)

    def _fetch_profile(self, session: SessionContext) -> None:
        result = self._tools.call("fetch_crm_profile", client_id=session.client_id)
        if result.ok:
            session.profile = result.data
            session.crm_source = CRMSource.LIVE
            try:
                self._memory.save_profile(result.data)
            except MemoryStoreError as exc:
                log_event(logger, "crm_cache_write_failed", logging.WARNING, error=str(exc))
            return

        # A missing profile is an answer, not an outage, so do not use a stale copy.
        cached = None if result.not_found else self._read_cache(session.client_id)
        if cached is None:
            session.warnings.append(f"CRM data unavailable ({result.error}); some checks skipped.")
            log_event(logger, "crm_unavailable", logging.WARNING)
            return
        session.profile = cached.profile
        session.crm_source = CRMSource.CACHE
        session.warnings.append(f"CRM unavailable; used the copy saved on {cached.fetched_on}.")
        log_event(logger, "crm_cache_used", logging.WARNING, fetched_on=cached.fetched_on)

    def _read_cache(self, client_id: str):
        try:
            return self._memory.cached_profile(client_id)
        except MemoryStoreError as exc:
            log_event(logger, "crm_cache_read_failed", logging.WARNING, error=str(exc))
            return None
