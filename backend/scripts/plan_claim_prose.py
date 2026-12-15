"""A reply that says the plan changed, read from its prose: the scenario judge.

The chat coach held its replies to this until ai-trainer-ops#266. Production
counters over 45 days of first drafts showed it never found a claim the reply's
own ``claims.planChanged`` field did not, so the coach now checks the field
against the change the reply carries. The coach scenarios still judge the
prose with it: a judge that read the model's own field would trust the reply
it is meant to check (ai-trainer-ops#343, scenario "out-of-sync-told").
"""

from __future__ import annotations

import re

from services.ai_service import _OFFER

# A reply that says the plan changed while it carries no change: the chat of
# 2026-06-24 ("Saturday is now a complete rest day", and nothing moved) and "Das
# machen wir" in the scenarios (ai-trainer-ops#103 Q33). The forms that report
# a change as made, and the ones that announce it for this reply with the coach
# as subject (``_ANNOUNCED_CHANGE``). "Lass uns … tauschen" is a proposal and
# stays out: in the owner's chat export it matched replies that changed
# nothing and promised nothing.
# "Made", "set" and a bare "gemacht" report progress as often as a change: "Wir
# haben heute einen großen Schritt gemacht". In the owner's chat export no claim
# needed them.
_CHANGED_DE = (
    r"(?:geändert|angepasst|verschoben|getauscht|gestrichen|eingetragen|umgestellt|"
    r"ersetzt|gekürzt|verkürzt|reduziert|umgeplant|aktualisiert|freigehalten|"
    r"herausgenommen|rausgenommen|gelöscht|hinzugefügt|eingeplant|umgewandelt|"
    r"markiert|verlegt|korrigiert|berichtigt|behoben|richtiggestellt|"
    r"(?:zu[mr]|zu\s+ein(?:em|er))\s+\w+\s+gemacht|frei\s*gemacht)"
)
_CHANGED_EN = (
    r"(?:changed|moved|swapped|updated|adjusted|replaced|removed|added|turned|"
    r"marked|scheduled|rescheduled|cleared|shortened|cut|converted|switched|"
    r"dropped|reduced|trimmed|shifted|pushed|lowered|capped|corrected|fixed)"
)
# A participle followed by another auxiliary belongs to someone else's clause:
# "dass du die Einheit verschoben hast".
_OWN_PARTICIPLE = r"\b(?!\s+(?:hast|hat|habt|hattest|hatte|hatten|wurde|wurden|worden))"
_CLAIMED_CHANGE = re.compile(
    rf"\b(?:ich|wir)\s+(?:habe|haben|hab)\b(?P<gap>[^.!?\n]{{0,80}}?)\b{_CHANGED_DE}{_OWN_PARTICIPLE}"
    rf"|\b(?:habe|haben|hab)\s+(?:ich|wir)\b(?P<gap2>[^.!?\n]{{0,80}}?)\b{_CHANGED_DE}{_OWN_PARTICIPLE}"
    r"|\b(?:i|we)(?:['’]ve|\s+have)\s+(?:now\s+|just\s+|also\s+|already\s+|gone\s+ahead\s+and\s+)?"
    rf"{_CHANGED_EN}\b"
    r"|\b(?:ist|sind|steht|stehen)\s+(?:jetzt|nun|ab\s+sofort)\b[^.!?\n]{0,50}?"
    r"\b(?:ruhetag|frei|eingetragen|verschoben|gestrichen|im\s+plan)\b"
    r"|\b(?:is|are)\s+now\b[^.!?\n]{0,40}?"
    r"\b(?:rest\s+day|off|in\s+(?:the|your)\s+plan|scheduled|moved|swapped|set)\b"
    r"|(?:^|[,;:—–-]\s*)(?:das|so)\s+machen\s+wir\b(?!\s+am\s+besten)"
    r"|^machen\s+wir\b|\bmachen\s+wir\s+(?:es\s+)?so\b|^erledigt\b|^done\b",
    re.IGNORECASE,
)
# A change the coach announces for this reply, with itself as the subject: "Ich
# trage dir Freitag als Ruhetag ein", "… und mache dir den nächsten Freitag zum
# Ruhetag" (scenario run 1594, with no change), "I'll move your intervals".
# Without the subject "Mache heute …" is advice to the athlete. Verbs that also
# say something else ("Ich stelle fest", "Ich mache mir Sorgen") count only with
# a change after them. In the owner's chat export this matched 1 of 270 replies
# without a plan change, and that one announced a ride-log entry.
# Each verb with the particle it needs to be a change, if any: "Ich mache mir
# Sorgen" and "Wir halten am Plan fest" are none.
_TO_REST = r"zu[mr]|zu\s+ein(?:em|er)|frei"
_ANNOUNCE_SINGULAR = (
    ("mache", _TO_REST),
    ("trage", "ein"),
    ("verschiebe", ""),
    ("streiche", ""),
    ("tausche", ""),
    ("ersetze", ""),
    ("kürze", ""),
    ("ändere", ""),
    ("wandle", "um"),
    ("halte", "frei"),
)
_ANNOUNCE_PLURAL = (
    ("machen", _TO_REST),
    ("tragen", "ein"),
    ("verschieben", ""),
    ("streichen", ""),
    ("tauschen", ""),
    ("ersetzen", ""),
    ("kürzen", ""),
    ("ändern", ""),
    ("halten", "frei"),
)


