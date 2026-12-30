"""Domain models exchanged between agents and tools."""

from datetime import date, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"

    @property
    def rank(self) -> int:
        return {"low": 0, "medium": 1, "high": 2}[self.value]


class RiskProfile(StrEnum):
    CONSERVATIVE = "conservative"
    MODERATE = "moderate"
    AGGRESSIVE = "aggressive"


class AssetClass(StrEnum):
    EQUITY = "equity"
    BOND = "bond"
    CASH = "cash"
    ALTERNATIVE = "alternative"


class StrictNumbers(BaseModel):
    """Rejects NaN and infinity, which would silently poison every calculation."""

    model_config = ConfigDict(allow_inf_nan=False, coerce_numbers_to_str=True)


# --- Inputs -----------------------------------------------------------------


class Transaction(StrictNumbers):
    """A cash movement. Positive amounts are inflows, negative are outflows."""

    id: str
    date: date
    amount: float
    category: str
    description: str = ""
    country: str | None = None


class Holding(StrictNumbers):
    symbol: str
    asset_class: AssetClass
    value: float = Field(ge=0)
    diversified: bool = Field(default=False, description="True for broad funds")


class ClientData(BaseModel):
    client_id: str
    name: str = "Unknown"
    currency: str = "USD"
    as_of: date
    holdings: list[Holding] = Field(default_factory=list)
    transactions: list[Transaction] = Field(default_factory=list)
    holdings_complete: bool = Field(
        default=True, description="False if any holding was unreadable, so totals are unreliable"
    )


class DataIssue(BaseModel):
    """A problem found, and worked around, while ingesting data."""

    field: str
    message: str


class LoadedClient(BaseModel):
    client: ClientData
    issues: list[DataIssue] = Field(default_factory=list)


class CRMProfile(BaseModel):
    client_id: str
    risk_profile: RiskProfile | None = None
    home_country: str | None = None
    goals: list[str] = Field(default_factory=list)
    last_contact: date | None = None


class CRMSource(StrEnum):
    LIVE = "live"
    CACHE = "cache"
    UNAVAILABLE = "unavailable"


# --- Analysis ---------------------------------------------------------------


class PortfolioMetrics(BaseModel):
    """Values are None when there is not enough data to compute them."""

    total_value: float = 0.0
    allocation_pct: dict[str, float] = Field(default_factory=dict)
    avg_monthly_income: float | None = None
    avg_monthly_spending: float | None = None
    months_of_cash: float | None = None


class FindingType(StrEnum):
    UNUSUAL_AMOUNT = "unusual_amount"
    LARGE_UNSEEN = "large_unseen_transaction"
    POSSIBLE_DUPLICATE = "possible_duplicate"
    UNFAMILIAR_COUNTRY = "unfamiliar_country"
    SPENDING_TREND = "spending_trend"
    NEGATIVE_CASH_FLOW = "negative_cash_flow"
    ALLOCATION_DRIFT = "allocation_drift"
    CONCENTRATION = "concentration"
    LOW_LIQUIDITY = "low_liquidity"
    STALE_CONTACT = "stale_contact"


class Finding(BaseModel):
    """An anomaly, trend or risk signal, with the evidence behind it."""

    id: str = Field(description="Stable across runs, so memory can recognise repeats")
    type: FindingType
    severity: Severity
    title: str
    detail: str
    evidence: dict[str, Any] = Field(default_factory=dict)
    first_seen: date | None = Field(default=None, description="Set when seen in an earlier run")


class SkippedCheck(BaseModel):
    """A check that did not run. Silence must never look like a clean result."""

    check: str
    reason: str


class AnalysisResult(BaseModel):
    metrics: PortfolioMetrics
    findings: list[Finding] = Field(default_factory=list)
    skipped_checks: list[SkippedCheck] = Field(default_factory=list)


# --- Advice and review ------------------------------------------------------


class Decision(StrEnum):
    NOT_REQUIRED = "not_required"
    PENDING = "pending"
    APPROVED = "approved"
    EDITED = "edited"
    REJECTED = "rejected"


class Recommendation(BaseModel):
    id: str
    finding_id: str
    priority: Severity
    action: str
    rationale: str
    decision: Decision = Decision.NOT_REQUIRED
    original_action: str | None = Field(default=None, description="Set when a reviewer edits it")
    reviewer_note: str | None = None
    history_note: str | None = Field(default=None, description="Earlier human decision, if any")


class RunStatus(StrEnum):
    COMPLETED = "completed"
    COMPLETED_WITH_WARNINGS = "completed_with_warnings"
    PENDING_REVIEW = "pending_review"
    FAILED = "failed"


class StepRecord(BaseModel):
    step: str
    reason: str
    ok: bool
    duration_ms: float


class AdvisoryReport(BaseModel):
    """The structured output handed to the advisor."""

    run_id: str
    client_id: str
    client_name: str | None = None
    currency: str | None = None
    as_of: date | None = None
    generated_at: datetime
    status: RunStatus
    summary: str
    summary_source: str
    crm_source: CRMSource
    metrics: PortfolioMetrics | None = None
    findings: list[Finding] = Field(default_factory=list)
    recommendations: list[Recommendation] = Field(default_factory=list)
    skipped_checks: list[SkippedCheck] = Field(default_factory=list)
    data_issues: list[DataIssue] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    steps: list[StepRecord] = Field(default_factory=list)
