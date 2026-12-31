"""The response schema the coach's Gemini call is constrained by (#558).

``response_mime_type: application/json`` is a request, not a guarantee: in
production the coach answered three questions in a row in plain German prose,
which nothing downstream could parse. A ``response_schema`` is the difference —
the API constrains generation to the shape instead of being asked nicely for
it, on any model. That matters more than the model choice: the same failure
predates the switch to Flash-Lite (#511), it was already guarded against in the
inquiry path while the coach still ran on Flash.

Two properties of this file are load-bearing.

**Nothing the plan pipeline can persist may be missing from it.** A field the
coach is allowed to write today but that this schema omits would stop reaching
the plan tomorrow, silently — the drift-bug class of #422 and #424, where the
coach promises a change in prose that never lands in the stored day. The
``planUpdates`` item therefore covers every field of
``schemas.PlanDayUpdateSchema``, the canonical shape the persist gate accepts,
and a test walks that model to prove it stays covered as it grows.

**The order is the reasoning order, and the prompt's.** Gemini emits
properties in ``propertyOrdering`` order, so ``thinking`` comes first: the
prompt asks the model to reason before it answers, and a schema that emitted
``response`` first would quietly delete the chain of thought — a quality
regression that no test of the JSON shape would ever catch. The model also
writes the fields in the order the prompt names them, and it cannot go back to
one this order puts before the last it wrote. So a field the prompt names
earlier than this order makes the model skip the fields in between. With the
required ``claims`` ordered last but named before ``planUpdates``, 11 of 16
coach scenarios that change the plan came back without a plan update; ordered
as the prompt names them, none did (against the real model,
ai-trainer-ops#266). A test holds the chat prompt's field list to this order.

Only ``thinking``, ``response`` and ``claims`` are required. Everything else
is a change the coach may or may not want to make, and a schema that demanded
them would push the model into inventing plan edits nobody asked for. The
claims are no edit: they say what the response tells the athlete happened, true
or false, so that a claim the reply's fields do not carry is a check on the
fields instead of on the prose (ai-trainer-ops#266).
"""

from __future__ import annotations

from domain import race_facts

# {low, high} — the shape ``schemas.plan_day._coerce_target_range`` normalises to. It
# accepts a bare scalar too, but a schema has to pick one spelling, and the
# range is the one the plan stores.
_RANGE = {
    "type": "OBJECT",
    "properties": {"low": {"type": "INTEGER"}, "high": {"type": "INTEGER"}},
    "required": ["low", "high"],
    "propertyOrdering": ["low", "high"],
}

# One interval rep. The prompt materialises every rep as its own object rather
# than a count, so that 4x2min is four entries; keep both in step. The target is
# watts on a ride at a known FTP, else a heart rate or a pace, as the chat's
# intervals rule says and ``schemas.PlanInterval`` stores (ai-trainer-ops#117).
# A required power made the model invent watts for an athlete without an FTP,
# which the pipeline then dropped, leaving reps without a target (#260).
_INTERVAL = {
    "type": "OBJECT",
    "properties": {
        "duration": {"type": "INTEGER", "description": "seconds"},
        "power": {"type": "INTEGER", "description": "watts, for a ride at a known FTP"},
        "heartRate": {"type": "INTEGER", "description": "bpm"},
        "pace": {"type": "STRING", "description": "m:ss/km"},
        "rest": {"type": "INTEGER", "description": "seconds"},
    },
    "required": ["duration", "rest"],
    "propertyOrdering": ["duration", "power", "heartRate", "pace", "rest"],
}

# One prescribed lift on a gym session (#714). ``rir`` is the autoregulation
# unit and the one the persist gate keeps when both are given, because the plan
# cannot know what a given weight will feel like on the day — which is the whole
# reason to prescribe in reps-in-reserve rather than in kilos.
_STRENGTH_EXERCISE = {
    "type": "OBJECT",
    "properties": {
        "exercise": {"type": "STRING", "description": "e.g. back squat"},
        "sets": {"type": "INTEGER"},
        "reps": {"type": "INTEGER"},
        "rir": {
            "type": "INTEGER",
            "description": "reps in reserve, 0-10; preferred over percentE1rm",
        },
        "percentE1rm": {
            "type": "NUMBER",
            "description": "percent of estimated 1RM; omit when rir is given",
        },
    },
    "required": ["exercise", "sets", "reps"],
    "propertyOrdering": ["exercise", "sets", "reps", "rir", "percentE1rm"],
}

