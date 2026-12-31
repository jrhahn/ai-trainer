"""The coach speaks first once onboarding is done (ai-trainer-ops#153).

In the owner's own walkthrough a new account got its first plan, which opened
with a rest day, and then nothing: the chat greeting is fixed frontend text,
and every way the coach asks something waits for eight activities. This writes
one coach message into the chat when onboarding finishes. It says what the plan
rests on, why it starts gently, and what the athlete can simply tell the coach.

Exactly once per account: ``users.opening_message_at`` is claimed with a
conditional update when the message is written, so a second ``isOnboarded``
write cannot post a second one. The text is composed before the request writes
anything, so the model call holds no lock. The model call is best-effort. When
it fails, times out or the budget is spent, a fixed text in the athlete's
language goes out instead, so the message is never missing.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

import crud
import models
import schemas
from domain import age_health
from services import (
    ai_service,
    import_jobs,
    plan_inputs,
    plan_translations,
    prompts,
    starting_hypotheses,
    starting_hypothesis_check,
)
from services.llm import resolve_user_provider
from services.token_accounting import track_llm_usage

logger = logging.getLogger(__name__)

# The athlete is waiting on the last onboarding step while this runs; past this
# the fixed text goes out instead.
MODEL_TIMEOUT_SECONDS = 20.0
# The assumptions' German is one more call on the same wait, so the worst case
# is the two limits added, about half a minute; past this one the fixed
# assumptions, whose German is written by hand, go out instead (#230).
TRANSLATION_TIMEOUT_SECONDS = 10.0
# The model's three parts longer than this are not the short note the prompt
# asked for. The stored message is longer by the assumptions the app lists
# under them (ai-trainer-ops#230).
MAX_MESSAGE_CHARS = 1500
# How far ahead the message looks at the plan: the first week, which is the
# one the cold-start rule keeps moderate.
FIRST_DAYS = 7

_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_WEEKDAYS_DE = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")

# Three things an athlete can simply say. English here; the model translates
# them, the fixed text has its own German ones.
EXAMPLES = (
    "I have no time on Saturday.",
    "I'm tired today, can we go easier?",
    "I have a race on 12 May.",
)
_EXAMPLES_DE = (
    "Samstag habe ich keine Zeit.",
    "Ich bin heute müde, können wir es lockerer machen?",
    "Am 12. Mai habe ich ein Rennen.",
)


def _sport_word(sports: list[str] | None) -> str:
    chosen = {str(s).strip().lower() for s in sports or [] if str(s).strip()}
    if chosen == {"running"}:
        return "running"
    if len(chosen) > 1:
        return "multisport endurance"
    return "cycling"


_WEEKDAY_KEYS = tuple(day[:3] for day in schemas.WEEK_ORDER)


def _is_rest(day: dict) -> bool:
    return (
        str(day.get("workoutType") or day.get("workout_type") or "rest").lower()
        == "rest"
    )


def first_days(plan: list | None, today: date) -> list[dict]:
    """The plan's sessions from today on, for the first week, in date order."""
    end = today + timedelta(days=FIRST_DAYS)
    days: list[dict] = []
    for day in plan or []:
        if not isinstance(day, dict):
            continue
        try:
            when = date.fromisoformat(str(day.get("date"))[:10])
        except ValueError:
            continue
        if today <= when < end:
            days.append(
                {
                    "date": when.isoformat(),
                    "weekday": _WEEKDAYS[when.weekday()],
                    "workoutType": day.get("workoutType")
                    or day.get("workout_type")
                    or "rest",
                    "title": str(day.get("title") or "")[:80],
                    "durationMinutes": day.get("durationMinutes")
                    or day.get("duration_minutes")
                    or 0,
                }
            )
    return sorted(days, key=lambda d: d["date"])


# The interface's own words for what was stored (ai-trainer-ops#190). The
# model got "cycling", "race", "tuesday" and "advanced" and wrote them into a
# German message; Werner's "Erfahren" came back as "fortgeschritten".
_SHOWN = {
    "German": {
        "cycling": "Radfahren",
        "running": "Laufen",
        "strength": "Kraft",
        "walking": "Gehen",
        "race": "Rennvorbereitung",
        "general fitness": "Allgemeine Fitness",
        "staying healthy": "Gesund bleiben",
        "beginner": "Einstieg",
        "intermediate": "Fortgeschritten",
        "advanced": "Erfahren",
        "monday": "Montag",
        "tuesday": "Dienstag",
        "wednesday": "Mittwoch",
        "thursday": "Donnerstag",
        "friday": "Freitag",
        "saturday": "Samstag",
        "sunday": "Sonntag",
    },
    "English": {
        "cycling": "Cycling",
        "running": "Running",
        "strength": "Strength",
        "walking": "Walking",
        "race": "Race Prep",
        "general fitness": "General Fitness",
        "staying healthy": "Stay Healthy",
        "beginner": "Beginner",
        "intermediate": "Intermediate",
        "advanced": "Advanced",
        **{day: day.capitalize() for day in schemas.WEEK_ORDER},
    },
}


