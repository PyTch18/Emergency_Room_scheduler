"""
model_pyomo.py  --  second version of our Smart OR Scheduler (Pyomo + HiGHS)
-----------------------------------------------------------------------------

Same model as model_pulp.py, written in Pyomo's algebraic style (sets,
parameters, variables and constraint *rules*, much closer to how GAMS or
the formulation document reads). It is solved with HiGHS, which comes from
`pip install highspy`, so no separate solver installation is needed.

How to run (identical interface to the PuLP version):

    python model_pyomo.py T1 1 0
    python model_pyomo.py T1 0.8 0.2
    python model_pyomo.py                # defaults: T1, w1 = 1, w2 = 0

Why keep two versions? They are written independently, so if both give the
same objective values on every test, we can be much more confident the
model is implemented correctly.
"""

from __future__ import annotations

import time

import pyomo.environ as pyo
from pyomo.opt import TerminationCondition

from scheduler_core import (
    N_SLOTS, FATIGUE_MAX_BUSY, SolveResult, Surgery,
    check_schedule, delay_if_started, evaluate, fatigue_windows, format_report, last_valid_start,
    parse_cli, quiet_solver_output, read_instance, readiness,
)


def build_model(surgeries: list[Surgery], w1: float, w2: float,
                locked_starts: dict[str, int] | None = None,
                no_new_starts_before: int | None = None) -> pyo.ConcreteModel:
    """Write the formulation in Pyomo. Arguments mean the same as in model_pulp.solve_day."""
    m = pyo.ConcreteModel(name="smart_or_scheduler")

    # ----- Sets -----------------------------------------------------------
    # I = surgeries (by name), J = time slots 1..5
    m.I = pyo.Set(initialize=[s.name for s in surgeries], ordered=True)
    m.J = pyo.RangeSet(1, N_SLOTS)

    # ----- Parameters (straight from the instance file) --------------------
    by_name = {s.name: s for s in surgeries}
    m.d = pyo.Param(m.I, initialize={s.name: s.d for s in surgeries})   # duration
    m.p = pyo.Param(m.I, initialize={s.name: s.p for s in surgeries})   # priority (column w)
    m.f = pyo.Param(m.I, initialize={s.name: s.f for s in surgeries})   # fixed start, 0 = none
    # Readiness matrix R_ij: 1 once the patient is ready, 0 before that.
    m.R = pyo.Param(m.I, m.J, initialize={(s.name, j): readiness(s, j)
                                          for s in surgeries for j in range(1, N_SLOTS + 1)})
    # The deadline D is NOT a constraint any more (it's soft); we only use it
    # afterwards to report DELAY, so it doesn't need to be a model parameter.

    # ----- Decision variables (C10: binary) --------------------------------
    m.X = pyo.Var(m.I, m.J, domain=pyo.Binary)   # X[i,j] = 1 if i occupies slot j
    m.Y = pyo.Var(m.I, m.J, domain=pyo.Binary)   # Y[i,j] = 1 if i starts in slot j

    # ----- Objective: Z = w1 * priority + w2 * number of surgeries ----------
    m.Z = pyo.Objective(
        expr=w1 * sum(m.p[i] * m.Y[i, j] for i in m.I for j in m.J)
           + w2 * sum(m.Y[i, j] for i in m.I for j in m.J),
        sense=pyo.maximize,
    )

    # ----- Constraints --------------------------------------------------------
    # C1 -- Single allocation: at most one surgery in the room per slot.
    m.C1_one_room = pyo.Constraint(m.J, rule=lambda m, j: sum(m.X[i, j] for i in m.I) <= 1)

    # C2 -- Patient readiness: X_ij <= R_ij.
    m.C2_ready = pyo.Constraint(m.I, m.J, rule=lambda m, i, j: m.X[i, j] <= m.R[i, j])

    # C3 -- Non-preemptive execution: starting at j means slots j..j+d-1 are all busy.
    # Only defined for starts that fit in the day; C9 rules out the others.
    def c3_rule(m, i, j):
        d = m.d[i]
        if j > last_valid_start(by_name[i]):
            return pyo.Constraint.Skip
        return sum(m.X[i, k] for k in range(j, j + d)) >= d * m.Y[i, j]
    m.C3_consecutive = pyo.Constraint(m.I, m.J, rule=c3_rule)

    # C4 -- Single start: each surgery starts at most once.
    m.C4_single_start = pyo.Constraint(m.I, rule=lambda m, i: sum(m.Y[i, j] for j in m.J) <= 1)

    # C5 -- Duration: busy slots = d if scheduled, 0 if not.
    m.C5_duration = pyo.Constraint(
        m.I, rule=lambda m, i: sum(m.X[i, j] for j in m.J) == m.d[i] * sum(m.Y[i, j] for j in m.J))

    # C6 -- Surgeon fatigue: at most 3 busy slots in any 4 consecutive slots.
    windows = fatigue_windows()
    m.W = pyo.RangeSet(1, len(windows))
    m.C6_fatigue = pyo.Constraint(
        m.W, rule=lambda m, w: sum(m.X[i, j] for i in m.I for j in windows[w - 1]) <= FATIGUE_MAX_BUSY)

    # C7 -- Fixed start (UPDATED): a fixed surgery may only start at slot f,
    # but it may also stay unscheduled (Milestone 1 forced it to happen).
    def c7_rule(m, i, j):
        if m.f[i] > 0 and j != m.f[i]:
            return m.Y[i, j] == 0
        return pyo.Constraint.Skip
    m.C7_fixed_start = pyo.Constraint(m.I, m.J, rule=c7_rule)

    # C8 -- (REMOVED) no hard deadline any more; lateness is reported as DELAY.

    # C9 -- Valid starts: the surgery must fit before the end of the day.
    def c9_rule(m, i, j):
        if j > last_valid_start(by_name[i]):
            return m.Y[i, j] == 0
        return pyo.Constraint.Skip
    m.C9_valid_start = pyo.Constraint(m.I, m.J, rule=c9_rule)

    # ----- Extra rules, ONLY for the mid-day emergency scenario --------------
    locked = locked_starts or {}
    if locked:
        m.EXTRA_locked = pyo.Constraint(list(locked), rule=lambda m, i: m.Y[i, locked[i]] == 1)
    if no_new_starts_before:
        past = [j for j in range(1, min(no_new_starts_before, N_SLOTS + 1))]
        def past_rule(m, i, j):
            if i in locked:
                return pyo.Constraint.Skip
            return m.Y[i, j] == 0
        m.EXTRA_past_slots = pyo.Constraint(m.I, past, rule=past_rule)

    return m


