"""
plotting.py
-----------
Tables and the schedule chart used by the notebooks. Nothing here is needed
to run the official tests, so the graders only need PuLP (or Pyomo) installed,
not pandas or matplotlib.

The chart is a one-lane timeline of the operating room: one box per surgery,
coloured by priority (light blue = optional ... dark blue = life-threatening),
free slots hatched in grey, and a "late +k" note on surgeries that finish
after their deadline.
"""

from __future__ import annotations

import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.patches import FancyBboxPatch, Patch

from scheduler_core import (
    N_SLOTS, SLOTS, SLOT_TIMES, SolveResult, Surgery, delay_if_started, fmt, occupancy,
)

# Colours: one blue ramp for priority 1..5 (checked to stay readable and
# colour-blind friendly as an ordered scale), plus neutral greys for the rest.
PRIORITY_COLOURS = {1: "#84b9f3", 2: "#519ced", 3: "#257de0", 4: "#1b64be", 5: "#0f4a96"}
TEXT_DARK = "#191919"
TEXT_MUTED = "#666666"
FREE_FILL = "#f2f2f2"
FREE_EDGE = "#c8c8c8"
PAST_FILL = "#e6e6e6"


def _priority_colour(p) -> str:
    """Map any priority (even 2.5) to the nearest of the five ramp steps."""
    return PRIORITY_COLOURS[min(5, max(1, int(round(float(p)))))]


def _label_ink(p) -> str:
    """White text on the dark blues, dark text on the light ones."""
    return "white" if round(float(p)) >= 3 else TEXT_DARK


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------

def input_table(surgeries: list[Surgery]) -> pd.DataFrame:
    """The day's requests, in the same columns as the instance files (with readable headers)."""
    return pd.DataFrame(
        [{"Surgery": s.name, "Duration d (slots)": s.d, "Deadline D": s.D, "Priority w": s.p,
          "Ready r": s.r, "Fixed start f": s.f if s.f else "-"} for s in surgeries]
    ).set_index("Surgery")


def surgery_table(surgeries: list[Surgery], result: SolveResult) -> pd.DataFrame:
    """One row per surgery: when it runs, whether it is late, or that it was postponed."""
    rows = []
    for s in surgeries:
        j = result.starts.get(s.name, 0)
        if j:
            late = delay_if_started(s, j)
            rows.append({"Surgery": s.name, "Priority": s.p, "Start": j, "End": j + s.d - 1,
                         "Time": f"{SLOT_TIMES[j][:2]}:00-{SLOT_TIMES[j + s.d - 1][-2:]}:00",
                         "Deadline": s.D, "Delay (slots)": late,
                         "Outcome": "on time" if late == 0 else f"late by {late}"})
        else:
            rows.append({"Surgery": s.name, "Priority": s.p, "Start": 0, "End": "-", "Time": "-",
                         "Deadline": s.D, "Delay (slots)": "-", "Outcome": "postponed (not today)"})
    return pd.DataFrame(rows).set_index("Surgery")


def slot_table(surgeries: list[Surgery], result: SolveResult) -> pd.DataFrame:
    """Slot-by-slot view of the room, like the schedule table in our Milestone 1 report."""
    occ = occupancy(surgeries, result.starts)
    return pd.DataFrame(
        {f"Slot {j}": {"Time": SLOT_TIMES[j], "Room": (occ[j][0] if occ[j] else "free")} for j in SLOTS}
    )


def summary_row(label: str, result: SolveResult) -> dict:
    """The report numbers as a dict, handy for building comparison tables."""
    return {"Case": label, "Status": result.status, "w1": fmt(result.w1), "w2": fmt(result.w2),
            "PRIORITY": fmt(result.priority), "COMPLETED": result.completed,
            "DELAY": result.delay, "Z": fmt(result.z),
            "Solve time (ms)": round(1000 * result.solve_seconds, 1)}


# ---------------------------------------------------------------------------
# The schedule chart
# ---------------------------------------------------------------------------