def _announcements(verbs, subject: str, coordinated: bool = False) -> list[str]:
    """ "ich trage … ein", "trage ich … ein", and "ich …, und trage … ein"."""
    forms = []
    for verb, particle in verbs:
        tail = rf"[^.!?\n]{{0,40}}?\b(?:{particle})\b" if particle else ""
        forms += [rf"\b{subject}\s+{verb}\b{tail}", rf"\b{verb}\s+{subject}\b{tail}"]
        if coordinated:
            forms.append(rf"\b{subject}\b[^.!?\n]{{0,60}}?\bund\s+{verb}\b{tail}")
    return forms


_ANNOUNCED_CHANGE = re.compile(
    "|".join(
        [
            *_announcements(_ANNOUNCE_SINGULAR, "ich", coordinated=True),
            *_announcements(_ANNOUNCE_PLURAL, "wir"),
            r"\b(?:i['’]ll|i\s+will|we['’]ll|we\s+will|i['’]m\s+going\s+to|i\s+am\s+going\s+to)\s+"
            r"(?:now\s+|just\s+|also\s+)?(?:make|move|swap|switch|shift|replace|cut|shorten|drop|"
            r"turn|mark|change|update|adjust|clear|reschedule|convert|push|lower)\b"
            r"(?!\s+(?:sure|you)\b)",
        ]
    ),
    re.IGNORECASE,
)
# Between the auxiliary and the participle: a negation ("Ich habe nichts
# geändert") or the start of a clause of its own ("Ich habe gesehen, dass …").
_GAP_BREAK = re.compile(
    r"\b(?:nicht|nichts|kein\w*|nie|dass|ob|weil|wenn|falls)\b", re.IGNORECASE
)
# The sentence has to name a day, the plan or a session. "I've updated my
# picture of your recovery" and "We've made good progress this week" change
# nothing the athlete would look for, so the week and "training" do not count.
_PLAN_WORDS = re.compile(
    r"\b(?:heute|morgen|übermorgen|montag|dienstag|mittwoch|donnerstag|freitag|"
    r"samstag|sonntag|today|tomorrow|monday|tuesday|wednesday|thursday|friday|"
    r"saturday|sunday|\w*plan|plan\w*|ruhetag\w*|einheit\w*|ausfahrt\w*|"
    r"intervall\w*|session\w*|rest\s+day|day\s+off|rides?|workout\w*|interval\w*)\b",
    re.IGNORECASE,
)


def claimed_change(text: str) -> str | None:
    """The first sentence of ``text`` that says the plan was or is being changed,
    or ``None``.

    A question is an offer, and a negated change ("Ich habe nichts geändert")
    is none. A sentence naming the FTP is skipped: the chat route sets a stated
    FTP before the coach answers (ai-trainer-ops#70), so "I've updated your FTP"
    can be true without any plan change.
    """
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text or ""):
        sentence = sentence.strip(" \t*-•\"'„“»«")
        if not sentence or sentence.endswith("?") or "ftp" in sentence.casefold():
            continue
        if not _PLAN_WORDS.search(sentence):
            continue
        for match in _CLAIMED_CHANGE.finditer(sentence):
            if not _GAP_BREAK.search(match.group("gap") or match.group("gap2") or ""):
                return sentence[:160]
        if _ANNOUNCED_CHANGE.search(sentence) and not _OFFER.search(sentence):
            return sentence[:160]
    return None
