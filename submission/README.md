# Smart OR Scheduler (NETW904, Milestone 2)

Team: Abdelrahman Elabyad (58-4464) and Amr Azouz (58-21006)

This project schedules one operating room for one day: 5 slots of 2 hours, from 07:00 to 17:00.
Given the day's list of surgeries, the model decides which ones to perform and in which slots.
It is written in Python, in two independent versions that give the same objective values:

| Version | File | Solver |
|---|---|---|
| Main | `model_pulp.py` | PuLP (HiGHS on PuLP 4.x, CBC on PuLP 2.x) |
| Second | `model_pyomo.py` | Pyomo + HiGHS (`pip install highspy`) |

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows (on macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
```

Running the official tests only needs `pulp` and `highspy`. Pyomo is only needed for the second version, and pandas, matplotlib and Jupyter only for the notebooks.

## Running a test case (the brief's interface)

```bash
python model_pulp.py T1 1 0          # same as the brief's run_model('T1', 1, 0)
python model_pulp.py T1 0.8 0.2
python model_pulp.py                 # defaults: T1, w1 = 1, w2 = 0
python model_pulp.py --inst T1 --w1 0.2 --w2 0.8
python model_pyomo.py T1 1 0         # same interface, second version
```

The script reads `instances/<ID>.txt` (columns `d D w r f`, with `f = 0` meaning no fixed start) and prints the report in the brief's exact format:

```
INSTANCE: T1
STATUS: optimal
WEIGHTS: w1=1, w2=0
PRIORITY: 8
COMPLETED: 3
DELAY: 6
Z: 8
SURGERY A: start=3
SURGERY B: start=5
SURGERY C: start=1
```

To add a new test case, drop `T2.txt` into `instances/` and run `python model_pulp.py T2 1 0`. The code doesn't need any edits.

## The four official runs and the Results.pdf table

```bash
python run_official_tests.py                   # T1, PuLP version
python run_official_tests.py T1 --backend both # both versions, plus a comparison
```

This prints the four reports (w = (1,0), (0,1), (0.8,0.2), (0.2,0.8)) and saves
`results/<ID>_<backend>.csv` and `.md`. Both files use the same layout as the Section 5 table in the brief.

## Checking the models

```bash
python check_models.py           # about 280 runs, a few seconds
python check_models.py --quick
```

The checker compares both versions against a brute-force search, which tries every possible schedule, on 60 random days and on edge cases:
- an empty day;
- a surgery longer than the day;
- a fixed start before the patient is ready;
- two clashing fixed surgeries;
- decimal priorities;
- a day with 10 requests.

Every schedule is also re-checked by an independent constraint checker, `scheduler_core.check_schedule`.

## Notebooks (extra scenarios for the discussion of results)

- `notebooks/01_scenarios_pulp.ipynb` uses the PuLP version.
- `notebooks/02_scenarios_pyomo.ipynb` runs the same scenarios with the Pyomo version.

Each notebook covers:
1. T1 with the four official runs: reports, the result table and schedule charts.
2. The Milestone 1 example, which reproduces the schedule in our report.
3. Busy days with 6, 8, 10 and 12 requests: what gets postponed, and how long solving takes.
4. An emergency arrival, both known before the day starts and arriving at 11:00 with the past locked.

Both notebooks are generated from `notebooks/build_notebooks.py`. Edit the template there to change both at once.

## The model (what changed since Milestone 1)

Objective pair **P then N**: Z = w1 · Priority + w2 · Completed.
Variables: X[i,j] (surgery i occupies slot j) and Y[i,j] (surgery i starts in slot j), both binary.

| # | Constraint | Status |
|---|---|---|
| C1 | at most one surgery per slot | unchanged |
| C2 | X[i,j] ≤ R[i,j] (patient readiness) | unchanged |
| C3 | a start at j fills slots j..j+d−1 | unchanged |
| C4 | at most one start per surgery | unchanged |
| C5 | busy slots = d × (started) | unchanged |
| C6 | at most 3 busy slots in every 4 consecutive slots | unchanged |
| C7 | fixed surgery: may only start at f | **UPDATED**: it may now stay unscheduled (it was mandatory) |
| C8 | hard deadline | **REMOVED**: deadlines are soft and only reported as DELAY |
| C9 | start late enough to finish within the day | unchanged |
| C10 | binary variables | unchanged |

DELAY = Σ max(0, end slot − D) over the scheduled surgeries. This matches the brief's sample report.

## Things worth knowing

- **DELAY can differ between runs and versions.** Our pair doesn't include delay, so when several schedules share the best Z the solver may return any of them. Z, PRIORITY and COMPLETED always agree. This is also why T1 Run 1 shows DELAY 6 here and 4 in the brief's sample, although Z = 8 in both.
- **The tie-break is used in the extra scenarios only.** The notebooks pass `tie_break_delay=True`, which picks the least-late schedule among those with the best Z. The official runs never use it, so the model uses exactly two objectives, as the brief requires.
- **Extra-scenario weights are w1 = 5, w2 = 1 (priority first).** The official runs use the brief's four settings.
- **The HiGHS banner is hidden.** HiGHS prints a copyright banner on its first solve, and `quiet_solver_output()` hides it so the report format stays exact.

## Files

| File | What it does |
|---|---|
| `scheduler_core.py` | Shared, solver-free parts: reading instances, R matrix, DELAY/Z, report printing, independent checker |
| `model_pulp.py` | Main model (PuLP) and command-line entry point |
| `model_pyomo.py` | Second model (Pyomo + HiGHS) and command-line entry point |
| `run_official_tests.py` | Four official runs, results table for Results.pdf |
| `check_models.py` | Brute-force and edge-case test bench |
| `scenarios.py` | Extra test days, written in Python |
| `plotting.py` | Tables and schedule charts for the notebooks |
| `instances/T1.txt` | The official test case |
| `notebooks/` | The two scenario notebooks and their builder |
| `report/Formulation.pdf` | Updated formulation, with the changes since Milestone 1 highlighted (source: `.tex` next to it) |
| `report/Results.pdf` | Pair line, filled Section 5 T1 table, the four reports and the discussion (source: `.tex` next to it) |

To rebuild the PDFs, run `pdflatex Formulation.tex` and `pdflatex Results.tex` twice inside `report/`.
