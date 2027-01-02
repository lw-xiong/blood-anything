"""Generated module: commands.mutate (split from blood_anything.py)."""
from pathlib import Path
import json
import shutil
import subprocess
import tempfile
from blood_anything_lib.compiler import (blood_bin)
from blood_anything_lib.config import (SCHEMA, __version__)
from blood_anything_lib.gate.tests import (any_needing_functions, failing_functions, tests_text, unported_units)
from blood_anything_lib.state import (load_state)


def mutable_positions(port_text):
    mask = [True] * len(port_text)
    index = 0
    while index < len(port_text):
        ch = port_text[index]
        if ch in ('"', "'"):
            quote = ch
            mask[index] = False
            index += 1
            while index < len(port_text):
                mask[index] = False
                if port_text[index] == "\\" and index + 1 < len(port_text):
                    mask[index + 1] = False
                    index += 2
                    continue
                if port_text[index] == quote:
                    index += 1
                    break
                index += 1
            continue
        if port_text.startswith("//", index):
            while index < len(port_text) and port_text[index] != "\n":
                mask[index] = False
                index += 1
            continue
        index += 1
    return mask


def mutation_candidates(port_text):
    mask = mutable_positions(port_text)
    pairs = [
        (" == ", " != "), (" != ", " == "), (" <= ", " < "), (" >= ", " > "),
        (" < ", " <= "), (" > ", " >= "), (" && ", " || "), (" || ", " && "),
        (" + ", " - "), (" - ", " + "), (" * ", " / "), (" / ", " * "), (" % ", " * "),
    ]
    candidates = []
    for old, new in pairs:
        start = 0
        while True:
            index = port_text.find(old, start)
            if index < 0:
                break
            if not all(mask[index:index + len(old)]):
                start = index + len(old)
                continue
            line = port_text.count("\n", 0, index) + 1
            mutated = port_text[:index] + new + port_text[index + len(old):]
            candidates.append((f"line {line}: {old.strip()} -> {new.strip()}", mutated))
            start = index + len(old)
    return candidates


def cmd_mutate(args):
    project = Path(args.project).resolve()
    state = load_state(project)
    if state.get("schema") != SCHEMA:
        print("mutate failed: state schema is old; run transfuse --refresh")
        return 1
    port_path = project / "blood/port.blood"
    if not port_path.exists():
        print("mutate failed: blood/port.blood missing")
        return 1
    port_text = port_path.read_text()
    unported = unported_units(port_text, state)
    if unported:
        print("mutate failed: unported units remain; run gate first")
        return 1
    baseline_tests = tests_text(state, any_needing_functions(port_text), failing_functions(port_text))
    candidates = mutation_candidates(port_text)
    limit = max(1, args.limit)
    candidates = candidates[:limit]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        blood_dir = root / "blood"
        shutil.copytree(project / "blood", blood_dir)
        (blood_dir / "port_tests.blood").write_text(baseline_tests)
        (blood_dir / "port.blood").write_text(port_text)
        try:
            baseline = subprocess.run([blood_bin(), "test"], cwd=blood_dir, capture_output=True, text=True, timeout=args.timeout)
        except subprocess.TimeoutExpired:
            print("mutate failed: baseline blood test timed out")
            return 1
        if baseline.returncode != 0:
            print("mutate failed: baseline port does not pass recorded tests")
            return 1
        survivors = []
        killed = 0
        for index, (label, mutated) in enumerate(candidates):
            (blood_dir / "port.blood").write_text(mutated)
            try:
                completed = subprocess.run([blood_bin(), "test"], cwd=blood_dir, capture_output=True, text=True, timeout=args.timeout)
                if completed.returncode == 0:
                    survivors.append(label)
                else:
                    killed += 1
            except subprocess.TimeoutExpired:
                killed += 1
        report = {
            "mutants": len(candidates),
            "total_available": len(mutation_candidates(port_text)),
            "killed": killed,
            "survived": len(survivors),
            "survivors": survivors,
            "passed": len(survivors) == 0,
            "tool_version": __version__,
        }
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"mutation: {report['killed']}/{report['mutants']} mutants killed, {report['survived']} survived")
        for label in survivors:
            print(f"  survivor: {label}")
    return 0 if report["passed"] else 1
