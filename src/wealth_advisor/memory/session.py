"""Short-term memory: the state agents share during one run."""

from dataclasses import dataclass, field

from wealth_advisor.models import (
    AnalysisResult,
    ClientData,
    CRMProfile,
    CRMSource,
    DataIssue,
    Recommendation,
    StepRecord,
)


@dataclass
class SessionContext:
    """Agents read what earlier agents wrote. None means "not produced yet"."""

    run_id: str
    client_id: str
    client: ClientData | None = None
    profile: CRMProfile | None = None
    crm_source: CRMSource = CRMSource.UNAVAILABLE
    analysis: AnalysisResult | None = None
    recommendations: list[Recommendation] | None = None
    summary: str = ""
    summary_source: str = "none"
    reviewed: bool = False
    data_issues: list[DataIssue] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    steps: list[StepRecord] = field(default_factory=list)