_MONTHS = {
    "German": (
        "Januar",
        "Februar",
        "März",
        "April",
        "Mai",
        "Juni",
        "Juli",
        "August",
        "September",
        "Oktober",
        "November",
        "Dezember",
    ),
    "English": (
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ),
}


def spoken_date(value: object, language: str | None) -> object:
    """``2027-04-26`` as the language writes it: "26. April 2027", "26 April 2027".

    The model copied the race date into the opening message as the facts carried
    it, 2027-04-26 (ai-trainer-ops#308). Another language, or a value that is no
    date, stays as it is.
    """
    months = _MONTHS.get(language or "English")
    if months is None:
        return value
    try:
        day = date.fromisoformat(str(value)[:10])
    except ValueError:
        return value
    separator = ". " if language == "German" else " "
    return f"{day.day}{separator}{months[day.month - 1]} {day.year}"


def shown_answers(answers: dict, language: str | None) -> dict:
    """``answers`` in the words the athlete picked them in, days Monday first."""
    words = _SHOWN.get(language or "English", _SHOWN["English"])

    def say(value: object) -> object:
        return words.get(value, value) if isinstance(value, str) else value

    shown = dict(answers)
    for key in ("goal", "level"):
        if key in shown:
            shown[key] = say(shown[key])
    if "sports" in shown:
        shown["sports"] = [say(s) for s in shown["sports"]]
    if "trainingDays" in shown:
        shown["trainingDays"] = [
            say(d) for d in schemas.week_ordered(shown["trainingDays"])
        ]
    if "raceDate" in shown:
        shown["raceDate"] = spoken_date(shown["raceDate"], language)
    return shown


# The labels of the answers in the athlete's language, as the onboarding and
# Settings show them (ai-trainer-ops#334). Under English keys the model made up
# its own German noun for each answer, and a few came out broken: "deine
# Lieblingse Sportart Radfahren", "deinem Erfahrungslevel als Erfahren".
_LABELS = {
    "German": {
        "sports": "Sportarten",
        "goal": "Ziel",
        "race": "Rennen",
        "raceDate": "Renndatum",
        "trainingDays": "Trainingstage",
        "weeklyHours": "Stunden pro Woche",
        "level": "Fitnessniveau",
        "ftpWatts": "FTP",
    },
}


def labelled_answers(shown: dict, language: str | None) -> dict:
    """``shown`` under the labels the athlete saw, where the language has them."""
    labels = _LABELS.get(language or "", {})
    labelled = {labels.get(key, key): value for key, value in shown.items()}
    # The unit beside the number, not in the label: under "Aktuelle FTP (Watt)"
    # the model wrote "deine aktuelle FTP (Watt) von 245".
    if "ftpWatts" in shown and "ftpWatts" in labels:
        labelled[labels["ftpWatts"]] = f"{shown['ftpWatts']} Watt"
    return labelled


def ridden_facts(rows: list, today: date) -> dict | None:
    """What the rides an athlete connected before the first plan say, or ``None``
    without any in the last weeks.

    Someone who connects intervals.icu in the onboarding has weeks of rides on
    record when the coach first speaks. The message said "there are no rides to
    measure yet" all the same, and asked how many hours a week they ride.
    ``hoursPerWeek`` only once the rides span enough to say (the same rule the
    first rides are read by, ``starting_hypothesis_check.weekly_hours``).
    """
    since = today - timedelta(days=starting_hypothesis_check.WINDOW_DAYS - 1)
    recent = [
        (str(row.activity_date), row.duration_seconds or 0)
        for row in rows
        if since.isoformat() <= str(row.activity_date)[:10] <= today.isoformat()
    ]
    if not recent:
        return None
    facts: dict = {
        "sessions": len(recent),
        "inTheLastDays": starting_hypothesis_check.WINDOW_DAYS,
        "longestMinutes": round(max(seconds for _, seconds in recent) / 60),
    }
    hours = starting_hypothesis_check.weekly_hours(recent, today)
    if hours is not None:
        facts["hoursPerWeek"] = round(hours * 2) / 2
    # A message that offered to start right away went to an athlete who had
    # trained that day already (ai-trainer-ops#438).
    done = sum(seconds for when, seconds in recent if when[:10] == today.isoformat())
    if done:
        facts["trainedTodayMinutes"] = round(done / 60)
    return facts


