"""Exposes the analysis functions as a tool."""

from pydantic import BaseModel

from wealth_advisor.analysis.config import AnalysisConfig
from wealth_advisor.analysis.detectors import analyze
from wealth_advisor.models import AnalysisResult, ClientData, CRMProfile
from wealth_advisor.tools.base import Tool


class AnalysisInput(BaseModel):
    client: ClientData
    profile: CRMProfile | None = None


class AnalysisTool(Tool):
    name = "analyze_finances"
    description = "Compute portfolio metrics and detect anomalies, trends and risk signals."
    input_model = AnalysisInput

    def __init__(self, config: AnalysisConfig | None = None) -> None:
        self._config = config or AnalysisConfig()

    def run(self, params: AnalysisInput) -> AnalysisResult:
        return analyze(params.client, params.profile, self._config)
