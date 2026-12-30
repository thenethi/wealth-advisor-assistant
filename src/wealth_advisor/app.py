"""Composition root: the one place where concrete implementations are chosen."""

from dataclasses import dataclass
from pathlib import Path

from wealth_advisor.agents.advisor import AdvisorAgent
from wealth_advisor.agents.analyzer import AnalyzerAgent
from wealth_advisor.agents.data_fetcher import DataFetcherAgent
from wealth_advisor.analysis.config import AnalysisConfig
from wealth_advisor.memory.long_term import SQLiteMemory
from wealth_advisor.orchestrator import Orchestrator
from wealth_advisor.review import Reviewer
from wealth_advisor.tools.analysis import AnalysisTool
from wealth_advisor.tools.base import ToolRegistry
from wealth_advisor.tools.client_data import ClientDataTool
from wealth_advisor.tools.crm import CRMMode, CRMProfileTool, MockCRMClient
from wealth_advisor.tools.summary import LLMClient, LLMSummaryTool


@dataclass(frozen=True)
class Settings:
    clients_file: Path = Path("data/clients.json")
    crm_file: Path = Path("data/crm_profiles.json")
    database: Path = Path(".state/memory.db")
    crm_mode: CRMMode = CRMMode.OK
    retry_backoff_seconds: float = 0.2


def build_orchestrator(
    settings: Settings,
    reviewer: Reviewer,
    llm: LLMClient | None = None,
    analysis_config: AnalysisConfig | None = None,
) -> Orchestrator:
    memory = SQLiteMemory(settings.database)
    registry = ToolRegistry(
        [
            ClientDataTool(settings.clients_file),
            CRMProfileTool(MockCRMClient(settings.crm_file, settings.crm_mode)),
            AnalysisTool(analysis_config),
            LLMSummaryTool(llm),
        ],
        backoff_seconds=settings.retry_backoff_seconds,
    )
    return Orchestrator(
        fetcher=DataFetcherAgent(registry.scoped(DataFetcherAgent.required_tools), memory),
        analyzer=AnalyzerAgent(registry.scoped(AnalyzerAgent.required_tools), memory),
        advisor=AdvisorAgent(
            registry.scoped(AdvisorAgent.required_tools), memory, use_llm=llm is not None
        ),
        reviewer=reviewer,
        memory=memory,
    )
