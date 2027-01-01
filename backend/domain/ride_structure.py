"""Which hard blocks of a ride were work, and which were only rises on the way.

A block is a stretch above 85 % of FTP. Every road ride has some: a bridge, a
ramp, a gap to close. Each of them used to make the ride an interval session, so
an easy ride with one bridge read as "sprint intervals" and a long endurance ride
as "mixed" (ai-trainer-ops#464).

A block says what kind of effort it was only where it is hard enough for its
length (:func:`effort_kind`). And the ride was a session only when those efforts
add up to one. Any of these is enough (:func:`work_blocks`):

- long efforts of together at least eight minutes;
- at least three sprints;
- short efforts repeated at an even rhythm, which hills are not;
- efforts that fill a fifth of the ride, as in a race or a fast group ride.

Everything else is a steady ride, and is named by its normalized power.

Pure module: no stream handling, no database.
"""

from __future__ import annotations

from statistics import median
from typing import Any, Mapping, Sequence

Block = Mapping[str, Any]

# A block starts here, as a share of FTP (``services.analysis.detect_intervals``).
BLOCK_FLOOR_PCT = 0.85

SPRINT = "sprint"
VO2MAX = "vo2max"
THRESHOLD = "threshold"
SWEETSPOT = "sweetspot"

# An effort this long counts by its minutes; a shorter one has to be repeated.
LONG_EFFORT_SECS = 2 * 60
LONG_EFFORTS_TOTAL_SECS = 8 * 60
# Below VO2max power a block has to last this long to be more than a rise.
STEADY_EFFORT_SECS = 5 * 60
MIN_SPRINTS = 3
# Short efforts in a row that make a set, and how far each may stray from the
# set's middle: start to start, length, and power.
MIN_REPEATS = 5
# Looked at together, which keeps a long ride with hundreds of blocks cheap; a
# longer row is found as several sets.
MAX_REPEATS = 30
# Outdoors the pauses follow the road; then it takes more of them.
MIN_UNEVEN_REPEATS = 6
UNEVEN_TOLERANCE = 0.40
RHYTHM_TOLERANCE = 0.20
LENGTH_TOLERANCE = 0.25
POWER_TOLERANCE = 0.12
# Efforts that fill this share of the ride are what the ride was.
WORK_SHARE = 0.20
# A block measured from its samples comes out a second or two short.
_SLACK_SECS = 5


def effort_kind(avg_power: float, duration_secs: float, ftp: float) -> str | None:
    """What kind of effort one block was, or ``None`` for a rise.

    Shared by the blocks of a power stream and the laps of a provider, so a ride
    is labelled the same whichever was there.
    """
    if ftp <= 0:
        return None
    pct = avg_power / ftp
    minutes = duration_secs / 60.0
    if pct > 1.30 and minutes < 2:
        return SPRINT
    if pct > 1.05 and minutes <= 5:
        return VO2MAX
    if 0.95 <= pct <= 1.05 and minutes <= 12:
        return THRESHOLD
    if 0.88 <= pct < 0.95 and 10 <= minutes <= 20:
        return SWEETSPOT
    if pct > BLOCK_FLOOR_PCT and duration_secs >= STEADY_EFFORT_SECS - _SLACK_SECS:
        return THRESHOLD
    return None


def _kind(block: Block, ftp: float) -> str | None:
    return effort_kind(float(block["avg_power"]), float(block["duration_secs"]), ftp)


def _near(values: Sequence[float], tolerance: float) -> bool:
    middle = median(values)
    return all(abs(value - middle) <= tolerance * middle for value in values)


def _is_set(row: Sequence[Block]) -> bool:
    """Like efforts in a row: an even rhythm, or enough of them without one."""
    if not (
        _near([float(b["duration_secs"]) for b in row], LENGTH_TOLERANCE)
        and _near([float(b["avg_power"]) for b in row], POWER_TOLERANCE)
    ):
        return False
    starts = [float(b["start_secs"]) for b in row]
    gaps = [later - earlier for earlier, later in zip(starts, starts[1:])]
    return _near(
        gaps, UNEVEN_TOLERANCE if len(row) >= MIN_UNEVEN_REPEATS else RHYTHM_TOLERANCE
    )


def repeated_efforts(blocks: Sequence[Block], ftp: float) -> list[Block]:
    """The efforts that belong to a set of repeats (:func:`_is_set`)."""
    efforts = [b for b in blocks if _kind(b, ftp) is not None]
    found: list[Block] = []
    first = 0
    while first <= len(efforts) - MIN_REPEATS:
        # The longest set that starts here; the next one is looked for after it.
        end = next(
            (
                end
                for end in range(
                    min(len(efforts), first + MAX_REPEATS), first + MIN_REPEATS - 1, -1
                )
                if _is_set(efforts[first:end])
            ),
            None,
        )
        if end is None:
            first += 1
        else:
            found += efforts[first:end]
            first = end
    return found


def work_blocks(
    blocks: Sequence[Block],
    *,
    short_blocks: Sequence[Block] | None = None,
    moving_secs: float,
    ftp: float,
) -> list[Block]:
    """The blocks that were the session's work; ``[]`` for a steady ride.

    ``short_blocks`` are the blocks found without bridging the pauses between
    them: 30 seconds on, 30 off is one long block otherwise.
    """
    if ftp <= 0:
        return []
    efforts = [b for b in blocks if _kind(b, ftp) is not None]
    repeats = repeated_efforts(blocks if short_blocks is None else short_blocks, ftp)
    long_ones = [
        b for b in efforts if b["duration_secs"] >= LONG_EFFORT_SECS - _SLACK_SECS
    ]
    sprints = [b for b in efforts if _kind(b, ftp) == SPRINT]

    work: list[Block] = []
    if sum(b["duration_secs"] for b in long_ones) >= LONG_EFFORTS_TOTAL_SECS - (
        _SLACK_SECS * len(long_ones)
    ):
        work += long_ones
    if len(sprints) >= MIN_SPRINTS:
        work += [b for b in sprints if b not in work]
    if repeats and not _covered(repeats, work):
        work = [b for b in work if not _overlaps(b, repeats)] + repeats
    if not work and (
        sum(b["duration_secs"] for b in efforts) >= WORK_SHARE * moving_secs > 0
    ):
        work = efforts
    return sorted(work, key=lambda b: b["start_secs"])


def _span(block: Block) -> tuple[float, float]:
    start = float(block["start_secs"])
    return start, start + float(block["duration_secs"])


def _overlaps(block: Block, others: Sequence[Block]) -> bool:
    start, end = _span(block)
    return any(start < b_end and b_start < end for b_start, b_end in map(_span, others))


def _covered(repeats: Sequence[Block], work: Sequence[Block]) -> bool:
    """Whether every repeat is already counted as a block of its own."""
    spans = [_span(b) for b in work]
    return all(
        any(
            abs(start - s) <= _SLACK_SECS and abs(end - e) <= _SLACK_SECS
            for s, e in spans
        )
        for start, end in map(_span, repeats)
    )
