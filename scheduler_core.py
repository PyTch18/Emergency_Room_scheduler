"""
scheduler_core.py
-----------------
The shared, solver-independent part of our Smart OR Scheduler (NETW904 project).

Both model versions (model_pulp.py and model_pyomo.py) import from here, so the
things that must be *identical* in both live in one place:

  * the fixed settings of the day (5 slots, the fatigue rule, ...),
  * reading a test case such as instances/T1.txt,
  * the readiness matrix R and the "valid start" rule,
  * how we compute PRIORITY, COMPLETED, DELAY and Z from a schedule,
  * printing the report in the exact format the brief asks for,
  * an independent checker that re-verifies every constraint of a schedule.

Nothing in this file talks to a solver. That way, if the two solvers ever
disagree, we know the difference comes from the models, not from the
bookkeeping around them.
"""

from __future__ import annotations

import contextlib
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path


# ---------------------------------------------------------------------------
# Fixed settings (Section 2 of the submission brief -- these never change)
# ---------------------------------------------------------------------------

N_SLOTS = 5                 # T: the day 07:00-17:00 is cut into 5 slots of 2 hours
FATIGUE_WINDOW = 4          # look at every block of 4 consecutive slots ...
FATIGUE_MAX_BUSY = 3        # ... and allow at most 3 busy slots inside it

SLOTS = list(range(1, N_SLOTS + 1))   # [1, 2, 3, 4, 5], handy for loops

# Only used to make tables and charts easier to read.
SLOT_TIMES = {1: "07-09", 2: "09-11", 3: "11-13", 4: "13-15", 5: "15-17"}


# ---------------------------------------------------------------------------
# The data we work with
# ---------------------------------------------------------------------------

@dataclass
class Surgery:
    """One surgical request, i.e. one row of an instance file.

    The column names follow the brief's file format (d D w r f):
        d = duration in slots
        D = deadline slot (soft: finishing later is allowed, it just counts as delay)
        w = priority weight (5 = life-threatening ... 1 = optional)
        r = readiness slot (earliest slot the patient can be operated on)
        f = fixed start slot, 0 means "no fixed start"
    We store the priority as `p` to match our formulation (p_i).
    """
    name: str
    d: int
    D: int
    p: float
    r: int
    f: int = 0

    @property
    def is_fixed(self) -> bool:
        return self.f > 0


@dataclass
class SolveResult:
    """Everything we want to know after solving one run.

    `starts` maps each surgery name to its start slot, with 0 meaning
    "not scheduled today" (exactly how the brief wants it printed).
    """
    status: str                       # "optimal" or "other"
    starts: dict[str, int]
    priority: float                   # P: total priority of scheduled surgeries
    completed: int                    # N: how many surgeries were scheduled
    delay: int                        # D: total slots finished past the deadlines
    z: float                          # value of the objective we optimized
    w1: float
    w2: float
    solve_seconds: float = 0.0
    backend: str = ""
    raw_status: str = ""              # the solver's own wording, for debugging
    extra: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Reading a test case
# ---------------------------------------------------------------------------

def _to_number(text: str):
    """Turn '2' into 2 and '2.5' into 2.5 (instance files are plain text)."""
    value = float(text)
    return int(value) if value.is_integer() else value


def read_instance(instance_id: str, folder: str | Path = "instances") -> list[Surgery]:
    """Load instances/<ID>.txt, e.g. read_instance("T1").

    The file looks like this (columns separated by any amount of whitespace):

        d D w r f
        A 2 2 5 2 0
        B 1 1 1 2 0

    The header names the columns, every other row starts with the surgery
    name. We look the columns up *by name* (and case-sensitively, because
    'd' and 'D' are different columns), so the order of the columns in the
    file doesn't matter. Blank lines and lines starting with '#' are skipped.
    """
    path = Path(folder) / f"{instance_id}.txt"
    if not path.exists():
        # Be forgiving if someone passes "T1.txt" instead of "T1".
        alt = Path(folder) / instance_id
        if alt.exists():
            path = alt
        else:
            raise FileNotFoundError(f"Could not find the instance file {path}")

    lines = [ln.strip() for ln in path.read_text().splitlines()]
    lines = [ln for ln in lines if ln and not ln.startswith("#")]
    if not lines:
        return []   # an empty day is still a valid (if boring) test case

    header = lines[0].split()
    rows = [ln.split() for ln in lines[1:]]

    # The brief's header has no name for the first column ("d D w r f").
    # If someone adds one (e.g. "name d D w r f"), we simply drop it.
    if rows and len(header) == len(rows[0]):
        header = header[1:]

    needed = ["d", "D", "w", "r", "f"]
    missing = [c for c in needed if c not in header]
    if missing:
        raise ValueError(f"{path}: header is missing column(s) {missing}; found {header}")
    col = {name: header.index(name) + 1 for name in needed}   # +1 skips the name column

    surgeries = []
    for row in rows:
        if len(row) < len(header) + 1:
            raise ValueError(f"{path}: row {row} has fewer values than the header")
        surgeries.append(rows_to_surgery(
            name=row[0],
            d=row[col["d"]], D=row[col["D"]], p=row[col["w"]],
            r=row[col["r"]], f=row[col["f"]],
        ))
    return surgeries


