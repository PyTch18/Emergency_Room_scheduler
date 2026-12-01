"""
model_pulp.py  --  main version of our Smart OR Scheduler (PuLP)
-----------------------------------------------------------------

How to run (same idea as the brief's run_model('T1', 1, 0)):

    python model_pulp.py T1 1 0          # instance T1, w1 = 1, w2 = 0
    python model_pulp.py T1 0.8 0.2
    python model_pulp.py                 # defaults: T1, w1 = 1, w2 = 0

It reads instances/<ID>.txt, solves the model once with the given weights,
and prints the report in the format required by the brief.

Our objective pair is "P then N":
    objective 1 (weight w1) = maximize total priority of scheduled surgeries
    objective 2 (weight w2) = maximize the number of scheduled surgeries
    Z = w1 * P + w2 * N

The model follows our formulation document constraint by constraint
(C1 ... C10). Two things changed from Milestone 1 to match the brief, and
they are marked "UPDATED" below:
    * deadlines are soft now (the old hard-deadline constraint C8 is gone;
      lateness is only reported as DELAY),
    * a fixed surgery may be left unscheduled; *if* it is scheduled, it must
      start at its fixed slot f.
"""

from __future__ import annotations

import time

import pulp

from scheduler_core import (
    N_SLOTS, SLOTS, FATIGUE_MAX_BUSY, SolveResult, Surgery,
    check_schedule, delay_if_started, evaluate, fatigue_windows, format_report, last_valid_start,
    parse_cli, quiet_solver_output, read_instance, readiness,
)


# ---------------------------------------------------------------------------
# Small compatibility layer
# ---------------------------------------------------------------------------
# PuLP 4 (2026) changed how variables are created and what solve() returns.
# These helpers make the same code work on PuLP 4 and on the older PuLP 2.x,
# so it doesn't matter which one is installed on the grader's machine.

def _binary(prob: pulp.LpProblem, name: str):
    """Create a 0/1 variable in a way both PuLP generations understand."""
    if hasattr(prob, "add_variable"):              # PuLP 4+
        return prob.add_variable(name, cat="Binary")
    return pulp.LpVariable(name, cat="Binary")     # PuLP 2.x


def _pick_solver(preferred: str | None = None):
    """Use HiGHS if PuLP can find it (default in PuLP 4), otherwise CBC (default in PuLP 2.x)."""
    available = pulp.listSolvers(onlyAvailable=True)
    for name in ([preferred] if preferred else []) + ["HiGHS", "PULP_CBC_CMD", "HiGHS_CMD"]:
        if name in available:
            return pulp.getSolver(name, msg=False), name
    raise RuntimeError(f"PuLP found no MILP solver. Available: {available}. Try: pip install highspy")


def _tiebreak_solver(used: str):
    """Solver for the optional tie-break step, with HiGHS presolve switched off.

    HiGHS 1.16's presolve sometimes mishandles the "keep Z at its best value"
    constraint of the tie-break step (it reports optimal and then rejects its
    own solution). These models are tiny, so presolve isn't needed anyway.
    """
    if used == "HiGHS":
        return pulp.HiGHS(msg=False, presolve="off")
    return pulp.getSolver(used, msg=False)


def _status_text(solve_return, prob) -> tuple[str, str]:
    """Translate PuLP's status into the brief's 'optimal' / 'other'."""
    code = getattr(solve_return, "status", None)    # PuLP 4: solve() returns a stats object
    if code is None:
        code = getattr(prob, "status", solve_return)  # PuLP 2.x: an int, also stored on prob
    raw = str(code)
    return ("optimal" if int(code) == 1 else "other"), raw


# ---------------------------------------------------------------------------
# The model
# ---------------------------------------------------------------------------

