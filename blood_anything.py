#!/usr/bin/env python3
import argparse
import ast
import copy
import hashlib
import importlib.util
import inspect
import itertools
import json
import math
import os
import pstats
import random
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

__version__ = "0.2.0"

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "blood", "build", "dist", ".blood-anything"}
SCALARS = (bool, int, float, str)
NAMESPACE = "blood_port"
STATE_DIR = ".blood-anything"
STATE_FILE = "state.json"
SCHEMA = 2
SAFE_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -_@./"
PORT_ERROR = """@derive(Discard)
pub enum PortError {
    Failed { kind: str }
}
"""
BLOOD_KEYWORDS = {
    "fn", "let", "pub", "priv", "test", "namespace", "struct", "enum", "impl", "trait",
    "type", "match", "if", "else", "for", "while", "loop", "return", "break", "continue",
    "fail", "defer", "errdefer", "try", "catch", "provide", "needs", "fails", "true",
    "false", "self", "use", "view", "where", "as", "is", "in", "and", "or", "not",
}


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


def file_sha(project, rel):
    if not rel:
        return None
    path = project / rel
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def new_state(mode):
    return {"schema": SCHEMA, "tool_version": __version__, "mode": mode, "adapter": None, "units": {}, "skipped": {}}


def ensure_state(state):
    state.setdefault("schema", SCHEMA)
    state.setdefault("tool_version", __version__)
    state.setdefault("units", {})
    state.setdefault("skipped", {})
    state.setdefault("adapter", None)
    return state


def load_state(project):
    path = project / STATE_DIR / STATE_FILE
    if not path.exists():
        raise SystemExit(f"no {STATE_DIR}/{STATE_FILE} in {project}. Run bleed or transfuse first")
    return json.loads(path.read_text())


def save_state(project, state):
    write_text(project / STATE_DIR / STATE_FILE, json.dumps(state, indent=2, sort_keys=True) + "\n")


def load_extra(project, inputs):
    if not inputs:
        return {}
    path = Path(inputs)
    if not path.is_absolute():
        path = project / path
    if not path.exists():
        raise SystemExit(f"inputs file not found: {path}")
    return json.loads(path.read_text())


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
                units.append({
                    "key": f"{module}:{node.name}",
                    "module": module,
                    "func": node.name,
                    "file": str(rel),
                    "line": node.lineno,
                    "async": isinstance(node, ast.AsyncFunctionDef),
                })
    return units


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


JS_FN_RE = re.compile(r"(?m)^\s*export\s+(async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(")
JS_ARROW_RE = re.compile(r"(?m)^\s*export\s+(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(async\s*)?\([^)]*\)\s*=>")


def scan_js_units(project):
    units = []
    for pattern in ("*.js", "*.mjs"):
        for path in sorted(project.rglob(pattern)):
            rel = path.relative_to(project)
            if any(part in SKIP_DIRS for part in rel.parts):
                continue
            module = ".".join(rel.with_suffix("").parts)
            text = path.read_text(errors="replace")
            for match in JS_FN_RE.finditer(text):
                name = match.group(2)
                line = text[: match.start()].count("\n") + 1
                units.append({"key": f"{module}:{name}", "module": module, "func": name, "file": str(rel), "line": line, "language": "javascript", "async": bool(match.group(1))})
            for match in JS_ARROW_RE.finditer(text):
                name = match.group(1)
                line = text[: match.start()].count("\n") + 1
                if any(u["key"] == f"{module}:{name}" for u in units):
                    continue
                units.append({"key": f"{module}:{name}", "module": module, "func": name, "file": str(rel), "line": line, "language": "javascript", "async": bool(match.group(2))})
    return units


def scan_units(project):
    units = []
    for unit in discover_units(project):
        units.append({
            "key": unit["key"], "module": unit["module"], "func": unit["func"],
            "file": unit["file"], "line": unit["line"], "language": "python",
            "async": unit.get("async", False),
        })
    units.extend(scan_js_units(project))
    return units


def cmd_scan(args):
    project = Path(args.project).resolve()
    units = scan_units(project)
    adapter = adapter_command(project, getattr(args, "adapter", None))
    if getattr(args, "json", False):
        payload = {"project": str(project), "units": units, "adapter": bool(adapter)}
        print(json.dumps(payload, indent=2))
        return 0
    for unit in units:
        note = "async (skipped by recorder)" if unit.get("async") else "candidate"
        print(f"{unit['language']:10} {unit['file']}:{unit['line']}  {unit['key']}  {note}")
    if adapter:
        print("adapter present: run `blood-anything transfuse <project>` to list adapter units")
    print(f"{len(units)} static candidates; nothing was executed")
    return 0


def adapter_command(project, override=None):
    if override:
        return shlex.split(override)
    path = project / STATE_DIR / "adapter"
    if not path.exists():
        return None
    if os.access(path, os.X_OK) and path.read_bytes()[:2] == b"#!":
        return [str(path)]
    return ["sh", str(path)]