def _get_highs():
    """Find HiGHS through Pyomo. 'appsi_highs' is the long-standing name;
    newer Pyomo releases also register plain 'highs'."""
    for name in ("appsi_highs", "highs"):
        try:
            opt = pyo.SolverFactory(name)
            if opt is not None and opt.available(exception_flag=False):
                return opt, name
        except Exception:
            continue
    raise RuntimeError("Pyomo cannot find HiGHS. Install it with: pip install highspy")


def _solve_and_read(m, opt, surgeries):
    """Solve the Pyomo model and read each surgery's start slot (0 = not scheduled)."""
    with quiet_solver_output():
        res = opt.solve(m, load_solutions=False)
    term = res.solver.termination_condition
    status = "optimal" if term == TerminationCondition.optimal else "other"
    starts = {s.name: 0 for s in surgeries}
    if status == "optimal":
        m.solutions.load_from(res)            # only read values if the solve worked
        for s in surgeries:
            chosen = [j for j in range(1, N_SLOTS + 1) if (pyo.value(m.Y[s.name, j]) or 0) > 0.5]
            starts[s.name] = chosen[0] if chosen else 0
    return status, term, starts


def solve_day(surgeries: list[Surgery], w1: float, w2: float,
              locked_starts: dict[str, int] | None = None,
              no_new_starts_before: int | None = None,
              tie_break_delay: bool = False) -> SolveResult:
    """Build, solve and read back one day (same signature as the PuLP version).

    tie_break_delay is only used by the extra scenarios: after the best Z is found,
    pick the least-late schedule among those with the same Z (see below).
    """
    # An empty day (no requests) is still a valid test case: the best and only
    # schedule is "do nothing", so we answer directly instead of building an
    # empty model (some solvers complain about models with no variables).
    if not surgeries:
        return SolveResult(status="optimal", starts={}, w1=w1, w2=w2, backend="Pyomo",
                           **evaluate(surgeries, {}, w1, w2))

    m = build_model(surgeries, w1, w2, locked_starts, no_new_starts_before)
    opt, used = _get_highs()
    by_name = {s.name: s for s in surgeries}

    t0 = time.perf_counter()
    status, term, starts = _solve_and_read(m, opt, surgeries)

    # Optional second step (extra scenarios only): keep Z at its best value and,
    # among all schedules with that Z, choose the one with the least total delay.
    # Our two objectives don't look at lateness, so without this the solver may
    # pick a needlessly late schedule when there is a tie.
    if tie_break_delay and status == "optimal":
        best_z = evaluate(surgeries, starts, w1, w2)["z"]
        m.TIEBREAK_keep_best_Z = pyo.Constraint(expr=m.Z.expr >= best_z - 1e-6)
        m.Z.deactivate()
        m.TIEBREAK_min_delay = pyo.Objective(
            expr=sum(delay_if_started(by_name[i], j) * m.Y[i, j] for i in m.I for j in m.J),
            sense=pyo.minimize)
        # HiGHS 1.16's presolve sometimes mishandles the "keep Z at its best value"
        # constraint (it says optimal, then rejects its own solution). The model is
        # tiny, so we simply switch presolve off for this step.
        opt.highs_options = {"presolve": "off"}
        status2, term2, starts2 = _solve_and_read(m, opt, surgeries)
        # Safety net: only accept the tie-break answer if it is optimal, still has
        # the best Z and passes our own checker; otherwise keep the first answer.
        if (status2 == "optimal"
                and abs(evaluate(surgeries, starts2, w1, w2)["z"] - best_z) < 1e-6
                and not check_schedule(surgeries, starts2, locked_starts, no_new_starts_before)):
            term, starts = term2, starts2
    seconds = time.perf_counter() - t0

    metrics = evaluate(surgeries, starts, w1, w2)
    return SolveResult(status=status, starts=starts, w1=w1, w2=w2,
                       solve_seconds=seconds, backend=f"Pyomo ({used})", raw_status=str(term),
                       **metrics)


def run_model(instance_id: str = "T1", w1: float = 1.0, w2: float = 0.0,
              folder=None, print_report: bool = True) -> SolveResult:
    """Load instances/<ID>.txt, solve, and print the report."""
    from scheduler_core import default_instances_dir
    surgeries = read_instance(instance_id, folder or default_instances_dir())
    result = solve_day(surgeries, w1, w2)
    if print_report:
        print(format_report(instance_id, result, surgeries))
    return result


if __name__ == "__main__":
    inst, w1, w2, folder = parse_cli(description="Smart OR Scheduler (Pyomo + HiGHS version)")
    run_model(inst, w1, w2, folder)