def rows_to_surgery(name, d, D, p, r, f=0) -> Surgery:
    """Build one Surgery and sanity-check it (used for files and for Python-defined scenarios)."""
    s = Surgery(name=str(name), d=int(_to_number(str(d))), D=int(_to_number(str(D))),
                p=_to_number(str(p)), r=int(_to_number(str(r))), f=int(_to_number(str(f))))
    if s.d < 1:
        raise ValueError(f"Surgery {s.name}: duration must be at least 1 slot (got {s.d})")
    if s.r < 1:
        raise ValueError(f"Surgery {s.name}: readiness slot must be at least 1 (got {s.r})")
    if s.f < 0:
        raise ValueError(f"Surgery {s.name}: fixed start must be 0 (none) or a slot number (got {s.f})")
    return s


def make_day(rows) -> list[Surgery]:
    """Quick way to write a day directly in Python, one tuple per surgery:

        make_day([("A", 2, 2, 5, 2, 0),     # name, d, D, priority, r, f
                  ("B", 1, 1, 1, 2, 0)])
    """
    return [rows_to_surgery(*row) for row in rows]


# ---------------------------------------------------------------------------
# Parameters that are computed before the solver runs
# ---------------------------------------------------------------------------

def readiness(s: Surgery, j: int) -> int:
    """R_ij from the formulation: 1 if the patient is ready in slot j, otherwise 0."""
    return 1 if j >= s.r else 0


def last_valid_start(s: Surgery) -> int:
    """Latest slot a surgery can start and still finish inside the day (C9).

    A 2-slot surgery can start at slot 4 at the latest (slots 4-5).
    If the surgery is longer than the whole day this is <= 0, which means
    it can never be scheduled.
    """
    return N_SLOTS - s.d + 1


def delay_if_started(s: Surgery, j: int) -> int:
    """How many slots surgery s finishes past its deadline if it starts in slot j.

    It ends in slot j + d - 1, so the delay is max(0, j + d - 1 - D).
    Example from the brief: A (d=2, D=2) starting at slot 4 ends in slot 5,
    so it is 3 slots late.
    """
    return max(0, j + s.d - 1 - s.D)


def fatigue_windows() -> list[list[int]]:
    """All blocks of 4 consecutive slots. With 5 slots that's [1..4] and [2..5]."""
    return [list(range(t, t + FATIGUE_WINDOW)) for t in range(1, N_SLOTS - FATIGUE_WINDOW + 2)]


# ---------------------------------------------------------------------------
# Turning a schedule into the numbers the report needs
# ---------------------------------------------------------------------------

def evaluate(surgeries: list[Surgery], starts: dict[str, int], w1: float, w2: float) -> dict:
    """Compute P, N, DELAY and Z for a schedule given as {name: start slot (0 = not scheduled)}.

    We recompute these from the start slots instead of trusting the solver's
    objective value, so tiny floating-point leftovers (like 7.999999) never
    end up in the printed report.
    """
    scheduled = [s for s in surgeries if starts.get(s.name, 0) > 0]
    priority = sum(s.p for s in scheduled)
    completed = len(scheduled)
    delay = sum(delay_if_started(s, starts[s.name]) for s in scheduled)
    # Our pair is "P then N": w1 goes with priority, w2 with the number of surgeries.
    z = w1 * priority + w2 * completed
    return {"priority": priority, "completed": completed, "delay": delay, "z": z}


def occupancy(surgeries: list[Surgery], starts: dict[str, int]) -> dict[int, list[str]]:
    """Which surgeries sit in each slot, e.g. {1: ['C'], 2: ['B'], 3: [], ...}."""
    occ = {j: [] for j in SLOTS}
    for s in surgeries:
        j0 = starts.get(s.name, 0)
        if j0 > 0:
            for j in range(j0, j0 + s.d):
                occ.setdefault(j, []).append(s.name)
    return occ


def check_schedule(surgeries: list[Surgery], starts: dict[str, int],
                   locked_starts: dict[str, int] | None = None,
                   no_new_starts_before: int | None = None) -> list[str]:
    """Re-check every constraint by hand, without any solver.

    Returns a list of human-readable problems; an empty list means the
    schedule is feasible. We run this after every solve, which is our own
    "is the solver really giving us a valid schedule?" safety net.
    """
    problems = []
    occ = occupancy(surgeries, starts)

    for s in surgeries:
        j0 = starts.get(s.name, 0)
        if j0 == 0:
            continue
        if j0 < s.r:
            problems.append(f"{s.name} starts at {j0} before the patient is ready (r={s.r})")
        if j0 > last_valid_start(s):
            problems.append(f"{s.name} starts at {j0} and would run past the end of the day")
        if s.is_fixed and j0 != s.f:
            problems.append(f"{s.name} is fixed to slot {s.f} but starts at {j0}")

    for j, names in occ.items():
        if j not in SLOTS and names:
            problems.append(f"slot {j} is outside the day but used by {names}")
        if len(names) > 1:
            problems.append(f"slot {j} is shared by {names} (only one room)")

    for window in fatigue_windows():
        busy = sum(1 for j in window if occ.get(j))
        if busy > FATIGUE_MAX_BUSY:
            problems.append(f"slots {window[0]}-{window[-1]} have {busy} busy slots (max {FATIGUE_MAX_BUSY})")

    # Extra rules used only by the mid-day emergency scenario.
    for name, slot in (locked_starts or {}).items():
        if starts.get(name, 0) != slot:
            problems.append(f"{name} was already started at slot {slot} and must keep that start")
    if no_new_starts_before:
        for s in surgeries:
            j0 = starts.get(s.name, 0)
            if 0 < j0 < no_new_starts_before and (locked_starts or {}).get(s.name) != j0:
                problems.append(f"{s.name} starts at {j0}, but new starts are only allowed from slot {no_new_starts_before}")
    return problems


