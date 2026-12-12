"""
scenarios.py
------------
The extra test days for our "discussion of results" notebooks. These are on
top of the official T1 test case and are written directly in Python (one
tuple per surgery), so they are easy to read and tweak.

Every surgery row is:  (name, d, D, priority, r, f)
    d = duration in slots, D = deadline slot (soft), priority 1..5,
    r = ready slot, f = fixed start slot (0 = none)

All numbers are made up for testing -- they are not clinical recommendations.
"""

from __future__ import annotations

import random

from scheduler_core import make_day

# Weights for the extra scenarios. The official tests use the four settings
# from the brief; for our own scenarios we use w1 = 5, w2 = 1 ("priority first").
# Why 5? At most 4 surgeries fit in a day (fatigue rule), so the count term can
# change Z by at most 3 between two schedules, while one extra point of priority
# is worth 5. So priority always wins, and the count only breaks ties.
EXTRA_W1, EXTRA_W2 = 5, 1


# ---------------------------------------------------------------------------
# 1) The example from our Milestone 1 report
# ---------------------------------------------------------------------------

def milestone1_example():
    """The four-surgery example from our Milestone 1 PDF.

    Surgery 2 has a fixed start at slot 3. In Milestone 1 the expected
    schedule was: S1 in slots 1-2, S2 in slot 3, rest in slot 4, S3 in slot 5,
    and S4 postponed. Re-running it is a good check that the code matches
    the report (and that the brief's changes don't change this answer).
    """
    return make_day([
        ("S1", 2, 3, 5, 1, 0),
        ("S2", 1, 3, 4, 2, 3),
        ("S3", 1, 5, 3, 3, 0),
        ("S4", 1, 5, 1, 2, 0),
    ])


MILESTONE1_EXPECTED_STARTS = {"S1": 1, "S2": 3, "S3": 5, "S4": 0}


# ---------------------------------------------------------------------------
# 2) Busy day: more requests than one room can handle
# ---------------------------------------------------------------------------

BUSY_DAY_SIZES = [6, 8, 10, 12]


def busy_day(n: int, seed: int = 2026):
    """A busy day with n requests, generated randomly but reproducibly.

    Using a fixed seed means everyone who runs the notebook gets exactly the
    same days (and we can talk about specific surgeries in the discussion).
    Roughly 1 in 6 surgeries gets a fixed start, always at a slot that is
    actually possible for it.
    """
    rng = random.Random(seed + n)
    rows = []
    for k in range(1, n + 1):
        d = rng.choice([1, 1, 1, 2, 2, 3])          # mostly short cases, some long ones
        r = rng.randint(1, 3)                        # patients ready in the morning
        D = rng.randint(min(5, r + d - 1), 5)        # deadline not earlier than the first possible finish
        p = rng.randint(1, 5)
        f = 0
        if rng.random() < 1 / 6:
            options = list(range(r, last_valid_start_for(d) + 1))
            f = rng.choice(options) if options else 0
        rows.append((f"S{k:02d}", d, D, p, r, f))
    return make_day(rows)


def last_valid_start_for(d: int) -> int:
    """Latest start for a surgery of length d (same rule as C9)."""
    return 5 - d + 1


# ---------------------------------------------------------------------------
# 3) Emergency arrival
# ---------------------------------------------------------------------------
# A normal day of six planned surgeries, then a life-threatening case arrives.
# The notebooks look at it two ways:
#   (a) the emergency is known BEFORE the day starts -> simply re-solve the whole day;
#   (b) it arrives MID-DAY, at 11:00 (end of slot 2) -> what already happened in
#       slots 1-2 can't change, so we lock those surgeries and only re-plan slots 3-5.

def planned_day():
    """The day as planned at 07:00, before anyone knows about the emergency."""
    return make_day([
        ("Hip",      2, 3, 3, 1, 0),   # hip replacement, long case
        ("Hernia",   1, 5, 2, 1, 0),
        ("Cardiac",  1, 4, 4, 1, 4),   # visiting specialist only available in slot 4
        ("Append",   1, 1, 4, 1, 0),   # appendectomy, should be done first thing
        ("Cataract", 1, 5, 1, 2, 0),   # optional
        ("Biopsy",   1, 2, 2, 2, 0),   # ready from slot 2, should be done by slot 2
    ])


EMERGENCY_ARRIVAL_SLOT = 3      # the emergency patient can be operated on from slot 3 (11:00)


def emergency_case():
    """The emergency: life-threatening (priority 5), one slot, should be done by slot 3."""
    return make_day([("EMERG", 1, 3, 5, EMERGENCY_ARRIVAL_SLOT, 0)])


def day_with_emergency():
    """Planned day + emergency, used in both versions (a) and (b)."""
    return planned_day() + emergency_case()


def mid_day_locks(planned_starts: dict[str, int], now_slot: int = EMERGENCY_ARRIVAL_SLOT) -> dict[str, int]:
    """Which surgeries are already 'done or in progress' when we re-plan at slot `now_slot`.

    Anything that started before now_slot has happened (or is on the table right
    now) and must keep its start. Everything planned for later is free to move,
    or to be postponed to make room for the emergency.
    """
    return {name: j for name, j in planned_starts.items() if 0 < j < now_slot}
