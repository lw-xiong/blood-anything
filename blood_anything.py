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
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

__version__ = "0.1.0"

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


def adapter_command(project, override=None):
    if override:
        return shlex.split(override)
    path = project / STATE_DIR / "adapter"
    if not path.exists():
        return None
    if os.access(path, os.X_OK) and path.read_bytes()[:2] == b"#!":
        return [str(path)]
    return ["sh", str(path)]


def generic_units(project, adapter):
    completed = subprocess.run(adapter + ["list"], cwd=project, capture_output=True, text=True)
    if completed.returncode != 0:
        sys.stderr.write(completed.stdout + completed.stderr)
        raise SystemExit(f"adapter list failed with exit code {completed.returncode}")
    try:
        data = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise SystemExit(f"adapter list returned invalid JSON: {error}")
    units = []
    for raw in data.get("units", []):
        params = raw.get("params", [])
        if params and isinstance(params[0], str):
            params = [{"name": name, "type": None} for name in params]
        key = raw["key"]
        module, _, func = key.partition(":")
        units.append({
            "key": key,
            "module": raw.get("module", module),
            "func": raw.get("func", func),
            "file": raw.get("file", ""),
            "line": raw.get("line", 0),
            "params": [param["name"] for param in params],
            "arg_types": [param.get("type") for param in params],
            "return_type": raw.get("returns"),
        })
    return units


