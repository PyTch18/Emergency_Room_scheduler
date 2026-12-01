"""
check_models.py
---------------
Our own test bench. The brief warns that the code "will be evaluated on other
test cases", so before trusting the models we hammer them with:

  1. random small days, where we can find the true optimum by brute force
     (try every possible start for every surgery) and compare;
  2. awkward edge cases a hidden test might contain (surgery longer than the
     day, a fixed slot the patient isn't ready for, an empty day, ...).

For every run we check that:
  * both versions (PuLP and Pyomo) report status 'optimal',
  * both reach the same Z as the brute-force optimum,
  * the schedule passes our independent constraint checker,
  * the optional delay tie-break (used only in the extra scenarios) keeps the
    same Z and really finds the least-late schedule among the tied ones.

Run it with:   python check_models.py          (about a minute)
               python check_models.py --quick  (fewer random days)
"""

from __future__ import annotations

import argparse
import itertools
import random

import model_pulp
import model_pyomo
from scheduler_core import (
    SLOTS, check_schedule, evaluate, last_valid_start, make_day,
)

OFFICIAL_WEIGHTS = [(1, 0), (0, 1), (0.8, 0.2), (0.2, 0.8)]


def possible_starts(s):
    """Every start a surgery could take on its own (0 = not scheduled)."""
    options = [0]
    for j in SLOTS:
        if j < s.r or j > last_valid_start(s):
            continue
        if s.is_fixed and j != s.f:
            continue
        options.append(j)
    return options


def brute_force(surgeries, w1, w2):
    """Try every combination of starts and return (best Z, smallest delay among best-Z schedules).

    Slow (it grows very fast with the number of surgeries) but impossible to get
    wrong, which is exactly what we want from a reference answer.
    """
    best_z, best_delay = None, None
    names = [s.name for s in surgeries]
    for combo in itertools.product(*(possible_starts(s) for s in surgeries)):
        starts = dict(zip(names, combo))
        if check_schedule(surgeries, starts):
            continue   # breaks some rule, skip it
        e = evaluate(surgeries, starts, w1, w2)
        if best_z is None or e["z"] > best_z + 1e-9:
            best_z, best_delay = e["z"], e["delay"]
        elif abs(e["z"] - best_z) <= 1e-9:
            best_delay = min(best_delay, e["delay"])
    return best_z, best_delay


def random_day(rng: random.Random, n: int):
    """A random day with n surgeries, deliberately including fixed starts
    that might be impossible (to test that the model just skips them)."""
    rows = []
    for k in range(n):
        d = rng.choice([1, 1, 1, 2, 2, 3])
        r = rng.randint(1, 4)
        D = rng.randint(1, 5)
        p = rng.randint(1, 5)
        f = rng.choice([0, 0, 0, rng.randint(1, 5)])
        rows.append((f"S{k + 1}", d, D, p, r, f))
    return make_day(rows)


def check_one(label, surgeries, w1, w2, expected=(None, None)):
    """Solve with both versions (with and without the delay tie-break) and compare
    everything we can compare against the brute-force answer."""
    expected_z, expected_delay = expected
    errors = []
    # The tie-break version must keep the same Z and reach the smallest possible delay.
    for name, backend in (("PuLP", model_pulp), ("Pyomo", model_pyomo)):
        t = backend.solve_day(surgeries, w1, w2, tie_break_delay=True)
        if check_schedule(surgeries, t.starts):
            errors.append(f"{name} tie-break schedule breaks rules")
        if expected_z is not None and abs(t.z - expected_z) > 1e-6:
            errors.append(f"{name} tie-break changed Z to {t.z} (best is {expected_z})")
        if expected_delay is not None and t.delay != expected_delay:
            errors.append(f"{name} tie-break DELAY={t.delay} but the least possible is {expected_delay}")
    a = model_pulp.solve_day(surgeries, w1, w2)
    b = model_pyomo.solve_day(surgeries, w1, w2)
    for name, res in (("PuLP", a), ("Pyomo", b)):
        if res.status != "optimal":
            errors.append(f"{name} status = {res.status}")
        problems = check_schedule(surgeries, res.starts)
        if problems:
            errors.append(f"{name} schedule breaks rules: {problems}")
    if abs(a.z - b.z) > 1e-6:
        errors.append(f"PuLP Z={a.z} but Pyomo Z={b.z}")
    if expected_z is not None and abs(a.z - expected_z) > 1e-6:
        errors.append(f"Z={a.z} but brute force says {expected_z}")
    if errors:
        print(f"[FAIL] {label} w=({w1},{w2}): " + "; ".join(errors))
    return not errors


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true", help="fewer random days")
    args = parser.parse_args()

    rng = random.Random(904)          # fixed seed: the same "random" days every time
    n_days = 15 if args.quick else 60
    ok = total = 0

    # 1) Random small days vs brute force
    for k in range(n_days):
        day = random_day(rng, rng.randint(1, 6))
        for w1, w2 in OFFICIAL_WEIGHTS:
            total += 1
            ok += check_one(f"random day {k + 1}", day, w1, w2, brute_force(day, w1, w2))

    # 2) Edge cases
    edge_cases = {
        "empty day": [],
        "surgery longer than the day": make_day([("Long", 6, 5, 5, 1, 0), ("Short", 1, 5, 1, 1, 0)]),
        "fixed before patient is ready": make_day([("F", 1, 5, 5, 4, 2), ("G", 1, 5, 1, 1, 0)]),
        "fixed start runs past the day": make_day([("F", 2, 5, 5, 1, 5), ("G", 1, 5, 1, 1, 0)]),
        "two fixed surgeries clash": make_day([("F1", 1, 3, 4, 1, 3), ("F2", 1, 3, 2, 1, 3)]),
        "patient ready after the day": make_day([("Late", 1, 5, 5, 6, 0)]),
        "decimal priorities": make_day([("A", 1, 2, 2.5, 1, 0), ("B", 2, 5, 1.5, 1, 0)]),
        "ten one-slot surgeries": make_day([(f"S{k}", 1, 5, (k % 5) + 1, 1, 0) for k in range(10)]),
        "brief sample T1": make_day([("A", 2, 2, 5, 2, 0), ("B", 1, 1, 1, 2, 0), ("C", 1, 5, 2, 1, 0)]),
    }
    for label, day in edge_cases.items():
        for w1, w2 in OFFICIAL_WEIGHTS:
            total += 1
            expected = brute_force(day, w1, w2) if len(day) <= 7 else (None, None)
            ok += check_one(label, day, w1, w2, expected)

    print(f"\n{ok}/{total} runs passed.")
    if ok != total:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
