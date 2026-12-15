"""The scenario judge of a claimed plan change (ai-trainer-ops#103 Q33, #343).

The chat coach no longer reads its replies with this (ai-trainer-ops#266): it
checks the reply's ``claims.planChanged`` against the change the reply carries.
The coach scenarios still judge the prose with it.
"""

from __future__ import annotations

import pytest

from scripts.plan_claim_prose import claimed_change


@pytest.mark.parametrize(
    "text",
    [
        "Ich habe den Freitag im Plan auf einen Ruhetag geändert.",
        "Das machen wir — nächsten Freitag halten wir komplett frei.",
        "Alles klar, das machen wir am Freitag.",
        "I’ve moved your intervals to Thursday.",
        "Saturday is now a complete rest day for you.",
        "Ich habe den Freitag zum Ruhetag gemacht.",
        "Done, Friday is free.",
        "Erledigt: Freitag ist frei.",
        # Announced for this reply, with the coach as subject. Run 1594 said the
        # first and changed nothing.
        "Ich habe deinen Wunsch verstanden und mache dir den nächsten Freitag gerne zum Ruhetag.",
        "Nächsten Freitag halten wir komplett frei für die Erholung.",
        "Den Freitag trage ich dir als Ruhetag ein.",
        "I'll move your intervals to Thursday.",
        "Ich habe es notiert und trage dir den Freitag als Ruhetag ein.",
        "Wir verschieben die Intervalle auf Donnerstag.",
        "I'm going to move your long ride to Sunday.",
        "We'll swap Tuesday and Thursday.",
        # A change reported as made stays a claim beside a "wenn".
        "Ich habe den Freitag als Ruhetag eingetragen, wenn du magst auch den Samstag.",
    ],
)
def test_a_change_reported_as_made_is_a_claim(text):
    assert claimed_change(text) == text


@pytest.mark.parametrize(
    "text",
    [
        "Soll ich den Freitag zum Ruhetag machen?",
        "Ich habe den Plan für Freitag nicht geändert.",
        "Ich habe gesehen, dass du die Einheit am Freitag verschoben hast.",
        # The chat route sets a stated FTP itself (ai-trainer-ops#70).
        "I've updated your FTP to 285 W, so tomorrow's intervals use it.",
        "Ich habe meine Einschätzung deiner Erholung angepasst.",
        "Das machen wir am besten so: zehn Minuten einrollen, dann die Intervalle.",
        # A proposal is not matched: in the owner's chat export "lass uns" caught
        # replies that changed nothing and promised nothing.
        "Lass uns den Freitag zum Ruhetag machen.",
        # An offer, advice to the athlete, and verbs that say something else.
        "Wenn du magst, verschiebe ich die Intervalle auf Donnerstag.",
        "Mache heute nur eine lockere Runde.",
        "Ich mache mir Sorgen um deine Erholung heute.",
        "Wir halten am Plan für Freitag fest.",
        "I'll update you tomorrow after the ride.",
        # A negated announcement reassures (raised in review).
        "Ich ändere den Plan für Freitag nicht.",
        "Wir ändern nichts am Plan für Freitag.",
        "I won't move your intervals on Thursday.",
        # Progress and notes, not a plan change (review of #913).
        "Wir haben diese Woche gute Fortschritte gemacht.",
        "Wir haben heute einen großen Schritt gemacht.",
        "We've made good progress this week.",
        "I've added that to my notes on your training.",
        # Every form needs a day, the plan or a session in its own sentence.
        "Done.",
        "Erledigt.",
    ],
)
def test_an_offer_a_negation_or_someone_elses_change_is_no_claim(text):
    assert claimed_change(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "Ich habe das korrigiert: Heute am Sonntag steht jetzt verbindlich das "
        "45-minütige Krafttraining im Plan.",
        "Ich habe den Dienstag im Plan berichtigt.",
        "I've corrected Tuesday in your plan.",
        "I've fixed the plan for Sunday.",
    ],
)
def test_a_correction_is_a_claimed_change(text):
    assert claimed_change(text) == text[:160]


def test_a_correction_denied_is_none():
    assert claimed_change("Ich habe am Plan nichts korrigiert.") is None
