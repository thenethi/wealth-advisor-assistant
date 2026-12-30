"""The orchestrator: decides what runs next, and always returns a report."""

import logging
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from enum import StrEnum

from wealth_advisor.agents.base import Agent
from wealth_advisor.errors import AgentError, MemoryStoreError
from wealth_advisor.memory.long_term import LongTermMemory
from wealth_advisor.memory.session import SessionContext
from wealth_advisor.models import AdvisoryReport, Decision, RunStatus, StepRecord
from wealth_advisor.observability import get_logger, log_event, run_id_var
from wealth_advisor.review import Reviewer, apply_outcome

logger = get_logger("orchestrator")


class Step(StrEnum):
    FETCH = "fetch"
    ANALYZE = "analyze"
    ADVISE = "advise"
    REVIEW = "review"
    DONE = "done"


def next_step(session: SessionContext) -> tuple[Step, str]:
    """Route on what the session holds, not on a fixed sequence. Returns (step, reason)."""
    if session.client is None:
        return Step.FETCH, "client data not loaded"
    if session.analysis is None:
        return Step.ANALYZE, "data loaded but not analysed"
    if session.recommendations is None:
        return Step.ADVISE, "analysis has no recommendations yet"
    pending = sum(r.decision is Decision.PENDING for r in session.recommendations)
    if pending and not session.reviewed:
        return Step.REVIEW, f"{pending} high-priority recommendation(s) need a decision"
    return Step.DONE, "nothing left to do"


class Orchestrator:
    def __init__(
        self,
        fetcher: Agent,
        analyzer: Agent,
        advisor: Agent,
        reviewer: Reviewer,
        memory: LongTermMemory,
    ) -> None:
        self._reviewer = reviewer
        self._memory = memory
        self._handlers: dict[Step, Callable[[SessionContext], None]] = {
            Step.FETCH: fetcher.run,
            Step.ANALYZE: analyzer.run,
            Step.ADVISE: advisor.run,
            Step.REVIEW: self._review,
        }

    def run(self, client_id: str) -> AdvisoryReport:
        """Process one client. Failures produce a report with status `failed`."""
        session = SessionContext(run_id=uuid.uuid4().hex[:12], client_id=client_id)
        token = run_id_var.set(session.run_id)
        try:
            log_event(logger, "run_started", client_id=client_id)
            error = self._execute(session)
            report = _build_report(session, error)
            self._remember(report)
            log_event(
                logger, "run_finished", status=report.status.value,
                findings=len(report.findings), warnings=len(report.warnings),
            )  # fmt: skip
            return report
        finally:
            run_id_var.reset(token)

    def _execute(self, session: SessionContext) -> str | None:
        """Run steps until done. Returns an error message if a step fails."""
        previous = None
        while True:
            step, reason = next_step(session)
            log_event(logger, "routed", step=step.value, reason=reason)
            if step is Step.DONE:
                return None
            if step is previous:
                return f"Step '{step}' finished without producing a result"
            error = self._run_step(session, step, reason)
            if error:
                return error
            previous = step

    def _run_step(self, session: SessionContext, step: Step, reason: str) -> str | None:
        started = time.perf_counter()
        error = None
        try:
            self._handlers[step](session)
        except AgentError as exc:
            error = str(exc)
            log_event(logger, "step_failed", logging.ERROR, step=step.value, error=error)
        except Exception as exc:  # An agent bug must still end in a report.
            error = f"Unexpected {type(exc).__name__} in step '{step}'"
            log_event(logger, "step_crashed", logging.ERROR, step=step.value, error=str(exc))
            logger.debug("step_traceback", exc_info=True)
        elapsed = round((time.perf_counter() - started) * 1000, 1)
        session.steps.append(
            StepRecord(step=step.value, reason=reason, ok=error is None, duration_ms=elapsed)
        )
        return error

    def _review(self, session: SessionContext) -> None:
        """Ask for a decision on each pending item. No answer always means still pending."""
        session.reviewed = True
        for recommendation in session.recommendations or []:
            if recommendation.decision is not Decision.PENDING:
                continue
            try:
                outcome = self._reviewer.review(recommendation)
            except Exception as exc:
                session.warnings.append("Review was interrupted; undecided items remain pending.")
                log_event(logger, "review_failed", logging.ERROR, error=type(exc).__name__)
                return
            apply_outcome(recommendation, outcome)
            log_event(
                logger, "review_decision",
                recommendation=recommendation.id, decision=recommendation.decision.value,
            )  # fmt: skip

    def _remember(self, report: AdvisoryReport) -> None:
        if report.status is RunStatus.FAILED:
            return
        try:
            self._memory.save_report(report)
        except MemoryStoreError as exc:
            report.warnings.append("This run could not be saved to long-term memory.")
            if report.status is RunStatus.COMPLETED:
                report.status = RunStatus.COMPLETED_WITH_WARNINGS
            log_event(logger, "memory_write_failed", logging.WARNING, error=str(exc))


def _build_report(session: SessionContext, error: str | None) -> AdvisoryReport:
    recommendations = session.recommendations or []
    analysis = session.analysis
    client = session.client
    if error:
        status = RunStatus.FAILED
    elif any(r.decision is Decision.PENDING for r in recommendations):
        status = RunStatus.PENDING_REVIEW
    elif session.warnings or session.data_issues:
        status = RunStatus.COMPLETED_WITH_WARNINGS
    else:
        status = RunStatus.COMPLETED
    return AdvisoryReport(
        run_id=session.run_id,
        client_id=session.client_id,
        client_name=client.name if client else None,
        currency=client.currency if client else None,
        as_of=client.as_of if client else None,
        generated_at=datetime.now(UTC),
        status=status,
        summary=f"Run failed: {error}" if error else session.summary,
        summary_source="error" if error else session.summary_source,
        crm_source=session.crm_source,
        metrics=analysis.metrics if analysis else None,
        findings=analysis.findings if analysis else [],
        recommendations=recommendations,
        skipped_checks=analysis.skipped_checks if analysis else [],
        data_issues=session.data_issues,
        warnings=session.warnings,
        steps=session.steps,
    )