def plot_schedule(surgeries: list[Surgery], result: SolveResult, title: str = "",
                  ax=None, past_until: int | None = None, show_legend: bool = True):
    """Draw the day as a one-lane timeline.

    past_until  if given (e.g. 2), slots 1..past_until are shaded as "already
                happened" -- used for the mid-day emergency re-plan.
    """
    if ax is None:
        fig, ax = plt.subplots(figsize=(9.5, 2.5))
    else:
        fig = ax.figure

    occ = occupancy(surgeries, result.starts)
    by_name = {s.name: s for s in surgeries}
    gap = 0.03          # small white gap between neighbouring boxes so they don't merge

    # Free slots first (hatched grey), so it's obvious where the team rests.
    for j in SLOTS:
        if not occ[j]:
            ax.add_patch(FancyBboxPatch((j - 0.5 + gap, 0.15), 1 - 2 * gap, 0.7,
                                        boxstyle="round,pad=0,rounding_size=0.04",
                                        facecolor=FREE_FILL, edgecolor=FREE_EDGE, hatch="///", linewidth=0.8))
            ax.text(j, 0.5, "free", ha="center", va="center", fontsize=9, color=TEXT_MUTED)

    # One box per scheduled surgery, spanning all of its slots.
    for name, j0 in result.starts.items():
        if not j0:
            continue
        s = by_name[name]
        x0, width = j0 - 0.5 + gap, s.d - 2 * gap
        ax.add_patch(FancyBboxPatch((x0, 0.15), width, 0.7, boxstyle="round,pad=0,rounding_size=0.04",
                                    facecolor=_priority_colour(s.p), edgecolor="white", linewidth=2))
        late = delay_if_started(s, j0)
        label = f"{name}\npriority {fmt(s.p)}"
        if late:
            label += f" · late +{late}"
        ax.text(x0 + width / 2, 0.5, label, ha="center", va="center", fontsize=9,
                color=_label_ink(s.p), linespacing=1.3)

    # Shade the past for the mid-day re-plan.
    if past_until:
        ax.axvspan(0.5, past_until + 0.5, color=PAST_FILL, alpha=0.55, zorder=3, linewidth=0)
        ax.axvline(past_until + 0.5, color=TEXT_DARK, linestyle="--", linewidth=1.2, zorder=4)
        ax.text(past_until + 0.55, 0.97, "re-plan from here", fontsize=8.5, color=TEXT_DARK,
                va="top", ha="left", zorder=5)

    # Axes: slots with their clock times; no y axis (there's only one room).
    ax.set_xlim(0.5, N_SLOTS + 0.5)
    ax.set_ylim(0, 1)
    ax.set_xticks(SLOTS)
    ax.set_xticklabels([f"Slot {j}\n{SLOT_TIMES[j]}" for j in SLOTS], fontsize=9, color=TEXT_MUTED)
    ax.set_yticks([])
    for side in ("left", "right", "top"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(FREE_EDGE)
    ax.tick_params(axis="x", length=0)

    postponed = [s.name for s in surgeries if not result.starts.get(s.name)]
    subtitle = (f"PRIORITY {fmt(result.priority)} · COMPLETED {result.completed} · "
                f"DELAY {result.delay} · Z {fmt(result.z)} (w1={fmt(result.w1)}, w2={fmt(result.w2)})")
    if postponed:
        subtitle += f"\nPostponed: {', '.join(postponed)}"
    ax.set_title((title + "\n" if title else "") + subtitle, loc="left", fontsize=10, color=TEXT_DARK)

    if show_legend:
        handles = [Patch(facecolor=PRIORITY_COLOURS[k], label=f"priority {k}") for k in range(1, 6)]
        handles.append(Patch(facecolor=FREE_FILL, edgecolor=FREE_EDGE, hatch="///", label="free slot"))
        ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.32), ncol=6,
                  frameon=False, fontsize=8.5, handlelength=1.2, labelcolor=TEXT_MUTED)
    fig.tight_layout()
    return ax


def plot_schedules(cases: list[tuple[str, list[Surgery], SolveResult]], past_until: dict | None = None):
    """Several schedules stacked under each other (same slots, easy to compare)."""
    fig, axes = plt.subplots(len(cases), 1, figsize=(9.5, 2.35 * len(cases) + 0.4))
    axes = [axes] if len(cases) == 1 else list(axes)
    for k, (ax, (title, surgeries, result)) in enumerate(zip(axes, cases)):
        plot_schedule(surgeries, result, title, ax=ax,
                      past_until=(past_until or {}).get(title), show_legend=(k == len(cases) - 1))
    fig.tight_layout()
    return fig
