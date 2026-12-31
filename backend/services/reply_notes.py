"""What the app itself says under a coach reply (ai-trainer-ops#262).

The router and the chat service wrote these notes into the reply's own text, in
two styles ("(Hinweis: …)" and "Hinweis: …") and with two language detections.
The reply was stored with them and replayed to the model as the coach's own
earlier words, and the language check read them as part of the reply. A note is
data now: ``{"kind", "text"}`` beside the reply, stored in
``ChatMessage.notes_json``, shown under the reply, and never part of the history
the model reads.
"""

from __future__ import annotations

from typing import TypedDict


class ReplyNote(TypedDict):
    kind: str
    text: str


# From the checks on the coach's own reply (``ai_service._reply_findings``).
UNTRACED_NUMBERS = "untraced_numbers"
PLAN_CHANGE_PRIORS = "plan_change_priors"
STANDING_PRIORS = "standing_priors"
# A change left a recovery week above its target hours (ai-trainer-ops#419).
RECOVERY_WEEK = "recovery_week"
UNCARRIED_CLAIM = "uncarried_claim"
FTP_CLAIM = "ftp_claim"
FTP_STATED = "ftp_stated"
LANGUAGE = "language"
PROMISE = "promise"
# A recovery value (HRV, sleep) the app does not have (ai-trainer-ops#424).
RECOVERY_VALUE = "recovery_value"
# From what the router did around the reply.
UNRESOLVED_DATES = "unresolved_dates"
CONSTRAINT_OVERRIDE = "constraint_override"
SESSION_CAP = "session_cap"
RULED_OUT_DAYS = "ruled_out_days"
ILLNESS_RETURN = "illness_return"
# A fever rests the coming days: until when, and what the plan holds after
# (ai-trainer-ops#446).
FEVER_PLAN = "fever_plan"
CONSTRAINT_LIFT = "constraint_lift"
# The reply says a day was made available, and the app lifted nothing (ai-trainer-ops#143).
AVAILABILITY_CLAIM = "availability_claim"
LOCATION = "location"
# From what the athlete said about their health (ai-trainer-ops#338): a warning
# sign to stop and see a doctor, and a doctor's word on heart-rate medication.
# The health notes below show in a box of their own under the reply; the
# frontend lists their kinds and order in ``frontend/src/utils/healthNotes.ts``
# (ai-trainer-ops#391 U4): a new health kind goes there too.
RED_FLAG = "red_flag"
# The emergency line that opens the warning-sign box: call 112 (ai-trainer-ops#391 U4).
RED_FLAG_EMERGENCY = "red_flag_emergency"
MEDICATION_DOCTOR = "medication_doctor"
# A known condition (high blood pressure, heart, diabetes): see a doctor before
# hard training, said once (ai-trainer-ops#338).
CONDITION_DOCTOR = "condition_doctor"
# Tiredness that lasts weeks or comes with lower performance: a blood check
# first, said once (ai-trainer-ops#338 training A7).
FATIGUE_DOCTOR = "fatigue_doctor"
# Pain that lasts about two weeks: a physio, a bike fit, lighter gearing; said
# once (ai-trainer-ops#338 training A6).
INJURY_PHYSIO = "injury_physio"
# The doctor's all-clear gave back the sessions a warning sign held
# (ai-trainer-ops#338).
CLEARANCE_RETURN = "clearance_return"
# Glandular fever: hard training waits about a month, and a doctor's OK first
# (ai-trainer-ops#387).
MONO_DOCTOR = "mono_doctor"
# A fever just over: the warning signs to stop and see a doctor for on the way
# back (ai-trainer-ops#387).
FEVER_RETURN_SIGNS = "fever_return_signs"
# The coach is no doctor: one short line per health topic, the owner's rule of
# 2026-12-20 (ai-trainer-ops#387). One kind per topic, so a warning sign after an
# illness still hears it.
NOT_A_DOCTOR_ILLNESS = "not_a_doctor_illness"
NOT_A_DOCTOR_WARNING = "not_a_doctor_warning"
NOT_A_DOCTOR_INJURY = "not_a_doctor_injury"
NOT_A_DOCTOR_KINDS = frozenset(
    {NOT_A_DOCTOR_ILLNESS, NOT_A_DOCTOR_WARNING, NOT_A_DOCTOR_INJURY}
)
# An absence said with no dates to block: which days? (ai-trainer-ops#143)
ABSENCE_DATES = "absence_dates"
# Age brought up without one, and none in the profile (ai-trainer-ops#182).
AGE_UNKNOWN = "age_unknown"

# A race without a day the app can use: which day, or which race?
# (ai-trainer-ops#432, the owner's rule: ask, never guess.)
RACE_DATE = "race_date"
RACE_WHICH = "race_which"
# The reply calls a race entered that the app has not stored (ai-trainer-ops#432).
RACE_CLAIM = "race_claim"


def note(kind: str, text: str) -> ReplyNote:
    return {"kind": kind, "text": text}