# Mirrors schemas.PlanDayUpdateSchema field for field; see the module docstring.
_PLAN_UPDATE = {
    "type": "OBJECT",
    "properties": {
        "date": {"type": "STRING", "description": "ISO date of an existing plan day"},
        # Two-a-days: which session on that date this update targets (#496).
        "slot": {"type": "INTEGER"},
        # Which sport the session is (#710). Enumerated rather than free text:
        # the persist gate maps anything it does not recognise back to cycling,
        # so an invented sport would silently become a bike session.
        "sport": {
            "type": "STRING",
            "enum": ["cycling", "running", "strength", "walking"],
            "description": "Omit to leave the session's sport unchanged",
        },
        "timeOfDay": {"type": "STRING"},
        "workoutType": {"type": "STRING"},
        "title": {"type": "STRING"},
        "description": {"type": "STRING"},
        "durationMinutes": {"type": "INTEGER"},
        # A planned window; when both are set durationMinutes is the midpoint (#368).
        "durationMinMinutes": {"type": "INTEGER"},
        "durationMaxMinutes": {"type": "INTEGER"},
        "targetPower": _RANGE,
        "targetHeartRate": _RANGE,
        "intervals": {"type": "ARRAY", "items": _INTERVAL},
        "strengthExercises": {"type": "ARRAY", "items": _STRENGTH_EXERCISE},
        "workoutPurpose": {"type": "STRING"},
        "keyFocusPoints": {"type": "ARRAY", "items": {"type": "STRING"}},
        "completed": {"type": "BOOLEAN"},
        # Shown under the reply, never in it (ai-trainer-ops#266): the reply stays
        # the coach's own words, and the athlete still sees every changed day.
        "summary": {
            "type": "STRING",
            "description": "one short sentence, in the language of the response, "
            "on what changes that day; the app shows it under the reply",
        },
    },
    "required": ["date", "summary"],
    "propertyOrdering": [
        "date",
        "slot",
        "sport",
        "timeOfDay",
        "workoutType",
        "title",
        "description",
        "durationMinutes",
        "durationMinMinutes",
        "durationMaxMinutes",
        "targetPower",
        "targetHeartRate",
        "intervals",
        "strengthExercises",
        "workoutPurpose",
        "keyFocusPoints",
        "completed",
        "summary",
    ],
}

# snake_case on purpose: these two keys are read straight off the parsed reply
# by ai_service, not through a CamelModel, and the prompt spells them this way.
_RIDE_NOTE_UPDATE = {
    "type": "OBJECT",
    "properties": {
        "activity_date": {"type": "STRING", "description": "YYYY-MM-DD"},
        "note": {"type": "STRING", "description": "1-2 sentence summary"},
    },
    "required": ["activity_date", "note"],
    "propertyOrdering": ["activity_date", "note"],
}

_RIDE_LABEL_UPDATE = {
    "type": "OBJECT",
    "properties": {
        "activity_date": {"type": "STRING", "description": "YYYY-MM-DD"},
        "label": {
            "type": "STRING",
            "description": "one of the labels named in the prompt",
        },
    },
    "required": ["activity_date", "label"],
    "propertyOrdering": ["activity_date", "label"],
}

# What the response tells the athlete happened (ai-trainer-ops#266). After the
# answer and before every change field, where the prompt names them: the model
# states them about the reply it has written, before the fields a claim is
# checked against. Ordered last, they made the model skip planUpdates (module
# docstring). A claim the reply's fields do not carry is a deterministic check,
# where the prose checks guess from the wording; both are counted until the
# counts show which regexes the claims cover.
_CLAIMS = {
    "type": "OBJECT",
    "properties": {
        "planChanged": {
            "type": "BOOLEAN",
            "description": "the response says the training plan was changed in this reply",
        },
        "ftpChanged": {
            "type": "BOOLEAN",
            "description": "the response says the athlete's FTP was set or changed",
        },
    },
    "required": ["planChanged", "ftpChanged"],
    "propertyOrdering": ["planChanged", "ftpChanged"],
}

# The arrangement a plan change is part of, when it spans more days than it
# edits (#667). A pin protects the day the coach wrote; this protects the days
# that day was written *for*.
_PLAN_COMMITMENT = {
    "type": "OBJECT",
    "properties": {
        "startDate": {"type": "STRING", "description": "YYYY-MM-DD, inclusive"},
        "endDate": {"type": "STRING", "description": "YYYY-MM-DD, inclusive"},
        "text": {
            "type": "STRING",
            "description": "the arrangement in one sentence, as the athlete would recognise it",
        },
    },
    "required": ["startDate", "endDate", "text"],
    "propertyOrdering": ["startDate", "endDate", "text"],
}

