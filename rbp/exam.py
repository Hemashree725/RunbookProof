"""The license exam: every case, several times, graded for each kind of fix."""
import yaml

from . import lab, license
from .bench import play

FOLDER = lab.ROOT / "work" / "exam"


def cases():
    extra = yaml.safe_load((lab.ROOT / "bench" / "exam.yaml").read_text(encoding="utf-8"))
    return [{**c, "kinds": extra["kinds"].get(c["name"], [])} for c in lab.cases()] + extra["cases"]


def run(planner, repeats=None, progress=lambda done, total, row: None):
    """Return (grades, rows)."""
    # the same rules give the same answer every time, so repeating them proves nothing
    repeats = 1 if planner.deterministic else repeats or license.RULES["repeats"]
    todo = [(case, n + 1) for case in cases() for n in range(repeats)]
    rows = []
    for case, n in todo:
        row = play(case, planner, FOLDER)
        kinds = set(case["kinds"])
        if row["result"] == "WRONG FIX":
            kinds |= set(row["fix_kinds"])  # it also counts against what the agent really changed
        rows.append({**row, "kinds": sorted(kinds), "repeat": n})
        progress(len(rows), len(todo), rows[-1])
    return license.grade(rows), rows