# ---------------------------------------------------------------------------
# Printing the report (Section 4 of the brief -- the format must match exactly)
# ---------------------------------------------------------------------------

def fmt(x) -> str:
    """Print 8 as '8' (not '8.0') and 0.8 as '0.8', without float noise."""
    x = float(x)
    if abs(x - round(x)) < 1e-9:
        return str(int(round(x)))
    return f"{x:.6f}".rstrip("0").rstrip(".")


def format_report(instance_id: str, result: SolveResult, surgeries: list[Surgery]) -> str:
    """Build the report text, one value per line, exactly like the brief's Sample 1."""
    lines = [
        f"INSTANCE: {instance_id}",
        f"STATUS: {result.status}",
        f"WEIGHTS: w1={fmt(result.w1)}, w2={fmt(result.w2)}",
        f"PRIORITY: {fmt(result.priority)}",
        f"COMPLETED: {result.completed}",
        f"DELAY: {result.delay}",
        f"Z: {fmt(result.z)}",
    ]
    # Surgeries are listed in the same order as in the instance file.
    for s in surgeries:
        lines.append(f"SURGERY {s.name}: start={result.starts.get(s.name, 0)}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Small helpers shared by both command-line scripts
# ---------------------------------------------------------------------------

@contextlib.contextmanager
def quiet_solver_output():
    """Temporarily silence anything the solver prints at the C level.

    HiGHS prints a copyright banner straight to the terminal the first time
    it runs, even when we ask it to be quiet. That banner would break the
    report format the graders read, so we point the operating system's
    stdout at /dev/null for the duration of the solve. (A plain Python
    redirect isn't enough because the banner comes from C++ code.)
    """
    try:
        stdout_fd = sys.stdout.fileno()
    except (AttributeError, OSError, ValueError):
        # e.g. inside Jupyter, where stdout isn't a real file: nothing to silence.
        yield
        return
    sys.stdout.flush()
    saved_fd = os.dup(stdout_fd)
    with open(os.devnull, "w") as devnull:
        os.dup2(devnull.fileno(), stdout_fd)
        try:
            yield
        finally:
            sys.stdout.flush()
            os.dup2(saved_fd, stdout_fd)
            os.close(saved_fd)


def parse_cli(argv=None, description=""):
    """Command-line arguments shared by model_pulp.py and model_pyomo.py.

    Mirrors the brief's run_model('T1', 1, 0) and the GAMS defaults
    (INST=T1, W1=1, W2=0), so all of these work:

        python model_pulp.py                 -> T1 with w1=1, w2=0
        python model_pulp.py T1 0.8 0.2
        python model_pulp.py --inst T1 --w1 0.8 --w2 0.2
    """
    import argparse

    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("inst", nargs="?", default=None, help="instance ID, e.g. T1 (default T1)")
    parser.add_argument("w1", nargs="?", type=float, default=None, help="weight of objective 1 = priority (default 1)")
    parser.add_argument("w2", nargs="?", type=float, default=None, help="weight of objective 2 = completed surgeries (default 0)")
    parser.add_argument("--inst", dest="inst_opt", default=None, help="same as the first positional argument")
    parser.add_argument("--w1", dest="w1_opt", type=float, default=None)
    parser.add_argument("--w2", dest="w2_opt", type=float, default=None)
    parser.add_argument("--instances-dir", default=None,
                        help="folder with the <ID>.txt files (default: ./instances next to this script)")
    args = parser.parse_args(argv)

    inst = args.inst_opt or args.inst or "T1"
    w1 = args.w1_opt if args.w1_opt is not None else (args.w1 if args.w1 is not None else 1.0)
    w2 = args.w2_opt if args.w2_opt is not None else (args.w2 if args.w2 is not None else 0.0)
    folder = args.instances_dir or default_instances_dir()
    return inst, w1, w2, folder


def default_instances_dir() -> Path:
    """Where to look for <ID>.txt when no folder is given.

    The brief's MATLAB/GAMS versions read 'instances/' relative to where you
    run them, so we try that first. If it isn't there (e.g. the script is run
    from another folder), we fall back to the instances/ folder next to this file.
    """
    here = Path.cwd() / "instances"
    return here if here.is_dir() else Path(__file__).resolve().parent / "instances"
