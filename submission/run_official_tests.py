"""
run_official_tests.py
---------------------
Runs the four official weight settings from the brief on one or more test
cases, prints the four reports, and fills in the Section 5 result table for
Results.pdf.

    Run 1: w1 = 1,   w2 = 0     -> priority only
    Run 2: w1 = 0,   w2 = 1     -> number of surgeries only
    Run 3: w1 = 0.8, w2 = 0.2
    Run 4: w1 = 0.2, w2 = 0.8

Examples:
    python run_official_tests.py                    # T1 with the PuLP version
    python run_official_tests.py T1 --backend pyomo
    python run_official_tests.py T1 T2 --backend both

Output:
    * the four printed reports (same format as model_pulp.py / model_pyomo.py)
    * results/<ID>_<backend>.csv and .md  -> the table laid out like the brief
      (rows = items, columns = Run 1..4), ready to copy into Results.pdf
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from scheduler_core import check_schedule, default_instances_dir, fmt, format_report, read_instance

OFFICIAL_RUNS = [("Run 1", 1.0, 0.0), ("Run 2", 0.0, 1.0), ("Run 3", 0.8, 0.2), ("Run 4", 0.2, 0.8)]


def get_backend(name: str):
    """Import the right model file only when it's needed (so PuLP users don't need Pyomo installed)."""
    if name == "pulp":
        import model_pulp
        return model_pulp
    if name == "pyomo":
        import model_pyomo
        return model_pyomo
    raise ValueError(name)


def run_instance(instance_id: str, backend_name: str, folder, out_dir: Path) -> list:
    """Do the four runs for one test case with one backend and save its table."""
    backend = get_backend(backend_name)
    surgeries = read_instance(instance_id, folder)

    results = []
    for label, w1, w2 in OFFICIAL_RUNS:
        res = backend.solve_day(surgeries, w1, w2)
        print(format_report(instance_id, res, surgeries))
        # Our own double check that the schedule really obeys every rule.
        problems = check_schedule(surgeries, res.starts)
        if problems:
            print(f"!! WARNING: schedule breaks a rule: {problems}")
        print()
        results.append((label, w1, w2, res))

    # Build the table exactly like Section 5 of the brief.
    header = ["Item"] + [f"{label} (w1={fmt(w1)}, w2={fmt(w2)})" for label, w1, w2, _ in results]
    rows = [[f"Start slot of {s.name} (0 = not scheduled)"] + [r.starts.get(s.name, 0) for *_, r in results]
            for s in surgeries]
    rows += [
        ["PRIORITY (P)"] + [fmt(r.priority) for *_, r in results],
        ["COMPLETED (N)"] + [r.completed for *_, r in results],
        ["DELAY (D)"] + [r.delay for *_, r in results],
        ["Z (value of the tested objective)"] + [fmt(r.z) for *_, r in results],
        ["Solver status (optimal/other)"] + [r.status for *_, r in results],
    ]

    out_dir.mkdir(parents=True, exist_ok=True)
    stem = out_dir / f"{instance_id}_{backend_name}"
    with open(f"{stem}.csv", "w", newline="") as fh:
        csv.writer(fh).writerows([header] + rows)
    with open(f"{stem}.md", "w") as fh:
        fh.write(f"## {instance_id} result ({backend_name}) -- Pair: P then N\n\n")
        fh.write("| " + " | ".join(header) + " |\n")
        fh.write("|" + "---|" * len(header) + "\n")
        for row in rows:
            fh.write("| " + " | ".join(str(c) for c in row) + " |\n")
    print(f"Saved {stem}.csv and {stem}.md")
    return results


def main():
    parser = argparse.ArgumentParser(description="Run the four official weight settings on test cases.")
    parser.add_argument("instances", nargs="*", default=["T1"], help="instance IDs (default: T1)")
    parser.add_argument("--backend", choices=["pulp", "pyomo", "both"], default="pulp")
    parser.add_argument("--instances-dir", default=None)
    parser.add_argument("--out", default="results", help="folder for the result tables")
    args = parser.parse_args()

    folder = args.instances_dir or default_instances_dir()
    backends = ["pulp", "pyomo"] if args.backend == "both" else [args.backend]

    for inst in args.instances:
        per_backend = {b: run_instance(inst, b, folder, Path(args.out)) for b in backends}

        # With both versions, compare them. Z, PRIORITY and COMPLETED must agree.
        # Start slots (and therefore DELAY) are allowed to differ: when several
        # schedules are equally good, each solver may return a different one.
        if len(backends) == 2:
            print(f"\nComparing PuLP and Pyomo on {inst}:")
            for (label, _, _, a), (_, _, _, b) in zip(per_backend["pulp"], per_backend["pyomo"]):
                same_z = abs(a.z - b.z) < 1e-6
                same_pn = a.priority == b.priority and a.completed == b.completed
                same_starts = a.starts == b.starts
                note = "identical schedule" if same_starts else "different but equally good schedule (tie)"
                verdict = "OK" if same_z else "MISMATCH"
                print(f"  {label}: Z {fmt(a.z)} vs {fmt(b.z)} -> {verdict}; "
                      f"P/N {'match' if same_pn else 'differ'}; {note}")


if __name__ == "__main__":
    main()