def build_facts(
    user: models.User, plan: list | None, today: date, ridden: dict | None = None
) -> dict:
    """What the message may say: the onboarding answers, the rides that came in
    with a connection (:func:`ridden_facts`) and the first week."""
    answers: dict = {"sports": list(user.sports or [])}
    if user.training_goal == "race" or user.race_date:
        answers["goal"] = "race"
        if user.race_date:
            answers["raceDate"] = user.race_date
        if user.race_description:
            answers["race"] = user.race_description
    elif user.training_goal == "health":
        answers["goal"] = "staying healthy"
    else:
        answers["goal"] = "general fitness"
    if user.training_days:
        answers["trainingDays"] = list(user.training_days)
    if user.weekly_hours:
        answers["weeklyHours"] = user.weekly_hours
    if user.fitness_level:
        answers["level"] = user.fitness_level
    if user.current_ftp:
        answers["ftpWatts"] = user.current_ftp
    days = first_days(plan, today)
    today_sessions = [d for d in days if d["date"] == today.isoformat()]
    first_day_is_rest = bool(today_sessions) and all(
        _is_rest(d) for d in today_sessions
    )
    # Which reason holds, so the model states it rather than picks one: Sam
    # signed up on a training day and was told it was not one (ai-trainer-ops#230).
    training_days = {str(d).lower()[:3] for d in user.training_days or []}
    off_day = (
        bool(training_days) and _WEEKDAY_KEYS[today.weekday()] not in training_days
    )
    return {
        "answers": answers,
        "today": today.isoformat(),
        # Its weekday as well: from the date alone, the model named the wrong
        # one for today in 1 of 4 German messages (ai-trainer-ops#230).
        "todayWeekday": schemas.WEEK_ORDER[today.weekday()].capitalize(),
        "firstWeek": days,
        **({"ridden": ridden} if ridden else {}),
        "first_day_is_rest": first_day_is_rest,
        "first_day_reason": (
            ("not_a_training_day" if off_day else "eases_in")
            if first_day_is_rest
            else None
        ),
        "examples": list(EXAMPLES),
    }


# The lead above the assumptions the app lists under the message (#230).
_ASSUMPTIONS_LEAD = {
    "German": "Zwei Annahmen über dich möchte ich prüfen",
    "English": "There are two assumptions about you I'd like to check",
}


def assumptions_block(lines: list[str], language: str | None) -> str:
    """The starting assumptions under the message, as the hypothesis cards show
    them, and the line on the questions (ai-trainer-ops#230).

    The model used to translate the English statements into its message on the
    fly, and garbled them ("Einvoraus-Ermüdung"). The app lists them itself:
    in English as stored, in German as the plan-text translation has them.
    Without lines it names them generically, as the fixed text always did.
    """
    key = "German" if language == "German" else "English"
    if not lines:
        return f"{_ASSUMPTIONS_LEAD[key]}. {prompts.QUESTIONS_LINE[key]}"
    return "\n".join(
        [
            f"{_ASSUMPTIONS_LEAD[key]}:",
            *[f"- {line}" for line in lines],
            "",
            prompts.QUESTIONS_LINE[key],
        ]
    )


# What becomes of the rides a connection is bringing in, under the message's three
# parts. The app's own words: whether the plan is provisional is a fact, and a
# promise the import keeps (``history_review``). ``promised_rebuild`` finds a promise
# by these words: messages already sent keep the old ones after an edit here.
_RIDES_COMING_IN = {
    "German": (
        "Deine Fahrten der letzten sechs Monate kamen noch herein, während ich den "
        "Plan geschrieben habe. Er ist deshalb vorläufig: Sobald alle da sind, baue "
        "ich ihn einmal neu auf und schreibe dir hier."
    ),
    "English": (
        "Your rides of the last six months were still coming in while I wrote the "
        "plan, so it is provisional: once they are all here, I'll rebuild it once and "
        "write to you here."
    ),
}
_RIDES_ARE_IN = {
    "German": "Deine Fahrten der letzten sechs Monate sind da, und der Plan berücksichtigt sie schon.",
    "English": "Your rides of the last six months are in, and the plan already takes them into account.",
}


