"""Human-in-the-loop checkpoint for high-priority recommendations."""

from collections.abc import Callable
from typing import Protocol

from pydantic import BaseModel

from wealth_advisor.models import Decision, Recommendation


class ReviewOutcome(BaseModel):
    decision: Decision
    new_action: str | None = None
    note: str | None = None


class Reviewer(Protocol):
    """Swap the console for a web queue or chat approval by implementing this."""

    def review(self, recommendation: Recommendation) -> ReviewOutcome: ...


class FixedReviewer:
    """Gives every recommendation the same decision. For automation and tests."""

    def __init__(self, decision: Decision, note: str | None = None) -> None:
        self._outcome = ReviewOutcome(decision=decision, note=note)

    def review(self, recommendation: Recommendation) -> ReviewOutcome:
        return self._outcome


class ConsoleReviewer:
    """Asks a person at the terminal. Closing the input leaves the item pending."""

    def __init__(
        self,
        ask: Callable[[str], str] = input,
        show: Callable[[str], None] = print,
    ) -> None:
        self._ask = ask
        self._show = show

    def review(self, recommendation: Recommendation) -> ReviewOutcome:
        self._show(f"\n[{recommendation.priority.upper()}] {recommendation.rationale}")
        self._show(f"  Proposed: {recommendation.action}")
        if recommendation.history_note:
            self._show(f"  History:  {recommendation.history_note}")
        try:
            return self._decide()
        except EOFError:
            return ReviewOutcome(decision=Decision.PENDING)

    def _decide(self) -> ReviewOutcome:
        while True:
            choice = self._ask("  [a]pprove, [e]dit, [r]eject or [s]kip? ").strip().lower()
            if choice in ("a", "approve"):
                return ReviewOutcome(decision=Decision.APPROVED)
            if choice in ("r", "reject"):
                note = self._ask("  Reason (optional): ").strip()
                return ReviewOutcome(decision=Decision.REJECTED, note=note or None)
            if choice in ("s", "skip"):
                return ReviewOutcome(decision=Decision.PENDING)
            if choice in ("e", "edit"):
                action = self._ask("  New action: ").strip()
                if action:
                    return ReviewOutcome(decision=Decision.EDITED, new_action=action)
                self._show("  An edited action cannot be empty.")
            else:
                self._show("  Please enter a, e, r or s.")


def apply_outcome(recommendation: Recommendation, outcome: ReviewOutcome) -> None:
    recommendation.decision = outcome.decision
    recommendation.reviewer_note = outcome.note
    if outcome.decision is Decision.EDITED and outcome.new_action:
        recommendation.original_action = recommendation.action
        recommendation.action = outcome.new_action