def record_generic(project, adapter, extra, only=None):
    units = generic_units(project, adapter)
    if only:
        units = [unit for unit in units if unit["key"] == only]
    reasons = {}
    pending = []
    requests = []
    request_id = 0
    for unit in units:
        if any(btype not in ("i64", "f64", "str", "bool") for btype in unit["arg_types"]):
            reasons[unit["key"]] = "missing or unsupported argument types"
            continue
        sample_lists = [samples_for(btype) for btype in unit["arg_types"]]
        combos = list(itertools.product(*sample_lists)) if sample_lists else [()]
        if len(combos) > 24:
            step = max(1, len(combos) // 24)
            combos = combos[::step][:24]
        extra_cases = extra.get(unit["key"]) or extra.get(unit["func"]) or []
        cases = [tuple(case) for case in extra_cases if isinstance(case, list)] + combos
        seen = set()
        unit_requests = []
        for args in cases:
            if len(args) != len(unit["params"]):
                continue
            label = json.dumps(list(args), sort_keys=True)
            if label in seen:
                continue
            seen.add(label)
            unit_requests.append({"id": request_id, "key": unit["key"], "args": list(args)})
            request_id += 1
        pending.append((unit, unit_requests))
        requests.extend(unit_requests)
    completed = subprocess.run(adapter + ["call"], cwd=project, input="\n".join(json.dumps(r) for r in requests) + "\n", capture_output=True, text=True)
    if completed.returncode != 0:
        sys.stderr.write(completed.stdout + completed.stderr)
        raise SystemExit(f"adapter call failed with exit code {completed.returncode}")
    by_id = {}
    for line in completed.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            response = json.loads(line)
        except json.JSONDecodeError:
            continue
        by_id[response.get("id")] = response
    infos = {}
    for unit, unit_requests in pending:
        records = []
        skipped = 0
        for request in unit_requests:
            response = by_id.get(request["id"], {})
            if not response.get("ok"):
                skipped += 1
                continue
            value = response.get("value")
            rtype = type_name(value)
            if rtype is None:
                skipped += 1
                continue
            if unit["return_type"] and rtype != unit["return_type"]:
                if unit["return_type"] == "f64" and rtype == "i64":
                    value = float(value)
                    rtype = "f64"
                else:
                    skipped += 1
                    continue
            records.append({"args": request["args"], "result": value, "result_type": rtype})
        if not records:
            reasons[unit["key"]] = "no scalar results"
            continue
        return_types = {record["result_type"] for record in records}
        if len(return_types) != 1:
            reasons[unit["key"]] = "mixed return types"
            continue
        ret = unit["return_type"] or return_types.pop()
        info = dict(unit)
        info["return_type"] = ret
        info["records"] = records
        info["skipped"] = skipped
        infos[unit["key"]] = info
    return infos, reasons


def discover_js_units(project):
    units = []
    for pattern in ("*.js", "*.mjs"):
        for path in sorted(project.rglob(pattern)):
            rel = path.relative_to(project)
            if any(part in SKIP_DIRS for part in rel.parts):
                continue
            module = ".".join(rel.with_suffix("").parts)
            units.append({"key": f"{module}:", "module": module, "file": str(rel), "line": 0})
    return units


def js_record_script():
    return """import { readFile } from "node:fs/promises";
import { pathToFileURL } from "node:url";

const SAMPLES = {
  i64: [0, 1, -1, 2, 10, 100],
  f64: [0.0, 1.5, -2.5, 10.25],
  str: ["", "a", "hello", "a@b", "  padded  "],
  bool: [true, false]
};
const TYPES = ["i64", "str", "bool", "f64"];

function scalar(value) {
  if (typeof value === "boolean") return { value, type: "bool" };
  if (typeof value === "number") return Number.isFinite(value) ? { value, type: Number.isInteger(value) ? "i64" : "f64" } : null;
  if (typeof value === "string") return { value, type: "str" };
  return null;
}

function combos(arity) {
  const out = [];
  for (const type of TYPES) {
    const list = SAMPLES[type];
    if (arity === 0) {
      out.push({ type, args: [[]] });
      continue;
    }
    let acc = [[]];
    for (let j = 0; j < arity; j++) {
      const next = [];
      for (const prefix of acc) {
        for (const value of list) next.push(prefix.concat([value]));
      }
      acc = next;
    }
    if (acc.length > 24) acc = acc.filter((_, k) => k % Math.ceil(acc.length / 24) === 0).slice(0, 24);
    out.push({ type, args: acc });
  }
  return out;
}

const [configPath] = process.argv.slice(2);
const config = JSON.parse(await readFile(configPath, "utf8"));
const out = {};
for (const entry of config.entries) {
  let mod;
  try {
    mod = await import(pathToFileURL(entry.path).href);
  } catch (error) {
    out[entry.key] = { error: String(error && error.message ? error.message : error) };
    continue;
  }
  const units = {};
  for (const [name, value] of Object.entries(mod)) {
    if (typeof value !== "function") continue;
    const arity = value.length;
    const extra = ((entry.extra || {})[name] || []).filter((c) => Array.isArray(c) && c.length === arity);
    let best = null;
    for (const group of combos(arity)) {
      const records = [];
      let skipped = 0;
      const cases = group.args.concat(extra);
      const seen = new Set();
      for (const args of cases) {
        const key = JSON.stringify(args);
        if (seen.has(key)) continue;
        seen.add(key);
        let result;
        try {
          result = value(...args);
        } catch (error) {
          skipped++;
          continue;
        }
        const s = scalar(result);
        if (!s) {
          skipped++;
          continue;
        }
        records.push({ args, result: s.value, result_type: s.type });
      }
      if (records.length && (!best || records.length > best.records.length)) best = { records, skipped };
    }
    if (best) units[name] = { records: best.records, skipped: best.skipped, arity };
  }
  out[entry.key] = { units };
}
process.stdout.write(JSON.stringify(out));
"""


def record_js_units(project, extra):
    files = [u for u in discover_js_units(project)]
    if not files:
        return {}, {}
    node = shutil.which("node")
    if not node:
        raise SystemExit("node not found; install Node.js 18+ to record JavaScript projects")
    harness = project / STATE_DIR / "record.mjs"
    write_text(harness, js_record_script())
    config = {
        "entries": [
            {"key": unit["key"], "path": str((project / unit["file"]).resolve()), "extra": extra}
            for unit in files
        ]
    }
    config_path = project / STATE_DIR / "record-config.json"
    write_text(config_path, json.dumps(config))
    completed = subprocess.run([node, str(harness), str(config_path)], cwd=project, capture_output=True, text=True)
    if completed.returncode != 0:
        sys.stderr.write(completed.stdout + completed.stderr)
        raise SystemExit(f"node recorder failed with exit code {completed.returncode}")
    results = json.loads(completed.stdout)
    reasons = {}
    infos = {}
    for file_unit in files:
        result = results.get(file_unit["key"], {})
        if "error" in result:
            reasons[file_unit["key"]] = f"import failed: {result['error']}"
            continue
        for func, data in result["units"].items():
            key = f"{file_unit['module']}:{func}"
            return_types = {record["result_type"] for record in data["records"]}
            if len(return_types) != 1:
                reasons[key] = "mixed return types"
                continue
            infos[key] = {
                "key": key,
                "module": file_unit["module"],
                "func": func,
                "file": file_unit["file"],
                "line": 0,
                "params": [f"a{i}" for i in range(data["arity"])],
                "arg_types": [],
                "return_type": return_types.pop(),
                "records": data["records"],
                "skipped": data["skipped"],
            }
    for info in list(infos.values()):
        first = info["records"][0]
        types = [type_name(arg) for arg in first["args"]]
        if any(t is None for t in types) or len(set(types)) != 1:
            reasons[info["key"]] = "mixed argument types"
            del infos[info["key"]]
            continue
        info["arg_types"] = [types[0]] * len(first["args"])
    return infos, reasons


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
    agents = blood_dir / "AGENTS.md"
    if not agents.exists():
        write_text(agents, """# Blood port

This package is a Blood port prepared by blood-anything.

1. Read `port_tests.blood` for recorded cases.
2. Replace each stub in `port.blood` with Blood code. Keep generated function names and signatures.
3. Run `blood-anything gate .` from the project root until it passes.

Add more cases with `blood-anything transfuse . --inputs cases.json` when a boundary is missing.
""")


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
    node = shutil.which("node")
    if node:
        node_version = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip()
        print(f"node: {node_version} ({node})")
    else:
        print("node: not found (needed for JavaScript projects)")
    return 0


def record_one(project, unit, extra, adapter=None):
    if unit["file"].endswith((".js", ".mjs")):
        infos, reasons = record_js_units(project, extra)
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    if adapter and "arg_types" in unit:
        infos, reasons = record_generic(project, adapter, extra, only=unit["key"])
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    return record_unit(project, unit, extra)


def cmd_bleed(args):
    project = Path(args.project).resolve()
    state = {"mode": "bleed", "units": {}}
    state_path = project / STATE_DIR / STATE_FILE
    if state_path.exists():
        state = json.loads(state_path.read_text())
    extra = load_extra(project, args.inputs)
    adapter = adapter_command(project, getattr(args, "adapter", None))
    if args.unit:
        module, _, func = args.unit.partition(":")
        matches = [u for u in discover_units(project) if u["module"] == module and u["func"] == func]
        for file_unit in discover_js_units(project):
            if file_unit["module"] == module:
                matches.append({**file_unit, "key": f"{module}:{func}", "func": func})
        if not matches and adapter:
            matches = [u for u in generic_units(project, adapter) if u["key"] == args.unit]
        if not matches:
            raise SystemExit(f"unit not found: {args.unit}")
        unit = matches[0]
    else:
        unit = profile_hot(project, args.workload)
    if unit["key"] in state["units"]:
        print(f"{unit['key']} already prepared")
        return 0
    info, reason = record_one(project, unit, extra, adapter)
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
    js_units = discover_js_units(project)
    adapter = adapter_command(project, getattr(args, "adapter", None))
    if not units and not js_units and not adapter:
        raise SystemExit("no Python or JavaScript functions found and no .blood-anything/adapter present")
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
    js_infos, js_reasons = record_js_units(project, extra)
    for key, info in js_infos.items():
        if key in state["units"]:
            continue
        prepare(project, state, info, info)
        prepared += 1
    skipped.extend(js_reasons.items())
    if adapter:
        g_infos, g_reasons = record_generic(project, adapter, extra)
        for key, info in g_infos.items():
            if key in state["units"]:
                continue
            prepare(project, state, info, info)
            prepared += 1
        skipped.extend(g_reasons.items())
    save_state(project, state)
    print(f"prepared {prepared} new units, {len(state['units'])} total")
    for key, reason in skipped:
        print(f"skipped {key}: {reason}")
    print(f"port:  {project / 'blood/port.blood'}")
    print(f"next: fill each function in blood/port.blood, then run blood-anything gate {project}")
    return 0


def cmd_context(args):
    project = Path(args.project).resolve()
    state = load_state(project)
    port_path = project / "blood/port.blood"
    port_text = port_path.read_text() if port_path.exists() else ""
    units = {}
    for key, info in state["units"].items():
        args_text = ", ".join(f"{name}: {btype}" for name, btype in zip(info["params"], info["arg_types"]))
        units[key] = {
            "blood_fn": info["blood_fn"],
            "file": info["file"],
            "signature": f"{info['blood_fn']}({args_text}) -> {info['return_type']}",
            "cases": info["cases"],
            "skipped": info["skipped"],
            "ported": info["stub"] not in port_text,
        }
    print(json.dumps({
        "project": str(project),
        "mode": state["mode"],
        "stubs_remaining": sum(1 for unit in units.values() if not unit["ported"]),
        "units": units,
    }, indent=2))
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
    parser.add_argument("--version", action="version", version=f"blood-anything {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="check blood and python")
    bleed = sub.add_parser("bleed", help="port the hottest function to Blood")
    bleed.add_argument("project")
    bleed.add_argument("--unit")
    bleed.add_argument("--inputs")
    bleed.add_argument("--adapter", help="adapter command for other languages")
    bleed.add_argument("workload", nargs=argparse.REMAINDER)
    transfuse = sub.add_parser("transfuse", help="port every function to Blood")
    transfuse.add_argument("project")
    transfuse.add_argument("--inputs")
    transfuse.add_argument("--adapter", help="adapter command for other languages")
    gate = sub.add_parser("gate", help="verify the Blood port against recorded behavior")
    gate.add_argument("project")
    status = sub.add_parser("status", help="list units and whether each is still a stub")
    status.add_argument("project")
    context = sub.add_parser("context", help="print state as JSON for coding agents")
    context.add_argument("project")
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
    if args.command == "context":
        return cmd_context(args)
    return cmd_selftest(args)


if __name__ == "__main__":
    sys.exit(main())
