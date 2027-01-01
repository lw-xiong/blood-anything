"""Generated module: recorders.js (split from blood_anything.py)."""
from pathlib import Path
import json
import re
import shutil
import subprocess
import tempfile
import types
from blood_anything_lib.config import (SKIP_DIRS)
from blood_anything_lib.recorders.adapter import (generic_type_supported)
from blood_anything_lib.recorders.common import (safe_args, safe_str, safe_value, type_name)
from blood_anything_lib.state import (write_text)


def discover_js_units(project):
    units = []
    for pattern in ("*.js", "*.mjs", "*.ts", "*.mts"):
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
    for pattern in ("*.js", "*.mjs", "*.ts", "*.mts"):
        for path in sorted(project.rglob(pattern)):
            rel = path.relative_to(project)
            if any(part in SKIP_DIRS for part in rel.parts):
                continue
            module = ".".join(rel.with_suffix("").parts)
            language = "typescript" if rel.suffix in (".ts", ".mts") else "javascript"
            text = path.read_text(errors="replace")
            for match in JS_FN_RE.finditer(text):
                name = match.group(2)
                line = text[: match.start()].count("\n") + 1
                units.append({"key": f"{module}:{name}", "module": module, "func": name, "file": str(rel), "line": line, "language": language, "async": bool(match.group(1))})
            for match in JS_ARROW_RE.finditer(text):
                name = match.group(1)
                line = text[: match.start()].count("\n") + 1
                if any(u["key"] == f"{module}:{name}" for u in units):
                    continue
                units.append({"key": f"{module}:{name}", "module": module, "func": name, "file": str(rel), "line": line, "language": language, "async": bool(match.group(2))})
    return units


def ts_type_hints(project, file_unit):
    if not str(file_unit.get("file", "")).endswith((".ts", ".mts")):
        return {}
    text = (project / file_unit["file"]).read_text(errors="replace")
    hints = {}
    ts_types = {"number": "i64", "string": "str", "boolean": "bool"}

    def split_params(raw):
        parts = []
        depth = 0
        current = []
        for ch in raw:
            if ch == "<":
                depth += 1
            elif ch == ">":
                depth = max(0, depth - 1)
            if ch == "," and depth == 0:
                parts.append("".join(current))
                current = []
            else:
                current.append(ch)
        parts.append("".join(current))
        return parts

    def parse_params(raw):
        params = []
        for part in split_params(raw):
            part = part.strip()
            if not part:
                continue
            if ":" not in part:
                return None
            name, _, rest = part.partition(":")
            typ = rest.split("=")[0].strip().rstrip("?")
            mapped = ts_types.get(typ)
            if mapped is None:
                array_match = re.fullmatch(r"(.+)\[\]", typ)
                generic_match = re.fullmatch(r"(?:Array|ReadonlyArray)<(.+)>", typ)
                inner = array_match.group(1).strip() if array_match else generic_match.group(1).strip() if generic_match else None
                if inner in ts_types:
                    mapped = f"list<{ts_types[inner]}>"
                record_match = re.fullmatch(r"(?:Record|Readonly<Record>)<\s*string\s*,\s*(.+?)\s*>", typ)
                if record_match and record_match.group(1) in ts_types:
                    mapped = f"map<str, {ts_types[record_match.group(1)]}>"
            if mapped is None:
                return None
            params.append(mapped)
        return params

    for match in re.finditer(r"export\s+(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(([^)]*)\)", text):
        params = parse_params(match.group(2))
        if params is not None:
            hints[match.group(1)] = params
    for match in re.finditer(r"export\s+(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:async\s*)?\(([^)]*)\)\s*(?::\s*[^=]+?)?=>", text):
        params = parse_params(match.group(2))
        if params is not None:
            hints[match.group(1)] = params
    return hints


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
const LIST_TYPES = ["list<i64>", "list<str>", "list<bool>", "list<f64>"];
const MAP_TYPES = ["map<str, i64>", "map<str, f64>", "map<str, bool>", "map<str, str>"];
const MAP_SAMPLES = {
  "map<str, i64>": [{}, { a: 0 }, { b: 1, a: 0 }],
  "map<str, f64>": [{}, { a: 0.5 }, { b: 1.5, a: 0.25 }],
  "map<str, bool>": [{}, { a: true }, { b: false, a: true }],
  "map<str, str>": [{}, { a: "a" }, { b: "b", a: "a" }]
};
const LIST_SAMPLES = {
  "list<i64>": [[], [0], [1, 0]],
  "list<str>": [[], ["a"], ["b", "a"]],
  "list<bool>": [[], [true], [false, true]],
  "list<f64>": [[], [0.5], [-1.5, 0.25]]
};
function samplesFor(type) {
  return SAMPLES[type] || LIST_SAMPLES[type] || MAP_SAMPLES[type];
}