def record_adapter_meta(project, state, adapter_cmd):
    if not adapter_cmd:
        state["adapter"] = None
        return
    path = project / STATE_DIR / "adapter"
    if path.exists() and adapter_command(project) == adapter_cmd:
        rel = str(path.relative_to(project))
        state["adapter"] = {"path": rel, "sha256": file_sha(project, rel), "command": None}
    else:
        state["adapter"] = {"path": None, "sha256": None, "command": list(adapter_cmd)}


def state_adapter_command(project, state):
    meta = state.get("adapter")
    if not meta:
        return None
    if meta.get("path"):
        return adapter_command(project)
    if meta.get("command"):
        return list(meta["command"])
    return None


def run_command(command, cwd, timeout, input_text=None):
    try:
        return subprocess.run(command, cwd=cwd, input=input_text, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise SystemExit(f"command timed out after {timeout}s: {command[0]}")


def generic_units(project, adapter, timeout=60):
    completed = run_command(adapter + ["list"], project, timeout)
    if completed.returncode != 0:
        sys.stderr.write(completed.stdout + completed.stderr)
        raise SystemExit(f"adapter list failed with exit code {completed.returncode}")
    try:
        data = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise SystemExit(f"adapter list returned invalid JSON: {error}")
    units = []
    for raw in data.get("units", []):
        if not isinstance(raw, dict) or not isinstance(raw.get("key"), str) or not raw["key"]:
            continue
        params = raw.get("params", [])
        if not isinstance(params, list):
            continue
        if params and isinstance(params[0], str):
            params = [{"name": name, "type": None} for name in params]
        params = [p for p in params if isinstance(p, dict)]
        key = raw["key"]
        module, _, func = key.partition(":")
        units.append({
            "key": key,
            "module": str(raw.get("module", module)),
            "func": str(raw.get("func", func)),
            "file": str(raw.get("file", "")),
            "line": raw.get("line", 0) if isinstance(raw.get("line", 0), int) else 0,
            "params": [str(param.get("name", f"a{i}")) for i, param in enumerate(params)],
            "arg_types": [param.get("type") for param in params],
            "return_type": raw.get("returns"),
            "backend": "adapter",
        })
    return units


def record_generic(project, adapter, extra, only=None, keys=None, samples=True, timeout=60.0):
    units = generic_units(project, adapter, timeout)
    if only:
        units = [unit for unit in units if unit["key"] == only]
    if keys is not None:
        units = [unit for unit in units if unit["key"] in keys]
    reasons = {}
    pending = []
    requests = []
    request_id = 0
    for unit in units:
        if any(btype not in ("i64", "f64", "str", "bool") for btype in unit["arg_types"]):
            reasons[unit["key"]] = "missing or unsupported argument types"
            continue
        if samples:
            sample_lists = [samples_for(btype) for btype in unit["arg_types"]]
            combos = list(itertools.product(*sample_lists)) if sample_lists else [()]
            if len(combos) > 24:
                step = max(1, len(combos) // 24)
                combos = combos[::step][:24]
        else:
            combos = []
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
        if not unit_requests:
            continue
        pending.append((unit, unit_requests))
        requests.extend(unit_requests)
    if not requests:
        for unit in units:
            reasons.setdefault(unit["key"], "no cases")
        return {}, reasons
    completed = run_command(adapter + ["call"], project, timeout, input_text="\n".join(json.dumps(r) for r in requests) + "\n")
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
        if isinstance(response, dict):
            by_id[response.get("id")] = response
    infos = {}
    for unit, unit_requests in pending:
        records = []
        errors = []
        skipped = 0
        for request in unit_requests:
            response = by_id.get(request["id"])
            if response is None:
                skipped += 1
                continue
            if not response.get("ok"):
                kind = response.get("error", "Error")
                if isinstance(kind, dict):
                    kind = kind.get("kind", "Error")
                kind = str(kind) or "Error"
                if safe_str(kind):
                    errors.append({"args": request["args"], "error": kind})
                else:
                    skipped += 1
                continue
            value = response.get("value")
            rtype = type_name(value)
            if rtype is None or not safe_value(value):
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
        info["errors"] = errors
        info["skipped"] = skipped
        infos[unit["key"]] = info
    return infos, reasons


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
    if (entry.only && !entry.only.includes(name)) continue;
    const arity = value.length;
    const extra = ((entry.extra || {})[entry.key + name] || (entry.extra || {})[name] || []).filter((c) => Array.isArray(c) && c.length === arity);
    let best = null;
    const groups = config.samples === false
      ? (extra.length ? [{ args: extra }] : [])
      : combos(arity).map((g) => ({ args: g.args.concat(extra) }));
    for (const group of groups) {
      const records = [];
      const errors = [];
      let skipped = 0;
      const seen = new Set();
      for (const args of group.args) {
        const key = JSON.stringify(args);
        if (seen.has(key)) continue;
        seen.add(key);
        let result;
        try {
          result = value(...args);
        } catch (error) {
          const kind = error && error.name ? String(error.name) : "Error";
          errors.push({ args, error: kind });
          continue;
        }
        const s = scalar(result);
        if (!s) {
          skipped++;
          continue;
        }
        records.push({ args, result: s.value, result_type: s.type });
      }
      const score = records.length;
      if ((records.length || errors.length) && (!best || score > best.score)) best = { records, errors, skipped, score };
    }
    if (best) units[name] = { records: best.records, errors: best.errors, skipped: best.skipped, arity };
  }
  out[entry.key] = { units };
}
process.stdout.write(JSON.stringify(out));
"""


def record_js_units(project, extra, timeout=60, only=None, samples=True):
    files = discover_js_units(project)
    if not files:
        return {}, {}
    node = shutil.which("node")
    if not node:
        raise SystemExit("node not found; install Node.js 18+ to record JavaScript projects")
    entries = []
    for file_unit in files:
        only_names = None
        if only is not None:
            prefix = file_unit["module"] + ":"
            names = [key[len(prefix):] for key in only if key.startswith(prefix)]
            if not names:
                continue
            only_names = names
        entries.append({"key": file_unit["key"], "path": str((project / file_unit["file"]).resolve()), "extra": extra, "only": only_names})
    if not entries:
        return {}, {}
    with tempfile.TemporaryDirectory() as tmp:
        harness = Path(tmp) / "record.mjs"
        write_text(harness, js_record_script())
        config_path = Path(tmp) / "config.json"
        write_text(config_path, json.dumps({"entries": entries, "samples": samples}))
        completed = run_command([node, str(harness), str(config_path)], project, timeout)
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
        for func, data in result.get("units", {}).items():
            key = f"{file_unit['module']}:{func}"
            if only is not None and key not in only:
                continue
            records = [r for r in data.get("records", []) if safe_args(r.get("args")) and safe_value(r.get("result"))]
            errors = [e for e in data.get("errors", []) if safe_args(e.get("args")) and safe_str(e.get("error"))]
            if not records:
                reasons[key] = "no scalar results"
                continue
            return_types = {record["result_type"] for record in records}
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
                "records": records,
                "errors": errors,
                "skipped": data.get("skipped", 0),
                "backend": "js",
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


def safe_str(value):
    return isinstance(value, str) and all(ch >= " " or ch in "\t\n\r" for ch in value)


def safe_value(value):
    if isinstance(value, str):
        return safe_str(value)
    return type_name(value) is not None


def safe_args(args):
    return isinstance(args, list) and all(safe_value(arg) for arg in args)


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
    return all(type_name(arg) is not None and safe_value(arg) for arg in args)


def record_unit(project, unit, extra, samples=True):
    try:
        module = load_module(project, unit)
    except BaseException as error:
        if isinstance(error, (KeyboardInterrupt, SystemExit)) and isinstance(error, KeyboardInterrupt):
            raise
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
        if param.kind in (param.VAR_POSITIONAL, param.VAR_KEYWORD):
            return None, "variadic parameters"
        if param.kind is param.KEYWORD_ONLY:
            return None, "keyword-only parameters"
        params.append(param)
    param_types = [type_from_annotation(param.annotation) for param in params]
    extra_cases = [list(case) for case in (extra.get(unit["key"]) or extra.get(unit["func"]) or []) if isinstance(case, list)]
    if not samples:
        if not extra_cases:
            return None, "no cases"
        first = extra_cases[0]
        if len(first) != len(params) or not scalar_args(first):
            return None, "unsupported values"
        inferred = [type_name(arg) for arg in first]
        if any(t is None for t in inferred):
            return None, "mixed argument types"
        choices = [inferred]
        param_types = inferred
    elif any(t is None for t in param_types):
        choices = [[t] * len(params) for t in ("i64", "str", "bool", "f64")]
    else:
        choices = [param_types]
    best = None
    for choice in choices:
        if samples:
            sample_lists = [samples_for(t) for t in choice]
            if sample_lists:
                combos = list(itertools.product(*sample_lists))
                if len(combos) > 24:
                    step = max(1, len(combos) // 24)
                    combos = combos[::step][:24]
            else:
                combos = [()]
        else:
            combos = []
        for case in extra_cases:
            combos.insert(0, tuple(case))
        seen = set()
        records = []
        errors = []
        skipped = 0
        for args in combos:
            if not isinstance(args, tuple):
                args = tuple(args)
            if len(args) != len(params) or not scalar_args(args):
                skipped += 1
                continue
            key = json.dumps(args, sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            try:
                result = fn(*args)
            except Exception as exc:
                kind = type(exc).__name__
                if safe_str(kind):
                    errors.append({"args": list(args), "error": kind})
                else:
                    skipped += 1
                continue
            result_type = type_name(result)
            if result_type is None or not safe_value(result):
                skipped += 1
                continue
            records.append({"args": list(args), "result": result, "result_type": result_type})
        score = len(records)
        if (records or errors) and (best is None or score > best[0]):
            best = (score, choice, records, errors, skipped)
    if best is None:
        return None, "no JSON-serializable calls"
    _score, arg_types, records, errors, skipped = best
    if not records:
        return None, "no scalar results"
    for index, _param in enumerate(params):
        for record in records + errors:
            actual = type_name(record["args"][index])
            if actual != arg_types[index]:
                if arg_types[index] == "f64" and actual == "i64":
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
        "errors": errors,
        "skipped": skipped,
        "backend": "python",
    }, None


def python_worker_main(config_path):
    config = json.loads(Path(config_path).read_text())
    project = Path(config["project"])
    out = {"infos": {}, "reasons": {}}
    for unit in config.get("units", []):
        try:
            info, reason = record_unit(project, unit, config.get("extra") or {}, samples=config.get("samples", True))
        except BaseException as error:
            info, reason = None, f"recorder error: {type(error).__name__}"
        if info is None:
            out["reasons"][unit["key"]] = reason or "unknown"
        else:
            out["infos"][unit["key"]] = info
    Path(config["result"]).write_text(json.dumps(out))


def record_python_units(project, units, extra, timeout=60, samples=True):
    if not units:
        return {}, {}
    state_dir = project / STATE_DIR
    state_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=state_dir) as tmp:
        tmp_path = Path(tmp)
        config_path = tmp_path / "config.json"
        result_path = tmp_path / "result.json"
        config_path.write_text(json.dumps({
            "project": str(project),
            "units": units,
            "extra": extra,
            "samples": samples,
            "result": str(result_path),
        }))
        file_dir = str(Path(__file__).resolve().parent)
        script = (
            "import sys; sys.path.insert(0, "
            + repr(file_dir)
            + "); import blood_anything as ba; ba.python_worker_main(sys.argv[1])"
        )
        completed = run_command([sys.executable, "-c", script, str(config_path)], project, timeout)
        if completed.returncode != 0 or not result_path.exists():
            detail = (completed.stdout + completed.stderr).strip()[-2000:]
            raise SystemExit(f"python recorder failed: {detail or completed.returncode}")
        data = json.loads(result_path.read_text())
    return data.get("infos", {}), data.get("reasons", {})


def sanitize_ident(text):
    cleaned = re.sub(r"[^a-z0-9_]", "_", text.lower())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_") or "fn"
    if cleaned[0].isdigit():
        cleaned = "f_" + cleaned
    if cleaned in BLOOD_KEYWORDS:
        cleaned = "fn_" + cleaned
    return cleaned


def blood_fn_name(unit):
    module = str(unit.get("module", "")).replace(".", "_")
    return sanitize_ident(f"{module}_{unit.get('func', 'fn')}")


def allocate_blood_fn(unit, state):
    existing = state["units"].get(unit["key"])
    if existing and existing.get("blood_fn"):
        return existing["blood_fn"]
    base = blood_fn_name(unit)
    used = {info.get("blood_fn") for key, info in state["units"].items() if key != unit["key"]}
    if base not in used:
        return base
    return f"{base}_{hashlib.sha1(unit['key'].encode()).hexdigest()[:6]}"


def stub_for(info):
    args = ", ".join(f"{name}: {btype}" for name, btype in zip(info["params"], info["arg_types"]))
    zero = {"i64": "0", "f64": "0.0", "str": '""', "bool": "false"}[info["return_type"]]
    fails = " fails { PortError }" if info.get("errors") else ""
    return f"pub fn {info['blood_fn']}({args}) -> {info['return_type']}{fails} {{\n    {zero}\n}}"


def tests_for_entry(key, info):
    fn = info["blood_fn"]
    fails = bool(info.get("errors"))
    blocks = []
    for index, record in enumerate(info.get("records", []), start=1):
        title = blood_literal(f"{key} case {index}")
        args = ", ".join(blood_literal(arg) for arg in record["args"])
        call = f"{fn}({args})?" if fails else f"{fn}({args})"
        blocks.append(f"test {title} {{\n    assert {call} == {blood_literal(record['result'])}\n}}")
    for index, error in enumerate(info.get("errors", []), start=1):
        title = blood_literal(f"{key} error {index}")
        args = ", ".join(blood_literal(arg) for arg in error["args"])
        kind = blood_literal(error["error"])
        blocks.append(
            f"test {title} {{\n    try {{\n        let _ = {fn}({args})?\n        assert false\n    }} catch {{\n        PortError.Failed {{ kind }} => assert kind == {kind}\n    }}\n}}"
        )
    return "\n\n".join(blocks)


def write_tests(project, state):
    parts = [f"namespace {NAMESPACE}"]
    for key in sorted(state["units"]):
        text = tests_for_entry(key, state["units"][key])
        if text:
            parts.append(text)
    write_text(project / "blood/port_tests.blood", "\n\n".join(parts) + "\n")


def write_package(project):
    blood_dir = project / "blood"
    manifest = blood_dir / "package.blood"
    if not manifest.exists():
        write_text(manifest, f'Package {{\n    name: "{NAMESPACE}"\n    version: "0.1.0"\n}}\n')
    agents = blood_dir / "AGENTS.md"
    if not agents.exists():
        write_text(agents, """# Blood port

