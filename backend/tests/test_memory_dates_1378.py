"""The memory writer dates what it notes (#1378).

Without today's date the writer filed an FTP as a "recent estimate", and the
note still read as recent half a year later.
"""

from datetime import date, datetime, timezone

from services import dates
from services.dates import app_today
from services.prompts import update_memory_system, update_memory_user


def test_the_writer_is_told_today():
    msg = update_memory_user("", "My FTP is 300 W", "Noted.", today=date(2026, 12, 12))
    assert msg.startswith("Today is 2026-12-12.")


def test_the_writer_defaults_to_the_real_today():
    msg = update_memory_user("", "My FTP is 300 W", "Noted.")
    assert f"Today is {app_today().isoformat()}." in msg


def test_the_writers_today_is_the_athletes_day_not_the_servers(monkeypatch):
    """At 23:30 UTC it is already the next day in Berlin: the note is dated
    with the athlete's day, as the plan is, not with the server's."""

    class LateEvening(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 31, 23, 30, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(dates, "datetime", LateEvening)
    monkeypatch.setattr(dates.settings, "app_timezone", "Europe/Berlin")

    msg = update_memory_user("", "My FTP is 300 W", "Noted.")

    assert msg.startswith("Today is 2027-01-01.")


def test_the_writer_dates_lines_and_never_writes_recent():
    system = update_memory_system()
    assert "(as of YYYY-MM)" in system
    assert "never 'recent'; kept lines keep theirs." in system
    assert "5 latest FTP estimates, each dated" in system
