"""Generated module: profiling (split from blood_anything.py)."""
from pathlib import Path
import json
import os
import pstats
import sys
from blood_anything_lib.config import (STATE_DIR, __version__)
from blood_anything_lib.recorders.adapter import (run_command)
from blood_anything_lib.scan import (discover_units)


def profile_workload(project, workload, timeout=60):
    if not workload:
        raise SystemExit("profile needs a workload command after --")
    interpreter = Path(workload[0]).name
    if not interpreter.startswith("python"):
        raise SystemExit("workload must start with python3 for profiling; pass --unit module:func instead")
    if len(workload) < 2:
        raise SystemExit("workload needs a script or -m module")
    profile_file = project / STATE_DIR / "profile.out"
    profile_file.parent.mkdir(parents=True, exist_ok=True)
    command = [workload[0], "-m", "cProfile", "-o", str(profile_file), *workload[1:]]
    completed = run_command(command, project, timeout)
    if completed.returncode != 0:
        sys.stderr.write(completed.stdout + completed.stderr)
        raise SystemExit(f"workload failed with exit code {completed.returncode}")
    try:
        stats = pstats.Stats(str(profile_file))
    finally:
        profile_file.unlink(missing_ok=True)
    project_real = str(project.resolve())
    candidates = []
    total_tottime = 0.0
    for (filename, _line, funcname), (_cc, _nc, tottime, _ct, _callers) in stats.stats.items():
        total_tottime += tottime
        resolved = str(Path(filename).resolve())
        if not resolved.startswith(project_real + os.sep):
            continue
        candidates.append((tottime, resolved, funcname))
    candidates.sort(reverse=True)
    units = discover_units(project)
    matched = []
    for tottime, filename, funcname in candidates:
        for unit in units:
            if (unit["func"] == funcname or unit.get("method") == funcname) and str((project / unit["file"]).resolve()) == filename:
                matched.append({"unit": unit, "tottime": tottime, "func": funcname, "file": unit["file"]})
                break
    return matched, total_tottime


def profile_hot_candidates(project, workload, timeout=60):
    matched, _total = profile_workload(project, workload, timeout)
    return matched


def profile_hot(project, workload, timeout=60):
    matched = profile_hot_candidates(project, workload, timeout)
    if matched:
        return matched[0]["unit"]
    raise SystemExit("no project function found in profile; pass --unit module:func")


def cmd_profile(args):
    project = Path(args.project).resolve()
    matched = profile_hot_candidates(project, args.workload, args.timeout)
    total = sum(item["tottime"] for item in matched) or 1.0
    limit = getattr(args, "limit", 10) or 10
    rows = []
    for item in matched[:limit]:
        unit = item["unit"]
        rows.append({
            "key": unit["key"],
            "file": unit["file"],
            "line": unit.get("line"),
            "func": item["func"],
            "time_ms": round(item["tottime"] * 1000, 3),
            "percent": round(item["tottime"] / total * 100, 1),
        })
    payload = {"project": str(project), "tool_version": __version__, "workload": args.workload, "units": rows}
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    if not rows:
        print("profile: no project functions matched the workload")
        return 0
    for row in rows:
        print(f"{row['time_ms']:9.3f} ms  {row['percent']:5.1f}%  {row['key']}  {row['file']}:{row['line']}")
    return 0