function scalar(value) {
  if (typeof value === "boolean") return { value, type: "bool" };
  if (typeof value === "number") return Number.isFinite(value) ? { value, type: Number.isInteger(value) ? "i64" : "f64" } : null;
  if (typeof value === "string") return { value, type: "str" };
  return null;
}

function classify(value) {
  const s = scalar(value);
  if (s) return s;
  if (value && typeof value === "object" && !Array.isArray(value)) {
    const keys = Object.keys(value);
    if (keys.length === 0) return { value, type: "map<unknown>" };
    const first = scalar(value[keys[0]]);
    if (!first) return null;
    for (const key of keys) {
      const t = scalar(value[key]);
      if (!t || t.type !== first.type) return null;
    }
    return { value, type: `map<str, ${first.type}>` };
  }
  if (!Array.isArray(value)) return null;
  if (value.length === 0) return { value, type: "list<unknown>" };
  const inner = scalar(value[0]);
  if (!inner) return null;
  for (const item of value) {
    const t = scalar(item);
    if (!t || t.type !== inner.type) return null;
  }
  return { value, type: `list<${inner.type}>` };
}

function inferType(arg) {
  const s = scalar(arg);
  if (s) return s.type;
  if (arg && typeof arg === "object" && !Array.isArray(arg)) {
    const keys = Object.keys(arg);
    if (keys.length === 0) return "map<unknown>";
    const inner = inferType(arg[keys[0]]);
    if (!inner || inner.startsWith("list<") || inner.startsWith("map<")) return null;
    return keys.every((key) => inferType(arg[key]) === inner) ? `map<str, ${inner}>` : null;
  }
  if (!Array.isArray(arg)) return null;
  if (arg.length === 0) return "list<unknown>";
  const inner = inferType(arg[0]);
  if (!inner || inner.startsWith("list<") || inner.startsWith("map<")) return null;
  return arg.every((item) => inferType(item) === inner) ? `list<${inner}>` : null;
}

function cartesian(lists, cap = 24) {
  let acc = [[]];
  for (const list of lists) {
    const next = [];
    for (const prefix of acc) for (const item of list) next.push(prefix.concat([item]));
    acc = next;
    if (acc.length > cap) {
      const step = Math.ceil(acc.length / cap);
      acc = acc.filter((_, k) => k % step === 0).slice(0, cap);
    }
  }
  return acc;
}

function homogeneousGroups(arity) {
  if (arity === 0) return [{ types: [], args: [[]] }];
  return TYPES.concat(LIST_TYPES, MAP_TYPES).map((type) => ({ types: Array(arity).fill(type), args: cartesian(Array(arity).fill(samplesFor(type))) }));
}

function typedGroups(arity, hints) {
  if (!Array.isArray(hints) || hints.length !== arity) return null;
  if (!hints.every((type) => typeof type === "string" && samplesFor(type))) return null;
  return [{ types: hints.slice(), args: cartesian(hints.map((type) => samplesFor(type))) }];
}

