# Context for Claude Code: NETW904 Smart OR Scheduler (Milestone 2)

University optimization project (GUC, NETW904, instructor Dr. Sarah Azzam, TA Eng. Marwa Abla).
Team: Abdelrahman Elabyad (58-4464), Amr Azouz (58-21006).
**Deadline: Saturday 12 December 2026.** Deliverables go to the team's Google Drive folder:
- Formulation.pdf, only because the model changed, with the changes highlighted;
- the model code;
- Results.pdf, including the Section 5 T1 table and the stated pair "Pair: P then N".

## Decisions already confirmed by the team (do not change without asking)
- **Language:** Python only. The brief lists MATLAB/GAMS, but the team decided on Python; don't add a MATLAB/GAMS version.
- **Two versions:** `model_pulp.py` (main) and `model_pyomo.py` (Pyomo + HiGHS via `highspy`). Both must keep the same CLI and report.
- **Objective pair "P then N":** Z = w1·Priority + w2·Completed. Exactly two objectives in the official runs.
- **Deadlines are soft:** the old hard-deadline C8 was removed. DELAY = Σ max(0, start + d − 1 − D) over scheduled surgeries.
- **Fixed starts are optional:** if f > 0 and the surgery is scheduled, it must start at f.
- **Official runs:** (w1, w2) = (1,0), (0,1), (0.8,0.2), (0.2,0.8), with no tie-breaking.
- **Extra scenarios only (notebooks):** w1 = 5, w2 = 1 and `tie_break_delay=True` (least-late schedule among best-Z ties).
- **Scenario inputs:** official test cases are `instances/<ID>.txt` (columns `d D w r f`). Extra scenarios are defined in Python in `scenarios.py`.
- **Notebooks:** two separate ones (PuLP, Pyomo), generated from `notebooks/build_notebooks.py`.
- **Charts:** tables plus a schedule chart (matplotlib), not saved to files.
- **Extra scenarios:** busy days of 6/8/10/12 requests, and an emergency arrival both before the day and mid-day at 11:00, with the past locked.

## Hard requirements from the brief
- `python model_pulp.py T1 1 0` (defaults T1, 1, 0) must print exactly:
  `INSTANCE:`, `STATUS: optimal|other`, `WEIGHTS: w1=.., w2=..`, `PRIORITY:`, `COMPLETED:`, `DELAY:`, `Z:`,
  then one `SURGERY <name>: start=<slot or 0>` line per surgery, in file order.
- The same file must run any test case by ID without edits (the graders use hidden test cases).
- Nothing else may be printed. `scheduler_core.quiet_solver_output()` hides the HiGHS banner; keep it.

## How to verify after any change
```bash
python check_models.py                         # must end with "N/N runs passed"
python run_official_tests.py T1 --backend both # Z must match between versions
```
Expected T1 values: PRIORITY 8 and COMPLETED 3 in all four runs, with Z = 8, 3, 7, 4.
DELAY and start slots may vary: the ties are expected because delay isn't in the objective.

## Known quirks
- PuLP 4 changed its API (`prob.add_variable`, `solve()` returns a stats object). `model_pulp.py` has a small compatibility layer for PuLP 4 and 2.x; keep it.
- HiGHS 1.16's presolve can fail on the tie-break step. That step therefore runs with presolve off and falls back to the first answer if anything looks wrong.

## Style
- Comments should read like a student explaining the code to a teammate: plain, friendly, explaining *why*.
- Constraint labels in code match the formulation numbering: C1–C10, with C8 marked REMOVED and C7 marked UPDATED.

## Deliverables
- `report/Formulation.pdf` and `report/Results.pdf` are built from the `.tex` files next to them (pdflatex, run twice).
  Formulation is based on our M1 PDF (`Milestone Description/surgical_scheduler_milestone1.pdf`), with changes in yellow boxes.
  Results numbers come from `model_pulp.py` and the notebooks; if the model changes, update both PDFs.
- Language is settled: Python (team decision), no MATLAB/GAMS version.
- Dependencies live in `.venv` (`.venv/Scripts/python`).

## Still open (not done yet)
- Upload the PDFs and code to the Google Drive folder, share it as "can edit", and email the link to the TA.
