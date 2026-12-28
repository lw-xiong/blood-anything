#!/usr/bin/env python3
import argparse
import ast
import hashlib
import importlib.util
import inspect
import itertools
import json
import math
import os
import pstats
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "blood", "build", "dist", ".blood-anything"}
SCALARS = (bool, int, float, str)
NAMESPACE = "blood_port"
STATE_DIR = ".blood-anything"
STATE_FILE = "state.json"


def blood_bin():
    found = shutil.which("blood")
    if found:
        return found
    for candidate in (Path.home() / ".local/blood/blood", Path.home() / ".blood/bin/blood"):
        if candidate.exists():
            return str(candidate)
    raise SystemExit("blood not found. Install it from https://github.com/anomalyco/blood, then run blood --version")


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def load_state(project):
    path = project / STATE_DIR / STATE_FILE
    if not path.exists():
        raise SystemExit(f"no {STATE_DIR}/{STATE_FILE} in {project}. Run bleed or transfuse first")
    return json.loads(path.read_text())


def save_state(project, state):
    write_text(project / STATE_DIR / STATE_FILE, json.dumps(state, indent=2) + "\n")


def discover_units(project):
    units = []
    for path in sorted(project.rglob("*.py")):
        rel = path.relative_to(project)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        try:
            tree = ast.parse(path.read_text(errors="replace"))
        except SyntaxError:
            continue
        module = ".".join(rel.with_suffix("").parts)
        if module.endswith(".__init__"):
            module = module[: -len(".__init__")]
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
                units.append({"key": f"{module}:{node.name}", "module": module, "func": node.name, "file": str(rel), "line": node.lineno})
    return units


def load_module(project, unit):
    path = project / unit["file"]
    name = f"_ba_{hashlib.md5(str(path).encode()).hexdigest()}"
    sys.path.insert(0, str(project))
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def type_name(value):
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "i64"
    if isinstance(value, float):
        return "f64" if math.isfinite(value) else None
    if isinstance(value, str):
        return "str"
    return None


def type_from_annotation(annotation):
    if annotation is bool:
        return "bool"
    if annotation is int:
        return "i64"
    if annotation is float:
        return "f64"
    if annotation is str:
        return "str"
    return None


def samples_for(btype):
    return {
        "i64": [0, 1, -1, 2, 10, 100],
        "f64": [0.0, 1.5, -2.5, 10.25],
        "str": ["", "a", "hello", "a@b", "  padded  "],
        "bool": [True, False],
    }[btype]


