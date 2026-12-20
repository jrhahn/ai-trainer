"""The question the coach asks about a session it could not classify (#580).

The coach already asked it — as a sentence inside the login summary, rendered as
body text in a card. There was no answer field, no state and no consequence: the
athlete could not reply anywhere, and the coach never learned the answer. A
question the coach says it needs an answer to in order to work should be an
object with a lifecycle, not prose in a paragraph.

The answer belongs on the *session*, not on the athlete. "Thursday was 4×8 at
threshold" is a fact about one activity; routing it through the memory-fact
channel that :class:`models.AthleteInquiry` uses would file per-session detail
as a durable trait of the athlete.

Pure module — no DB, no HTTP, no LLM — so the API, the prompts and the
persistence gate all read the same rule.
"""

from __future__ import annotations

import re
from typing import Iterable, Protocol

from domain import motivation_model as mm
from domain.training_utility import modality_for_sport

# Recorded in ``ride_metrics.classification_confidence``. It sits outside the
# high/medium/low scale on purpose: those grade an inference we made, and this
# is not an inference. It is also the marker that stops a re-import overwriting
# the answer — see ``crud.upsert_ride_metric``.
ATHLETE_STATED_CONFIDENCE = "athlete"

# ``ride_metrics.purpose_question_status``. NULL means the question is still
# open; both terminal values stop it being asked again.
QUESTION_ANSWERED = "answered"
QUESTION_SKIPPED = "skipped"

# What the athlete may answer. Deliberately the vocabulary the rest of the app
# already reasons about (``classify_ride_purpose``) rather than free text: an
# answer that nothing downstream can read would leave the question just as
# consequence-free as the prose version was.
#
# The browser mirrors these values with its own display labels, the way it
# already does for ``feel_legs``; ``schemas.RidePurposeAnswerRequest`` is the
# enforcement point, and ``test_ride_purpose_question.py`` pins the exact set.
ATHLETE_PURPOSE_CHOICES: tuple[str, ...] = (
    "recovery",
    "endurance",
    "tempo",
    "interval_sweetspot",
    "interval_threshold",
    "interval_vo2max",
    "interval_sprints",
    "mixed",
)

# Purposes that mean "we could not work this out". Anything else — including the
# non-cycling families #578 introduced — is a statement, not a question.
_UNCERTAIN_PURPOSES = frozenset({None, "", "unknown"})


def question_is_open(
    *,
    ride_purpose: str | None,
    classification_confidence: str | None,
    purpose_question_status: str | None,
) -> bool:
    """Should this session still be asking the athlete what it was?

    Open when the classification is genuinely unsure — no purpose at all, or one
    the classifier itself graded ``low`` — and the athlete has neither answered
    nor waved it away.

    Deliberately *not* open for ``medium``: the coach asking about every
    half-certain endurance ride is how a useful question becomes wallpaper. And
    never open once the athlete has spoken, which is what
    :data:`ATHLETE_STATED_CONFIDENCE` records.
    """
    if purpose_question_status in (QUESTION_ANSWERED, QUESTION_SKIPPED):
        return False
    if classification_confidence == ATHLETE_STATED_CONFIDENCE:
        return False
    if ride_purpose in _UNCERTAIN_PURPOSES:
        return True
    return classification_confidence == "low"


def athlete_answer_reason(purpose: str) -> str:
    """The classification reason stored when the athlete answers.

    Written in a form the coach prompt can quote back, and phrased so that the
    reason for the label reads as evidence rather than as a residual doubt —
    because that is what it is.
    """
    label = purpose.replace("_", " ")
    return f"The athlete said this session was {label}."


# --- The coach's question about a ride in its note (ai-trainer-ops#391 C13) ---
#
# The ride review told the coach to say it was unsure how to rate a ride and to
# ask what it was whenever the classification was low or medium. ``mixed`` is
# always medium, and almost every outdoor ride is mixed: the same question came
# after every ride, five times in a row, and none was answered.

# After this many unanswered questions in a row the coach stops asking, until
# the athlete answers one or says something about a ride.
MAX_UNANSWERED_CLASSIFICATION_QUESTIONS = 2

# Outside, terrain, traffic and wind vary the intensity on every ride, so
# several interval types on one ride is what an outdoor ride looks like, not a
# sign the classifier could not read it.
_OUTDOOR_MODALITIES = frozenset({mm.MODALITY_ROAD, mm.MODALITY_MTB, mm.MODALITY_GRAVEL})


class ReviewedRide(Protocol):
    ride_purpose: str | None
    classification_confidence: str | None
    purpose_question_status: str | None
    sport_type: str | None
    coach_note: str | None
    user_note: str | None


def classification_unclear(
    *,
    ride_purpose: str | None,
    classification_confidence: str | None,
    sport_type: str | None,
) -> bool:
    """Is what this ride was unclear enough for the coach to ask about it?

    Unclear when the classifier found no purpose or graded its guess low or
    medium, as before; but a ``mixed`` ride outdoors is not unclear, and
    neither is a session the athlete has named.
    """
    if classification_confidence == ATHLETE_STATED_CONFIDENCE:
        return False
    if (
        ride_purpose == "mixed"
        and modality_for_sport(sport_type) in _OUTDOOR_MODALITIES
    ):
        return False
    if ride_purpose in _UNCERTAIN_PURPOSES:
        return True
    return classification_confidence in ("low", "medium")


def _athlete_spoke(ride: ReviewedRide) -> bool:
    """Did the athlete say anything about this ride: an answer to the question
    on its card, a skip, or a note of their own (on the card or through the
    chat, which writes the ride's note)?"""
    return (
        ride.purpose_question_status in (QUESTION_ANSWERED, QUESTION_SKIPPED)
        or ride.classification_confidence == ATHLETE_STATED_CONFIDENCE
        or bool((ride.user_note or "").strip())
    )


def unanswered_classification_questions(earlier: Iterable[ReviewedRide]) -> int:
    """How many rides in a row, newest first, the coach asked about unanswered.

    A ride counts as asked when its review ran (it has a coach note) while its
    classification was unclear. The count stops at the first ride the athlete
    said something about, so one answer resets it; rides with nothing to ask
    about neither count nor reset.
    """
    count = 0
    for ride in earlier:
        if _athlete_spoke(ride):
            break
        if not (ride.coach_note or "").strip():
            continue
        if classification_unclear(
            ride_purpose=ride.ride_purpose,
            classification_confidence=ride.classification_confidence,
            sport_type=ride.sport_type,
        ):
            count += 1
    return count


def may_ask_about_classification(earlier: Iterable[ReviewedRide]) -> bool:
    """Whether the next ride review may still ask what a ride was."""
    return (
        unanswered_classification_questions(earlier)
        < MAX_UNANSWERED_CLASSIFICATION_QUESTIONS
    )


_SENTENCE = re.compile(r"[^.!?]*[.!?]+[\"'“”’)]*\s*|[^.!?]+$")


def without_questions(text: str) -> str:
    """``text`` with its questions taken out: the backstop for a review that
    asked although it was told not to."""
    kept = [
        sentence
        for sentence in _SENTENCE.findall(text)
        if not sentence.rstrip().rstrip("\"'“”’)").endswith("?")
    ]
    return "".join(kept).strip()