async def _rides_line(
    db: AsyncSession, user_id: str, plan_row: models.TrainingPlan | None, language
) -> str:
    """What the message says about an intervals.icu import, or nothing without one.

    Still running, or finished after the plan had read the rides: provisional.
    One that was cut short promises nothing.
    """
    job = await import_jobs.latest(db, user_id, import_jobs.INTERVALS)
    if job is None or plan_row is None:
        return ""
    if job.status == "running":
        said = _RIDES_COMING_IN
    elif job.status == "done" and job.imported:
        read = await plan_inputs.read_every_ride(db, plan_row)
        said = _RIDES_ARE_IN if read else _RIDES_COMING_IN
    else:
        return ""
    return said.get(language or "English", said["English"])


def _utc(at: datetime) -> datetime:
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


async def promised_rebuild(db: AsyncSession, user_id: str) -> str | None:
    """The language in which the opening message promised a rebuild after the
    latest import, or None. The promise is about the import that was running when
    the message was written: one started later was promised nothing."""
    job = await import_jobs.latest(db, user_id, import_jobs.INTERVALS)
    told = await db.scalar(
        select(models.User.opening_message_at).where(models.User.id == user_id)
    )
    if job is None or told is None or _utc(job.started_at) > _utc(told):
        return None
    for language, said in _RIDES_COMING_IN.items():
        found = await db.scalar(
            select(models.ChatMessage.id)
            .where(
                models.ChatMessage.user_id == user_id,
                models.ChatMessage.role == "assistant",
                models.ChatMessage.content.contains(said, autoescape=True),
            )
            .limit(1)
        )
        if found is not None:
            return language
    return None


def fixed_message(facts: dict, language: str | None) -> str:
    """The message without a model: same three parts, in German or English. The
    assumptions are listed under it as under the model's (ai-trainer-ops#230)."""
    answers = facts.get("answers") or {}
    german = language == "German"
    days = answers.get("trainingDays") or []
    ridden = facts.get("ridden")
    trained_today = bool((ridden or {}).get("trainedTodayMinutes"))
    if german:
        built = ["deinen Antworten aus der Anmeldung"]
        if ridden:
            built.insert(0, "deinen Fahrten der letzten Wochen")
        if days:
            built.append("deinen Trainingstagen")
        if answers.get("goal") == "race":
            built.append("deinem Rennen")
        lines = [
            "Hallo! Dein erster Plan steht. Er beruht auf " + " und ".join(built) + ".",
            "",
            (
                "Aus deinen Aufzeichnungen sehe ich schon, was du zuletzt "
                "trainiert hast, und daran knüpft die erste Woche an."
                if ridden
                else "Ich kenne noch keine einzige Fahrt von dir, deshalb starten wir "
                "die erste Woche bewusst locker: Die ersten Einheiten messen erst "
                "einmal, wo du stehst."
            ),
        ]
        if facts.get("first_day_is_rest"):
            # The reason the facts give, as the model is told to (#230): "deshalb"
            # told an athlete on a day off that the plan was easing in.
            lines.append(
                (
                    "Heute ist keiner deiner Trainingstage, also ein Ruhetag. "
                    if facts.get("first_day_reason") == "not_a_training_day"
                    else "Der Plan beginnt heute mit einem Ruhetag. "
                    if ridden
                    else "Heute ist deshalb ein Ruhetag. "
                )
                + (
                    "Trainiert hast du heute ja schon."
                    if trained_today
                    else "Wenn du lieber gleich loslegen willst, sag es mir einfach."
                )
            )
        lines += [
            "",
            "Je mehr ich über dich weiß, desto besser wird der Plan. Schreib mir hier "
            "einfach, zum Beispiel:",
            *[f"- „{e}“" for e in _EXAMPLES_DE],
        ]
        return "\n".join(lines)
    built = ["your answers from sign-up"]
    if ridden:
        built.insert(0, "your rides of the last few weeks")
    if days:
        built.append("your training days")
    if answers.get("goal") == "race":
        built.append("your race")
    lines = [
        "Hi! Your first plan is ready. It is built from " + " and ".join(built) + ".",
        "",
        (
            "Your recordings already show me what you have been training, and "
            "the first week picks up from there."
            if ridden
            else "I have not seen a single ride of yours yet, so the first week starts "
            "deliberately easy: the first sessions measure where you are."
        ),
    ]
    if facts.get("first_day_is_rest"):
        lines.append(
            (
                "Today is not one of your training days, so it is a rest day. "
                if facts.get("first_day_reason") == "not_a_training_day"
                else "The plan starts with a rest day today. "
                if ridden
                else "That is why today is a rest day. "
            )
            + (
                "You have trained today already."
                if trained_today
                else "If you would rather start right away, just tell me."
            )
        )
    lines += [
        "",
        "The more I know about you, the better the plan gets. Just write to me here, "
        "for example:",
        *[f"- “{e}”" for e in EXAMPLES],
    ]
    return "\n".join(lines)