function mixedGroups(arity) {
  if (arity < 2 || arity > 3) return [];
  let tuples = [[]];
  for (let i = 0; i < arity; i++) {
    const next = [];
    for (const prefix of tuples) for (const type of TYPES) next.push(prefix.concat([type]));
    tuples = next;
  }
  const groups = [];
  for (const types of tuples) {
    if (new Set(types).size === 1) continue;
    const lists = types.map((type) => SAMPLES[type].slice(0, 2));
    groups.push({ types, args: cartesian(lists, 4) });
  }
  return groups;
}

function runGroup(value, group, extraCases) {
  const records = [];
  const errors = [];
  let skipped = 0;
  const seen = new Set();
  for (const args of group.args.concat(extraCases)) {
    if (!Array.isArray(args) || args.length !== group.types.length) continue;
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
    const s = classify(result);
    if (!s) {
      skipped++;
      continue;
    }
    records.push({ args, result: s.value, result_type: s.type });
  }
  return { records, errors, skipped, score: records.length, types: group.types };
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
    if (value.constructor && value.constructor.name === "AsyncFunction") {
      units[name] = { async: true };
      continue;
    }
    const arity = value.length;
    const extra = ((entry.extra || {})[entry.key + name] || (entry.extra || {})[name] || []).filter((c) => Array.isArray(c) && c.length === arity);
    let best = null;
    const keepBest = (result) => {
      if ((result.records.length || result.errors.length) && (!best || result.score > best.score)) best = result;
    };
    if (config.samples === false) {
      if (extra.length) {
        const hints = (entry.argTypes && entry.argTypes[name]) || (entry.typeHints && entry.typeHints[name]);
        const types = Array.isArray(hints) && hints.length === arity ? hints.slice() : extra[0].map(inferType);
        const result = runGroup(value, { types, args: extra }, []);
        units[name] = { records: result.records, errors: result.errors, skipped: result.skipped, arity, arg_types: types };
      }
      continue;
    }
    const hints = entry.typeHints && entry.typeHints[name];
    const typed = typedGroups(arity, hints);
    if (typed) for (const group of typed) keepBest(runGroup(value, group, extra));
    if (!best || !best.records.length) {
      for (const group of homogeneousGroups(arity)) {
        keepBest(runGroup(value, group, extra));
        if (best && best.records.length >= 2) break;
      }
    }
    if (!best || !best.records.length) {
      for (const group of mixedGroups(arity)) keepBest(runGroup(value, group, extra));
    }
    if (best) units[name] = { records: best.records, errors: best.errors, skipped: best.skipped, arity, arg_types: best.types };
  }
  out[entry.key] = { units };
}
process.stdout.write(JSON.stringify(out));
"""


def record_js_units(project, extra, timeout=60, only=None, samples=True, arg_types=None):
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
        types_map = {}
        prefix = file_unit["module"] + ":"
        for key, types in (arg_types or {}).items():
            if key.startswith(prefix):
                types_map[key[len(prefix):]] = types
        entries.append({"key": file_unit["key"], "path": str((project / file_unit["file"]).resolve()), "extra": extra, "only": only_names, "typeHints": ts_type_hints(project, file_unit), "argTypes": types_map})
    if not entries:
        return {}, {}
    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        harness = Path(tmp) / "record.mjs"
        write_text(harness, js_record_script())
        for entry in entries:
            config_path = Path(tmp) / "config.json"
            write_text(config_path, json.dumps({"entries": [entry], "samples": samples}))
            try:
                completed = subprocess.run([node, str(harness), str(config_path)], cwd=project, capture_output=True, text=True, timeout=timeout)
            except subprocess.TimeoutExpired:
                results[entry["key"]] = {"error": f"recorder timed out after {timeout}s"}
                continue
            if completed.returncode != 0:
                results[entry["key"]] = {"error": f"recorder exited with code {completed.returncode}"}
                continue
            try:
                data = json.loads(completed.stdout)
            except json.JSONDecodeError:
                results[entry["key"]] = {"error": "recorder output unreadable"}
                continue
            if isinstance(data, dict):
                results.update(data)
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
            if data.get("async"):
                reasons[key] = "async functions are not recorded"
                continue
            arity = data.get("arity", len(data.get("arg_types") or []))
            raw_types = data.get("arg_types")
            if not (isinstance(raw_types, list) and len(raw_types) == arity and all(isinstance(t, str) and generic_type_supported(t) for t in raw_types)):
                raw_types = None
            records = []
            errors = []
            skipped = data.get("skipped", 0)
            for record in data.get("records", []):
                args = record.get("args")
                if not isinstance(args, list) or len(args) != arity or not safe_args(args):
                    skipped += 1
                    continue
                types = raw_types or [type_name(arg) for arg in args]
                if any(t is None for t in types):
                    skipped += 1
                    continue
                ok = True
                args = list(args)
                for index, (arg, expected) in enumerate(zip(args, types)):
                    actual = type_name(arg)
                    if actual != expected:
                        if expected == "f64" and actual == "i64":
                            args[index] = float(arg)
                        else:
                            ok = False
                            break
                if not ok or not safe_value(record.get("result")):
                    skipped += 1
                    continue
                result_type = type_name(record.get("result"))
                if result_type is None:
                    skipped += 1
                    continue
                if raw_types is None:
                    raw_types = types
                records.append({"args": args, "result": record["result"], "result_type": result_type})
            if raw_types is None:
                raw_types = []
            for error in data.get("errors", []):
                args = error.get("args")
                if not isinstance(args, list) or len(args) != arity or not safe_args(args) or not safe_str(error.get("error")):
                    continue
                types = raw_types or [type_name(arg) for arg in args]
                if any(t is None for t in types):
                    continue
                ok = True
                args = list(args)
                for index, (arg, expected) in enumerate(zip(args, types)):
                    actual = type_name(arg)
                    if actual != expected:
                        if expected == "f64" and actual == "i64":
                            args[index] = float(arg)
                        else:
                            ok = False
                            break
                if raw_types is None and ok:
                    raw_types = types
                if ok:
                    errors.append({"args": args, "error": error["error"]})
            if raw_types is None or any(t is None for t in raw_types):
                reasons[key] = "mixed argument types"
                continue
            if not records:
                reasons[key] = "no scalar results"
                continue
            return_types = {record["result_type"] for record in records}
            unknown_types = ("list<unknown>", "map<unknown>")
            explicit_types = {rt for rt in return_types if rt not in unknown_types}
            if len(explicit_types) == 1:
                concrete = next(iter(explicit_types))
                if all(rt in unknown_types or rt == concrete for rt in return_types) and all(
                    concrete.startswith(rt.split("<", 1)[0] + "<") for rt in return_types if rt in unknown_types
                ):
                    for record in records:
                        if record["result_type"] in unknown_types:
                            record["result_type"] = concrete
                    return_types = {concrete}
            if return_types <= {"i64", "f64"} and "f64" in return_types:
                for record in records:
                    if record["result_type"] == "i64":
                        record["result"] = float(record["result"])
                        record["result_type"] = "f64"
                return_types = {"f64"}
            if len(return_types) != 1:
                reasons[key] = "mixed return types"
                continue
            if return_types <= {"list<unknown>", "map<unknown>"}:
                reasons[key] = "unresolved return type"
                continue
            infos[key] = {
                "key": key,
                "module": file_unit["module"],
                "func": func,
                "file": file_unit["file"],
                "line": 0,
                "params": [f"a{i}" for i in range(arity)],
                "arg_types": raw_types,
                "return_type": return_types.pop(),
                "records": records,
                "errors": errors,
                "skipped": skipped,
                "backend": "js",
            }
    return infos, reasons
