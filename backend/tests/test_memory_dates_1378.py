"""The memory writer dates what it notes (#1378).

Without today's date the writer filed an FTP as a "recent estimate", and the
note still read as recent half a year later.
"""

from datetime import date

from services.prompts import update_memory_system, update_memory_user


def test_the_writer_is_told_today():
    msg = update_memory_user("", "My FTP is 300 W", "Noted.", today=date(2026, 12, 12))
    assert msg.startswith("Today is 2026-12-12.")


def test_the_writer_defaults_to_the_real_today():
    msg = update_memory_user("", "My FTP is 300 W", "Noted.")
    assert f"Today is {date.today().isoformat()}." in msg


def test_the_writer_dates_lines_and_never_writes_recent():
    system = update_memory_system()
    assert "(as of YYYY-MM)" in system
    assert "Never write 'recent' or 'current' instead of a date" in system
    assert "Keep the date of a line you do not change" in system