@dataclass(frozen=True)
class OpeningMessage:
    """What the coach says first, and the assumptions it asks about (#154)."""

    content: str
    hypotheses: list[starting_hypotheses.StartingHypothesis]
    language: str | None
    # The assumptions' German that the message shows, keyed by the English
    # statement, kept as the plan-text translations so that the hypothesis
    # cards read the same words (ai-trainer-ops#230).
    translations: dict[str, str] = field(default_factory=dict)


async def _shown_statements(
    db: AsyncSession,
    user: models.User,
    hypotheses: list[starting_hypotheses.StartingHypothesis],
    language: str | None,
) -> tuple[list[str], dict[str, str]] | None:
    """The statements as the athlete reads them, and the translations written
    for them; ``None`` when a German one could not be written.

    English as stored. German from the hand-written fixed texts, else from one
    call to the plan-text translation, the step every coach text passes before
    the athlete reads it (ai-trainer-ops#258). A model's on-the-fly German in
    the message is what this replaces, so a statement the translation leaves
    out is never shown in another way.
    """
    statements = [h.statement for h in hypotheses]
    code = plan_translations.LANGUAGE_CODES.get(language or "")
    if code is None:
        return statements, {}
    fixed = plan_translations.FIXED.get(code, {})
    missing = [text for text in statements if text not in fixed]
    written: dict[str, str] = {}
    if missing:
        try:
            async with track_llm_usage(db, user, source="step:opening-message"):
                written = await asyncio.wait_for(
                    ai_service.translate_plan_texts(
                        missing, language, provider=resolve_user_provider(user)
                    ),
                    timeout=TRANSLATION_TIMEOUT_SECONDS,
                )
        except Exception:
            logger.warning(
                "The starting assumptions could not be translated for %s",
                user.id,
                exc_info=True,
            )
            return None
    german = {**written, **{text: fixed[text] for text in statements if text in fixed}}
    if any(text not in german for text in statements):
        return None
    return [german[text] for text in statements], written


async def _model_message(
    db: AsyncSession, user: models.User, facts: dict, language: str
) -> tuple[str, list]:
    async with track_llm_usage(db, user, source="step:opening-message"):
        return await asyncio.wait_for(
            ai_service.write_opening_message(
                facts,
                language,
                _sport_word(user.sports),
                provider=resolve_user_provider(user),
            ),
            timeout=MODEL_TIMEOUT_SECONDS,
        )