This package is a Blood port prepared by blood-anything.

1. Read `port_tests.blood` for recorded cases. It is regenerated from state on every gate.
2. Replace each stub in `port.blood` with Blood code. Keep generated function names and signatures.
3. Run `blood-anything gate .` from the project root until it passes.

Add more cases with `blood-anything transfuse . --inputs cases.json --refresh` when a boundary is missing.
""")


def ensure_port_error(port_text):
    if "enum PortError" in port_text:
        return port_text
    marker = f"namespace {NAMESPACE}\n"
    if marker in port_text:
        return port_text.replace(marker, marker + "\n" + PORT_ERROR + "\n", 1)
    return f"namespace {NAMESPACE}\n\n{PORT_ERROR}\n{port_text}"


def prepare(project, state, unit, info):
    ensure_state(state)
    write_package(project)
    port_path = project / "blood/port.blood"
    port_text = port_path.read_text() if port_path.exists() else f"namespace {NAMESPACE}\n"
    info = dict(info)
    info["blood_fn"] = allocate_blood_fn(unit, state)
    stub = stub_for(info)
    if not re.search(rf"\bpub\s+fn\s+{re.escape(info['blood_fn'])}\b", port_text):
        if info.get("errors"):
            port_text = ensure_port_error(port_text)
        port_text = port_text.rstrip() + "\n\n" + stub + "\n"
        write_text(port_path, port_text)
    state["units"][unit["key"]] = {
        "key": unit["key"],
        "blood_fn": info["blood_fn"],
        "module": unit.get("module", ""),
        "func": unit.get("func", ""),
        "file": unit.get("file", ""),
        "line": unit.get("line", 0),
        "params": info["params"],
        "arg_types": info["arg_types"],
        "return_type": info["return_type"],
        "records": info.get("records", []),
        "errors": info.get("errors", []),
        "cases": len(info.get("records", [])),
        "errors_count": len(info.get("errors", [])),
        "skipped": info.get("skipped", 0),
        "stub": stub,
        "source_sha256": file_sha(project, unit.get("file", "")),
        "backend": info.get("backend", "python"),
    }
    write_tests(project, state)


def extract_function(text, name):
    match = re.search(rf"\bpub\s+fn\s+{re.escape(name)}\s*\(", text)
    if not match:
        return None
    i = text.find("{", match.end())
    if i < 0:
        return None
    depth = 0
    in_str = False
    in_char = False
    esc = False
    while i < len(text):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif in_char:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == "'":
                in_char = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "'":
                in_char = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[match.start(): i + 1]
        i += 1
    return None


def normalize_block(text):
    return " ".join(text.split())


def unported_units(port_text, state):
    out = []
    for key, info in state["units"].items():
        block = extract_function(port_text, info["blood_fn"])
        if block is None:
            out.append((key, "missing function"))
            continue
        if normalize_block(block) == normalize_block(info["stub"]):
            out.append((key, "stub"))
    return out


def stale_units(project, state):
    stale = []
    for key, info in state["units"].items():
        if info.get("source_sha256") != file_sha(project, info.get("file", "")):
            stale.append(key)
    meta = state.get("adapter")
    if meta and meta.get("path"):
        if meta.get("sha256") != file_sha(project, meta["path"]):
            stale.append("adapter")
    return stale


def profile_hot(project, workload, timeout=60):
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


def heldout_value(btype, rng):
    if btype == "i64":
        return rng.randint(-1000, 1000)
    if btype == "f64":
        return rng.randint(-8000, 8000) / 8.0
    if btype == "bool":
        return rng.choice([True, False])
    length = rng.randint(0, 12)
    return "".join(rng.choice(SAFE_CHARS) for _ in range(length))


def heldout_cases(state, count, seed):
    rng = random.Random(seed)
    extra = {}
    for key in sorted(state["units"]):
        info = state["units"][key]
        types = info.get("arg_types") or []
        if not types:
            continue
        existing = {json.dumps(r["args"], sort_keys=True) for r in info.get("records", [])}
        existing |= {json.dumps(e["args"], sort_keys=True) for e in info.get("errors", [])}
        cases = []
        tries = 0
        while len(cases) < count and tries < count * 5:
            tries += 1
            args = [heldout_value(t, rng) for t in types]
            label = json.dumps(args, sort_keys=True)
            if label in existing:
                continue
            existing.add(label)
            cases.append(args)
        if cases:
            extra[key] = cases
    return extra


def collect_heldout(project, state, extra, timeout):
    infos = {}
    py_units = []
    js_keys = set()
    adapter_keys = set()
    for key, info in state["units"].items():
        if key not in extra:
            continue
        backend = info.get("backend") or ("js" if str(info.get("file", "")).endswith((".js", ".mjs")) else "python")
        if backend == "python":
            py_units.append({
                "key": key,
                "module": info.get("module", ""),
                "func": info.get("func", ""),
                "file": info.get("file", ""),
                "line": info.get("line", 0),
            })
        elif backend == "js":
            js_keys.add(key)
        else:
            adapter_keys.add(key)
    if py_units:
        sub_extra = {u["key"]: extra[u["key"]] for u in py_units}
        found, _reasons = record_python_units(project, py_units, sub_extra, timeout, samples=False)
        infos.update(found)
    if js_keys:
        found, _reasons = record_js_units(project, {k: extra[k] for k in js_keys}, timeout, only=js_keys, samples=False)
        for key, info in found.items():
            if key in js_keys:
                infos[key] = info
    if adapter_keys:
        command = state_adapter_command(project, state)
        if command:
            found, _reasons = record_generic(project, command, {k: extra[k] for k in adapter_keys}, keys=adapter_keys, samples=False, timeout=timeout)
            for key, info in found.items():
                if key in adapter_keys:
                    infos[key] = info
    return infos


def extract_failures(output):
    lines = output.splitlines()
    collected = []
    capture = False
    for line in lines:
        if line.startswith(f"{NAMESPACE}."):
            capture = True
        elif line.startswith(("listed=", "ok ")):
            capture = False
        if capture:
            collected.append(line)
    return collected[:80]


def run_gate(project, state, timeout=120, held_out=8, seed=0, as_json=False):
    report = {
        "passed": False,
        "schema": state.get("schema"),
        "stale": [],
        "unported": [],
        "held_out_added": 0,
        "seed": seed,
    }

    def emit(code, message=None, reason=None):
        report["passed"] = code == 0
        if reason:
            report["reason"] = reason
        if as_json:
            print(json.dumps(report, indent=2, sort_keys=True))
        elif message:
            print(message)
        return code

    if state.get("schema") != SCHEMA:
        return emit(1, f"gate failed: state schema {state.get('schema')} is old; run `blood-anything transfuse {project} --refresh`", "legacy_state")
    port_path = project / "blood/port.blood"
    if not port_path.exists():
        return emit(1, "gate failed: blood/port.blood missing", "missing_port")
    port_text = port_path.read_text()
    stale = stale_units(project, state)
    report["stale"] = stale
    if stale:
        message = "gate failed: recordings are stale; source or adapter changed:\n" + "\n".join(f"  {key}" for key in stale)
        message += f"\nrerun `blood-anything transfuse {project} --refresh`"
        return emit(1, message, "stale_recordings")
    unported = unported_units(port_text, state)
    report["unported"] = [key for key, _reason in unported]
    if unported:
        message = "gate failed: stubs or missing functions in blood/port.blood:\n" + "\n".join(f"  {key} ({reason})" for key, reason in unported)
        return emit(1, message, "unported_units")
    tests_state = {"schema": SCHEMA, "units": copy.deepcopy(state["units"])}
    if held_out > 0:
        extra = heldout_cases(state, held_out, seed)
        try:
            held_infos = collect_heldout(project, state, extra, timeout)
        except SystemExit as error:
            return emit(1, f"gate failed: held-out recording failed: {error}", "held_out_failed")
        added = 0
        for key, hinfo in held_infos.items():
            if key not in tests_state["units"]:
                continue
            unit = tests_state["units"][key]
            seen = {json.dumps(r["args"], sort_keys=True) for r in unit.get("records", [])}
            for record in hinfo.get("records", []):
                label = json.dumps(record["args"], sort_keys=True)
                if label not in seen:
                    seen.add(label)
                    unit.setdefault("records", []).append(record)
                    added += 1
            seen_err = {json.dumps(e["args"], sort_keys=True) for e in unit.get("errors", [])}
            for error in hinfo.get("errors", []):
                label = json.dumps(error["args"], sort_keys=True)
                if label not in seen_err:
                    seen_err.add(label)
                    unit.setdefault("errors", []).append(error)
                    added += 1
        report["held_out_added"] = added
    write_tests(project, tests_state)
    try:
        completed = subprocess.run([blood_bin(), "test"], cwd=project / "blood", capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return emit(1, f"gate failed: blood test timed out after {timeout}s", "test_timeout")
    output = (completed.stdout + completed.stderr).strip()
    summary = output.splitlines()[-1] if output else ""
    report["tests"] = {
        "exit_code": completed.returncode,
        "summary": summary,
        "failures": extract_failures(output),
    }
    if completed.returncode != 0:
        if not as_json and output:
            print("\n".join(output.splitlines()[-40:]))
        return emit(1, "gate failed: blood test did not pass", "tests_failed")
    report["units"] = len(state["units"])
    report["cases"] = sum(len(info.get("records", [])) + len(info.get("errors", [])) for info in tests_state["units"].values())
    return emit(0, f"gate passed: {report['units']} units, {report['cases']} cases match recorded and held-out behavior (seed {seed})")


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


def record_one(project, unit, extra, adapter=None, timeout=60):
    if str(unit["file"]).endswith((".js", ".mjs")):
        infos, reasons = record_js_units(project, extra, timeout, only={unit["key"]})
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    if adapter and "arg_types" in unit:
        infos, reasons = record_generic(project, adapter, extra, only=unit["key"], timeout=timeout)
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    infos, reasons = record_python_units(project, [unit], extra, timeout)
    if unit["key"] in infos:
        return infos[unit["key"]], None
    return None, reasons.get(unit["key"], "not found")


def cmd_bleed(args):
    project = Path(args.project).resolve()
    state_path = project / STATE_DIR / STATE_FILE
    if state_path.exists():
        state = json.loads(state_path.read_text())
        if state.get("schema") != SCHEMA:
            if not args.refresh:
                raise SystemExit(f"state schema {state.get('schema')} is old; run `blood-anything transfuse {project} --refresh`")
            state = {"schema": SCHEMA, "tool_version": __version__, "mode": "bleed", "adapter": None, "units": state.get("units", {}), "skipped": {}}
    else:
        state = new_state("bleed")
    extra = load_extra(project, args.inputs)
    timeout = args.timeout
    adapter = adapter_command(project, getattr(args, "adapter", None))
    if args.unit:
        module, _, func = args.unit.partition(":")
        matches = [u for u in discover_units(project) if u["module"] == module and u["func"] == func]
        for file_unit in discover_js_units(project):
            if file_unit["module"] == module:
                matches.append({**file_unit, "key": f"{module}:{func}", "func": func})
        if not matches and adapter:
            matches = [u for u in generic_units(project, adapter, timeout) if u["key"] == args.unit]
        if not matches:
            raise SystemExit(f"unit not found: {args.unit}")
        unit = matches[0]
    else:
        unit = profile_hot(project, args.workload, timeout)
    if unit["key"] in state["units"] and not args.refresh and not args.inputs:
        print(f"{unit['key']} already prepared")
        return 0
    info, reason = record_one(project, unit, extra, adapter, timeout)
    if info is None:
        raise SystemExit(f"cannot record {unit['key']}: {reason}")
    if adapter:
        record_adapter_meta(project, state, adapter)
    prepare(project, state, unit, info)
    save_state(project, state)
    fn = state["units"][unit["key"]]["blood_fn"]
    print(f"bled {unit['key']} ({len(info['records'])} cases, {len(info.get('errors', []))} errors, {info['skipped']} skipped)")
    print(f"port:  {project / 'blood/port.blood'}")
    print(f"tests: {project / 'blood/port_tests.blood'}")
    print(f"next: fill {fn} in blood/port.blood, then run blood-anything gate {project}")
    return 0


def cmd_transfuse(args):
    project = Path(args.project).resolve()
    state_path = project / STATE_DIR / STATE_FILE
    if state_path.exists():
        state = json.loads(state_path.read_text())
        if state.get("schema") != SCHEMA:
            if not args.refresh:
                raise SystemExit(f"state schema {state.get('schema')} is old; run `blood-anything transfuse {project} --refresh`")
            state = {"schema": SCHEMA, "tool_version": __version__, "mode": "transfuse", "adapter": state.get("adapter"), "units": state.get("units", {}), "skipped": {}}
        state["mode"] = "transfuse"
    else:
        state = new_state("transfuse")
    ensure_state(state)
    extra = load_extra(project, args.inputs)
    timeout = args.timeout
    update_existing = args.refresh or bool(args.inputs)
    units = discover_units(project)
    js_units = discover_js_units(project)
    adapter = adapter_command(project, getattr(args, "adapter", None))
    if not units and not js_units and not adapter:
        raise SystemExit("no Python or JavaScript functions found and no .blood-anything/adapter present")
    prepared = 0
    skipped = {}
    python_targets = units if update_existing else [u for u in units if u["key"] not in state["units"]]
    if python_targets:
        infos, reasons = record_python_units(project, python_targets, extra, timeout)
        for unit in python_targets:
            if unit["key"] in infos:
                prepare(project, state, unit, infos[unit["key"]])
                prepared += 1
            else:
                skipped[unit["key"]] = reasons.get(unit["key"], "skipped")
    js_infos, js_reasons = record_js_units(project, extra, timeout)
    for key, info in js_infos.items():
        if not update_existing and key in state["units"]:
            continue
        prepare(project, state, info, info)
        prepared += 1
    skipped.update(js_reasons)
    g_infos = {}
    if adapter:
        g_infos, g_reasons = record_generic(project, adapter, extra, timeout=timeout)
        for key, info in g_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, info, info)
            prepared += 1
        skipped.update(g_reasons)
        record_adapter_meta(project, state, adapter)
    if update_existing:
        discovered = {u["key"] for u in units} | set(js_infos) | set(g_infos)
        state["units"] = {k: v for k, v in state["units"].items() if k in discovered}
        state["skipped"] = skipped
    else:
        state["skipped"].update(skipped)
    save_state(project, state)
    write_tests(project, state)
    print(f"prepared {prepared} units, {len(state['units'])} total recorded")
    for key, reason in sorted(skipped.items()):
        print(f"skipped {key}: {reason}")
    print(f"port:  {project / 'blood/port.blood'}")
    print(f"next: fill each function in blood/port.blood, then run blood-anything gate {project}")
    return 0


def cmd_context(args):
    project = Path(args.project).resolve()
    state = load_state(project)
    port_path = project / "blood/port.blood"
    port_text = port_path.read_text() if port_path.exists() else ""
    unported = dict(unported_units(port_text, state)) if port_path.exists() else {key: "missing port" for key in state["units"]}
    stale = stale_units(project, state) if state.get("schema") == SCHEMA else []
    units = {}
    for key, info in sorted(state["units"].items()):
        args_text = ", ".join(f"{name}: {btype}" for name, btype in zip(info.get("params", []), info.get("arg_types", [])))
        fails = " fails { PortError }" if info.get("errors") else ""
        units[key] = {
            "blood_fn": info.get("blood_fn"),
            "file": info.get("file"),
            "signature": f"{info.get('blood_fn')}({args_text}) -> {info.get('return_type')}{fails}",
            "cases": len(info.get("records", [])),
            "errors": len(info.get("errors", [])),
            "skipped": info.get("skipped", 0),
            "ported": key not in unported,
            "stale": key in stale,
        }
    payload = {
        "project": str(project),
        "schema": state.get("schema"),
        "tool_version": state.get("tool_version"),
        "mode": state.get("mode"),
        "adapter": state.get("adapter"),
        "stubs_remaining": len(unported),
        "stale": stale,
        "coverage": {
            "recorded_units": len(state["units"]),
            "skipped_units": len(state.get("skipped") or {}),
            "ported_units": sum(1 for u in units.values() if u["ported"]),
        },
        "skipped": state.get("skipped") or {},
        "units": units,
    }
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


def cmd_gate(args):
    project = Path(args.project).resolve()
    return run_gate(project, load_state(project), timeout=args.timeout, held_out=args.held_out, seed=args.seed, as_json=args.json)


def cmd_status(args):
    project = Path(args.project).resolve()
    state = load_state(project)
    port_path = project / "blood/port.blood"
    port_text = port_path.read_text() if port_path.exists() else ""
    unported = dict(unported_units(port_text, state))
    stale = set(stale_units(project, state))
    if state.get("schema") != SCHEMA:
        print("warning: state schema is old; run transfuse --refresh")
    for key, info in sorted(state["units"].items()):
        if key in stale:
            mark = "stale"
        elif key in unported:
            mark = "stub" if unported[key] == "stub" else "missing"
        else:
            mark = "ported"
        print(f"{mark:7} {key} ({len(info.get('records', []))} cases, {len(info.get('errors', []))} errors, {info.get('return_type')})")
    return 0


def cmd_selftest(_args):
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        write_text(project / "calc.py", "def add(a: int, b: int) -> int:\n    return a + b\n\ndef slow_double(x: int) -> int:\n    total = 0\n    for _ in range(50000):\n        total += x\n    return x * 2\n")
        write_text(project / "run.py", "import calc\nprint(calc.slow_double(21))\n")
        state = new_state("bleed")
        unit = profile_hot(project, ["python3", "run.py"], 30)
        assert unit["key"] == "calc:slow_double", unit
        infos, reasons = record_python_units(project, [unit], {}, 30)
        assert unit["key"] in infos, reasons
        prepare(project, state, unit, infos[unit["key"]])
        save_state(project, state)
        assert run_gate(project, state, timeout=60, held_out=4, seed=1) == 1
        port = project / "blood/port.blood"
        port.write_text(f"namespace {NAMESPACE}\n\npub fn calc_slow_double(x: i64) -> i64 {{\n    x * 2\n}}\n")
        assert run_gate(project, state, timeout=60, held_out=4, seed=1) == 0
        state2 = new_state("transfuse")
        units = discover_units(project)
        infos2, _ = record_python_units(project, units, {}, 30)
        for discovered in units:
            if discovered["key"] in infos2:
                prepare(project, state2, discovered, infos2[discovered["key"]])
        assert "calc:add" in state2["units"]
        print("selftest ok")
        return 0


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if argv and argv[0] == "__record__" and len(argv) >= 2:
        python_worker_main(argv[1])
        return 0
    parser = argparse.ArgumentParser(prog="blood-anything", description="Move code into Blood, verified against the original.")
    parser.add_argument("--version", action="version", version=f"blood-anything {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="check blood, python and node")
    bleed = sub.add_parser("bleed", help="port the hottest function to Blood")
    bleed.add_argument("project")
    bleed.add_argument("--unit")
    bleed.add_argument("--inputs")
    bleed.add_argument("--adapter", help="adapter command for other languages")
    bleed.add_argument("--refresh", action="store_true")
    bleed.add_argument("--timeout", type=float, default=60)
    bleed.add_argument("workload", nargs="*")
    transfuse = sub.add_parser("transfuse", help="port every function to Blood")
    transfuse.add_argument("project")
    transfuse.add_argument("--inputs")
    transfuse.add_argument("--adapter", help="adapter command for other languages")
    transfuse.add_argument("--refresh", action="store_true")
    transfuse.add_argument("--timeout", type=float, default=60)
    gate = sub.add_parser("gate", help="verify the Blood port against recorded and held-out behavior")
    gate.add_argument("project")
    gate.add_argument("--timeout", type=float, default=120)
    gate.add_argument("--held-out", type=int, default=8)
    gate.add_argument("--seed", type=int, default=0)
    gate.add_argument("--json", action="store_true")
    status = sub.add_parser("status", help="list units and whether each is still a stub")
    status.add_argument("project")
    context = sub.add_parser("context", help="print state as JSON for coding agents")
    context.add_argument("project")
    scan = sub.add_parser("scan", help="list candidate functions without executing code")
    scan.add_argument("project")
    scan.add_argument("--adapter")
    scan.add_argument("--json", action="store_true")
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
    if args.command == "scan":
        return cmd_scan(args)
    return cmd_selftest(args)


if __name__ == "__main__":
    sys.exit(main())