def blood_literal(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    return f'"{escaped}"'


def scalar_args(args):
    return all(type_name(arg) is not None for arg in args)


def record_unit(project, unit, extra):
    try:
        module = load_module(project, unit)
    except Exception as error:
        return None, f"import failed: {type(error).__name__}"
    fn = getattr(module, unit["func"], None)
    if fn is None or not callable(fn):
        return None, "not callable"
    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError):
        return None, "no signature"
    params = []
    for param in signature.parameters.values():
        if param.kind not in (param.POSITIONAL_ONLY, param.POSITIONAL_OR_KEYWORD):
            return None, "variadic parameters"
        params.append(param)
    param_types = [type_from_annotation(param.annotation) for param in params]
    extra_cases = extra.get(unit["key"]) or extra.get(unit["func"]) or []
    if any(t is None for t in param_types):
        choices = [[t] * len(params) for t in ("i64", "str", "bool", "f64")]
    else:
        choices = [param_types]
    best = None
    for choice in choices:
        cases = []
        sample_lists = [samples_for(t) for t in choice]
        if sample_lists:
            combos = list(itertools.product(*sample_lists))
            if len(combos) > 24:
                step = max(1, len(combos) // 24)
                combos = combos[::step][:24]
        else:
            combos = [()]
        for case in extra_cases:
            if isinstance(case, list):
                combos.insert(0, tuple(case))
        seen = set()
        records = []
        skipped = 0
        for args in combos:
            if not isinstance(args, tuple):
                args = tuple(args)
            if not scalar_args(args):
                skipped += 1
                continue
            key = json.dumps(args, sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            try:
                result = fn(*args)
            except Exception:
                skipped += 1
                continue
            result_type = type_name(result)
            if result_type is None:
                skipped += 1
                continue
            records.append({"args": list(args), "result": result, "result_type": result_type})
        if records:
            if best is None or len(records) > len(best[1]):
                best = (choice, records, skipped)
    if best is None:
        return None, "no JSON-serializable calls"
    arg_types, records, skipped = best
    for index, param in enumerate(params):
        for record in records:
            if type_name(record["args"][index]) != arg_types[index]:
                if arg_types[index] == "f64" and type_name(record["args"][index]) == "i64":
                    record["args"][index] = float(record["args"][index])
                else:
                    return None, "mixed argument types"
    result_types = {record["result_type"] for record in records}
    if len(result_types) != 1:
        return None, "mixed return types"
    return {
        "params": [param.name for param in params],
        "arg_types": arg_types,
        "return_type": result_types.pop(),
        "records": records,
        "skipped": skipped,
    }, None


def blood_fn_name(unit):
    module = unit["module"].replace(".", "_")
    return f"{module}_{unit['func']}".lower()


def stub_for(unit, info):
    args = ", ".join(f"{name}: {btype}" for name, btype in zip(info["params"], info["arg_types"]))
    zero = {"i64": "0", "f64": "0.0", "str": '""', "bool": "false"}[info["return_type"]]
    return f"pub fn {blood_fn_name(unit)}({args}) -> {info['return_type']} {{\n    {zero}\n}}"


def test_name(unit, index):
    return f"{unit['key']} case {index}"


def tests_for(unit, info):
    lines = []
    fn = blood_fn_name(unit)
    for index, record in enumerate(info["records"], start=1):
        args = ", ".join(blood_literal(arg) for arg in record["args"])
        lines.append(f'test "{test_name(unit, index)}" {{\n    assert {fn}({args}) == {blood_literal(record["result"])}\n}}')
    return "\n\n".join(lines)


def write_package(project):
    blood_dir = project / "blood"
    manifest = blood_dir / "package.blood"
    if not manifest.exists():
        write_text(manifest, f'Package {{\n    name: "{NAMESPACE}"\n    version: "0.1.0"\n}}\n')


def prepare(project, state, unit, info):
    write_package(project)
    port_path = project / "blood/port.blood"
    tests_path = project / "blood/port_tests.blood"
    port_text = port_path.read_text() if port_path.exists() else f"namespace {NAMESPACE}\n"
    tests_text = tests_path.read_text() if tests_path.exists() else f"namespace {NAMESPACE}\n"
    stub = stub_for(unit, info)
    if stub not in port_text:
        port_text = port_text.rstrip() + "\n\n" + stub + "\n"
    tests = tests_for(unit, info)
    if tests not in tests_text:
        tests_text = tests_text.rstrip() + "\n\n" + tests + "\n"
    write_text(port_path, port_text)
    write_text(tests_path, tests_text)
    state["units"][unit["key"]] = {
        "blood_fn": blood_fn_name(unit),
        "file": unit["file"],
        "line": unit["line"],
        "params": info["params"],
        "arg_types": info["arg_types"],
        "return_type": info["return_type"],
        "cases": len(info["records"]),
        "skipped": info["skipped"],
        "stub": stub,
    }


def load_extra(project, inputs):
    if not inputs:
        return {}
    path = Path(inputs)
    if not path.is_absolute():
        path = project / path
    if not path.exists():
        raise SystemExit(f"inputs file not found: {path}")
    return json.loads(path.read_text())


def profile_hot(project, workload):
    if not workload:
        raise SystemExit("bleed needs a workload command after --, or --unit module:func")
    interpreter = Path(workload[0]).name
    if not interpreter.startswith("python"):
        raise SystemExit("workload must start with python3 for profiling; pass --unit module:func instead")
    if len(workload) < 2:
        raise SystemExit("workload needs a script or -m module")
    profile_file = project / STATE_DIR / "profile.out"
    profile_file.parent.mkdir(parents=True, exist_ok=True)
    command = [workload[0], "-m", "cProfile", "-o", str(profile_file), *workload[1:]]
    completed = subprocess.run(command, cwd=project, capture_output=True, text=True)
    if completed.returncode != 0:
        sys.stderr.write(completed.stdout + completed.stderr)
        raise SystemExit(f"workload failed with exit code {completed.returncode}")
    stats = pstats.Stats(str(profile_file))
    project_real = str(project.resolve())
    candidates = []
    for (filename, _line, funcname), (_cc, _nc, tottime, _ct, _callers) in stats.stats.items():
        resolved = str(Path(filename).resolve())
        if not resolved.startswith(project_real + os.sep):
            continue
        candidates.append((tottime, resolved, funcname))
    candidates.sort(reverse=True)
    units = discover_units(project)
    for _tottime, filename, funcname in candidates:
        for unit in units:
            if unit["func"] == funcname and str((project / unit["file"]).resolve()) == filename:
                return unit
    raise SystemExit("no project function found in profile; pass --unit module:func")


def run_gate(project, state):
    port_path = project / "blood/port.blood"
    if not port_path.exists():
        print("gate failed: blood/port.blood missing")
        return 1
    port_text = port_path.read_text()
    unported = [key for key, info in state["units"].items() if info["stub"] in port_text]
    if unported:
        print("gate failed: stubs still in blood/port.blood:")
        for key in unported:
            print(f"  {key}")
        return 1
    completed = subprocess.run([blood_bin(), "test"], cwd=project / "blood", capture_output=True, text=True)
    output = (completed.stdout + completed.stderr).strip()
    if output:
        print("\n".join(output.splitlines()[-12:]))
    if completed.returncode != 0:
        print("gate failed: blood test did not pass")
        return 1
    print(f"gate passed: {len(state['units'])} units match recorded behavior")
    return 0


def cmd_doctor(_args):
    print(f"blood: {blood_bin()}")
    version = subprocess.run([blood_bin(), "--version"], capture_output=True, text=True).stdout.strip()
    print(version)
    print(f"python: {sys.version.split()[0]}")
    return 0


def cmd_bleed(args):
    project = Path(args.project).resolve()
    state = {"mode": "bleed", "units": {}}
    state_path = project / STATE_DIR / STATE_FILE
    if state_path.exists():
        state = json.loads(state_path.read_text())
    extra = load_extra(project, args.inputs)
    if args.unit:
        module, _, func = args.unit.partition(":")
        matches = [u for u in discover_units(project) if u["module"] == module and u["func"] == func]
        if not matches:
            raise SystemExit(f"unit not found: {args.unit}")
        unit = matches[0]
    else:
        unit = profile_hot(project, args.workload)
    if unit["key"] in state["units"]:
        print(f"{unit['key']} already prepared")
        return 0
    info, reason = record_unit(project, unit, extra)
    if info is None:
        raise SystemExit(f"cannot record {unit['key']}: {reason}")
    prepare(project, state, unit, info)
    save_state(project, state)
    print(f"bled {unit['key']} ({len(info['records'])} cases, {info['skipped']} skipped)")
    print(f"port:  {project / 'blood/port.blood'}")
    print(f"tests: {project / 'blood/port_tests.blood'}")
    print(f"next: fill {blood_fn_name(unit)} in blood/port.blood, then run blood-anything gate {project}")
    return 0


def cmd_transfuse(args):
    project = Path(args.project).resolve()
    state = {"mode": "transfuse", "units": {}}
    state_path = project / STATE_DIR / STATE_FILE
    if state_path.exists():
        state = json.loads(state_path.read_text())
        state["mode"] = "transfuse"
    extra = load_extra(project, args.inputs)
    units = discover_units(project)
    if not units:
        raise SystemExit("no Python functions found")
    prepared = 0
    skipped = []
    for unit in units:
        if unit["key"] in state["units"]:
            continue
        info, reason = record_unit(project, unit, extra)
        if info is None:
            skipped.append((unit["key"], reason))
            continue
        prepare(project, state, unit, info)
        prepared += 1
    save_state(project, state)
    print(f"prepared {prepared} new units, {len(state['units'])} total")
    for key, reason in skipped:
        print(f"skipped {key}: {reason}")
    print(f"port:  {project / 'blood/port.blood'}")
    print(f"next: fill each function in blood/port.blood, then run blood-anything gate {project}")
    return 0


def cmd_gate(args):
    project = Path(args.project).resolve()
    return run_gate(project, load_state(project))


def cmd_status(args):
    project = Path(args.project).resolve()
    state = load_state(project)
    port_path = project / "blood/port.blood"
    port_text = port_path.read_text() if port_path.exists() else ""
    for key, info in state["units"].items():
        mark = "stub" if info["stub"] in port_text else "ported"
        print(f"{mark:7} {key} ({info['cases']} cases, {info['return_type']})")
    return 0


def cmd_selftest(_args):
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        write_text(project / "calc.py", "def add(a: int, b: int) -> int:\n    return a + b\n\ndef slow_double(x: int) -> int:\n    total = 0\n    for _ in range(50000):\n        total += x\n    return x * 2\n")
        write_text(project / "run.py", "import calc\nprint(calc.slow_double(21))\n")
        state = {"mode": "bleed", "units": {}}
        unit = profile_hot(project, ["python3", "run.py"])
        assert unit["key"] == "calc:slow_double", unit
        info, reason = record_unit(project, unit, {})
        assert info is not None, reason
        prepare(project, state, unit, info)
        save_state(project, state)
        assert run_gate(project, state) == 1
        port = project / "blood/port.blood"
        port.write_text(f"namespace {NAMESPACE}\n\npub fn calc_slow_double(x: i64) -> i64 {{\n    x * 2\n}}\n")
        assert run_gate(project, state) == 0
        state2 = {"mode": "transfuse", "units": {}}
        for u in discover_units(project):
            info, _ = record_unit(project, u, {})
            if info:
                prepare(project, state2, u, info)
        assert "calc:add" in state2["units"]
        print("selftest ok")
        return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="blood-anything", description="Move code into Blood, verified against the original.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="check blood and python")
    bleed = sub.add_parser("bleed", help="port the hottest function to Blood")
    bleed.add_argument("project")
    bleed.add_argument("--unit")
    bleed.add_argument("--inputs")
    bleed.add_argument("workload", nargs=argparse.REMAINDER)
    transfuse = sub.add_parser("transfuse", help="port every function to Blood")
    transfuse.add_argument("project")
    transfuse.add_argument("--inputs")
    gate = sub.add_parser("gate", help="verify the Blood port against recorded behavior")
    gate.add_argument("project")
    status = sub.add_parser("status", help="list units and whether each is still a stub")
    status.add_argument("project")
    sub.add_parser("selftest", help="run the built-in end-to-end check")
    args = parser.parse_args(argv)
    if getattr(args, "workload", None) and args.workload and args.workload[0] == "--":
        args.workload = args.workload[1:]
    if args.command == "doctor":
        return cmd_doctor(args)
    if args.command == "bleed":
        return cmd_bleed(args)
    if args.command == "transfuse":
        return cmd_transfuse(args)
    if args.command == "gate":
        return cmd_gate(args)
    if args.command == "status":
        return cmd_status(args)
    return cmd_selftest(args)


if __name__ == "__main__":
    sys.exit(main())