def solve_day(surgeries: list[Surgery], w1: float, w2: float,
              locked_starts: dict[str, int] | None = None,
              no_new_starts_before: int | None = None,
              solver_name: str | None = None,
              tie_break_delay: bool = False) -> SolveResult:
    """Build the scheduling model for one day and solve it.

    surgeries             the day's requests (from read_instance or make_day)
    w1, w2                weights of objective 1 (priority) and objective 2 (count)
    locked_starts         ONLY for the mid-day emergency scenario: surgeries that
                          already started and must keep their start slot
    no_new_starts_before  ONLY for the mid-day emergency scenario: slots that are
                          already in the past, so nothing new may start before this slot
    tie_break_delay       ONLY for the extra scenarios (off for the official tests):
                          after finding the best Z, pick the least-late schedule among
                          all schedules with that same Z (see the step at the end)
    """
    # An empty day (no requests) is still a valid test case: the best and only
    # schedule is "do nothing", so we answer directly instead of building an
    # empty model (some solvers complain about models with no variables).
    if not surgeries:
        return SolveResult(status="optimal", starts={}, w1=w1, w2=w2, backend="PuLP",
                           **evaluate(surgeries, {}, w1, w2))

    prob = pulp.LpProblem("smart_or_scheduler", pulp.LpMaximize)

    # We name variables by position (X_0_3 = surgery #0 in slot 3) rather than by
    # surgery name, so odd names in a test file can never break the model.
    idx = {s.name: k for k, s in enumerate(surgeries)}

    # Decision variables (C10: both are binary)
    #   X[i, j] = 1 if surgery i occupies slot j   (the allocation matrix X)
    #   Y[i, j] = 1 if surgery i starts in slot j  (the start matrix Y)
    X = {(s.name, j): _binary(prob, f"X_{idx[s.name]}_{j}") for s in surgeries for j in SLOTS}
    Y = {(s.name, j): _binary(prob, f"Y_{idx[s.name]}_{j}") for s in surgeries for j in SLOTS}

    # Objective: Z = w1 * (total priority) + w2 * (number of surgeries).
    # A surgery "counts" through its start variable Y, so a 2-slot surgery
    # is counted once, not twice.
    priority_term = pulp.lpSum(s.p * Y[s.name, j] for s in surgeries for j in SLOTS)
    count_term = pulp.lpSum(Y[s.name, j] for s in surgeries for j in SLOTS)
    prob += w1 * priority_term + w2 * count_term, "Z"

    for s in surgeries:
        i, d = s.name, s.d

        # C2 -- Patient readiness: no slot before the patient is ready (X_ij <= R_ij).
        for j in SLOTS:
            prob += X[i, j] <= readiness(s, j), f"C2_ready_{idx[i]}_{j}"

        # C3 -- Non-preemptive execution: if i starts at j, all d slots j..j+d-1 are busy.
        # Only starts that fit in the day are considered here; C9 forbids the rest.
        for j in range(1, last_valid_start(s) + 1):
            prob += (pulp.lpSum(X[i, k] for k in range(j, j + d)) >= d * Y[i, j],
                     f"C3_consecutive_{idx[i]}_{j}")

        # C4 -- Single start: each surgery starts at most once (it may also not start at all).
        prob += pulp.lpSum(Y[i, j] for j in SLOTS) <= 1, f"C4_single_start_{idx[i]}"

        # C5 -- Duration: a scheduled surgery uses exactly d slots, an unscheduled one uses none.
        # Together with C3 this pins X to exactly the d slots after the start.
        prob += (pulp.lpSum(X[i, j] for j in SLOTS) == d * pulp.lpSum(Y[i, j] for j in SLOTS),
                 f"C5_duration_{idx[i]}")

        # C7 -- Fixed start (UPDATED): if f > 0, the surgery may only start at slot f.
        # It is allowed to stay unscheduled (brief: "if f > 0 and the surgery is
        # scheduled, it must start at slot f"). In Milestone 1 we forced it to happen.
        if s.is_fixed:
            for j in SLOTS:
                if j != s.f:
                    prob += Y[i, j] == 0, f"C7_fixed_start_{idx[i]}_{j}"

        # C8 -- (REMOVED) The hard deadline from Milestone 1 is gone: the brief treats
        # deadlines as soft. Finishing late is allowed and shows up as DELAY in the report.

        # C9 -- Valid starts: no start so late that the surgery would run past slot 5.
        for j in SLOTS:
            if j > last_valid_start(s):
                prob += Y[i, j] == 0, f"C9_valid_start_{idx[i]}_{j}"

    # C1 -- Single allocation: one operating room, so at most one surgery per slot.
    for j in SLOTS:
        prob += pulp.lpSum(X[s.name, j] for s in surgeries) <= 1, f"C1_one_room_{j}"

    # C6 -- Surgeon fatigue: in every 4 consecutive slots, at most 3 are busy.
    # With 5 slots that's two windows: slots 1-4 and slots 2-5.
    for window in fatigue_windows():
        prob += (pulp.lpSum(X[s.name, j] for s in surgeries for j in window) <= FATIGUE_MAX_BUSY,
                 f"C6_fatigue_{window[0]}")

    # Extra rules, ONLY used by the mid-day emergency scenario in the notebook.
    # They are not part of the formulation and are off for the official tests.
    for name, slot in (locked_starts or {}).items():
        prob += Y[name, slot] == 1, f"EXTRA_locked_{idx[name]}"
    if no_new_starts_before:
        for s in surgeries:
            if s.name in (locked_starts or {}):
                continue
            for j in range(1, min(no_new_starts_before, N_SLOTS + 1)):
                prob += Y[s.name, j] == 0, f"EXTRA_past_slot_{idx[s.name]}_{j}"

    # Solve
    solver, used = _pick_solver(solver_name)
    t0 = time.perf_counter()
    with quiet_solver_output():
        ret = prob.solve(solver)
    status, raw = _status_text(ret, prob)
    starts = _read_starts(surgeries, Y)

    # Optional second step (extra scenarios only): our two objectives say nothing
    # about lateness, so when several schedules share the best Z the solver may
    # return a needlessly late one. Here we keep Z at its best value and, among
    # those schedules, ask for the smallest total delay. Z, PRIORITY and COMPLETED
    # cannot change; only the choice between equally good schedules does.
    if tie_break_delay and status == "optimal":
        best_z = evaluate(surgeries, starts, w1, w2)["z"]
        prob += w1 * priority_term + w2 * count_term >= best_z - 1e-6, "TIEBREAK_keep_best_Z"
        delay_term = pulp.lpSum(delay_if_started(s, j) * Y[s.name, j]
                                for s in surgeries for j in SLOTS)
        prob.setObjective(-1 * delay_term)          # maximize -delay = minimize delay
        with quiet_solver_output():
            ret = prob.solve(_tiebreak_solver(used))
        status2, raw2 = _status_text(ret, prob)
        starts2 = _read_starts(surgeries, Y)
        # Safety net: only accept the tie-break answer if it is optimal, still
        # reaches the best Z, and passes our own constraint checker. Otherwise
        # we simply keep the first answer, which is already optimal.
        if (status2 == "optimal"
                and abs(evaluate(surgeries, starts2, w1, w2)["z"] - best_z) < 1e-6
                and not check_schedule(surgeries, starts2, locked_starts, no_new_starts_before)):
            starts, raw = starts2, raw2
    seconds = time.perf_counter() - t0

    metrics = evaluate(surgeries, starts, w1, w2)
    return SolveResult(status=status, starts=starts, w1=w1, w2=w2,
                       solve_seconds=seconds, backend=f"PuLP ({used})", raw_status=raw,
                       **metrics)


def _read_starts(surgeries, Y) -> dict[str, int]:
    """Read each surgery's start slot from Y (0 = not scheduled)."""
    starts = {}
    for s in surgeries:
        chosen = [j for j in SLOTS if (Y[s.name, j].value() or 0) > 0.5]
        starts[s.name] = chosen[0] if chosen else 0
    return starts


def run_model(instance_id: str = "T1", w1: float = 1.0, w2: float = 0.0,
              folder=None, print_report: bool = True) -> SolveResult:
    """Python twin of the brief's run_model('T1', 1, 0): load, solve, print."""
    from scheduler_core import default_instances_dir
    surgeries = read_instance(instance_id, folder or default_instances_dir())
    result = solve_day(surgeries, w1, w2)
    if print_report:
        print(format_report(instance_id, result, surgeries))
    return result


if __name__ == "__main__":
    inst, w1, w2, folder = parse_cli(description="Smart OR Scheduler (PuLP version)")
    run_model(inst, w1, w2, folder)
