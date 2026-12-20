"""Review state machine, pure domain logic (REV-001 to REV-003, REQ-045, ADR-020).

The expected transition table is written out here as literals, separately from the
implementation's ``TRANSITIONS`` dictionary.
"""

from __future__ import annotations

import pytest

from awre.reviews import (
    InvalidReviewNoteError,
    InvalidReviewTransitionError,
    ReviewDisposition,
    ReviewState,
    StaleReviewVersionError,
    plan_decision,
    validate_note,
)

# (state, disposition) -> expected new state, or None when the transition must be refused.
EXPECTED = {
    ("OPEN", "ACKNOWLEDGE"): "ACKNOWLEDGED",
    ("OPEN", "REQUEST_CORRECTION"): "CORRECTION_REQUESTED",
    ("OPEN", "CLOSE_CASE"): "CLOSED",
    ("ACKNOWLEDGED", "ACKNOWLEDGE"): None,
    ("ACKNOWLEDGED", "REQUEST_CORRECTION"): "CORRECTION_REQUESTED",
    ("ACKNOWLEDGED", "CLOSE_CASE"): "CLOSED",
    ("CORRECTION_REQUESTED", "ACKNOWLEDGE"): "ACKNOWLEDGED",
    ("CORRECTION_REQUESTED", "REQUEST_CORRECTION"): None,
    ("CORRECTION_REQUESTED", "CLOSE_CASE"): "CLOSED",
    ("CLOSED", "ACKNOWLEDGE"): None,
    ("CLOSED", "REQUEST_CORRECTION"): None,
    ("CLOSED", "CLOSE_CASE"): None,
}


def test_rev_001_the_state_and_disposition_vocabulary_is_exactly_the_documented_one() -> (
    None
):
    assert [state.value for state in ReviewState] == [
        "OPEN",
        "ACKNOWLEDGED",
        "CORRECTION_REQUESTED",
        "CLOSED",
    ]
    assert [item.value for item in ReviewDisposition] == [
        "ACKNOWLEDGE",
        "REQUEST_CORRECTION",
        "CLOSE_CASE",
    ]
    assert len(EXPECTED) == len(ReviewState) * len(
        ReviewDisposition
    )  # every pair is specified


@pytest.mark.parametrize(("state", "disposition"), sorted(EXPECTED))
def test_rev_001_every_transition_matches_the_literal_table(
    state: str, disposition: str
) -> None:
    expected = EXPECTED[(state, disposition)]
    if expected is None:
        with pytest.raises(InvalidReviewTransitionError) as raised:
            plan_decision(ReviewState(state), 3, ReviewDisposition(disposition), 3)
        assert raised.value.state is ReviewState(state)
        assert raised.value.disposition is ReviewDisposition(disposition)
    else:
        plan = plan_decision(ReviewState(state), 3, ReviewDisposition(disposition), 3)
        assert (plan.new_state.value, plan.new_version) == (expected, 4)


def test_rev_002_a_stale_version_is_reported_before_an_invalid_transition() -> None:
    # CLOSED + ACKNOWLEDGE is invalid AND the version is stale: the stale version wins.
    with pytest.raises(StaleReviewVersionError) as raised:
        plan_decision(ReviewState.CLOSED, 5, ReviewDisposition.ACKNOWLEDGE, 4)
    assert (
        raised.value.expected,
        raised.value.current_version,
        raised.value.current_state,
    ) == (
        4,
        5,
        ReviewState.CLOSED,
    )
    # A version from the future is stale too, never accepted.
    with pytest.raises(StaleReviewVersionError):
        plan_decision(ReviewState.OPEN, 1, ReviewDisposition.ACKNOWLEDGE, 2)


@pytest.mark.parametrize(
    "note", [None, "x", "Seen on 2026-12-20.", "line one\nline two\tTabbed", "é" * 500]
)
def test_rev_003_acceptable_notes_are_returned_unchanged(note: str | None) -> None:
    assert validate_note(note) == note


@pytest.mark.parametrize(
    "note",
    [
        "",
        "   ",
        "\n\t",
        "x" * 501,
        "bad\x00byte",
        "bell\x07",
        "esc\x1b[31m",
        "del\x7f",
        42,
        b"bytes",
    ],
)
def test_rev_003_unacceptable_notes_are_refused_not_repaired(note: object) -> None:
    with pytest.raises(InvalidReviewNoteError):
        validate_note(note)
