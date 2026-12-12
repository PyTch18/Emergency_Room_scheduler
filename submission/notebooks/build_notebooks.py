"""
build_notebooks.py
------------------
Writes the two scenario notebooks from one template, so they always contain
exactly the same scenarios and explanations:

    01_scenarios_pulp.ipynb    -> uses model_pulp   (main version)
    02_scenarios_pyomo.ipynb   -> uses model_pyomo  (second version)

Run it from inside the notebooks/ folder after changing the template:
    python build_notebooks.py
(You only need this if you want to change both notebooks at once; editing a
notebook directly in Jupyter is fine too.)
"""

from pathlib import Path

import nbformat as nbf

TEAM = "Abdelrahman Elabyad (58-4464) & Amr Azouz (58-21006)"


def md(text):
    return nbf.v4.new_markdown_cell(text.strip("\n"))


def code(text):
    return nbf.v4.new_code_cell(text.strip("\n"))


def build(module: str, label: str, other_nb: str) -> nbf.NotebookNode:
    cells = []

    # ------------------------------------------------------------------ intro
    cells.append(md(f"""
# Smart OR Scheduler: test scenarios ({label})

**NETW904 Linear and Nonlinear Optimization, Milestone 2**
Team: {TEAM}

This notebook runs our scheduler on the official test case **T1** and on a few extra scenarios
that help us discuss how the model behaves. It uses the **{label}** version of the model
(`{module}.py`). The notebook `{other_nb}` runs exactly the same scenarios with the other version,
so the two can be compared side by side.

**Reminder of the model**
* One operating room, one surgical team, 5 slots of 2 hours (07:00-17:00).
* Objective pair **P then N**: $Z = w_1 \\cdot \\text{{Priority}} + w_2 \\cdot \\text{{Completed}}$.
* Deadlines are **soft**: finishing late is allowed, and it is reported as DELAY.
* A fixed surgery may be postponed, but if it is scheduled it must start at its fixed slot.
* Fatigue rule: at most 3 busy slots in any 4 consecutive slots.
"""))

    cells.append(code(f"""
# Setup: make the project folder importable (the notebook lives in notebooks/).
import sys
from pathlib import Path

PROJECT = Path.cwd().parent if Path.cwd().name == "notebooks" else Path.cwd()
sys.path.insert(0, str(PROJECT))

import pandas as pd
from IPython.display import display

import {module} as model                      # <- the only line that differs between the two notebooks
from scheduler_core import read_instance, format_report, check_schedule, fmt
from plotting import input_table, surgery_table, slot_table, summary_row, plot_schedule, plot_schedules
import scenarios as sc

pd.set_option("display.max_columns", None)
print("Solver version:", model.__name__)
"""))

    # ------------------------------------------------------------ section 1
    cells.append(md("""
## 1. Official test case T1: the four required runs

These are the runs that go into the Section 5 table of `Results.pdf`. The weights are fixed by the brief:

| Run | w1 (priority) | w2 (completed) |
|---|---|---|
| 1 | 1 | 0 |
| 2 | 0 | 1 |
| 3 | 0.8 | 0.2 |
| 4 | 0.2 | 0.8 |

The model is used **exactly as submitted** here: two objectives, no tie-breaking.
"""))

    cells.append(code("""
t1 = read_instance("T1", PROJECT / "instances")
display(input_table(t1))
"""))

    cells.append(code("""
OFFICIAL_RUNS = [("Run 1", 1, 0), ("Run 2", 0, 1), ("Run 3", 0.8, 0.2), ("Run 4", 0.2, 0.8)]

t1_results = []
for label, w1, w2 in OFFICIAL_RUNS:
    res = model.solve_day(t1, w1, w2)
    t1_results.append((label, w1, w2, res))
    print(format_report("T1", res, t1))                      # the exact report format from the brief
    problems = check_schedule(t1, res.starts)               # our own independent check
    print("Independent check:", "all constraints OK" if not problems else problems)
    print()
"""))

    cells.append(code("""
# The result table, laid out like Section 5 of the brief (rows = items, columns = runs).
table = {}
for label, w1, w2, res in t1_results:
    column = {f"Start slot of {s.name} (0 = not scheduled)": res.starts[s.name] for s in t1}
    column.update({"PRIORITY (P)": fmt(res.priority), "COMPLETED (N)": res.completed,
                   "DELAY (D)": res.delay, "Z (value of the tested objective)": fmt(res.z),
                   "Solver status (optimal/other)": res.status})
    table[f"{label} (w1={fmt(w1)}, w2={fmt(w2)})"] = column
pd.DataFrame(table)
"""))

    cells.append(code("""
plot_schedules([(f"T1, {label}", t1, res) for label, w1, w2, res in t1_results]);
"""))

    cells.append(md("""
**What we see in T1**

* All three surgeries fit into the day in every run (PRIORITY = 8, COMPLETED = 3), so the four weight
  settings all reach the same P and N; only Z changes, because it is a different weighted sum each time.
* Doing all three needs 4 busy slots, which is exactly the daily maximum allowed by the fatigue rule:
  one of slots 2, 3 or 4 always has to stay free.
* **DELAY is not part of our objective pair.** When several schedules have the same Z, the solver may
  return any of them, so the DELAY value (and the start slots) can differ between runs, between PuLP and
  Pyomo, and from the brief's sample report, while Z, P and N stay the same. This is expected behaviour
  for the pair "P then N", not an error.
"""))

    # ------------------------------------------------------------ extras intro
    cells.append(md("""
## Extra scenarios

The rest of the notebook is our own material for the *discussion of results*.

* Weights: **w1 = 5, w2 = 1** ("priority first"). At most 4 surgeries fit in a day, so the count can
  change Z by at most 3 between two schedules, while one point of priority is worth 5. Priority
  therefore always wins, and the number of surgeries only breaks ties.
* **Tie-break on lateness (extras only).** Because our objectives don't look at lateness, we ask the solver
  for one more thing in these scenarios: among all schedules with the best Z, pick the least-late one.
  Z, P and N don't change; it only stops the solver from choosing a needlessly late schedule. The official
  runs above do **not** use this.
"""))

    cells.append(code("""
W1, W2 = sc.EXTRA_W1, sc.EXTRA_W2
print(f"Extra scenarios use w1 = {W1}, w2 = {W2} with the lateness tie-break switched on.")
"""))

    # ------------------------------------------------------------ section 2
    cells.append(md("""
## 2. The Milestone 1 example

The four-surgery example from our Milestone 1 report. Surgery S2 has a fixed start at slot 3.
Our report expected: **S1 in slots 1-2, S2 in slot 3, rest in slot 4, S3 in slot 5, S4 postponed**.

Since Milestone 1 we changed two rules to follow the brief (soft deadlines, fixed surgeries may be
postponed). This example checks that the code reproduces the report and that those changes do not alter
this particular answer.
"""))

    cells.append(code("""
m1 = sc.milestone1_example()
display(input_table(m1))

m1_res = model.solve_day(m1, W1, W2, tie_break_delay=True)
display(surgery_table(m1, m1_res))
print("Matches the Milestone 1 report:", m1_res.starts == sc.MILESTONE1_EXPECTED_STARTS)
plot_schedule(m1, m1_res, "Milestone 1 example");
"""))

    cells.append(md("""
**Why this is the best schedule:** the fatigue rule allows at most 4 busy slots, and doing all four
surgeries would need 5 (S1 alone takes 2). So at most three surgeries can be done, and the three
highest priorities (5 + 4 + 3 = 12) are exactly S1, S2 and S3. Slot 4 has to stay free, because slots 1-4
would otherwise be 4 busy slots in a row.
"""))

    # ------------------------------------------------------------ section 3
    cells.append(md("""
## 3. Busy day: more requests than one room can handle

We generate busy days with **6, 8, 10 and 12** requests (random but with a fixed seed, so everyone
gets the same days) and look at what gets scheduled, what gets postponed, and how long the solver takes.
"""))

    cells.append(code("""
# The 8-request day as an example of what the generated inputs look like.
display(input_table(sc.busy_day(8)))
"""))

    cells.append(code("""
busy = []
rows = []
for n in sc.BUSY_DAY_SIZES:
    day = sc.busy_day(n)
    res = model.solve_day(day, W1, W2, tie_break_delay=True)
    assert not check_schedule(day, res.starts)          # stop immediately if a schedule breaks a rule
    busy.append((n, day, res))
    row = summary_row(f"{n} requests", res)
    row["Requested"] = n
    row["Postponed"] = n - res.completed
    row["Priority requested"] = fmt(sum(s.p for s in day))
    row["Busy slots"] = sum(s.d for s in day if res.starts[s.name])
    rows.append(row)

cols = ["Case", "Requested", "COMPLETED", "Postponed", "Busy slots", "PRIORITY", "Priority requested",
        "DELAY", "Z", "Status", "Solve time (ms)"]
pd.DataFrame(rows)[cols].set_index("Case")
"""))

    cells.append(code("""
plot_schedules([(f"Busy day, {n} requests", day, res) for n, day, res in busy]);
"""))

    cells.append(code("""
# Which surgeries were postponed on the 12-request day, and why that makes sense.
n, day, res = busy[-1]
display(surgery_table(day, res).sort_values(["Start", "Priority"], ascending=[True, False]))
"""))

    cells.append(md("""
**What we see on busy days**

* The room never takes more than **4 surgery-slots** a day: that is the ceiling set by the fatigue rule,
  so adding more requests cannot increase COMPLETED beyond 4 (and long surgeries lower it further).
* With priority first, the model keeps the **highest-priority short cases** and postpones the rest.
  Long (2-3 slot) cases are postponed more often, because they use slots that could hold several
  other cases.
* Solve times stay in the **milliseconds**, even for 12 requests: the model is small
  (11 binary variables per surgery), so size is not a practical concern for one room and one day.
"""))

    # ------------------------------------------------------------ section 4
    cells.append(md("""
## 4. Emergency arrival

A normal day of six planned surgeries, then a **life-threatening case (priority 5, one slot, should be
done by slot 3, ready from 11:00)** arrives. We look at it two ways:

* **(a) Known before the day starts:** we can still re-plan the whole day, so we just re-solve.
* **(b) Known mid-day, at 11:00:** slots 1-2 have already happened. Surgeries that already started keep
  their slot, nothing new may start before slot 3, and only slots 3-5 are re-planned.
"""))

    cells.append(code("""
planned = sc.planned_day()
display(input_table(planned))
print("Emergency case:")
display(input_table(sc.emergency_case()))
"""))

    cells.append(code("""
# The plan made at 07:00, without the emergency.
plan = model.solve_day(planned, W1, W2, tie_break_delay=True)

# (a) Emergency known before the day: re-solve the whole day.
full_day = sc.day_with_emergency()
before = model.solve_day(full_day, W1, W2, tie_break_delay=True)

# (b) Emergency known at 11:00: lock what already happened, re-plan the rest.
now = sc.EMERGENCY_ARRIVAL_SLOT
locks = sc.mid_day_locks(plan.starts, now)
print("Already done or in progress at 11:00 (locked):", locks)
midday = model.solve_day(full_day, W1, W2, locked_starts=locks, no_new_starts_before=now,
                         tie_break_delay=True)
assert not check_schedule(full_day, midday.starts, locks, now)

pd.DataFrame([summary_row("Original plan (no emergency)", plan),
              summary_row("(a) Emergency known before the day", before),
              summary_row("(b) Emergency known at 11:00", midday)]).set_index("Case")
"""))

    cells.append(code("""
plot_schedules(
    [("Original plan (no emergency)", planned, plan),
     ("(a) Emergency known before the day", full_day, before),
     ("(b) Emergency known at 11:00", full_day, midday)],
    past_until={"(b) Emergency known at 11:00": now - 1},
);
"""))

    cells.append(code("""
# Side by side: where each surgery ended up in the three cases (0 = postponed).
pd.DataFrame({"Original plan": plan.starts, "(a) known before": before.starts,
              "(b) known at 11:00": midday.starts}).fillna(0).astype(int)
"""))

    cells.append(md("""
**What we see in the emergency scenario**

* **(a) Known before the day:** the emergency goes into **slot 3, on time**. To make room, the
  priority-2 biopsy is postponed; the cardiac case (priority 4, fixed at slot 4) and the hernia stay.
* **(b) Known at 11:00:** slots 1 and 2 are already used. With slot 4 taken by the fixed cardiac case,
  using slot 3 as well would make slots 1-4 four busy slots in a row, which the fatigue rule forbids.
  The emergency therefore moves to **slot 5 (15:00), two slots late**, and the hernia is postponed instead.
* The model could have done the emergency on time in (b) by cancelling the cardiac case, but that gives a
  lower total priority (13 instead of 15). With our objective pair (priority, then number of surgeries)
  and soft deadlines, keeping two important cases beats doing one of them on time.
  If the hospital required emergencies to be on time, we would need a hard deadline for priority-5 cases
  or the delay objective in the pair. This is a limitation of the "P then N" choice worth mentioning in
  the report.
* Knowing about an emergency earlier is clearly better: the same day ends with **DELAY 0 instead of 2**.
"""))

    # ------------------------------------------------------------ wrap-up
    cells.append(md(f"""
## Summary

* **T1:** all three surgeries are scheduled in every run (P = 8, N = 3); the status is optimal each time,
  and our independent checker confirms every constraint.
* **Milestone 1 example:** reproduced exactly.
* **Busy days:** the fatigue rule caps the room at 4 busy slots a day; priority decides who is
  postponed; solving takes milliseconds.
* **Emergency:** re-planning works both before and during the day; late information costs lateness,
  and the "P then N" pair prefers keeping important cases over finishing the emergency on time.

The same scenarios with the other solver version are in `{other_nb}`.
"""))

    nb = nbf.v4.new_notebook()
    nb["cells"] = cells
    nb["metadata"]["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
    nb["metadata"]["language_info"] = {"name": "python"}
    return nb


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    nbf.write(build("model_pulp", "PuLP", "02_scenarios_pyomo.ipynb"), here / "01_scenarios_pulp.ipynb")
    nbf.write(build("model_pyomo", "Pyomo + HiGHS", "01_scenarios_pulp.ipynb"), here / "02_scenarios_pyomo.ipynb")
    print("Wrote 01_scenarios_pulp.ipynb and 02_scenarios_pyomo.ipynb")
