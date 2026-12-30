import pytest

from wealth_advisor.models import Decision, Recommendation
from wealth_advisor.review import ConsoleReviewer, FixedReviewer, apply_outcome


@pytest.fixture
def rec():
    return Recommendation(
        id="r", finding_id="f", priority="high", action="Original", rationale="Because",
        decision=Decision.PENDING,
    )  # fmt: skip


def review(rec, *answers):
    replies = iter(answers)

    def ask(_):
        try:
            return next(replies)
        except StopIteration:
            raise EOFError from None

    apply_outcome(rec, ConsoleReviewer(ask=ask, show=lambda _: None).review(rec))
    return rec


@pytest.mark.parametrize(
    ("answers", "decision"),
    [
        (["a"], Decision.APPROVED),
        (["nonsense", "", "A"], Decision.APPROVED),
        (["r", "not suitable"], Decision.REJECTED),
        (["s"], Decision.PENDING),
        ([], Decision.PENDING),
    ],
)
def test_console_decisions(rec, answers, decision):
    assert review(rec, *answers).decision is decision


def test_rejection_keeps_the_reason(rec):
    assert review(rec, "r", "not suitable").reviewer_note == "not suitable"


def test_edit_keeps_the_original_and_refuses_empty_text(rec):
    review(rec, "e", "", "e", "Better")
    assert (rec.action, rec.original_action, rec.decision) == ("Better", "Original", "edited")


def test_fixed_reviewer(rec):
    assert FixedReviewer(Decision.REJECTED).review(rec).decision is Decision.REJECTED