# An illness the athlete reports as their own now, read by the model beside
# the regex over the message (ai-trainer-ops#391, C7): the regex missed a sore
# throat with a runny nose, a stuffy nose and a cold that did not get better,
# and the model heard each. Either source makes the state; both are counted.
# Only the kind and the dates: no symptom, no words of the athlete's (Art. 9
# GDPR). After the span, before the updates the illness hold applies to.
_REPORTED_STATE = {
    "type": "OBJECT",
    "properties": {
        "kind": {
            "type": "STRING",
            "enum": ["none", "ill", "fever", "pain"],
            "description": "fever: fever or symptoms below the neck; ill: a cold "
            "or its first signs; pain: pain or tightness in one body part "
            "(a knee, the back, a calf), not tiredness; none: none of these, "
            "the athlete's own now, in this message",
        },
        "since": {"type": "STRING", "description": "YYYY-MM-DD, when said"},
        "until": {"type": "STRING", "description": "YYYY-MM-DD, when said"},
    },
    "required": ["kind"],
    "propertyOrdering": ["kind", "since", "until"],
}

# A race the athlete names (ai-trainer-ops#432): the words for one are endless
# ("die Sonnenrunde", "die 24 Stunden von …"), so the reply says it beside its prose.
_REPORTED_RACE = {
    "type": "OBJECT",
    "properties": {
        "date": {
            "type": "STRING",
            "description": "YYYY-MM-DD; empty when the day is not certain",
        },
        "name": {"type": "STRING"},
        "distanceKm": {"type": "NUMBER"},
        "climbM": {"type": "NUMBER"},
        "hours": {"type": "NUMBER"},
        "fixedTime": {
            "type": "BOOLEAN",
            "description": "true when the race goes over a fixed time",
        },
        "discipline": {"type": "STRING", "enum": list(race_facts.DISCIPLINES)},
    },
    "propertyOrdering": [
        "date",
        "name",
        "distanceKm",
        "climbM",
        "hours",
        "fixedTime",
        "discipline",
    ],
}

COACH_REPLY_SCHEMA: dict = {
    "type": "OBJECT",
    "properties": {
        "thinking": {
            "type": "STRING",
            "description": "internal reasoning, never shown",
        },
        "response": {"type": "STRING", "description": "the answer to the athlete"},
        "physiologyRationale": {"type": "STRING"},
        "contextRationale": {"type": "STRING"},
        # What the advice buys the athlete in terms of what THEY train for
        # (#565). Distinct from the two above: those say where a claim came
        # from, this says what it is for.
        "objectiveRationale": {"type": "STRING"},
        "sources": {"type": "ARRAY", "items": {"type": "STRING"}},
        "ride_note_update": _RIDE_NOTE_UPDATE,
        "ride_label_update": _RIDE_LABEL_UPDATE,
        "planUpdates": {"type": "ARRAY", "items": _PLAN_UPDATE},
        "planCommitment": _PLAN_COMMITMENT,
        "claims": _CLAIMS,
        # How long a reported situation affects the plan, stated before the
        # updates it is checked against (ai-trainer-ops#344).
        "affectedUntil": {
            "type": "STRING",
            "description": "YYYY-MM-DD, or empty when nothing reported lasts",
        },
        "reportedState": _REPORTED_STATE,
        "reportedRace": _REPORTED_RACE,
        # Entered or only offered (ai-trainer-ops#391 C8): the code saves the
        # updates or puts them under the reply with a button, and takes a
        # question asking leave for an entered change out of the reply.
        "changeMode": {
            "type": "STRING",
            "enum": ["applied", "proposed"],
            "description": "with planUpdates: applied = saved with this reply; "
            "proposed = only offered, saved when the athlete taps the button",
        },
    },
    "required": ["thinking", "response", "claims"],
    "propertyOrdering": [
        "thinking",
        "response",
        "physiologyRationale",
        "contextRationale",
        "objectiveRationale",
        "sources",
        "ride_note_update",
        "claims",
        "affectedUntil",
        "reportedState",
        "reportedRace",
        "changeMode",
        "planUpdates",
        "ride_label_update",
        "planCommitment",
    ],
}