async def compose_opening_message(
    db: AsyncSession,
    user: models.User,
    *,
    language: str | None,
    today: date,
) -> OpeningMessage:
    """The coach's first message and its starting assumptions. Writes nothing.

    Called before the request writes anything, so the model call (up to
    ``MODEL_TIMEOUT_SECONDS``) holds no lock on the account or the database.
    ``language`` is "German", "English" or None (English).
    """
    rides_line = ""
    try:
        # In a savepoint: a failed read would otherwise leave a Postgres
        # transaction aborted, and the onboarding write after it would fail.
        async with db.begin_nested():
            plan_row = await crud.get_training_plan(db, user.id)
            rides = await crud.get_ride_metrics_history(db, user.id, limit=120)
            rides_line = await _rides_line(db, user.id, plan_row, language)
        facts = build_facts(
            user,
            plan_row.plan if plan_row else None,
            today,
            ridden_facts(rides, today),
        )
    except Exception:
        # Without the plan the message still says the three things, minus
        # today's rest day; it is never worth failing onboarding over.
        logger.warning(
            "Opening message without the plan for %s", user.id, exc_info=True
        )
        facts = build_facts(user, None, today)
    content, raw = "", []
    try:
        content, raw = await _model_message(
            db,
            user,
            {
                **facts,
                "answers": labelled_answers(
                    shown_answers(facts.get("answers") or {}, language), language
                ),
            },
            language or "English",
        )
    except Exception:
        # A spent budget, a rate limit, a timeout or a broken reply: the fixed
        # text says the same three things.
        logger.warning(
            "Opening message fell back to the fixed text for %s", user.id, exc_info=True
        )
    # Hours a week the rides already answer are no assumption and no question.
    volume_known = "hoursPerWeek" in (facts.get("ridden") or {})
    hypotheses = starting_hypotheses.parse(
        raw, without=("weekly_volume",) if volume_known else ()
    )
    if not content or len(content) > MAX_MESSAGE_CHARS:
        content = fixed_message(facts, language)
    if len(hypotheses) < starting_hypotheses.MAX_STARTING:
        # Two assumptions are listed under every message; with fewer usable ones,
        # or none, the fixed assumptions go out. The message stays the model's:
        # it names no assumption, since the app lists them under it. Replacing
        # it too cost about half the German athletes their first message, over
        # an answer label longer than 40 characters (real model, 2026-10-27).
        hypotheses = starting_hypotheses.fallback(
            facts.get("answers") or {}, language, volume_known=volume_known
        )
    else:
        hypotheses = starting_hypothesis_check.with_fixed_volume(
            hypotheses, facts.get("answers") or {}, language
        )
    shown = await _shown_statements(db, user, hypotheses, language)
    if shown is None:
        # Their German could not be written: the fixed assumptions, whose German
        # is written by hand, rather than English lines or a garbled guess.
        hypotheses = starting_hypotheses.fallback(
            facts.get("answers") or {}, language, volume_known=volume_known
        )
        shown = await _shown_statements(db, user, hypotheses, language) or ([], {})
    lines, translations = shown
    if rides_line:
        content = f"{content}\n\n{rides_line}"
    # An athlete of 60 or more, or one who wants to stay healthy, is asked once
    # about their health before the first session (ai-trainer-ops#182).
    if age_health.health_check_due(user.training_goal, user.birth_year, today):
        content = f"{content}\n\n{age_health.health_check(language)}"
    content = f"{content}\n\n{assumptions_block(lines, language)}"
    return OpeningMessage(content, hypotheses, language, translations)


async def post_opening_message(
    db: AsyncSession, user: models.User, opening: OpeningMessage
) -> models.ChatMessage | None:
    """Claim the account's one opening message and write it. Never raises.

    The claim is a conditional update, so two onboarding writes racing each
    other post one message between them. Claim and message share a savepoint:
    if the write fails, neither is kept, and onboarding still finishes.
    """
    # Read now: a rolled-back savepoint expires the row, and reading an
    # expired attribute here would need IO the except branch cannot do.
    user_id = user.id
    try:
        async with db.begin_nested():
            claimed = await db.execute(
                update(models.User)
                .where(
                    models.User.id == user_id, models.User.opening_message_at.is_(None)
                )
                .values(opening_message_at=datetime.now(timezone.utc))
            )
            if claimed.rowcount != 1:
                return None
            now = datetime.now(timezone.utc)
            message = await crud.create_chat_message(
                db,
                user_id,
                role="assistant",
                content=opening.content,
                timestamp=now.isoformat(),
            )
    except Exception:
        logger.warning(
            "Could not write the opening message for %s", user_id, exc_info=True
        )
        return None
    # Its own savepoint: the message stands even when the assumptions cannot be
    # stored (ai-trainer-ops#154).
    try:
        async with db.begin_nested():
            await starting_hypotheses.store(
                db, user_id, opening.hypotheses, language=opening.language, now=now
            )
    except Exception:
        logger.warning(
            "Could not store the starting hypotheses for %s", user_id, exc_info=True
        )
    # The German the message shows, kept where the hypothesis cards read theirs,
    # so both say the same words and the page asks for no second translation
    # (ai-trainer-ops#230). Best-effort, in its own savepoint.
    code = plan_translations.LANGUAGE_CODES.get(opening.language or "")
    if code is not None and opening.translations:
        try:
            async with db.begin_nested():
                await crud.save_plan_text_translations(
                    db,
                    user_id,
                    code,
                    {
                        plan_translations.source_hash(text): german
                        for text, german in opening.translations.items()
                    },
                )
        except Exception:
            logger.warning(
                "Could not keep the assumptions' German for %s", user_id, exc_info=True
            )
    return message
