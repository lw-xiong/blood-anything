#!/usr/bin/env python3
import argparse
import ast
import base64
import contextlib
import copy
import hashlib
import importlib.util
import inspect
import io
import itertools
import json
import math
import os
import pstats
import random
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import types
import typing
from pathlib import Path

__version__ = "0.3.1"

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "blood", "build", "dist", ".blood-anything"}
SCALARS = (bool, int, float, str)
NAMESPACE = "blood_port"
STATE_DIR = ".blood-anything"
STATE_FILE = "state.json"
SCHEMA = 2
BLOOD_BACKEND_VERSION = "0.0.28"
MIN_BLOOD_VERSION = (0, 0, 24)
SUPPORTED_BLOOD_SERIES = (0, 0)
STDLIB_PROFILES = {
    "0.0.24": {
        "text_push_i64": "std.text.push_i64",
        "text_push_str": "std.bytes.push_str",
        "text_from_utf8": "std.text.from_utf8_slice",
    },
    "0.0.25": {
        "text_push_i64": "std.text.push_i64",
        "text_push_str": "std.bytes.push_str",
        "text_from_utf8": "std.text.from_utf8_slice",
    },
    "0.0.26": {
        "text_push_i64": "std.text.push_i64",
        "text_push_str": "std.bytes.push_str",
        "text_from_utf8": "std.text.from_utf8_slice",
    },
    "0.0.27": {
        "text_push_i64": "std.text.push_i64",
        "text_push_str": "std.bytes.push_str",
        "text_from_utf8": "std.text.from_utf8_slice",
    },
    "0.0.28": {
        "text_push_i64": "std.text.push_i64",
        "text_push_str": "std.bytes.push_str",
        "text_from_utf8": "std.text.from_utf8_slice",
    },
}
KNOWN_LIMITATIONS = [
    "Blood compiler is pre-alpha; generated C ABI and FFI behavior are tested only for documented scalar, string and supported list signatures.",
    "Python recording covers scalar values, one-level lists/maps, scalar tuple arguments and returns, keyword-only parameters and selected class methods.",
    "Held-out tests exercise recorded types with seeded safe values; they do not prove equivalence for arbitrary inputs or side effects.",
    "Bridge wrappers cover Python ctypes and C/C++ header consumers only; other host bindings are not generated.",
]
SAFE_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -_@./éÀñЖ日"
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


_BLOOD_VERSION_CACHE = {}


def blood_version():
    binary = blood_bin()
    try:
        stat = os.stat(binary)
        cache_key = (binary, stat.st_mtime_ns, stat.st_size)
    except OSError:
        cache_key = (binary, None, None)
    if cache_key in _BLOOD_VERSION_CACHE:
        return _BLOOD_VERSION_CACHE[cache_key]
    try:
        completed = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(f"could not run Blood version check: {error}") from error
    match = re.search(r"\bblood\s+(\d+)\.(\d+)\.(\d+)\b", completed.stdout + completed.stderr)
    if not match:
        raise RuntimeError("could not determine Blood compiler version from `blood --version`")
    version = ".".join(match.groups())
    _BLOOD_VERSION_CACHE[cache_key] = version
    return version


def check_compiler():
    version = blood_version()
    parts = tuple(int(part) for part in version.split("."))
    if parts[:2] != SUPPORTED_BLOOD_SERIES or parts < MIN_BLOOD_VERSION:
        raise RuntimeError(
            f"unsupported Blood compiler {version}; supported Blood series 0.0.x with version >= 0.0.24 (tested 0.0.24 through 0.0.28)"
        )
    return version


def stdlib_profile(version=None):
    if version is None:
        try:
            version = blood_version()
        except Exception:
            version = BLOOD_BACKEND_VERSION
    return STDLIB_PROFILES.get(version, STDLIB_PROFILES[BLOOD_BACKEND_VERSION])


def compiler_metadata():
    try:
        version = blood_version()
    except Exception:
        version = None
    return {
        "name": "blood",
        "version": version,
        "backend_version": BLOOD_BACKEND_VERSION,
        "stdlib_profile": version if version in STDLIB_PROFILES else BLOOD_BACKEND_VERSION,
    }


def _classify_diagnostic(message):
    lower = message.lower()
    if "old_syntax" in lower or "syntax" in lower or "unexpected token" in lower or "parse" in lower:
        return "syntax"
    if "ownership" in lower or "borrow" in lower or "convention" in lower or "moved" in lower or "write `mut`" in lower or "view" in lower:
        return "ownership"
    if "std." in lower or "no method" in lower or "method" in lower or "unresolved" in lower:
        return "stdlib"
    if "type" in lower or "mismatch" in lower or "expected" in lower and "found" in lower:
        return "types"
    return "other"


def parse_diagnostics(output, port_text, state):
    line_map = {}
    for key, info in state.get("units", {}).items():
        block = extract_function(port_text, info.get("blood_fn", ""))
        if not block:
            continue
        start = port_text[: port_text.find(block)].count("\n") + 1
        for offset in range(block.count("\n") + 1):
            line_map[start + offset] = (key, info.get("blood_fn"))
    diagnostics = []
    seen = set()
    for raw in output.splitlines():
        line = raw.strip()
        if not line or line.startswith(("-->", "|", "hint:", "note:", "error:", "warning:")) or line.lower().startswith("blood:"):
            continue
        matches = list(re.finditer(r"([\w./-]+\.(?:blood|rs|py)):(\d+):(\d+)", line))
        if not matches:
            continue
        match = matches[-1]
        filename, line_no, column = match.group(1), int(match.group(2)), int(match.group(3))
        message = line[: match.start()].strip(" -[]") or line[match.end():].strip(" -")
        if message.startswith("rejected "):
            message = message[len("rejected "):]
        key, blood_fn = line_map.get(line_no, (None, None))
        unit_info = state.get("units", {}).get(key, {}) if key else {}
        category = _classify_diagnostic(message)
        signature = (filename, line_no, column, message)
        if signature in seen:
            continue
        seen.add(signature)
        diagnostics.append({
            "file": filename,
            "line": line_no,
            "column": column,
            "message": message,
            "category": category,
            "unit": key,
            "blood_fn": blood_fn,
            "source_file": unit_info.get("file"),
            "source_func": unit_info.get("func"),
        })
    return diagnostics


def diagnostics_by_category(diagnostics):
    grouped = {"syntax": [], "types": [], "ownership": [], "stdlib": [], "other": []}
    for item in diagnostics:
        grouped.setdefault(item.get("category", "other"), []).append(item)
    return grouped


def build_ir(state):
    units = []
    for key in sorted(state.get("units", {})):
        info = state["units"][key]
        units.append({
            "key": key,
            "source": {
                "backend": info.get("backend", "python"),
                "file": info.get("file"),
                "module": info.get("module"),
                "func": info.get("func"),
                "class": info.get("class"),
                "method": info.get("method"),
                "kind": info.get("kind"),
                "sha256": info.get("source_sha256"),
            },
            "signature": {
                "params": info.get("params") or [],
                "arg_types": info.get("arg_types") or [],
                "return_type": info.get("return_type"),
            },
            "cases": [{"args": r.get("args", []), "result": r.get("result"), "result_type": r.get("result_type")} for r in info.get("records", [])],
            "errors": [{"args": e.get("args", []), "error": e.get("error")} for e in info.get("errors", [])],
            "skipped": info.get("skipped", 0),
            "blood_fn": info.get("blood_fn"),
        })
    return {
        "ir_version": 1,
        "tool_version": __version__,
        "backend": {"name": "blood", "version": BLOOD_BACKEND_VERSION, "stdlib_profile": compiler_metadata()["stdlib_profile"]},
        "compiler": state.get("compiler") or {},
        "last_gate": state.get("last_gate"),
        "skipped": dict(sorted((state.get("skipped") or {}).items())),
        "units": units,
    }


def write_ir(project, state):
    path = project / STATE_DIR / "ir.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(build_ir(state), indent=2, sort_keys=True) + "\n")


def stdlib_changes(recorded_version, current_version):
    if not recorded_version or not current_version:
        return []
    old = STDLIB_PROFILES.get(recorded_version, {})
    new = STDLIB_PROFILES.get(current_version, {})
    changes = []
    for api in sorted(set(old) | set(new)):
        if old.get(api) != new.get(api):
            changes.append({"api": api, "recorded": old.get(api), "current": new.get(api)})
    return changes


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
    return {
        "schema": SCHEMA,
        "tool_version": __version__,
        "backend_version": BLOOD_BACKEND_VERSION,
        "compiler": compiler_metadata(),
        "mode": mode,
        "adapter": None,
        "units": {},
        "skipped": {},
    }


def ensure_state(state):
    state.setdefault("schema", SCHEMA)
    state.setdefault("tool_version", __version__)
    state.setdefault("backend_version", BLOOD_BACKEND_VERSION)
    if "compiler" not in state:
        state["compiler"] = compiler_metadata()
    state.setdefault("units", {})
    state.setdefault("skipped", {})
    state.setdefault("adapter", None)
    return state


def load_state(project):
    path = project / STATE_DIR / STATE_FILE
    if not path.exists():
        raise SystemExit(f"no {STATE_DIR}/{STATE_FILE} in {project}. Run bleed or transfuse first")
    try:
        state = json.loads(path.read_text())
    except json.JSONDecodeError as error:
        raise SystemExit(f"state file is not valid JSON: {path}: {error}")
    if not isinstance(state, dict):
        raise SystemExit(f"state file must contain a JSON object: {path}")
    return state


def save_state(project, state):
    write_text(project / STATE_DIR / STATE_FILE, json.dumps(state, indent=2, sort_keys=True) + "\n")
    write_ir(project, state)


def load_extra(project, inputs):
    if not inputs:
        return {}
    path = Path(inputs)
    if not path.is_absolute():
        path = project / path
    if not path.exists():
        raise SystemExit(f"inputs file not found: {path}")
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as error:
        raise SystemExit(f"inputs file is not valid JSON: {path}: {error}")
    if not isinstance(data, dict):
        raise SystemExit(f"inputs file must be a JSON object mapping unit keys to case lists: {path}")
    for key, cases in data.items():
        if not isinstance(key, str) or not isinstance(cases, list):
            raise SystemExit(f"inputs file entries must map unit keys to lists of argument lists: {key!r} in {path}")
        for case in cases:
            if isinstance(case, list):
                continue
            if isinstance(case, dict) and isinstance(case.get("args"), list) and isinstance(case.get("files", {}), dict):
                continue
            raise SystemExit(f"inputs file entries must be argument lists or {{args, files}} objects: {key!r} in {path}")
    return data


def discover_units(project):
    units = []
    for path in sorted(project.rglob("*.py")):
        rel = path.relative_to(project)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        try:
            tree = ast.parse(path.read_bytes())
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
            if isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
                for method in node.body:
                    if not isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) or method.name.startswith("_"):
                        continue
                    decorators = {dec.id for dec in method.decorator_list if isinstance(dec, ast.Name)}
                    kind = "static" if "staticmethod" in decorators else "class" if "classmethod" in decorators else "instance"
                    units.append({
                        "key": f"{module}:{node.name}.{method.name}",
                        "module": module,
                        "func": f"{node.name}.{method.name}",
                        "class": node.name,
                        "method": method.name,
                        "kind": kind,
                        "file": str(rel),
                        "line": method.lineno,
                        "async": isinstance(method, ast.AsyncFunctionDef),
                    })
    return units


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


GO_FUNC_RE = re.compile(r"(?m)^func\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*([^{\n]*)\{")


def go_snake(name):
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def parse_go_params(raw):
    parts = [part.strip() for part in raw.split(",") if part.strip()]
    out = []
    pending = None
    for part in reversed(parts):
        bits = part.split(None, 1)
        if len(bits) == 2:
            name, pending = bits[0].strip(), bits[1].strip()
            out.append((name, pending))
        else:
            name = bits[0]
            if pending is None:
                raise ValueError("unsupported Go parameter list")
            out.append((name, pending))
    out.reverse()
    return out


def go_blood_type(gotype):
    gotype = gotype.strip()
    scalars = {"int": "i64", "int8": "i64", "int16": "i64", "int32": "i64", "int64": "i64",
               "uint": "i64", "uint8": "i64", "uint16": "i64", "uint32": "i64", "uint64": "i64",
               "uintptr": "i64", "float32": "f64", "float64": "f64", "string": "str", "bool": "bool"}
    if gotype in scalars:
        return scalars[gotype]
    if gotype.startswith("[]"):
        inner = go_blood_type(gotype[2:])
        return f"list<{inner}>" if inner in ("i64", "f64", "str", "bool") else None
    if gotype.startswith("map[string]"):
        inner = go_blood_type(gotype[len("map[string]"):])
        return f"map<str, {inner}>" if inner in ("i64", "f64", "str", "bool") else None
    return None


def discover_go_units(project):
    units = []
    seen = set()
    for path in sorted(project.rglob("*.go")):
        rel = path.relative_to(project)
        if any(part in SKIP_DIRS for part in rel.parts) or rel.name.endswith("_test.go"):
            continue
        try:
            source = path.read_text(errors="replace")
        except OSError:
            continue
        module = ".".join(rel.with_suffix("").parts)
        for match in GO_FUNC_RE.finditer(source):
            raw_name = match.group(1)
            if raw_name.startswith("_") or raw_name in ("init", "main"):
                continue
            try:
                params = parse_go_params(match.group(2))
            except ValueError:
                continue
            returns = match.group(3).strip()
            ret_type = None if not returns or returns.startswith("(") else go_blood_type(returns)
            key = f"{module}:{go_snake(raw_name)}"
            if key in seen:
                continue
            seen.add(key)
            units.append({
                "key": key,
                "module": module,
                "func": go_snake(raw_name),
                "go_name": raw_name,
                "file": str(rel),
                "line": source[: match.start()].count("\n") + 1,
                "language": "go",
                "params": [name for name, _ in params],
                "arg_types": [go_blood_type(gotype) for _, gotype in params],
                "go_types": [gotype for _, gotype in params],
                "return_type": ret_type,
            })
    return units


def scan_go_units(project):
    return [{k: unit[k] for k in ("key", "module", "func", "file", "line", "language")} for unit in discover_go_units(project)]


def go_value_matches(btype, value):
    if btype == "i64":
        return isinstance(value, int) and not isinstance(value, bool) and -(2 ** 63) <= value < 2 ** 63
    if btype == "f64":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    if btype == "str":
        return isinstance(value, str)
    if btype == "bool":
        return isinstance(value, bool)
    if isinstance(btype, str) and btype.startswith("list<") and btype.endswith(">"):
        inner = btype[5:-1]
        return isinstance(value, list) and all(go_value_matches(inner, item) for item in value)
    if isinstance(btype, str) and btype.startswith("map<str, ") and btype.endswith(">"):
        inner = btype[9:-1]
        return isinstance(value, dict) and all(isinstance(k, str) and go_value_matches(inner, v) for k, v in value.items())
    return False


def go_arg_literal(gotype, btype, value):
    gotype = gotype.strip()
    if btype == "i64":
        if not go_value_matches(btype, value):
            return None
        return f"{gotype}({value})"
    if btype == "f64":
        if not go_value_matches(btype, value):
            return None
        return f"{gotype}({repr(float(value))})"
    if btype == "str":
        return json.dumps(value) if isinstance(value, str) else None
    if btype == "bool":
        return ("true" if value else "false") if isinstance(value, bool) else None
    if gotype.startswith("[]") and isinstance(value, list):
        inner_go, inner_blood = gotype[2:].strip(), btype[5:-1]
        items = []
        for item in value:
            lit = go_arg_literal(inner_go, inner_blood, item)
            if lit is None:
                return None
            items.append(lit)
        return f"{gotype}{{{', '.join(items)}}}"
    if gotype.startswith("map[string]") and isinstance(value, dict):
        inner_go, inner_blood = gotype[len("map[string]"):].strip(), btype[9:-1]
        items = []
        for key, item in value.items():
            lit = go_arg_literal(inner_go, inner_blood, item)
            if lit is None:
                return None
            items.append(f"{json.dumps(key)}: {lit}")
        return f"{gotype}{{{', '.join(items)}}}"
    return None


def normalize_go_result(btype, value):
    if btype == "i64":
        return value if isinstance(value, int) and not isinstance(value, bool) else None
    if btype == "f64":
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value) if math.isfinite(value) else None
        return None
    if btype == "str":
        return value if isinstance(value, str) else None
    if btype == "bool":
        return value if isinstance(value, bool) else None
    if isinstance(btype, str) and btype.startswith("list<") and btype.endswith(">") and isinstance(value, list):
        inner = btype[5:-1]
        out = [normalize_go_result(inner, item) for item in value]
        return out if all(item is not None for item in out) else None
    if isinstance(btype, str) and btype.startswith("map<str, ") and btype.endswith(">") and isinstance(value, dict):
        inner = btype[9:-1]
        out = {key: normalize_go_result(inner, item) for key, item in value.items()}
        return out if all(isinstance(key, str) and item is not None for key, item in out.items()) else None
    return None


def go_toolchain_version(go):
    try:
        out = subprocess.run([go, "env", "GOVERSION"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "1.20"
    match = re.match(r"go(\d+\.\d+)", out)
    return match.group(1) if match else "1.20"


def record_go_units(project, extra, timeout=60, only=None, samples=True):
    go = shutil.which("go")
    if not go:
        raise SystemExit("go not found; install Go 1.20+ to record Go projects")
    go_units = discover_go_units(project)
    if only is not None:
        only_set = {only} if isinstance(only, str) else set(only)
        go_units = [unit for unit in go_units if unit["key"] in only_set]
    reasons = {}
    infos = {}
    files = {}
    for unit in go_units:
        key = unit["key"]
        if len(unit["params"]) != len(unit["arg_types"]):
            reasons[key] = "unsupported Go parameter shape"
            continue
        if any(t is None or not generic_type_supported(t) for t in unit["arg_types"]) or not unit["return_type"] or not generic_type_supported(unit["return_type"]):
            reasons[key] = "unsupported Go signature"
            continue
        if any(gotype.strip() in ("uint", "uint8", "uint16", "uint32", "uint64", "uintptr", "byte") for gotype in unit.get("go_types") or []):
            reasons[key] = "unsupported Go signature"
            continue
        if samples:
            lists = [samples_for(t) for t in unit["arg_types"]]
            combos = list(itertools.product(*lists)) if lists else [()]
            if len(combos) > 24:
                step = max(1, len(combos) // 24)
                combos = combos[::step][:24]
        else:
            combos = []
        extra_cases = extra.get(key) or extra.get(unit["func"]) or []
        cases = [tuple(case) for case in extra_cases if isinstance(case, list)] + combos
        valid = []
        seen = set()
        for args in cases:
            if len(args) != len(unit["params"]):
                continue
            marker = json.dumps(list(args), sort_keys=True, default=str)
            if marker in seen:
                continue
            seen.add(marker)
            if not all(go_value_matches(t, arg) for t, arg in zip(unit["arg_types"], args)):
                continue
            valid.append(list(args))
        if not valid:
            reasons[key] = "no valid argument cases"
            continue
        files.setdefault(str(Path(unit["file"]).parent), []).append((unit, valid))
    with tempfile.TemporaryDirectory() as tmp:
        workspace = Path(tmp) / "module"
        shutil.copytree(project, workspace, ignore=shutil.ignore_patterns(".git", "node_modules", ".venv", "venv", "__pycache__", ".blood-anything", "*.c", "*.cc", "*.cpp", "*.cxx", "*.m", "*.mm", "*.s", "*.swig", "*_test.go"), ignore_dangling_symlinks=True)
        for existing_test in workspace.rglob("*_test.go"):
            existing_test.unlink()
        if not (workspace / "go.mod").exists():
            write_text(workspace / "go.mod", f"module bloodrec\n\ngo {go_toolchain_version(go)}\n")
        go_files_cache = {}
        for rel_dir, entries in files.items():
            package = None
            args_map = {}
            readable = []
            for unit, cases_list in entries:
                try:
                    source = (project / unit["file"]).read_text(errors="replace")
                except OSError:
                    reasons[unit["key"]] = "source file unreadable"
                    continue
                if package is None:
                    package_match = re.search(r"(?m)^\s*package\s+([A-Za-z_]\w*)", source)
                    if package_match:
                        package = package_match.group(1)
                readable.append((unit, cases_list))
                for match in GO_FUNC_RE.finditer(source):
                    if match.group(1) == unit["go_name"]:
                        try:
                            args_map[unit["key"]] = parse_go_params(match.group(2))
                        except ValueError:
                            args_map[unit["key"]] = []
                        break
            if not readable:
                continue
            if package is None:
                for unit, _ in readable:
                    reasons[unit["key"]] = "missing Go package declaration"
                continue
            pkg_dir = workspace / rel_dir
            cached_dir = Path(rel_dir).as_posix()
            if cached_dir not in go_files_cache:
                listed = subprocess.run([go, "list", "-f", '{{join .GoFiles "\\n"}}', "."], cwd=pkg_dir, capture_output=True, text=True)
                go_files_cache[cached_dir] = set(listed.stdout.split()) if listed.returncode == 0 else None
            built_files = go_files_cache[cached_dir]
            entries = []
            for unit, cases_list in readable:
                if built_files is not None and Path(unit["file"]).name not in built_files:
                    reasons[unit["key"]] = "file not built on this platform"
                    continue
                entries.append((unit, cases_list))
            if not entries:
                continue
            out_path = Path(tmp) / "records.json"
            test_lines = ["package " + package, "", "import (", '\t"encoding/json"', '\t"fmt"', '\t"os"', '\t"testing"', ")", "",
                          'type bloodRec struct {', '\tKey string `json:"key"`', '\tArgs []interface{} `json:"args"`', '\tResult interface{} `json:"result,omitempty"`', '\tError string `json:"error,omitempty"`', '\tOK bool `json:"ok"`', '}', 'var bloodRecs []bloodRec',
                          'func bloodCall(key string, args []interface{}, fn func() interface{}) {',
                          '\tdefer func() { if r := recover(); r != nil { bloodRecs = append(bloodRecs, bloodRec{Key: key, Args: args, Error: fmt.Sprint(r)}) } }()',
                          '\tres := fn()', '\tbloodRecs = append(bloodRecs, bloodRec{Key: key, Args: args, Result: res, OK: true})', '}',
                          'func TestBloodRecorder(t *testing.T) {']
            for unit, cases_list in entries:
                params = args_map.get(unit["key"], [])
                for args in cases_list:
                    lits, arg_lits = [], []
                    ok = True
                    for (_, gotype), btype, arg in zip(params, unit["arg_types"], args):
                        lit = go_arg_literal(gotype, btype, arg)
                        if lit is None:
                            ok = False
                            break
                        lits.append(lit)
                        if btype == "str":
                            arg_lits.append(json.dumps(arg))
                        elif btype == "bool":
                            arg_lits.append("true" if arg else "false")
                        elif btype in ("i64", "f64"):
                            arg_lits.append(repr(float(arg)) if btype == "f64" else str(arg))
                        else:
                            arg_lits.append(lit)
                    if not ok:
                        continue
                    test_lines.append(f'\tbloodCall({json.dumps(unit["key"])}, []interface{{}}{{{", ".join(arg_lits)}}}, func() interface{{}} {{ return {unit["go_name"]}({", ".join(lits)}) }})')
            test_lines.extend(['\tb, err := json.Marshal(bloodRecs)', '\tif err != nil { t.Fatal(err) }', '\tif err := os.WriteFile(os.Getenv("BLOOD_RECORD_OUT"), b, 0644); err != nil { t.Fatal(err) }', '}', ''])
            recorder_path = pkg_dir / "zz_blood_recorder_test.go"
            write_text(recorder_path, "\n".join(test_lines))
            env = os.environ.copy()
            env["BLOOD_RECORD_OUT"] = str(out_path)
            try:
                proc = subprocess.Popen([go, "test", "-run", "^TestBloodRecorder$", "."], cwd=pkg_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace", start_new_session=True)
                try:
                    stdout, stderr = proc.communicate(timeout=timeout)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    proc.communicate()
                    for unit, _ in entries:
                        reasons[unit["key"]] = f"go test timed out after {timeout}s"
                    continue
                if proc.returncode != 0:
                    lines = [line.strip() for line in (stdout + stderr).strip().splitlines() if line.strip()]
                    errors = [line for line in lines if ".go:" in line][:2] or lines[-2:]
                    reason = "go test failed" + (": " + " | ".join(errors)[:240] if errors else "")
                    for unit, _ in entries:
                        reasons[unit["key"]] = reason
                    continue
                try:
                    rows = json.loads(out_path.read_text())
                except (OSError, json.JSONDecodeError) as error:
                    for unit, _ in entries:
                        reasons[unit["key"]] = f"go recorder output unreadable: {error}"
                    continue
            finally:
                recorder_path.unlink(missing_ok=True)
                out_path.unlink(missing_ok=True)
            per_key = {}
            for row in rows if isinstance(rows, list) else []:
                if not isinstance(row, dict) or not isinstance(row.get("key"), str):
                    continue
                per_key.setdefault(row["key"], []).append(row)
            for unit, cases_list in entries:
                key = unit["key"]
                records, errors = [], []
                skipped = 0
                for row in per_key.get(key, []):
                    args = row.get("args")
                    if not isinstance(args, list) or len(args) != len(unit["arg_types"]):
                        skipped += 1
                        continue
                    if not all(go_value_matches(t, arg) for t, arg in zip(unit["arg_types"], args)):
                        skipped += 1
                        continue
                    args = [float(arg) if t == "f64" and isinstance(arg, int) else arg for t, arg in zip(unit["arg_types"], args)]
                    if row.get("ok"):
                        result = normalize_go_result(unit["return_type"], row.get("result"))
                        if result is None:
                            skipped += 1
                            continue
                        records.append({"args": args, "result": result, "result_type": unit["return_type"]})
                    elif isinstance(row.get("error"), str) and row["error"]:
                        errors.append({"args": args, "error": row["error"]})
                    else:
                        skipped += 1
                if not records:
                    reasons[key] = "no scalar results"
                    continue
                infos[key] = {
                    "key": key,
                    "module": unit["module"],
                    "func": unit["func"],
                    "file": unit["file"],
                    "line": unit["line"],
                    "params": [f"a{i}" for i in range(len(unit["params"]))],
                    "arg_types": unit["arg_types"],
                    "return_type": unit["return_type"],
                    "records": records,
                    "errors": errors,
                    "skipped": skipped,
                    "backend": "go",
                }
    return infos, reasons

C_FUNC_RE = re.compile(r"(?m)^[ \t]*(?!if\b|for\b|while\b|switch\b|return\b)([A-Za-z_][\w \t\*]*?)\b([A-Za-z_]\w*)\s*\(([^)]*)\)\s*\{")


def c_string_literal(value):
    out = ['"']
    for ch in value:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def c_blood_type(raw):
    cleaned = " ".join(raw.replace("const", " ").replace("static", " ").replace("inline", " ").replace("register", " ").split())
    if "*" in cleaned:
        if "char" in cleaned:
            return "str"
        return None
    if cleaned in ("bool", "_Bool"):
        return "bool"
    if cleaned in ("float", "double"):
        return "f64"
    if cleaned in ("int", "long", "short", "signed", "unsigned", "long long", "unsigned long", "unsigned long long",
                   "short int", "long int", "unsigned int", "unsigned short", "unsigned char", "char",
                   "int8_t", "int16_t", "int32_t", "int64_t", "uint8_t", "uint16_t", "uint32_t", "uint64_t",
                   "size_t", "ssize_t", "ptrdiff_t", "intptr_t", "uintptr_t"):
        return "i64"
    return None


def discover_c_units(project):
    units = []
    for path in sorted(project.rglob("*.c")):
        rel = path.relative_to(project)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        try:
            source = path.read_text(errors="replace")
        except OSError:
            continue
        module = ".".join(rel.with_suffix("").parts)
        for match in C_FUNC_RE.finditer(source):
            raw_return = match.group(1).strip()
            name = match.group(2)
            if name in ("if", "for", "while", "switch", "return") or raw_return.endswith(("=", "(")):
                continue
            param_text = match.group(3).strip()
            params = []
            if param_text and param_text != "void":
                ok = True
                for part in param_text.split(","):
                    part = part.strip()
                    if not part or part == "...":
                        ok = False
                        break
                    names = re.findall(r"[A-Za-z_]\w*", part)
                    if not names:
                        ok = False
                        break
                    pname = names[-1]
                    ptype = part[: part.rfind(pname)].strip()
                    params.append({"name": pname, "raw": ptype, "blood": c_blood_type(ptype)})
                if not ok:
                    continue
            ret_type = c_blood_type(raw_return)
            units.append({
                "key": f"{module}:{name}",
                "module": module,
                "func": name,
                "file": str(rel),
                "line": source[: match.start()].count("\n") + 1,
                "language": "c",
                "return_raw": raw_return,
                "return_type": ret_type,
                "params": params,
                "param_raw": match.group(3).strip(),
                "arg_types": [param["blood"] for param in params],
            })
    return units


def scan_c_units(project):
    return [{k: unit[k] for k in ("key", "module", "func", "file", "line", "language")} for unit in discover_c_units(project)]


def c_arg_literal(unit_param, value):
    btype = unit_param["blood"]
    raw = unit_param["raw"]
    if isinstance(btype, str) and btype.startswith("list<") and btype.endswith(">"):
        vector_match = re.search(r"std::vector\s*<(.+)>", raw)
        if not vector_match or not isinstance(value, list):
            return None
        inner_raw = vector_match.group(1).strip()
        inner_type = btype[5:-1]
        items = []
        for item in value:
            lit = c_arg_literal({"raw": inner_raw, "blood": inner_type}, item)
            if lit is None:
                return None
            items.append(lit)
        return "std::vector<" + inner_raw + ">{" + ", ".join(items) + "}"
    if btype == "i64":
        if not go_value_matches("i64", value):
            return None
        return f"(({raw}){value})"
    if btype == "f64":
        if not go_value_matches("f64", value):
            return None
        return f"(({raw}){repr(float(value))})"
    if btype == "bool":
        return ("(({0})true)".format(raw) if value else "(({0})false)".format(raw)) if isinstance(value, bool) else None
    if btype == "str":
        if not isinstance(value, str):
            return None
        if "string" in raw:
            return f"std::string({c_string_literal(value)})"
        return f"(({raw}){c_string_literal(value)})"
    return None


def cpp_blood_type(raw):
    cleaned = " ".join(raw.replace("const", " ").replace("volatile", " ").replace("&", " ").split())
    if "std::string" in cleaned or cleaned == "string":
        return "str"
    vector_match = re.search(r"std::vector\s*<(.+)>", cleaned)
    if vector_match:
        inner = cpp_blood_type(vector_match.group(1))
        if inner in ("i64", "f64", "str", "bool"):
            return f"list<{inner}>"
        return None
    return c_blood_type(raw)


CPP_FUNC_RE = re.compile(r"(?m)^[ \t]*(?!if\b|for\b|while\b|switch\b|return\b)([A-Za-z_][\w \t\*:&<>]*?)\b([A-Za-z_]\w*)\s*\(([^)]*)\)\s*(?:const\s*)?\{")


def discover_cpp_units(project):
    units = []
    for pattern in ("*.cpp", "*.cc", "*.cxx"):
        for path in sorted(project.rglob(pattern)):
            rel = path.relative_to(project)
            if any(part in SKIP_DIRS for part in rel.parts):
                continue
            try:
                source = path.read_text(errors="replace")
            except OSError:
                continue
            module = ".".join(rel.with_suffix("").parts)
            for match in CPP_FUNC_RE.finditer(source):
                raw_return = match.group(1).strip()
                name = match.group(2)
                if name in ("if", "for", "while", "switch", "return", "catch") or raw_return.endswith(("=", "(")):
                    continue
                param_text = match.group(3).strip()
                params = []
                if param_text and param_text != "void":
                    ok = True
                    for part in param_text.split(","):
                        part = part.strip()
                        if not part or part == "...":
                            ok = False
                            break
                        names = re.findall(r"[A-Za-z_]\w*", part)
                        if not names:
                            ok = False
                            break
                        pname = names[-1]
                        ptype = part[: part.rfind(pname)].strip()
                        params.append({"name": pname, "raw": ptype, "blood": cpp_blood_type(ptype)})
                    if not ok:
                        continue
                ret_type = cpp_blood_type(raw_return)
                units.append({
                    "key": f"{module}:{name}",
                    "module": module,
                    "func": name,
                    "file": str(rel),
                    "line": source[: match.start()].count("\n") + 1,
                    "language": "cpp",
                    "return_raw": raw_return,
                    "return_type": ret_type,
                    "params": params,
                    "param_raw": match.group(3).strip(),
                    "arg_types": [param["blood"] for param in params],
                })
    return units


def scan_cpp_units(project):
    return [{k: unit[k] for k in ("key", "module", "func", "file", "line", "language")} for unit in discover_cpp_units(project)]


def record_c_units(project, extra, timeout=60, only=None, samples=True, language="c"):
    is_cpp = language == "cpp"
    gcc = (shutil.which("g++") or shutil.which("clang++")) if is_cpp else (shutil.which("cc") or shutil.which("gcc"))
    if not gcc:
        label = "C++" if is_cpp else "C"
        raise SystemExit(f"{label} compiler not found; install gcc/clang to record {label} projects")
    units = discover_cpp_units(project) if is_cpp else discover_c_units(project)
    if only is not None:
        only_set = {only} if isinstance(only, str) else set(only)
        units = [unit for unit in units if unit["key"] in only_set]
    reasons = {}
    infos = {}
    files = {}
    for unit in units:
        key = unit["key"]
        if not unit["return_type"] or any(t is None for t in unit["arg_types"]):
            reasons[key] = ("unsupported C++ signature" if is_cpp else "unsupported C signature")
            continue
        if not samples:
            combos = []
        else:
            lists = [samples_for(t) for t in unit["arg_types"]]
            combos = list(itertools.product(*lists)) if lists else [()]
            if len(combos) > 24:
                step = max(1, len(combos) // 24)
                combos = combos[::step][:24]
        extra_cases = extra.get(key) or extra.get(unit["func"]) or []
        cases = [tuple(case) for case in extra_cases if isinstance(case, list)] + combos
        valid, seen = [], set()
        for args in cases:
            if len(args) != len(unit["params"]):
                continue
            marker = json.dumps(list(args), sort_keys=True, default=str)
            if marker in seen:
                continue
            seen.add(marker)
            if not all(go_value_matches(t, arg) for t, arg in zip(unit["arg_types"], args)):
                continue
            valid.append(list(args))
        if not valid:
            reasons[key] = "no valid argument cases"
            continue
        files.setdefault(unit["file"], []).append((unit, valid))
    for rel_file, entries in files.items():
        source_path = project / rel_file
        project_dir = source_path.parent
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            compile_std = "c++17" if is_cpp else "c11"
            patterns = ("*.cpp", "*.cc", "*.cxx") if is_cpp else ("*.c",)
            sibling_sources = []
            for pattern in patterns:
                for sibling in sorted(source_path.parent.glob(pattern)):
                    if not sibling.is_file():
                        continue
                    if sibling.name.startswith("test_") or sibling.stem.endswith("_test"):
                        continue
                    sibling_sources.append(sibling)
            if source_path not in sibling_sources:
                sibling_sources.insert(0, source_path)
            objects = []
            compile_failed = False
            for index, sibling in enumerate(sibling_sources):
                obj = tmp_path / f"source_{index}.o"
                compiled = subprocess.run([gcc, f"-std={compile_std}", "-O0", f"-Dmain=blood_source_main_{index}", "-I", str(project_dir), "-I", str(source_path.parent), "-c", str(sibling), "-o", str(obj)], capture_output=True, text=True, timeout=timeout)
                if compiled.returncode != 0:
                    detail = (compiled.stderr or compiled.stdout).strip().splitlines()
                    reason = ("C++" if is_cpp else "C") + " compile failed" + (": " + detail[-1][:160] if detail else "")
                    for unit, _ in entries:
                        reasons[unit["key"]] = reason
                    compile_failed = True
                    break
                objects.append(obj)
            if compile_failed:
                continue
            lines = ["#include <stdio.h>", "#include <stdlib.h>", "#include <stdbool.h>", "#include <stdint.h>", "#include <string.h>", "#include <math.h>"]
            if is_cpp:
                lines.append("#include <string>")
                lines.append("#include <vector>")
            lines.append("")
            for unit, _ in entries:
                lines.append(f"extern {unit['return_raw']} {unit['func']}({unit['param_raw']});")
            lines += [
                "static void bl_str(const char *s) { if (!s) { printf(\"null\"); return; } putchar('\"'); for (const unsigned char *p=(const unsigned char*)s; *p; p++) { unsigned char c=*p; if (c=='\"' || c=='\\\\') { putchar('\\\\'); putchar(c); } else if (c=='\\n') printf(\"\\\\n\"); else if (c=='\\r') printf(\"\\\\r\"); else if (c=='\\t') printf(\"\\\\t\"); else if (c < 0x20) printf(\"\\\\u%04x\", c); else putchar(c); } putchar('\"'); }",
                "static void bl_i64(long long v) { printf(\"%lld\", v); }",
                "static void bl_f64(double v) { if (!isfinite(v)) { printf(\"null\"); return; } printf(\"%.17g\", v); }",
                "static void bl_bool(bool v) { printf(\"%s\", v ? \"true\" : \"false\"); }",
                "int main(int argc, char **argv) {",
                "\tif (argc < 2) return 2;",
                "\tconst char *key = argv[1];",
            ]
            for unit, cases_list in entries:
                params = unit["params"]
                lines.append(f'\tif (strcmp(key, {c_string_literal(unit["key"])}) == 0) {{')
                for args in cases_list:
                    lits = [c_arg_literal(param, arg) for param, arg in zip(params, args)]
                    if any(lit is None for lit in lits):
                        continue
                    lines.append("\t\t{")
                    call = f"{unit['func']}({', '.join(lits)})"
                    ret = unit["return_type"]
                    if isinstance(ret, str) and ret.startswith("list<"):
                        lines.append(f"\t\t\t{unit['return_raw']} res = {call};")
                    elif ret == "str":
                        if is_cpp and "string" in unit["return_raw"]:
                            lines.append(f"\t\t\tstd::string res = {call};")
                        else:
                            lines.append(f"\t\t\tconst char *res = {call};")
                    elif ret == "f64":
                        lines.append(f"\t\t\tdouble res = (double)({call});")
                    elif ret == "bool":
                        lines.append(f"\t\t\tbool res = (bool)({call});")
                    else:
                        lines.append(f"\t\t\tlong long res = (long long)({call});")
                    lines.append(f'\t\t\tprintf("BLOODREC {{\\"key\\":\\"{unit["key"]}\\",\\"args\\":[");')
                    for index, (arg, lit, param) in enumerate(zip(args, lits, params)):
                        if index:
                            lines.append('\t\t\tprintf(",");')
                        btype = param["blood"]
                        if isinstance(btype, str) and btype.startswith("list<"):
                            inner = btype[5:-1]
                            lines.append('\t\t\tprintf("[");')
                            for item_index, item in enumerate(arg):
                                if item_index:
                                    lines.append('\t\t\tprintf(",");')
                                if inner == "str":
                                    lines.append(f"\t\t\tbl_str({c_string_literal(item)});")
                                elif inner == "bool":
                                    lines.append("\t\t\tbl_bool(" + ("true" if item else "false") + ");")
                                elif inner == "f64":
                                    lines.append(f"\t\t\tbl_f64({repr(float(item))});")
                                else:
                                    lines.append(f"\t\t\tbl_i64({int(item)}LL);")
                            lines.append('\t\t\tprintf("]");')
                        elif btype == "str":
                            if "string" in param["raw"]:
                                lines.append(f"\t\t\tbl_str(({lit}).c_str());")
                            else:
                                lines.append(f"\t\t\tbl_str({lit});")
                        elif btype == "f64":
                            lines.append(f"\t\t\tbl_f64((double)({lit}));")
                        elif btype == "bool":
                            lines.append(f"\t\t\tbl_bool((bool)({lit}));")
                        else:
                            lines.append(f"\t\t\tbl_i64((long long)({lit}));")
                    lines.append('\t\t\tprintf("],\\"result\\":");')
                    if isinstance(ret, str) and ret.startswith("list<"):
                        inner = ret[5:-1]
                        lines.append('\t\t\tprintf("[");')
                        lines.append("\t\t\tfor (size_t bi = 0; bi < res.size(); bi++) {")
                        lines.append('\t\t\t\tif (bi > 0) printf(",");')
                        if inner == "str":
                            lines.append("\t\t\t\tbl_str(res[bi].c_str());")
                        elif inner == "bool":
                            lines.append("\t\t\t\tbl_bool(res[bi]);")
                        elif inner == "f64":
                            lines.append("\t\t\t\tbl_f64((double)res[bi]);")
                        else:
                            lines.append("\t\t\t\tbl_i64((long long)res[bi]);")
                        lines.append("\t\t\t}")
                        lines.append('\t\t\tprintf("]");')
                    elif ret == "str":
                        if is_cpp and "string" in unit["return_raw"]:
                            lines.append('\t\t\tbl_str(res.c_str());')
                        else:
                            lines.append('\t\t\tbl_str(res);')
                    elif ret == "f64":
                        lines.append('\t\t\tbl_f64(res);')
                    elif ret == "bool":
                        lines.append('\t\t\tbl_bool(res);')
                    else:
                        lines.append('\t\t\tbl_i64(res);')
                    lines.append('\t\t\tprintf(",\\"ok\\":true}\\n");')
                    lines.append("\t\t}")
                lines.append("\t\treturn 0;")
                lines.append("\t}")
            lines.append("\treturn 0;")
            lines.append("}")
            harness = tmp_path / ("recorder.cpp" if is_cpp else "recorder.c")
            write_text(harness, "\n".join(l for l in lines if l is not None) + "\n")
            executable = tmp_path / "recorder"
            compiled = subprocess.run([gcc, f"-std={compile_std}", "-O0", "-I", str(project_dir), str(harness), *[str(obj) for obj in objects], "-o", str(executable), "-lm"], capture_output=True, text=True, timeout=timeout)
            if compiled.returncode != 0:
                detail = (compiled.stderr or compiled.stdout).strip().splitlines()
                reason = ("C++" if is_cpp else "C") + " harness compile failed" + (": " + detail[-1][:160] if detail else "")
                for unit, _ in entries:
                    reasons[unit["key"]] = reason
                continue
            for unit, cases_list in entries:
                key = unit["key"]
                try:
                    completed = subprocess.run([str(executable), key], capture_output=True, text=True, timeout=timeout)
                except subprocess.TimeoutExpired:
                    reasons[key] = ("C++" if is_cpp else "C") + " recorder timed out"
                    continue
                if completed.returncode != 0:
                    reasons[key] = f"{('C++' if is_cpp else 'C')} recorder crashed with exit code {completed.returncode}"
                    continue
                rows = []
                for line in completed.stdout.splitlines():
                    if line.startswith("BLOODREC "):
                        try:
                            rows.append(json.loads(line[len("BLOODREC "):]))
                        except json.JSONDecodeError:
                            pass
                records, errors, skipped = [], [], 0
                for row in rows:
                    args = row.get("args")
                    if not isinstance(args, list) or len(args) != len(unit["arg_types"]):
                        skipped += 1
                        continue
                    if not all(go_value_matches(t, arg) for t, arg in zip(unit["arg_types"], args)):
                        skipped += 1
                        continue
                    args = [float(arg) if t == "f64" and isinstance(arg, int) else arg for t, arg in zip(unit["arg_types"], args)]
                    if row.get("ok"):
                        result = normalize_go_result(unit["return_type"], row.get("result"))
                        if result is None:
                            skipped += 1
                            continue
                        records.append({"args": args, "result": result, "result_type": unit["return_type"]})
                    else:
                        skipped += 1
                if not records:
                    reasons[key] = "no scalar results"
                    continue
                infos[key] = {
                    "key": key,
                    "module": unit["module"],
                    "func": unit["func"],
                    "file": unit["file"],
                    "line": unit["line"],
                    "params": [f"a{i}" for i in range(len(unit["params"]))],
                    "arg_types": unit["arg_types"],
                    "return_type": unit["return_type"],
                    "records": records,
                    "errors": errors,
                    "skipped": skipped,
                    "backend": "cpp" if is_cpp else "c",
                }
    return infos, reasons

RUST_FN_RE = re.compile(r"(?m)^\s*(?:pub\s+)?(?:async\s+)?fn\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*(?:->\s*([^{]+?))?\s*\{")


def rust_string_literal(value):
    out = ['"']
    for ch in value:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def rust_blood_type(raw):
    text = raw.strip()
    if text.startswith("&"):
        text = re.sub(r"^&\s*(?:'[A-Za-z_]\w*\s*)?(?:mut\s+)?", "", text).strip()
        if text == "str":
            return "str"
        return None
    text = text.strip()
    mapping = {"i8": "i64", "i16": "i64", "i32": "i64", "i64": "i64", "i128": "i64", "isize": "i64",
               "u8": "i64", "u16": "i64", "u32": "i64", "u64": "i64", "u128": "i64", "usize": "i64",
               "f32": "f64", "f64": "f64", "bool": "bool", "str": "str", "String": "str"}
    if text in mapping:
        return mapping[text]
    if text.startswith("Vec<") and text.endswith(">"):
        inner = rust_blood_type(text[4:-1])
        if inner in ("i64", "f64", "str", "bool"):
            return f"list<{inner}>"
    return None



def record_cpp_units(project, extra, timeout=60, only=None, samples=True):
    return record_c_units(project, extra, timeout, only=only, samples=samples, language="cpp")


def discover_rust_units(project):
    units = []
    for path in sorted(project.rglob("*.rs")):
        rel = path.relative_to(project)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        try:
            source = path.read_text(errors="replace")
        except OSError:
            continue
        module = ".".join(rel.with_suffix("").parts)
        for match in RUST_FN_RE.finditer(source):
            header = match.group(0)
            name = match.group(1)
            if "async" in header or name.startswith("_") or name == "main":
                continue
            raw_params = []
            ok = True
            for part in match.group(2).split(","):
                part = part.strip()
                if not part:
                    continue
                if "self" in part or ":" not in part:
                    ok = False
                    break
                pname, ptype = part.split(":", 1)
                pname = re.sub(r"^mut\s+", "", pname.strip())
                raw_params.append((pname, ptype.strip()))
            if not ok:
                continue
            returns = (match.group(3) or "").strip()
            ret_type = rust_blood_type(returns) if returns else None
            units.append({
                "key": f"{module}:{name}",
                "module": module,
                "func": name,
                "file": str(rel),
                "line": source[: match.start()].count("\n") + 1,
                "language": "rust",
                "return_raw": returns,
                "return_type": ret_type,
                "params": raw_params,
                "arg_types": [rust_blood_type(ptype) for _, ptype in raw_params],
            })
    return units


def scan_rust_units(project):
    return [{k: unit[k] for k in ("key", "module", "func", "file", "line", "language")} for unit in discover_rust_units(project)]


def rust_value_matches(raw_type, btype, value):
    if isinstance(btype, str) and btype.startswith("list<") and btype.endswith(">"):
        raw = raw_type.strip()
        if not (raw.startswith("Vec<") and raw.endswith(">")) or not isinstance(value, list):
            return False
        return all(rust_value_matches(raw[4:-1].strip(), btype[5:-1], item) for item in value)
    if btype == "i64":
        if not go_value_matches("i64", value):
            return False
        bare = raw_type.strip()
        if bare.startswith("u") and value < 0:
            return False
        limits = {"i8": (-128, 127), "i16": (-32768, 32767), "i32": (-2**31, 2**31 - 1), "i128": (-(2**127), 2**127 - 1),
                  "u8": (0, 255), "u16": (0, 65535), "u32": (0, 2**32 - 1), "u64": (0, 2**64 - 1), "u128": (0, 2**128 - 1),
                  "usize": (0, 2**64 - 1), "isize": (-(2**63), 2**63 - 1)}
        if bare in limits and not (limits[bare][0] <= value <= limits[bare][1]):
            return False
        return True
    if btype == "f64":
        return go_value_matches("f64", value)
    if btype == "bool":
        return isinstance(value, bool)
    if btype == "str":
        return isinstance(value, str)
    return False


def rust_arg_literal(raw_type, btype, value):
    raw = raw_type.strip()
    if isinstance(btype, str) and btype.startswith("list<") and btype.endswith(">"):
        if not (raw.startswith("Vec<") and raw.endswith(">")) or not isinstance(value, list):
            return None
        inner_raw, inner_type = raw[4:-1].strip(), btype[5:-1]
        items = []
        for item in value:
            lit = rust_arg_literal(inner_raw, inner_type, item)
            if lit is None:
                return None
            items.append(lit)
        return "vec![" + ", ".join(items) + "]"
    if btype == "i64":
        if not rust_value_matches(raw, btype, value):
            return None
        return f"({value} as {raw})"
    if btype == "f64":
        if not rust_value_matches(raw, btype, value):
            return None
        return f"({repr(float(value))} as {raw})"
    if btype == "bool":
        return "true" if value is True else "false" if value is False else None
    if btype == "str":
        if not isinstance(value, str):
            return None
        if raw == "String":
            return f"{rust_string_literal(value)}.to_string()"
        if raw.startswith("&") and raw.endswith("str"):
            return rust_string_literal(value)
    return None


def record_rust_units(project, extra, timeout=60, only=None, samples=True):
    rustc = shutil.which("rustc")
    if not rustc:
        raise SystemExit("rustc not found; install Rust to record Rust projects")
    units = discover_rust_units(project)
    if only is not None:
        only_set = {only} if isinstance(only, str) else set(only)
        units = [unit for unit in units if unit["key"] in only_set]
    reasons = {}
    infos = {}
    files = {}
    for unit in units:
        key = unit["key"]
        if not unit["return_type"] or any(t is None for t in unit["arg_types"]):
            reasons[key] = "unsupported Rust signature"
            continue
        if any(not generic_type_supported(t) for t in [unit["return_type"], *unit["arg_types"]]):
            reasons[key] = "unsupported Rust signature"
            continue
        if not samples:
            combos = []
        else:
            lists = [samples_for(t) for t in unit["arg_types"]]
            combos = list(itertools.product(*lists)) if lists else [()]
            if len(combos) > 24:
                step = max(1, len(combos) // 24)
                combos = combos[::step][:24]
        extra_cases = extra.get(key) or extra.get(unit["func"]) or []
        cases = [tuple(case) for case in extra_cases if isinstance(case, list)] + combos
        valid, seen = [], set()
        for args in cases:
            if len(args) != len(unit["params"]):
                continue
            marker = json.dumps(list(args), sort_keys=True, default=str)
            if marker in seen:
                continue
            seen.add(marker)
            if not all(rust_value_matches(raw, t, arg) for (_, raw), t, arg in zip(unit["params"], unit["arg_types"], args)):
                continue
            valid.append(list(args))
        if not valid:
            reasons[key] = "no valid argument cases"
            continue
        files.setdefault(unit["file"], []).append((unit, valid))
    for rel_file, entries in files.items():
        source = (project / rel_file).read_text(errors="replace")
        helpers = [
            "#[allow(dead_code)]",
            'fn bl_str<S: AsRef<str>>(s: S) { let s = s.as_ref(); print!("\\""); for c in s.chars() { for e in c.escape_default() { print!("{}", e); } } print!("\\""); }',
            '#[allow(dead_code)] fn bl_i64(v: i64) { print!("{}", v); }',
            '#[allow(dead_code)] fn bl_f64(v: f64) { if v.is_finite() { print!("{}", v); } else { print!("null"); } }',
            '#[allow(dead_code)] fn bl_bool(v: bool) { print!("{}", if v { "true" } else { "false" }); }',
            "fn main() {",
            "    let key = std::env::args().nth(1).unwrap_or_default();",
        ]
        lines = source.splitlines() + [""] + helpers
        for unit, cases_list in entries:
            key_json = json.dumps(unit["key"])
            lines.append(f"    if key == {key_json} {{")
            for args in cases_list:
                lits = [rust_arg_literal(raw, t, arg) for (_, raw), t, arg in zip(unit["params"], unit["arg_types"], args)]
                if any(lit is None for lit in lits):
                    continue
                lines.append("        {")
                lines.append(f"            let res = {unit['func']}({', '.join(lits)});")
                prefix = f'BLOODREC {{"key":{key_json},"args":['
                lines.append(f'            print!("{{}}", r#"{prefix}"#);')
                for index, (lit, btype, arg_value) in enumerate(zip(lits, unit["arg_types"], args)):
                    if index:
                        lines.append('            print!(",");')
                    if isinstance(btype, str) and btype.startswith("list<"):
                        inner = btype[5:-1]
                        lines.append('            print!("[");')
                        for item_index, item in enumerate(arg_value):
                            if item_index:
                                lines.append('            print!(",");')
                            if inner == "str":
                                lines.append(f"            bl_str({rust_string_literal(item)});")
                            elif inner == "bool":
                                lines.append("            bl_bool(" + ("true" if item else "false") + ");")
                            elif inner == "f64":
                                lines.append(f"            bl_f64({repr(float(item))});")
                            else:
                                lines.append(f"            bl_i64({int(item)}i64);")
                        lines.append('            print!("]");')
                    else:
                        lines.append(f"            bl_{btype}({lit});")
                lines.append('            print!("{}", r#"],"result":"#);')
                ret = unit["return_type"]
                if isinstance(ret, str) and ret.startswith("list<"):
                    inner = ret[5:-1]
                    lines.append('            print!("[");')
                    lines.append("            for (i, item) in res.iter().enumerate() {")
                    lines.append('                if i > 0 { print!(","); }')
                    if inner == "i64":
                        lines.append("                bl_i64(*item as i64);")
                    elif inner == "f64":
                        lines.append("                bl_f64(*item as f64);")
                    elif inner == "bool":
                        lines.append("                bl_bool(*item);")
                    elif "String" in str(unit.get("return_raw", "")):
                        lines.append("                bl_str(item.as_str());")
                    else:
                        lines.append("                bl_str(*item);")
                    lines.append("            }")
                    lines.append('            print!("]");')
                elif ret == "i64":
                    lines.append("            bl_i64(res as i64);")
                elif ret == "f64":
                    lines.append("            bl_f64(res as f64);")
                elif ret == "bool":
                    lines.append("            bl_bool(res);")
                else:
                    lines.append("            bl_str(res);")
                lines.append('            println!("{}", r#","ok":true}"#);')
                lines.append("        }")
            lines.append("        return;")
            lines.append("    }")
        lines.append("}")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source_file = tmp_path / "recorder.rs"
            write_text(source_file, "\n".join(lines) + "\n")
            executable = tmp_path / "recorder"
            compiled = subprocess.run([rustc, "--edition=2021", "-A", "warnings", str(source_file), "-o", str(executable)], capture_output=True, text=True, timeout=timeout)
            if compiled.returncode != 0:
                detail = (compiled.stderr or compiled.stdout).strip().splitlines()
                reason = "rustc failed" + (": " + detail[-1][:160] if detail else "")
                for unit, _ in entries:
                    reasons[unit["key"]] = reason
                continue
            for unit, cases_list in entries:
                key = unit["key"]
                try:
                    completed = subprocess.run([str(executable), key], capture_output=True, text=True, timeout=timeout)
                except subprocess.TimeoutExpired:
                    reasons[key] = "Rust recorder timed out"
                    continue
                if completed.returncode != 0:
                    reasons[key] = f"Rust recorder crashed with exit code {completed.returncode}"
                    continue
                rows = []
                for line in completed.stdout.splitlines():
                    if line.startswith("BLOODREC "):
                        try:
                            rows.append(json.loads(line[len("BLOODREC "):]))
                        except json.JSONDecodeError:
                            pass
                records, errors, skipped = [], [], 0
                for row in rows:
                    args = row.get("args")
                    if not isinstance(args, list) or len(args) != len(unit["arg_types"]):
                        skipped += 1
                        continue
                    if not all(rust_value_matches(raw, t, arg) for (_, raw), t, arg in zip(unit["params"], unit["arg_types"], args)):
                        skipped += 1
                        continue
                    args = [float(arg) if t == "f64" and isinstance(arg, int) else arg for t, arg in zip(unit["arg_types"], args)]
                    if row.get("ok"):
                        result = normalize_go_result(unit["return_type"], row.get("result"))
                        if result is None:
                            skipped += 1
                            continue
                        records.append({"args": args, "result": result, "result_type": unit["return_type"]})
                    else:
                        skipped += 1
                if not records:
                    reasons[key] = "no scalar results"
                    continue
                infos[key] = {
                    "key": key,
                    "module": unit["module"],
                    "func": unit["func"],
                    "file": unit["file"],
                    "line": unit["line"],
                    "params": [f"a{i}" for i in range(len(unit["params"]))],
                    "arg_types": unit["arg_types"],
                    "return_type": unit["return_type"],
                    "records": records,
                    "errors": errors,
                    "skipped": skipped,
                    "backend": "rust",
                }
    return infos, reasons

RUBY_FUNC_RE = re.compile(r"(?m)^\s*def\s+([A-Za-z_]\w*[!?]?)\s*(?:\(([^)]*)\))?\s*(?:#.*)?$")


def discover_ruby_units(project):
    units = []
    for path in sorted(project.rglob("*.rb")):
        rel = path.relative_to(project)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        try:
            source = path.read_text(errors="replace")
        except OSError:
            continue
        module = ".".join(rel.with_suffix("").parts)
        for match in RUBY_FUNC_RE.finditer(source):
            name = match.group(1)
            raw_params = (match.group(2) or "").strip()
            params = []
            ok = True
            if raw_params:
                for part in raw_params.split(","):
                    part = part.strip()
                    if not part or "=" in part or part.startswith(("*", "&")) or ":" in part:
                        ok = False
                        break
                    params.append(part)
            if not ok:
                continue
            units.append({
                "key": f"{module}:{name}",
                "module": module,
                "func": name,
                "file": str(rel),
                "line": source[: match.start()].count("\n") + 1,
                "language": "ruby",
                "params": params,
                "arity": len(params),
            })
    return units


def scan_ruby_units(project):
    return [{k: unit[k] for k in ("key", "module", "func", "file", "line", "language")} for unit in discover_ruby_units(project)]


RUBY_RECORD_SCRIPT = r"""
require "json"
config = JSON.parse(File.read(ARGV[0]))
SAMPLES = {
  "i64" => [0, 1, -1, 2, 10, 100],
  "f64" => [0.0, 1.5, -2.5, 10.25],
  "str" => ["", "a", "hello", "a@b", "  padded  "],
  "bool" => [true, false]
}
TYPES = ["i64", "str", "bool", "f64"]
LIST_SAMPLES = {
  "list<i64>" => [[], [0], [1, 0], [-1, 1, 0]],
  "list<f64>" => [[], [0.5], [1.5, 0.25]],
  "list<str>" => [[], ["a"], ["b", "a"]],
  "list<bool>" => [[], [true], [false, true]],
  "map<str, i64>" => [{}, {"a" => 0}, {"b" => 1, "a" => 0}],
  "map<str, f64>" => [{}, {"a" => 0.5}, {"b" => 1.5, "a" => 0.25}],
  "map<str, str>" => [{}, {"a" => "a"}, {"b" => "b", "a" => "a"}],
  "map<str, bool>" => [{}, {"a" => true}, {"b" => false, "a" => true}]
}
SAMPLES = SAMPLES.merge(LIST_SAMPLES)
ALL_TYPES = TYPES + LIST_SAMPLES.keys
def cartesian(lists, cap = 24)
  acc = [[]]
  lists.each do |list|
    nxt = []
    acc.each { |prefix| list.each { |item| nxt << (prefix + [item]) } }
    acc = nxt
    if acc.length > cap
      step = (acc.length.to_f / cap).ceil
      acc = acc.each_with_index.select { |_, k| k % step == 0 }.map(&:first).first(cap)
    end
  end
  acc
end
def homogeneous_groups(arity)
  return [{ types: [], args: [[]] }] if arity == 0
  ALL_TYPES.map { |t| { types: Array.new(arity, t), args: cartesian(Array.new(arity, SAMPLES[t])) } }
end
def mixed_groups(arity)
  return [] if arity < 2 || arity > 3
  tuples = [[]]
  arity.times do
    nxt = []
    tuples.each { |prefix| TYPES.each { |t| nxt << (prefix + [t]) } }
    tuples = nxt
  end
  tuples.reject { |types| types.uniq.length == 1 }.map do |types|
    { types: types, args: cartesian(types.map { |t| SAMPLES[t].first(2) }, 4) }
  end
end
def classify(value)
  if value == true || value == false
    [value, "bool"]
  elsif value.is_a?(Integer)
    value >= -(2**63) && value < 2**63 ? [value, "i64"] : nil
  elsif value.is_a?(Float)
    value.finite? ? [value, "f64"] : nil
  elsif value.is_a?(String)
    [value, "str"]
  elsif value.is_a?(Array)
    return nil if value.empty?
    first = classify(value[0]); return nil unless first
    inner = first[1]
    return nil if inner.start_with?("list<", "map<")
    return nil unless value.all? { |item| c = classify(item); c && c[1] == inner }
    [value, "list<#{inner}>"]
  elsif value.is_a?(Hash)
    return nil if value.empty? || !value.keys.all? { |k| k.is_a?(String) }
    first = classify(value.values[0]); return nil unless first
    inner = first[1]
    return nil if inner.start_with?("list<", "map<")
    return nil unless value.values.all? { |item| c = classify(item); c && c[1] == inner }
    [value, "map<str, #{inner}>"]
  end
end
def run_group(receiver, name, group, extra)
  records = []; errors = []; skipped = 0; seen = {}
  (group[:args] + extra).each do |args|
    next unless args.is_a?(Array) && args.length == group[:types].length
    marker = JSON.generate(args)
    next if seen[marker]
    seen[marker] = true
    begin
      result = receiver.send(name, *args)
    rescue Exception => e
      errors << { "args" => args, "error" => e.class.name.to_s }
      next
    end
    classified = classify(result)
    if classified.nil?
      skipped += 1
      next
    end
    begin
      JSON.generate(classified[0])
    rescue Exception
      skipped += 1
      next
    end
    records << { "args" => args, "result" => classified[0], "result_type" => classified[1] }
  end
  { records: records, errors: errors, skipped: skipped, score: records.length, types: group[:types] }
end
out = {}
config["entries"].each do |entry|
  begin
    load entry["path"]
  rescue Exception => e
    out[entry["key"]] = { "error" => "#{e.class}: #{e.message}" }
    next
  end
  units = {}
  receiver = Object.new
  entry["names"].each do |name|
    arity = entry["arities"][name]
    extra = ((entry["extra"] || {})[entry["key"] + name] || (entry["extra"] || {})[name] || []).select { |c| c.is_a?(Array) && c.length == arity }
    best = nil
    keep = lambda do |res|
      if (!res[:records].empty? || !res[:errors].empty?) && (best.nil? || res[:score] > best[:score])
        best = res
      end
    end
    next if config["samples"] == false
    homogeneous_groups(arity).each do |group|
      keep.call(run_group(receiver, name, group, extra))
      break if best && best[:records].length >= 2
    end
    if best.nil? || best[:records].empty?
      mixed_groups(arity).each { |group| keep.call(run_group(receiver, name, group, extra)) }
    end
    if best
      units[name] = { "records" => best[:records], "errors" => best[:errors], "skipped" => best[:skipped], "arity" => arity, "arg_types" => best[:types] }
    end
  end
  out[entry["key"]] = { "units" => units }
end
puts JSON.generate(out)
"""


def record_ruby_units(project, extra, timeout=60, only=None, samples=True):
    files = {}
    for unit in discover_ruby_units(project):
        if only is not None:
            only_set = {only} if isinstance(only, str) else set(only)
            if unit["key"] not in only_set:
                continue
        if unit["func"].endswith(("?", "!")):
            continue
        files.setdefault(unit["file"], []).append(unit)
    if not files:
        return {}, {}
    ruby = shutil.which("ruby")
    if not ruby:
        raise SystemExit("ruby not found; install Ruby 3+ to record Ruby projects")
    entries = []
    for rel_file, units in files.items():
        entries.append({
            "key": "file:" + rel_file,
            "path": str((project / rel_file).resolve()),
            "names": [unit["func"] for unit in units],
            "arities": {unit["func"]: unit["arity"] for unit in units},
            "extra": extra,
        })
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "record.rb"
        write_text(script, RUBY_RECORD_SCRIPT)
        config_path = Path(tmp) / "config.json"
        write_text(config_path, json.dumps({"entries": entries, "samples": samples}))
        completed = run_command([ruby, str(script), str(config_path)], project, timeout)
    if completed.returncode != 0:
        sys.stderr.write(completed.stdout + completed.stderr)
        raise SystemExit(f"ruby recorder failed with exit code {completed.returncode}")
    try:
        results = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise SystemExit(f"ruby recorder returned invalid JSON: {error}")
    reasons, infos = {}, {}
    for rel_file, units in files.items():
        result = results.get("file:" + rel_file, {})
        if "error" in result:
            for unit in units:
                reasons[unit["key"]] = f"load failed: {result['error']}"
            continue
        for unit in units:
            key = unit["key"]
            data = result.get("units", {}).get(unit["func"])
            if not data:
                reasons[key] = "not callable"
                continue
            arity = data.get("arity", len(data.get("arg_types") or []))
            raw_types = data.get("arg_types")
            if not (isinstance(raw_types, list) and len(raw_types) == arity and all(isinstance(t, str) and generic_type_supported(t) for t in raw_types)):
                raw_types = None
            records, errors = [], []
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
                args = list(args)
                ok = True
                for index, (arg, expected) in enumerate(zip(args, types)):
                    actual = type_name(arg)
                    if actual != expected:
                        if expected == "f64" and actual == "i64":
                            args[index] = float(arg)
                        else:
                            ok = False
                            break
                result_type = type_name(record.get("result"))
                if not ok or result_type is None or type_name(record.get("result")) is None:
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
                args = list(args)
                ok = True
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
                "module": unit["module"],
                "func": unit["func"],
                "file": unit["file"],
                "line": unit["line"],
                "params": [f"a{i}" for i in range(arity)],
                "arg_types": raw_types,
                "return_type": return_types.pop(),
                "records": records,
                "errors": errors,
                "skipped": skipped,
                "backend": "ruby",
            }
    return infos, reasons

def find_ruby_function(project, info):
    source = (project / info["file"]).read_text(errors="replace")
    lines = source.splitlines()
    name = re.escape(info["func"])
    start = None
    pattern = re.compile(rf"^\s*def\s+{name}\b(.*)$")
    for index, line in enumerate(lines):
        match = pattern.match(line)
        if not match:
            continue
        header = match.group(1)
        if header.lstrip().startswith("(") and ")" in header:
            raw = header[header.index("(") + 1: header.index(")")].strip()
        else:
            raw = header.strip()
        params = [part.strip() for part in raw.split(",") if part.strip()] if raw else []
        start = index + 1
        break
    if start is None:
        raise UnsupportedDraft("Ruby function not found")
    depth = 1
    body_lines = []
    for line in lines[start:]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            if depth == 1:
                continue
            body_lines.append(stripped)
            continue
        word = stripped.split()[0]
        if word in ("def", "class", "module", "case", "begin", "for") or re.match(r"^(if|unless|while|until)\b", stripped) or stripped.endswith(" do") or " do |" in stripped:
            depth += 1
        elif word == "end":
            depth -= 1
            if depth == 0:
                break
        if depth >= 1:
            body_lines.append(stripped)
    if depth != 0:
        raise UnsupportedDraft("unterminated Ruby function")
    return params, body_lines


def ruby_parse_lines(lines, i=0, stop=None):
    stop = stop or set()
    nodes = []
    while i < len(lines):
        line = lines[i].strip()
        if not line:
            i += 1
            continue
        word = line.split()[0]
        if word in stop:
            break
        if word == "if":
            cond = line[2:].strip()
            i += 1
            body, i = ruby_parse_lines(lines, i, {"elsif", "else", "end"})
            branches = [(cond, body)]
            while i < len(lines) and lines[i].strip().startswith("elsif "):
                cond2 = lines[i].strip()[6:].strip()
                i += 1
                body2, i = ruby_parse_lines(lines, i, {"elsif", "else", "end"})
                branches.append((cond2, body2))
            else_body = []
            if i < len(lines) and lines[i].strip() == "else":
                i += 1
                else_body, i = ruby_parse_lines(lines, i, {"end"})
            if i < len(lines) and lines[i].strip() == "end":
                i += 1
            nodes.append(("if", branches, else_body))
        elif word == "unless":
            cond = line[6:].strip()
            i += 1
            body, i = ruby_parse_lines(lines, i, {"else", "end"})
            else_body = []
            if i < len(lines) and lines[i].strip() == "else":
                i += 1
                else_body, i = ruby_parse_lines(lines, i, {"end"})
            if i < len(lines) and lines[i].strip() == "end":
                i += 1
            nodes.append(("if", [("!(" + cond + ")", body)], else_body))
        elif re.match(r"^.+?\.times\s+do\s+\|[^|]+\|$", line):
            match = re.match(r"^(.+?)\.times\s+do\s+\|([^|]+)\|$", line)
            expr, var = match.group(1).strip(), match.group(2).strip()
            i += 1
            body, i = ruby_parse_lines(lines, i, {"end"})
            if i < len(lines) and lines[i].strip() == "end":
                i += 1
            nodes.append(("for_range", var, "0", expr, False, body))
        elif re.match(r"^.+?\.each\s+do\s+\|[^|]+\|$", line):
            match = re.match(r"^(.+?)\.each\s+do\s+\|([^|]+)\|$", line)
            expr, var = match.group(1).strip(), match.group(2).strip()
            i += 1
            body, i = ruby_parse_lines(lines, i, {"end"})
            if i < len(lines) and lines[i].strip() == "end":
                i += 1
            nodes.append(("for_each", var, expr, body))
        elif word == "for":
            match = re.match(r"^for\s+([A-Za-z_]\w*)\s+in\s+(.+)$", line)
            if not match:
                i += 1
                continue
            var, expr = match.group(1), match.group(2).strip()
            range_match = re.match(r"^(.+?)(\.\.\.|\.\.)(.+)$", expr)
            i += 1
            body, i = ruby_parse_lines(lines, i, {"end"})
            if i < len(lines) and lines[i].strip() == "end":
                i += 1
            if range_match:
                nodes.append(("for_range", var, range_match.group(1).strip(), range_match.group(3).strip(), range_match.group(2) == "..", body))
            else:
                nodes.append(("for_each", var, expr, body))
        elif word in ("while", "until"):
            cond = line[5:].strip()
            if word == "until":
                cond = f"!({cond})"
            i += 1
            body, i = ruby_parse_lines(lines, i, {"end"})
            if i < len(lines) and lines[i].strip() == "end":
                i += 1
            nodes.append(("while", cond, body))
        elif word == "return":
            nodes.append(("return", line[6:].strip().rstrip(";")))
            i += 1
        elif word in ("break", "next"):
            nodes.append(("jump", "break" if word == "break" else "continue"))
            i += 1
        else:
            nodes.append(("line", line.rstrip(";")))
            i += 1
    return nodes, i


def ruby_js_expr(expr):
    expr = re.sub(r"\.upcase\b(?!\s*\()", ".toUpperCase()", expr)
    expr = re.sub(r"\.downcase\b(?!\s*\()", ".toLowerCase()", expr)
    expr = re.sub(r"\.strip\b(?!\s*\()", ".trim()", expr)
    expr = re.sub(r"\.lstrip\b(?!\s*\()", ".trimStart()", expr)
    expr = re.sub(r"\.rstrip\b(?!\s*\()", ".trimEnd()", expr)
    expr = re.sub(r"\.delete_prefix\s*\(", ".removeprefix(", expr)
    expr = re.sub(r"\.index\s*\(", ".find(", expr)
    expr = re.sub(r"\.delete_suffix\s*\(", ".removesuffix(", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.chomp\b(?!\s*\()", r'\1.removesuffix("\\n")', expr)
    expr = re.sub(r"\.start_with\?", ".startsWith", expr)
    expr = re.sub(r"\.end_with\?", ".endsWith", expr)
    expr = re.sub(r"\.include\?", ".includes", expr)
    expr = re.sub(r"\.empty\?", ".length == 0", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.abs\b(?!\s*\()", r"Math.abs(\1)", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.floor\b(?!\s*\()", r"Math.floor(\1)", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.ceil\b(?!\s*\()", r"Math.ceil(\1)", expr)
    expr = re.sub(r"\.gsub\s*\(", ".replace(", expr)
    expr = re.sub(r"\.push\s*\(", ".append(", expr)
    expr = re.sub(r"\.reverse\b(?!\s*\()", ".reverse()", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.to_s\b(?!\s*\()", r"String(\1)", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.to_i\b(?!\s*\()", r"Math.trunc(\1)", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.to_f\b(?!\s*\()", r"float(\1)", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.zero\?", r"(\1 == 0)", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.positive\?", r"(\1 > 0)", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.negative\?", r"(\1 < 0)", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.even\?", r"(\1 % 2 == 0)", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.odd\?", r"(\1 % 2 != 0)", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.between\?\(\s*([^,()]+?)\s*,\s*([^()]+?)\s*\)", r"((\1 >= \2) && (\1 <= \3))", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.clamp\(\s*([^,()]+?)\s*,\s*([^()]+?)\s*\)", r"Math.max(\2, Math.min(\1, \3))", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.first\b(?!\s*\()", r"\1[0]", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.last\b(?!\s*\()", r"\1[(\1.length - 1)]", expr)
    return expr


def ruby_render_nodes(nodes, params, declared, return_last):
    parts = []
    for index, node in enumerate(nodes):
        last = return_last and index == len(nodes) - 1
        kind = node[0]
        if kind == "if":
            rendered = []
            for bidx, (cond, body) in enumerate(node[1]):
                body_js = ruby_render_nodes(body, params, declared, last)
                head = ("if" if bidx == 0 else "else if") + f" ({ruby_js_expr(cond)})"
                rendered.append(f"{head} {{ {body_js} }}")
            if node[2]:
                rendered.append("else { " + ruby_render_nodes(node[2], params, declared, last) + " }")
            parts.append(" ".join(rendered))
        elif kind == "while":
            body_js = ruby_render_nodes(node[2], params, declared, False)
            parts.append(f"while ({ruby_js_expr(node[1])}) {{ {body_js} }}")
        elif kind == "for_range":
            _, var, start, stop, inclusive, body = node
            body_js = ruby_render_nodes(body, params, declared, False)
            op = "<=" if inclusive else "<"
            parts.append(f"for (let {var} = {ruby_js_expr(start)}; {var} {op} {ruby_js_expr(stop)}; {var}++) {{ {body_js} }}")
        elif kind == "for_each":
            _, var, expr, body = node
            body_js = ruby_render_nodes(body, params, declared, False)
            parts.append(f"for (const {var} of {ruby_js_expr(expr)}) {{ {body_js} }}")
        elif kind == "return":
            parts.append("return " + ruby_js_expr(node[1]) + ";")
        elif kind == "jump":
            parts.append(node[1] + ";")
        else:
            line = node[1]
            match = re.match(r"^([A-Za-z_]\w*)\s*(?<![<>=!])(\+=|-=|\*=|/=|=)(?!=)\s*(.+)$", line)
            if match:
                name, op, value = match.group(1), match.group(2), match.group(3)
                if op == "=":
                    if name not in declared and name not in params:
                        declared.add(name)
                        parts.append(f"let {name} = {ruby_js_expr(value)};")
                    else:
                        parts.append(f"{name} = {ruby_js_expr(value)};")
                else:
                    parts.append(f"{name} {op} {ruby_js_expr(value)};")
            elif last:
                parts.append("return " + ruby_js_expr(line) + ";")
            else:
                parts.append(ruby_js_expr(line) + ";")
    return " ".join(part for part in parts if part)


def ruby_body_to_js(lines, params=()):
    nodes, _ = ruby_parse_lines(lines, 0, set())
    return ruby_render_nodes(nodes, set(params), set(), True)


JAVA_CLASS_RE = re.compile(r"(?m)^\s*(?:public\s+)?(?:final\s+|abstract\s+)?class\s+([A-Za-z_]\w*)")
JAVA_PACKAGE_RE = re.compile(r"(?m)^\s*package\s+([\w.]+)\s*;")
JAVA_METHOD_RE = re.compile(r"(?m)^[ \t]*(?P<prefix>(?:(?:public|private|protected|static|final|synchronized|abstract)\s+)+)(?P<ret>[A-Za-z_][\w<>\[\]]*)\s+(?P<name>[A-Za-z_]\w*)\s*\((?P<params>[^)]*)\)\s*(?:throws\s+[^{]+)?\{")


def java_blood_type(raw):
    cleaned = raw.strip()
    if cleaned.endswith("[]"):
        inner = java_blood_type(cleaned[:-2])
        if inner in ("i64", "f64", "str", "bool"):
            return f"list<{inner}>"
        return None
    if cleaned in ("int", "long", "short", "byte", "Integer", "Long"):
        return "i64"
    if cleaned in ("double", "float", "Double", "Float"):
        return "f64"
    if cleaned in ("boolean", "Boolean"):
        return "bool"
    if cleaned == "String":
        return "str"
    return None


def discover_java_units(project):
    units = []
    for path in sorted(project.rglob("*.java")):
        rel = path.relative_to(project)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        try:
            source = path.read_text(errors="replace")
        except OSError:
            continue
        class_match = JAVA_CLASS_RE.search(source)
        package_match = JAVA_PACKAGE_RE.search(source)
        if not class_match:
            continue
        class_name = class_match.group(1)
        package = package_match.group(1) if package_match else ""
        module = ".".join(rel.with_suffix("").parts)
        for match in JAVA_METHOD_RE.finditer(source):
            if "static" not in match.group("prefix"):
                continue
            name = match.group("name")
            ret_raw = match.group("ret")
            ret_type = java_blood_type(ret_raw)
            if not ret_type or ret_type == "void":
                continue
            param_text = match.group("params").strip()
            params = []
            ok = True
            if param_text:
                for part in param_text.split(","):
                    part = re.sub(r"^\s*final\s+", "", part.strip())
                    if "..." in part:
                        ok = False
                        break
                    bits = part.rsplit(None, 1)
                    if len(bits) != 2:
                        ok = False
                        break
                    ptype, pname = bits[0].strip(), bits[1].strip()
                    params.append({"name": pname, "raw": ptype, "blood": java_blood_type(ptype)})
            if not ok:
                continue
            units.append({
                "key": f"{module}:{name}",
                "module": module,
                "func": name,
                "file": str(rel),
                "line": source[: match.start()].count("\n") + 1,
                "language": "java",
                "class": class_name,
                "package": package,
                "return_raw": ret_raw,
                "return_type": ret_type,
                "params": params,
                "arg_types": [param["blood"] for param in params],
            })
    return units


def scan_java_units(project):
    return [{k: unit[k] for k in ("key", "module", "func", "file", "line", "language")} for unit in discover_java_units(project)]


def java_arg_literal(unit_param, value):
    btype = unit_param["blood"]
    raw = unit_param["raw"]
    if isinstance(btype, str) and btype.startswith("list<") and btype.endswith(">"):
        if not isinstance(value, list) or not raw.strip().endswith("[]"):
            return None
        inner_btype = btype[5:-1]
        base_raw = raw.strip()[:-2].strip()
        items = []
        for item in value:
            if inner_btype == "str":
                if not isinstance(item, str):
                    return None
                items.append(c_string_literal(item))
            elif inner_btype == "bool":
                if not isinstance(item, bool):
                    return None
                items.append("true" if item else "false")
            elif inner_btype == "f64":
                if not go_value_matches("f64", item):
                    return None
                items.append(f"((double){repr(float(item))})")
            else:
                if not go_value_matches("i64", item):
                    return None
                items.append(f"((long){item})")
        return f"new {base_raw}[]{{" + ", ".join(items) + "}"
    if btype == "i64":
        if not go_value_matches("i64", value):
            return None
        return f"(({raw}){value})"
    if btype == "f64":
        if not go_value_matches("f64", value):
            return None
        return f"(({raw}){repr(float(value))})"
    if btype == "bool":
        return ("true" if value else "false") if isinstance(value, bool) else None
    if btype == "str":
        return c_string_literal(value) if isinstance(value, str) else None
    return None


def record_java_units(project, extra, timeout=60, only=None, samples=True):
    javac = shutil.which("javac")
    java = shutil.which("java")
    if not javac or not java:
        raise SystemExit("javac/java not found; install a JDK to record Java projects")
    units = discover_java_units(project)
    if only is not None:
        only_set = {only} if isinstance(only, str) else set(only)
        units = [unit for unit in units if unit["key"] in only_set]
    reasons, infos, files = {}, {}, {}
    for unit in units:
        key = unit["key"]
        if not unit["return_type"] or any(t is None for t in unit["arg_types"]):
            reasons[key] = "unsupported Java signature"
            continue
        if not samples:
            combos = []
        else:
            lists = [samples_for(t) for t in unit["arg_types"]]
            combos = list(itertools.product(*lists)) if lists else [()]
            if len(combos) > 24:
                step = max(1, len(combos) // 24)
                combos = combos[::step][:24]
        extra_cases = extra.get(key) or extra.get(unit["func"]) or []
        valid, seen = [], set()
        for args in [tuple(case) for case in extra_cases if isinstance(case, list)] + combos:
            if len(args) != len(unit["params"]):
                continue
            marker = json.dumps(list(args), sort_keys=True, default=str)
            if marker in seen:
                continue
            seen.add(marker)
            if not all(go_value_matches(t, arg) for t, arg in zip(unit["arg_types"], args)):
                continue
            valid.append(list(args))
        if not valid:
            reasons[key] = "no valid argument cases"
            continue
        files.setdefault(unit["file"], []).append((unit, valid))
    for rel_file, entries in files.items():
        source_path = project / rel_file
        first = entries[0][0]
        class_name = first["class"]
        fqn = (first["package"] + "." if first["package"] else "") + class_name
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            classes = tmp_path / "classes"
            classes.mkdir()
            compiled = subprocess.run([javac, "-d", str(classes), "-sourcepath", str(source_path.parent), str(source_path)], capture_output=True, text=True, timeout=timeout)
            if compiled.returncode != 0:
                detail = (compiled.stderr or compiled.stdout).strip().splitlines()
                reason = "javac failed" + (": " + detail[-1][:160] if detail else "")
                for unit, _ in entries:
                    reasons[unit["key"]] = reason
                continue
            lines = [
                "import java.util.*;",
                "public class BloodRecorder {",
                "  static void bl_str(String s) { if (s == null) { System.out.print(\"null\"); return; } StringBuilder b = new StringBuilder(\"\\\"\"); for (int i = 0; i < s.length(); i++) { char c = s.charAt(i); if (c == '\\\\' || c == '\"') { b.append('\\\\').append(c); } else if (c == '\\n') b.append(\"\\\\n\"); else if (c == '\\r') b.append(\"\\\\r\"); else if (c == '\\t') b.append(\"\\\\t\"); else if (c < 32) b.append(String.format(\"\\\\u%04x\", (int)c)); else b.append(c); } b.append('\"'); System.out.print(b.toString()); }",
                "  static void bl_i64(long v) { System.out.print(v); }",
                "  static void bl_f64(double v) { if (Double.isFinite(v)) System.out.print(v); else System.out.print(\"null\"); }",
                "  static void bl_bool(boolean v) { System.out.print(v ? \"true\" : \"false\"); }",
                "  public static void main(String[] args) {",
                "    if (args.length < 1) return;",
                "    String key = args[0];",
            ]
            for unit, cases_list in entries:
                key_json = json.dumps(unit["key"])
                lines.append(f"    if (key.equals({key_json})) {{")
                for args in cases_list:
                    lits = [java_arg_literal(param, arg) for param, arg in zip(unit["params"], args)]
                    if any(lit is None for lit in lits):
                        continue
                    lines.append("      {")
                    call = f"{fqn}.{unit['func']}({', '.join(lits)})"
                    ret = unit["return_type"]
                    if isinstance(ret, str) and ret.startswith("list<"):
                        lines.append(f"        {unit['return_raw']} res = {call};")
                    elif ret == "str":
                        lines.append(f"        String res = {call};")
                    elif ret == "f64":
                        lines.append(f"        double res = (double)({call});")
                    elif ret == "bool":
                        lines.append(f"        boolean res = (boolean)({call});")
                    else:
                        lines.append(f"        long res = (long)({call});")
                    prefix = f'BLOODREC {{"key":{key_json},"args":['
                    lines.append(f'        System.out.print({json.dumps(prefix)});')
                    for index, (lit, btype, arg_value) in enumerate(zip(lits, unit["arg_types"], args)):
                        if index:
                            lines.append('        System.out.print(",");')
                        if isinstance(btype, str) and btype.startswith("list<"):
                            inner = btype[5:-1]
                            lines.append('        System.out.print("[");')
                            for item_index, item in enumerate(arg_value):
                                if item_index:
                                    lines.append('        System.out.print(",");')
                                if inner == "str":
                                    lines.append(f"        bl_str({c_string_literal(item)});")
                                elif inner == "bool":
                                    lines.append("        bl_bool(" + ("true" if item else "false") + ");")
                                elif inner == "f64":
                                    lines.append(f"        bl_f64((double){repr(float(item))});")
                                else:
                                    lines.append(f"        bl_i64((long){int(item)});")
                            lines.append('        System.out.print("]");')
                        elif btype == "str":
                            lines.append(f"        bl_str({lit});")
                        elif btype == "f64":
                            lines.append(f"        bl_f64((double)({lit}));")
                        elif btype == "bool":
                            lines.append(f"        bl_bool({lit});")
                        else:
                            lines.append(f"        bl_i64((long)({lit}));")
                    lines.append('        System.out.print("],\\"result\\":");')
                    if isinstance(ret, str) and ret.startswith("list<"):
                        inner = ret[5:-1]
                        lines.append('        System.out.print("[");')
                        lines.append("        for (int bi = 0; bi < res.length; bi++) {")
                        lines.append('            if (bi > 0) System.out.print(",");')
                        if inner == "str":
                            lines.append("            bl_str(res[bi]);")
                        elif inner == "bool":
                            lines.append("            bl_bool(res[bi]);")
                        elif inner == "f64":
                            lines.append("            bl_f64((double)res[bi]);")
                        else:
                            lines.append("            bl_i64((long)res[bi]);")
                        lines.append("        }")
                        lines.append('        System.out.print("]");')
                    elif ret == "str":
                        lines.append("        bl_str(res);")
                    elif ret == "f64":
                        lines.append("        bl_f64(res);")
                    elif ret == "bool":
                        lines.append("        bl_bool(res);")
                    else:
                        lines.append("        bl_i64(res);")
                    lines.append('        System.out.println(",\\"ok\\":true}");')
                    lines.append("      }")
                lines.append("      return;")
                lines.append("    }")
            lines.append("  }")
            lines.append("}")
            harness = tmp_path / "BloodRecorder.java"
            write_text(harness, "\n".join(l for l in lines if l is not None) + "\n")
            compiled = subprocess.run([javac, "-cp", str(classes), "-d", str(classes), str(harness)], capture_output=True, text=True, timeout=timeout)
            if compiled.returncode != 0:
                detail = (compiled.stderr or compiled.stdout).strip().splitlines()
                reason = "Java harness compile failed" + (": " + detail[-1][:160] if detail else "")
                for unit, _ in entries:
                    reasons[unit["key"]] = reason
                continue
            for unit, cases_list in entries:
                key = unit["key"]
                try:
                    completed = subprocess.run([java, "-cp", str(classes), "BloodRecorder", key], capture_output=True, text=True, timeout=timeout)
                except subprocess.TimeoutExpired:
                    reasons[key] = "Java recorder timed out"
                    continue
                if completed.returncode != 0:
                    reasons[key] = f"Java recorder crashed with exit code {completed.returncode}"
                    continue
                records, errors, skipped = [], [], 0
                for line in completed.stdout.splitlines():
                    if not line.startswith("BLOODREC "):
                        continue
                    try:
                        row = json.loads(line[len("BLOODREC "):])
                    except json.JSONDecodeError:
                        continue
                    args = row.get("args")
                    if not isinstance(args, list) or len(args) != len(unit["arg_types"]):
                        skipped += 1
                        continue
                    if not all(go_value_matches(t, arg) for t, arg in zip(unit["arg_types"], args)):
                        skipped += 1
                        continue
                    args = [float(arg) if t == "f64" and isinstance(arg, int) else arg for t, arg in zip(unit["arg_types"], args)]
                    if row.get("ok"):
                        result = normalize_go_result(unit["return_type"], row.get("result"))
                        if result is None:
                            skipped += 1
                            continue
                        records.append({"args": args, "result": result, "result_type": unit["return_type"]})
                    else:
                        skipped += 1
                if not records:
                    reasons[key] = "no scalar results"
                    continue
                infos[key] = {
                    "key": key,
                    "module": unit["module"],
                    "func": unit["func"],
                    "file": unit["file"],
                    "line": unit["line"],
                    "params": [f"a{i}" for i in range(len(unit["params"]))],
                    "arg_types": unit["arg_types"],
                    "return_type": unit["return_type"],
                    "records": records,
                    "errors": errors,
                    "skipped": skipped,
                    "backend": "java",
                }
    return infos, reasons

BASH_FUNC_RE = re.compile(r"(?m)^\s*(?:function\s+)?([A-Za-z_]\w*)\s*(?:\(\s*\))?\s*\{")
BASH_ARG_RE = re.compile(r"\$(?:\{(\d+)\}|(\d+))")


def bash_arity(body):
    highest = 0
    for match in BASH_ARG_RE.finditer(body):
        number = match.group(1) or match.group(2)
        try:
            highest = max(highest, int(number))
        except ValueError:
            pass
    return highest


def discover_bash_units(project):
    units = []
    for pattern in ("*.sh", "*.bash"):
        for path in sorted(project.rglob(pattern)):
            rel = path.relative_to(project)
            if any(part in SKIP_DIRS for part in rel.parts):
                continue
            try:
                source = path.read_text(errors="replace")
            except OSError:
                continue
            module = ".".join(rel.with_suffix("").parts)
            for match in BASH_FUNC_RE.finditer(source):
                name = match.group(1)
                if name in ("if", "for", "while", "case", "until", "do"):
                    continue
                brace = source.find("{", match.start())
                depth = 0
                quote = None
                i = brace
                body = ""
                while i < len(source):
                    ch = source[i]
                    if quote:
                        if ch == "\\" and quote == '"':
                            i += 2
                            continue
                        if ch == quote:
                            quote = None
                    elif ch in ("'", '"'):
                        quote = ch
                    elif ch == "#" and (i == brace or source[i - 1] in "\n \t"):
                        newline = source.find("\n", i)
                        i = len(source) if newline < 0 else newline
                        continue
                    elif ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                        if depth == 0:
                            body = source[brace + 1:i]
                            break
                    i += 1
                if not body:
                    continue
                units.append({
                    "key": f"{module}:{name}",
                    "module": module,
                    "func": name,
                    "file": str(rel),
                    "line": source[: match.start()].count("\n") + 1,
                    "language": "bash",
                    "arity": bash_arity(body),
                })
    return units


def scan_bash_units(project):
    return [{k: unit[k] for k in ("key", "module", "func", "file", "line", "language")} for unit in discover_bash_units(project)]


def bash_function_definition(source, name):
    for match in BASH_FUNC_RE.finditer(source):
        if match.group(1) != name:
            continue
        brace = source.find("{", match.start())
        depth = 0
        quote = None
        i = brace
        while i < len(source):
            ch = source[i]
            if quote:
                if ch == "\\" and quote == '"':
                    i += 2
                    continue
                if ch == quote:
                    quote = None
            elif ch in ("'", '"'):
                quote = ch
            elif ch == "#" and (i == brace or source[i - 1] in "\n \t"):
                newline = source.find("\n", i)
                i = len(source) if newline < 0 else newline
                continue
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return source[match.start():i + 1]
            i += 1
        return None
    return None


def record_bash_units(project, extra, timeout=60, only=None, samples=True):
    bash = shutil.which("bash")
    if not bash:
        raise SystemExit("bash not found; install Bash to record shell projects")
    units = discover_bash_units(project)
    if only is not None:
        only_set = {only} if isinstance(only, str) else set(only)
        units = [unit for unit in units if unit["key"] in only_set]
    reasons, infos = {}, {}
    for unit in units:
        key = unit["key"]
        arity = unit["arity"]
        if not samples:
            combos = []
        else:
            lists = [samples_for("str") for _ in range(arity)]
            combos = list(itertools.product(*lists)) if lists else [()]
        extra_cases = extra.get(key) or extra.get(unit["func"]) or []
        cases = [tuple(case) for case in extra_cases if isinstance(case, list)] + combos
        try:
            definition = bash_function_definition((project / unit["file"]).read_text(errors="replace"), unit["func"])
        except OSError:
            definition = None
        if not definition:
            reasons[key] = "function definition not found"
            continue
        seen = set()
        records, errors, skipped = [], [], 0
        for args in cases:
            if len(args) != arity or not all(isinstance(arg, str) for arg in args) or not safe_args(list(args)):
                skipped += 1
                continue
            marker = json.dumps(list(args), sort_keys=True)
            if marker in seen:
                continue
            seen.add(marker)
            script = definition + "\n" + shlex.quote(unit["func"]) + "".join(" " + shlex.quote(arg) for arg in args) + "\n"
            proc = subprocess.Popen([bash, "-c", script], cwd=project, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace", start_new_session=True)
            try:
                stdout, stderr = proc.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.communicate()
                skipped += 1
                continue
            if proc.returncode != 0:
                detail = stderr.strip().splitlines()
                message = "exit " + str(proc.returncode) + (": " + detail[-1][:160] if detail else "")
                errors.append({"args": list(args), "error": message})
                continue
            result = stdout.rstrip("\n")
            if not safe_str(result):
                skipped += 1
                continue
            records.append({"args": list(args), "result": result, "result_type": "str"})
        if not records:
            reasons[key] = "no string results"
            continue
        infos[key] = {
            "key": key,
            "module": unit["module"],
            "func": unit["func"],
            "file": unit["file"],
            "line": unit["line"],
            "params": [f"a{i}" for i in range(arity)],
            "arg_types": ["str"] * arity,
            "return_type": "str",
            "records": records,
            "errors": errors,
            "skipped": skipped,
            "backend": "bash",
        }
    return infos, reasons

LUA_FUNC_RE = re.compile(r"(?m)^\s*function\s+([A-Za-z_]\w*)\s*\(([^)]*)\)")
LUA_BLOCK_OPEN = ("function", "if", "for", "while", "do", "repeat")


def lua_quote(value):
    out = ['"']
    for ch in value:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def lua_literal(value):
    if value is None:
        return "nil"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return lua_quote(value)
    if isinstance(value, list):
        return "{" + ", ".join(lua_literal(item) for item in value) + "}"
    if isinstance(value, dict):
        parts = []
        for key, item in value.items():
            if isinstance(key, str):
                parts.append("[" + lua_quote(key) + "] = " + lua_literal(item))
            else:
                parts.append("[" + lua_literal(key) + "] = " + lua_literal(item))
        return "{" + ", ".join(parts) + "}"
    return "nil"


def discover_lua_units(project):
    units = []
    for path in sorted(project.rglob("*.lua")):
        rel = path.relative_to(project)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        try:
            source = path.read_text(errors="replace")
        except OSError:
            continue
        module = ".".join(rel.with_suffix("").parts)
        for match in LUA_FUNC_RE.finditer(source):
            name = match.group(1)
            if name.startswith("_") or name == "main":
                continue
            raw_params = match.group(2).strip()
            params = [part.strip() for part in raw_params.split(",") if part.strip()] if raw_params else []
            if any(not re.match(r"^[A-Za-z_]\w*$", part) for part in params):
                continue
            next_match = LUA_FUNC_RE.search(source, match.end())
            block = source[match.start(): next_match.start() if next_match else len(source)]
            units.append({
                "key": f"{module}:{name}",
                "module": module,
                "func": name,
                "file": str(rel),
                "line": source[: match.start()].count("\n") + 1,
                "language": "lua",
                "params": params,
                "arity": len(params),
                "prefers_str": "table.concat" in block or "string." in block,
            })
    return units


def scan_lua_units(project):
    return [{k: unit[k] for k in ("key", "module", "func", "file", "line", "language")} for unit in discover_lua_units(project)]


def lua_samples_for(btype):
    values = samples_for(btype)
    if btype == "str":
        return [value for value in values if value.isascii()]
    return values


def lua_groups_for_arity(arity):
    types = ["i64", "str", "bool", "f64"]
    list_types = ["list<i64>", "list<f64>", "list<str>", "list<bool>",
                  "map<str, i64>", "map<str, f64>", "map<str, str>", "map<str, bool>"]
    if arity == 0:
        return [{"types": [], "args": [[]]}]
    groups = []
    for btype in types + list_types:
        lists = [lua_samples_for(btype) for _ in range(arity)]
        combos = list(itertools.product(*lists))
        if len(combos) > 24:
            step = max(1, len(combos) // 24)
            combos = combos[::step][:24]
        groups.append({"types": [btype] * arity, "args": [list(args) for args in combos]})
    if 2 <= arity <= 3:
        for combo in itertools.product(types, repeat=arity):
            if len(set(combo)) == 1:
                continue
            lists = [lua_samples_for(t)[:2] for t in combo]
            mixed = list(itertools.product(*lists))
            if len(mixed) > 4:
                mixed = mixed[:4]
            groups.append({"types": list(combo), "args": [list(args) for args in mixed]})
    return groups


def record_lua_units(project, extra, timeout=60, only=None, samples=True):
    lua = shutil.which("lua") or shutil.which("lua5.4") or shutil.which("lua5.3")
    if not lua:
        raise SystemExit("lua not found; install Lua 5.3+ to record Lua projects")
    units = discover_lua_units(project)
    if only is not None:
        only_set = {only} if isinstance(only, str) else set(only)
        units = [unit for unit in units if unit["key"] in only_set]
    if not units:
        return {}, {}
    files = {}
    for unit in units:
        files.setdefault(unit["file"], []).append(unit)
    reasons, infos = {}, {}
    for rel_file, file_units in files.items():
        entries = []
        for unit in file_units:
            extra_cases = extra.get(unit["key"]) or extra.get(unit["func"]) or []
            valid_extra = [case for case in extra_cases if isinstance(case, list) and len(case) == unit["arity"]]
            groups = lua_groups_for_arity(unit["arity"]) if samples else []
            if unit.get("prefers_str"):
                groups = sorted(groups, key=lambda group: 0 if any(isinstance(t, str) and ("str" in t) for t in group["types"]) else 1)
            for group in groups:
                group["args"] = valid_extra + group["args"]
            entries.append({"key": unit["key"], "name": unit["func"], "arity": unit["arity"], "groups": groups})
        script = r"""
local function esc(s)
  s = s:gsub('\\\\', '\\\\\\\\'):gsub('"', '\\\\"'):gsub('\\n', '\\\\n'):gsub('\\r', '\\\\r'):gsub('\\t', '\\\\t')
  return '"' .. s .. '"'
end
local function encode(v)
  local t = type(v)
  if t == 'nil' then return 'null'
  elseif t == 'boolean' then return v and 'true' or 'false'
  elseif t == 'number' then
    if math.type and math.type(v) == 'integer' then return tostring(v) end
    if v ~= v or v == math.huge or v == -math.huge then return 'null' end
    return tostring(v)
  elseif t == 'string' then return esc(v)
  elseif t == 'table' then
    local n = #v
    if n > 0 or next(v) == nil then
      local parts = {}
      for i = 1, n do parts[#parts + 1] = encode(v[i]) end
      return '[' .. table.concat(parts, ',') .. ']'
    end
    local keys = {}
    for k in pairs(v) do if type(k) == 'string' then keys[#keys + 1] = k end end
    table.sort(keys)
    local parts = {}
    for _, k in ipairs(keys) do parts[#parts + 1] = esc(k) .. ':' .. encode(v[k]) end
    return '{' .. table.concat(parts, ',') .. '}'
  end
  return 'null'
end
local unpack_fn = table.unpack or unpack
local function run_group(fn, group)
  local records, errors, skipped = {}, {}, 0
  local seen = {}
  for _, args in ipairs(group.args) do
    local marker = encode(args)
    if not seen[marker] then
      seen[marker] = true
      local packed = table.pack(pcall(fn, unpack_fn(args)))
      if packed[1] then
        local value = packed[2]
        local vt = type(value)
        if vt == 'nil' or vt == 'function' or vt == 'thread' or vt == 'userdata' then
          skipped = skipped + 1
        else
          local encoded = encode(value)
          if encoded == 'null' or encoded == '[]' then skipped = skipped + 1
          else records[#records + 1] = { args = args, result = value } end
        end
      else
        errors[#errors + 1] = { args = args, error = tostring(packed[2]) }
      end
    end
  end
  return { records = records, errors = errors, skipped = skipped, score = #records, types = group.types }
end
local entries = CONFIG_ENTRIES
local source_path = CONFIG_PATH
local loaded, load_err = pcall(dofile, source_path)
for _, entry in ipairs(entries) do
  if not loaded then
    print('BLOODREC ' .. encode({ key = entry.key, error = tostring(load_err) }))
  else
    local fn = _G[entry.name]
    if type(fn) ~= 'function' then
      print('BLOODREC ' .. encode({ key = entry.key, error = 'function not found' }))
    else
      local best = nil
      for _, group in ipairs(entry.groups) do
        local res = run_group(fn, group)
        if (#res.records > 0 or #res.errors > 0) and (best == nil or res.score > best.score) then best = res end
        if best ~= nil and #best.records >= 2 then break end
      end
      if best == nil then
        print('BLOODREC ' .. encode({ key = entry.key, types = {}, records = {}, errors = {}, skipped = 0 }))
      else
        print('BLOODREC ' .. encode({ key = entry.key, types = best.types, records = best.records, errors = best.errors, skipped = best.skipped }))
      end
    end
  end
end
""".replace("CONFIG_ENTRIES", lua_literal(entries)).replace("CONFIG_PATH", lua_literal(str((project / rel_file).resolve())))
        with tempfile.TemporaryDirectory() as tmp:
            script_path = Path(tmp) / "record.lua"
            write_text(script_path, script)
            try:
                completed = subprocess.run([lua, str(script_path)], cwd=project, capture_output=True, text=True, timeout=timeout)
            except subprocess.TimeoutExpired:
                for unit in file_units:
                    reasons[unit["key"]] = "Lua recorder timed out"
                continue
            if completed.returncode != 0:
                detail = (completed.stderr or completed.stdout).strip().splitlines()
                reason = "lua recorder failed" + (": " + detail[-1][:160] if detail else "")
                for unit in file_units:
                    reasons[unit["key"]] = reason
                continue
            rows = {}
            for line in completed.stdout.splitlines():
                if line.startswith("BLOODREC "):
                    try:
                        row = json.loads(line[len("BLOODREC "):])
                        if isinstance(row, dict) and isinstance(row.get("key"), str):
                            rows[row["key"]] = row
                    except json.JSONDecodeError:
                        pass
        for unit in file_units:
            key = unit["key"]
            data = rows.get(key)
            if not data:
                reasons[key] = "no recorder output"
                continue
            if "error" in data:
                reasons[key] = str(data["error"])
                continue
            raw_types = data.get("types")
            arity = unit["arity"]
            if not (isinstance(raw_types, list) and len(raw_types) == arity and all(isinstance(t, str) and generic_type_supported(t) for t in raw_types)):
                raw_types = None
            records, errors = [], []
            skipped = data.get("skipped", 0) if isinstance(data.get("skipped", 0), int) else 0
            for record in data.get("records", []):
                args = record.get("args")
                result = record.get("result")
                if not isinstance(args, list) or len(args) != arity or not safe_args(args) or not safe_value(result):
                    skipped += 1
                    continue
                types = raw_types or [type_name(arg) for arg in args]
                if any(t is None for t in types):
                    skipped += 1
                    continue
                args = list(args)
                ok = True
                for index, (arg, expected) in enumerate(zip(args, types)):
                    actual = type_name(arg)
                    if actual != expected:
                        if expected == "f64" and actual == "i64":
                            args[index] = float(arg)
                        else:
                            ok = False
                            break
                result_type = type_name(result)
                if not ok or result_type is None:
                    skipped += 1
                    continue
                if raw_types is None:
                    raw_types = types
                records.append({"args": args, "result": result, "result_type": result_type})
            if raw_types is None:
                raw_types = []
            for error in data.get("errors", []):
                args = error.get("args")
                if not isinstance(args, list) or len(args) != arity or not safe_args(args) or not safe_str(error.get("error")):
                    continue
                types = raw_types or [type_name(arg) for arg in args]
                if any(t is None for t in types):
                    continue
                args = list(args)
                ok = True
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
                "module": unit["module"],
                "func": unit["func"],
                "file": unit["file"],
                "line": unit["line"],
                "params": [f"a{i}" for i in range(arity)],
                "arg_types": raw_types,
                "return_type": return_types.pop(),
                "records": records,
                "errors": errors,
                "skipped": skipped,
                "backend": "lua",
            }
    return infos, reasons

def find_lua_function(project, info):
    source = (project / info["file"]).read_text(errors="replace")
    lines = source.splitlines()
    pattern = re.compile(rf"^\s*function\s+{re.escape(info['func'])}\s*\(([^)]*)\)")
    start = None
    params = []
    for index, line in enumerate(lines):
        match = pattern.match(line)
        if match:
            raw = match.group(1).strip()
            params = [part.strip() for part in raw.split(",") if part.strip()] if raw else []
            start = index + 1
            break
    if start is None:
        raise UnsupportedDraft("Lua function not found")
    depth = 1
    body = []
    for line in lines[start:]:
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        word = stripped.split()[0]
        if word in ("if", "for", "while", "function") or word == "do":
            depth += 1
        elif word == "end":
            depth -= 1
            if depth == 0:
                break
        if depth > 0:
            body.append(stripped)
    if depth != 0:
        raise UnsupportedDraft("unterminated Lua function")
    return params, body


def lua_expr_to_js(text):
    text = re.sub(r"#\s*([A-Za-z_]\w*)", r"__lua_len(\1)", text)
    def shift_index(match):
        name, expr = match.group(1), match.group(2).strip()
        if re.fullmatch(r"\d+", expr):
            return f"{name}[{max(0, int(expr) - 1)}]"
        return f"{name}[({expr}) - 1]"
    text = re.sub(r"\b([A-Za-z_]\w*)\s*\[\s*([^\]]+)\]", shift_index, text)
    text = re.sub(r"~=", "!=", text)
    text = re.sub(r"\band\b", "&&", text)
    text = re.sub(r"\bor\b", "||", text)
    text = re.sub(r"\bnot\b", "!", text)
    text = re.sub(r"\bmath\.(abs|min|max|floor|ceil|sqrt|trunc|sin|cos|tan|exp)\b", r"Math.\1", text)
    text = re.sub(r"\bstring\.upper\s*\(\s*([^()]+?)\s*\)", r"String(\1).toUpperCase()", text)
    text = re.sub(r"\bstring\.lower\s*\(\s*([^()]+?)\s*\)", r"String(\1).toLowerCase()", text)
    text = re.sub(r"\bstring\.len\s*\(\s*([^()]+?)\s*\)", r"String(\1).length", text)
    text = re.sub(r"\btostring\s*\(\s*([^()]+?)\s*\)", r"String(\1)", text)
    text = re.sub(r"\bstring\.rep\s*\(\s*([^,()]+?)\s*,\s*([^()]+?)\s*\)", r"(String(\1) * \2)", text)
    text = re.sub(r"\btable\.concat\s*\(\s*([^,()]+?)\s*,\s*([^()]+?)\s*\)", r"\1.join(\2)", text)
    text = re.sub(r"\btable\.insert\s*\(\s*([^,()]+?)\s*,\s*([^()]+?)\s*\)", r"\1.push(\2)", text)
    return text


def lua_parse_block(lines, i=0, stop=None):
    stop = set(stop or [])
    nodes = []
    declared = []
    while i < len(lines):
        line = lines[i].strip()
        if not line:
            i += 1
            continue
        word = line.split()[0]
        if word in stop:
            break
        if word == "if" and line.endswith(" then"):
            cond = lua_expr_to_js(line[3: -len(" then")].strip())
            i += 1
            body, i = lua_parse_block(lines, i, {"elseif", "else", "end"})
            branches = [(cond, body)]
            while i < len(lines) and lines[i].strip().startswith("elseif "):
                header = lines[i].strip()
                if not header.endswith(" then"):
                    i += 1
                    continue
                cond2 = lua_expr_to_js(header[7: -len(" then")].strip())
                i += 1
                body2, i = lua_parse_block(lines, i, {"elseif", "else", "end"})
                branches.append((cond2, body2))
            else_body = []
            if i < len(lines) and lines[i].strip() == "else":
                i += 1
                else_body, i = lua_parse_block(lines, i, {"end"})
            if i < len(lines) and lines[i].strip() == "end":
                i += 1
            nodes.append(("if", branches, else_body))
        elif word == "while" and line.endswith(" do"):
            cond = lua_expr_to_js(line[6: -len(" do")].strip())
            i += 1
            body, i = lua_parse_block(lines, i, {"end"})
            if i < len(lines) and lines[i].strip() == "end":
                i += 1
            nodes.append(("while", cond, body))
        elif word == "for" and line.endswith(" do"):
            header = line[4: -len(" do")].strip()
            match = re.match(r"^([A-Za-z_]\w*)\s*=\s*(.+)$", header)
            if not match:
                i += 1
                continue
            var, bounds = match.group(1), match.group(2)
            parts = [part.strip() for part in bounds.split(",")]
            if len(parts) not in (2, 3):
                i += 1
                continue
            start, stop = lua_expr_to_js(parts[0]), lua_expr_to_js(parts[1])
            step = lua_expr_to_js(parts[2]) if len(parts) == 3 else "1"
            i += 1
            body, i = lua_parse_block(lines, i, {"end"})
            if i < len(lines) and lines[i].strip() == "end":
                i += 1
            nodes.append(("for", var, start, stop, step, body))
        elif word == "local":
            rest = line[5:].strip()
            match = re.match(r"^([A-Za-z_]\w*)\s*=\s*(.+)$", rest)
            if match:
                nodes.append(("local", match.group(1), lua_expr_to_js(match.group(2))))
                declared.append(match.group(1))
            i += 1
        elif word in ("return", "break"):
            if word == "return":
                nodes.append(("return", lua_expr_to_js(line[6:].strip())))
            else:
                nodes.append(("jump", "break"))
            i += 1
        else:
            line = lua_expr_to_js(line.rstrip(";"))
            match = re.match(r"^([A-Za-z_]\w*)\s*=(?!=)\s*(.+)$", line)
            if match:
                nodes.append(("assign", match.group(1), match.group(2)))
            else:
                nodes.append(("raw", line))
            i += 1
    return nodes, i


def lua_render_nodes(nodes, params, declared):
    parts = []
    for node in nodes:
        kind = node[0]
        if kind == "if":
            chunks = []
            for index, (cond, body) in enumerate(node[1]):
                head = ("if" if index == 0 else "else if") + f" ({cond})"
                chunks.append(head + " { " + lua_render_nodes(body, params, declared) + " }")
            if node[2]:
                chunks.append("else { " + lua_render_nodes(node[2], params, declared) + " }")
            parts.append(" ".join(chunks))
        elif kind == "while":
            parts.append(f"while ({node[1]}) {{ {lua_render_nodes(node[2], params, declared)} }}")
        elif kind == "for":
            _, var, start, stop, step, body = node
            if step.strip() == "1":
                parts.append(f"for (let {var} = {start}; {var} <= {stop}; {var}++) {{ {lua_render_nodes(body, params, declared)} }}")
            else:
                comparison = ">=" if step.strip().startswith("-") else "<="
                declared.add(var)
                body_js = lua_render_nodes(body, params, declared)
                parts.append(f"let {var} = {start}; while ({var} {comparison} {stop}) {{ {body_js} {var} = {var} + ({step}); }}")
            declared.add(var)
        elif kind == "local":
            name, value = node[1], node[2]
            if name in declared:
                parts.append(f"{name} = {value};")
            else:
                declared.add(name)
                parts.append(f"let {name} = {value};")
        elif kind == "assign":
            name, value = node[1], node[2]
            if name not in declared and name not in params:
                declared.add(name)
                parts.append(f"let {name} = {value};")
            else:
                parts.append(f"{name} = {value};")
        elif kind == "return":
            value = node[1]
            if not value:
                raise UnsupportedDraft("Lua bare return is unsupported")
            parts.append("return " + value + ";")
        elif kind == "jump":
            parts.append(node[1] + ";")
        else:
            if not node[1]:
                continue
            parts.append(node[1] + ";")
    return " ".join(parts)


def lua_body_to_js(lines, params=()):
    nodes, _ = lua_parse_block(lines, 0, set())
    return lua_render_nodes(nodes, set(params), set())

PERL_SUB_RE = re.compile(r"(?m)^\s*sub\s+([A-Za-z_]\w*)\s*\{")


def perl_sub_arity(body):
    match = re.search(r"my\s*\(\s*([^)]*)\)\s*=\s*@_", body)
    if match:
        return len([part for part in match.group(1).split(",") if part.strip()])
    shifts = len(re.findall(r"\bshift\b", body))
    highest = 0
    for match in re.finditer(r"\$_\[(\d+)\]", body):
        highest = max(highest, int(match.group(1)) + 1)
    return max(shifts, highest)


def discover_perl_units(project):
    units = []
    for pattern in ("*.pl", "*.pm"):
        for path in sorted(project.rglob(pattern)):
            rel = path.relative_to(project)
            if any(part in SKIP_DIRS for part in rel.parts):
                continue
            try:
                source = path.read_text(errors="replace")
            except OSError:
                continue
            module = ".".join(rel.with_suffix("").parts)
            for match in PERL_SUB_RE.finditer(source):
                name = match.group(1)
                if name.startswith("_") or name in ("BEGIN", "END", "import"):
                    continue
                brace = source.find("{", match.start())
                depth = 0
                quote = None
                i = brace
                body = ""
                while i < len(source):
                    ch = source[i]
                    if quote:
                        if ch == "\\":
                            i += 2
                            continue
                        if ch == quote:
                            quote = None
                    elif ch in ("'", '"'):
                        quote = ch
                    elif ch == "#":
                        newline = source.find("\n", i)
                        i = len(source) if newline < 0 else newline
                        continue
                    elif ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                        if depth == 0:
                            body = source[brace + 1:i]
                            break
                    i += 1
                if not body:
                    continue
                units.append({
                    "key": f"{module}:{name}",
                    "module": module,
                    "func": name,
                    "file": str(rel),
                    "line": source[: match.start()].count("\n") + 1,
                    "language": "perl",
                    "arity": perl_sub_arity(body),
                })
    return units


def scan_perl_units(project):
    return [{k: unit[k] for k in ("key", "module", "func", "file", "line", "language")} for unit in discover_perl_units(project)]


AWK_FUNC_RE = re.compile(r"(?m)^\s*function\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*\{")


def discover_awk_units(project):
    units = []
    for pattern in ("*.awk",):
        for path in sorted(project.rglob(pattern)):
            rel = path.relative_to(project)
            if any(part in SKIP_DIRS for part in rel.parts):
                continue
            try:
                source = path.read_text(errors="replace")
            except OSError:
                continue
            module = ".".join(rel.with_suffix("").parts)
            for match in AWK_FUNC_RE.finditer(source):
                name = match.group(1)
                if name.startswith("_"):
                    continue
                params = [part.strip() for part in match.group(2).split(",") if part.strip()]
                if any(not re.match(r"^[A-Za-z_]\w*$", part) for part in params):
                    continue
                brace = source.find("{", match.start())
                depth = 0
                quote = None
                i = brace
                body = ""
                while i < len(source):
                    ch = source[i]
                    if quote:
                        if ch == "\\":
                            i += 2
                            continue
                        if ch == quote:
                            quote = None
                    elif ch in ("'", '"'):
                        quote = ch
                    elif ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                        if depth == 0:
                            body = source[brace + 1 : i]
                            break
                    i += 1
                units.append({
                    "key": f"{module}:{name}",
                    "module": module,
                    "func": name,
                    "file": str(rel),
                    "line": source[: match.start()].count("\n") + 1,
                    "language": "awk",
                    "params": params,
                    "arity": len(params),
                    "prefers_str": '"' in body or any(word in body for word in ("toupper", "tolower", "substr", "sprintf")),
                })
    return units


def scan_awk_units(project):
    return [{k: unit[k] for k in ("key", "module", "func", "file", "line", "language")} for unit in discover_awk_units(project)]


def awk_groups_for_arity(arity):
    types = ["i64", "f64", "str"]
    if arity == 0:
        return [{"types": [], "args": [[]]}]
    groups = []
    for btype in types:
        lists = [samples_for(btype)[:4] for _ in range(arity)]
        combos = list(itertools.product(*lists))
        if len(combos) > 10:
            step = max(1, len(combos) // 10)
            combos = combos[::step][:10]
        groups.append({"types": [btype] * arity, "args": [list(args) for args in combos]})
    if 2 <= arity <= 3:
        for combo_types in itertools.product(types, repeat=arity):
            if len(set(combo_types)) == 1:
                continue
            lists = [samples_for(t)[:3] for t in combo_types]
            combos = list(itertools.product(*lists))[:8]
            groups.append({"types": list(combo_types), "args": [list(args) for args in combos]})
    return groups


def awk_literal(value, btype):
    if btype == "str":
        return json.dumps(value, ensure_ascii=False)
    if btype == "f64":
        return repr(float(value))
    if btype == "bool":
        return "1" if value else "0"
    return str(int(value))


def awk_harness(func, args, types):
    literals = ", ".join(awk_literal(arg, btype) for arg, btype in zip(args, types))
    return (
        "BEGIN {\n"
        f"    result = {func}({literals})\n"
        "    t = result \"\"\n"
        "    if (t ~ /^[+-]?[0-9]+$/) {\n"
        "        printf \"INT\\t%d\\n\", result\n"
        "    } else if (t ~ /^[+-]?[0-9]+([.][0-9]+)?([eE][+-]?[0-9]+)?$/) {\n"
        "        printf \"FLOAT\\t%.17g\\n\", result\n"
        "    } else {\n"
        "        s = t\n"
        "        gsub(/\\\\/, \"\\\\\\\\\", s)\n"
        "        gsub(/\\t/, \"\\\\t\", s)\n"
        "        gsub(/\\r/, \"\\\\r\", s)\n"
        "        gsub(/\\n/, \"\\\\n\", s)\n"
        "        gsub(/\"/, \"\\\\\\\"\", s)\n"
        "        printf \"STR\\t\\\"%s\\\"\\n\", s\n"
        "    }\n"
        "}\n"
    )


def record_awk_units(project, extra, timeout=60, only=None, samples=True):
    awk = shutil.which("awk") or shutil.which("gawk") or shutil.which("mawk")
    if not awk:
        raise SystemExit("awk not found; install awk to record AWK projects")
    units = discover_awk_units(project)
    if only is not None:
        only_set = {only} if isinstance(only, str) else set(only)
        units = [unit for unit in units if unit["key"] in only_set]
    if not units:
        return {}, {}
    reasons, infos = {}, {}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for unit in units:
            arity = unit["arity"]
            extra_cases = extra.get(unit["key"]) or extra.get(unit["func"]) or []
            valid_extra = [case for case in extra_cases if isinstance(case, list) and len(case) == arity]
            groups = awk_groups_for_arity(arity) if samples else ([{"types": None, "args": valid_extra}] if valid_extra else [])
            if unit.get("prefers_str"):
                groups = sorted(groups, key=lambda group: 0 if all(t == "str" for t in (group.get("types") or ["str"])) else 1)
            for group in groups:
                if samples:
                    group["args"] = valid_extra + group["args"]
            best = None
            source_path = (project / unit["file"]).resolve()
            for group in groups:
                records, skipped = [], 0
                expected_types = group.get("types")
                inferred_types = expected_types
                for case_index, args in enumerate(group["args"]):
                    if expected_types is None:
                        inferred_types = [type_name(arg) for arg in args]
                        if any(not t or t in ("list<unknown>", "map<unknown>", "option<unknown>") for t in inferred_types):
                            skipped += 1
                            continue
                    try:
                        if any(type_name(arg) != expected and not (expected == "f64" and type_name(arg) == "i64") for arg, expected in zip(args, inferred_types)):
                            skipped += 1
                            continue
                        harness = Path(tmp) / f"harness-{unit['func']}-{case_index}.awk"
                        harness.write_text(awk_harness(unit["func"], args, inferred_types))
                        completed = subprocess.run([awk, "-f", str(source_path), "-f", str(harness)], cwd=project, capture_output=True, text=True, timeout=timeout)
                    except subprocess.TimeoutExpired:
                        skipped += 1
                        continue
                    if completed.returncode != 0:
                        skipped += 1
                        continue
                    lines = [line for line in completed.stdout.splitlines() if "\t" in line]
                    if not lines:
                        skipped += 1
                        continue
                    kind, payload = lines[-1].split("\t", 1)
                    try:
                        if kind == "INT":
                            value, rtype = int(payload), "i64"
                        elif kind == "FLOAT":
                            value, rtype = float(payload), "f64"
                        elif kind == "STR":
                            value, rtype = json.loads(payload), "str"
                        else:
                            skipped += 1
                            continue
                    except (ValueError, json.JSONDecodeError):
                        skipped += 1
                        continue
                    converted_args = []
                    for arg, expected in zip(args, inferred_types):
                        if expected == "f64" and isinstance(arg, int) and not isinstance(arg, bool):
                            converted_args.append(float(arg))
                        else:
                            converted_args.append(arg)
                    records.append({"args": converted_args, "result": value, "result_type": rtype})
                if not records:
                    continue
                if expected_types is None:
                    expected_types = inferred_types
                result_types = {record["result_type"] for record in records}
                if result_types <= {"i64", "f64"} and "f64" in result_types:
                    for record in records:
                        if record["result_type"] == "i64":
                            record["result"] = float(record["result"])
                            record["result_type"] = "f64"
                    result_types = {"f64"}
                if len(result_types) != 1:
                    continue
                if best is None or len(records) > len(best[0]):
                    best = (records, expected_types, result_types.pop(), skipped)
                if len(records) >= 2:
                    break
            if best is None:
                reasons[unit["key"]] = "no scalar results"
                continue
            records, arg_types, return_type, skipped = best
            infos[unit["key"]] = {
                "key": unit["key"],
                "module": unit["module"],
                "func": unit["func"],
                "file": unit["file"],
                "line": unit["line"],
                "params": unit.get("params") or [f"a{i}" for i in range(arity)],
                "arg_types": arg_types,
                "return_type": return_type,
                "records": records,
                "errors": [],
                "skipped": skipped,
                "backend": "awk",
            }
    return infos, reasons


PERL_RECORD_SCRIPT = r"""
use strict;
use warnings;
no strict 'refs';
use JSON::PP;
local $/;
open my $fh, '<', $ARGV[0] or die "cannot read config: $!";
my $config = decode_json(<$fh>);
close $fh;
my $json = JSON::PP->new->canonical;
my %loaded;
my %load_errors;
for my $entry (@{$config->{entries}}) {
    my $path = $entry->{path};
    if (!$loaded{$path}) {
        $loaded{$path} = 1;
        my $ok;
        {
            no warnings 'redefine';
            do $path;
            if ($@) {
                $load_errors{$path} = $@;
            } elsif ($!) {
                $load_errors{$path} = $!;
            }
        }
    }
    if ($load_errors{$path}) {
        print "BLOODREC " . $json->encode({ key => $entry->{key}, error => $load_errors{$path} }) . "\n";
        next;
    }
    my $name = $entry->{name};
    if (!defined &{$name}) {
        print "BLOODREC " . $json->encode({ key => $entry->{key}, error => "function not found" }) . "\n";
        next;
    }
    my ($best_records, $best_errors, $best_skipped, $best_types) = (undef, undef, 0, undef);
    for my $group (@{$entry->{groups}}) {
        my ($records, $errors, $skipped) = ([], [], 0);
        my %seen;
        for my $args (@{$group->{args}}) {
            my $marker = $json->encode($args);
            next if $seen{$marker}++;
            my @results;
            my $ok = eval { @results = &{$name}(@$args); 1 };
            if (!$ok) {
                push @$errors, { args => $args, error => "$@" };
                next;
            }
            if (scalar(@results) != 1 || !defined $results[0]) {
                $skipped++;
                next;
            }
            my $value = $results[0];
            my $encoded;
            eval { $encoded = $json->encode($value); 1 } or do { $skipped++; next; };
            if (!defined $encoded || $encoded eq 'null') { $skipped++; next; }
            push @$records, { args => $args, result => $value };
        }
        if ((scalar(@$records) > 0 || scalar(@$errors) > 0) && (!defined $best_records || scalar(@$records) > scalar(@$best_records))) {
            $best_records = $records;
            $best_errors = $errors;
            $best_skipped = $skipped;
            $best_types = $group->{types};
        }
        last if defined $best_records && scalar(@$best_records) >= 2;
    }
    my $row;
    if (!defined $best_records) {
        $row = { key => $entry->{key}, types => [], records => [], errors => [], skipped => 0 };
    } else {
        $row = { key => $entry->{key}, types => $best_types, records => $best_records, errors => $best_errors, skipped => $best_skipped };
    }
    print "BLOODREC " . $json->encode($row) . "\n";
}
"""


def record_perl_units(project, extra, timeout=60, only=None, samples=True):
    perl = shutil.which("perl")
    if not perl:
        raise SystemExit("perl not found; install Perl 5 to record Perl projects")
    units = discover_perl_units(project)
    if only is not None:
        only_set = {only} if isinstance(only, str) else set(only)
        units = [unit for unit in units if unit["key"] in only_set]
    if not units:
        return {}, {}
    entries = []
    for unit in units:
        extra_cases = extra.get(unit["key"]) or extra.get(unit["func"]) or []
        valid_extra = [case for case in extra_cases if isinstance(case, list) and len(case) == unit["arity"]]
        groups = lua_groups_for_arity(unit["arity"]) if samples else []
        for group in groups:
            group["args"] = valid_extra + group["args"]
        entries.append({
            "key": unit["key"],
            "path": str((project / unit["file"]).resolve()),
            "name": unit["func"],
            "groups": groups,
        })
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "record.pl"
        write_text(script, PERL_RECORD_SCRIPT)
        config_path = Path(tmp) / "config.json"
        write_text(config_path, json.dumps({"entries": entries}))
        try:
            completed = subprocess.run([perl, str(script), str(config_path)], cwd=project, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return {}, {unit["key"]: "Perl recorder timed out" for unit in units}
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip().splitlines()
        reason = "perl recorder failed" + (": " + detail[-1][:160] if detail else "")
        return {}, {unit["key"]: reason for unit in units}
    rows = {}
    for line in completed.stdout.splitlines():
        if line.startswith("BLOODREC "):
            try:
                row = json.loads(line[len("BLOODREC "):])
                if isinstance(row, dict) and isinstance(row.get("key"), str):
                    rows[row["key"]] = row
            except json.JSONDecodeError:
                pass
    reasons, infos = {}, {}
    for unit in units:
        key = unit["key"]
        data = rows.get(key)
        if not data:
            reasons[key] = "no recorder output"
            continue
        if "error" in data:
            reasons[key] = str(data["error"])
            continue
        arity = unit["arity"]
        raw_types = data.get("types")
        if not (isinstance(raw_types, list) and len(raw_types) == arity and all(isinstance(t, str) and generic_type_supported(t) for t in raw_types)):
            raw_types = None
        records, errors = [], []
        skipped = data.get("skipped", 0) if isinstance(data.get("skipped", 0), int) else 0
        for record in data.get("records", []):
            args, result = record.get("args"), record.get("result")
            if not isinstance(args, list) or len(args) != arity or not safe_args(args) or not safe_value(result):
                skipped += 1
                continue
            types = raw_types or [type_name(arg) for arg in args]
            if any(t is None for t in types):
                skipped += 1
                continue
            args = list(args)
            ok = True
            for index, (arg, expected) in enumerate(zip(args, types)):
                actual = type_name(arg)
                if actual != expected:
                    if expected == "f64" and actual == "i64":
                        args[index] = float(arg)
                    else:
                        ok = False
                        break
            result_type = type_name(result)
            if not ok or result_type is None:
                skipped += 1
                continue
            if raw_types is None:
                raw_types = types
            records.append({"args": args, "result": result, "result_type": result_type})
        if raw_types is None:
            raw_types = []
        for error in data.get("errors", []):
            args = error.get("args")
            if not isinstance(args, list) or len(args) != arity or not safe_args(args) or not safe_str(error.get("error")):
                continue
            types = raw_types or [type_name(arg) for arg in args]
            if any(t is None for t in types):
                continue
            args = list(args)
            ok = True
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
            if all(rt in unknown_types or rt == concrete for rt in return_types):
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
            "module": unit["module"],
            "func": unit["func"],
            "file": unit["file"],
            "line": unit["line"],
            "params": [f"a{i}" for i in range(arity)],
            "arg_types": raw_types,
            "return_type": return_types.pop(),
            "records": records,
            "errors": errors,
            "skipped": skipped,
            "backend": "perl",
        }
    return infos, reasons

def find_perl_function(project, info):
    source = (project / info["file"]).read_text(errors="replace")
    pattern = re.compile(rf"(?m)^\s*sub\s+{re.escape(info['func'])}\s*\{{")
    match = pattern.search(source)
    if not match:
        raise UnsupportedDraft("Perl function not found")
    brace = source.find("{", match.start())
    depth = 0
    quote = None
    i = brace
    body = ""
    while i < len(source):
        ch = source[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "#":
            newline = source.find("\n", i)
            i = len(source) if newline < 0 else newline
            continue
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                body = source[brace + 1:i]
                break
        i += 1
    if not body:
        raise UnsupportedDraft("unterminated Perl function")
    params_match = re.search(r"my\s*\(\s*([^)]*)\)\s*=\s*@_", body)
    params = []
    if params_match:
        params = [part.strip().lstrip("$") for part in params_match.group(1).split(",") if part.strip()]
    else:
        params = re.findall(r"\bmy\s+\$(\w+)\s*=\s*shift\b", body)
    return params, body


def perl_body_to_js(body, param_map=None):
    param_map = param_map or {}
    body = re.sub(r"(?m)^\s*my\s*\([^)]*\)\s*=\s*@_;?\s*", "", body)
    body = re.sub(r"(?m)^\s*my\s+\$\w+\s*=\s*shift(?:\s*\(?\s*@_?\s*\)?)?\s*;?\s*", "", body)
    lines = []
    for raw in body.splitlines():
        line = raw.strip()
        if not line:
            continue
        if re.match(r"^my\s*\([^)]*\)\s*=\s*@_;?$", line):
            continue
        if re.match(r"^my\s+\$\w+\s*=\s*shift(?:\s*\(?\s*@_?\s*\)?)?\s*;?$", line):
            continue
        if re.match(r"^die\b.*\bunless\s+ref\(\$\w+\)\s+eq\s+['\"](?:ARRAY|HASH)['\"]\s*;?$", line):
            continue
        match = re.match(r"^(?:for|foreach)\s+my\s+\$(\w+)\s*\(\s*@(?:\{|\$)?\{?(\w+)\}?\}?\s*\)\s*\{$", line)
        if match:
            var = param_map.get(match.group(1), match.group(1))
            source = param_map.get(match.group(2), match.group(2))
            lines.append(f"for (const {var} of {source}) {{")
            continue
        line = re.sub(r"\buc\s*\(\s*\$(\w+)\s*\)", r"String($\1).toUpperCase()", line)
        line = re.sub(r"\blc\s*\(\s*\$(\w+)\s*\)", r"String($\1).toLowerCase()", line)
        line = re.sub(r"\blength\s*\(\s*\$(\w+)\s*\)", r"String($\1).length", line)
        line = re.sub(r"\bint\s*\(\s*\$(\w+)\s*\)", r"Math.trunc($\1)", line)
        line = re.sub(r"\bsqrt\s*\(\s*\$(\w+)\s*\)", r"Math.sqrt($\1)", line)
        line = re.sub(r"\babs\s*\(\s*\$(\w+)\s*\)", r"Math.abs($\1)", line)
        line = re.sub(r'\bsprintf\s*\(\s*"%[sd]i?"\s*,\s*(\$?\w+)\s*\)', r"String(\1)", line)
        line = re.sub(r"\bmy\s+\$", "let ", line)
        line = re.sub(r"\$([A-Za-z_]\w*)", lambda m: param_map.get(m.group(1), m.group(1)), line)
        line = re.sub(r"^unless\s*\((.*)\)\s*\{$", r"if (!(\1)) {", line)
        line = re.sub(r"^until\s*\((.*)\)\s*\{$", r"while (!(\1)) {", line)
        line = re.sub(r"\belsif\b", "else if", line)
        if not line.endswith((";", "{", "}")):
            line += ";"
        lines.append(line)
    body = "\n".join(lines)
    return re.sub(r"\}\s*\n\s*(else\b)", r"} \1", body)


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


CURATED_BACKENDS = {
    "php": {
        "extensions": (".php",),
        "pattern": re.compile(r"(?m)^\s*(?:public\s+|private\s+|protected\s+)?(?:static\s+)?function\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*(?::\s*([?A-Za-z_\\][\w\\]*))?\s*\{"),
        "types": {"int": "i64", "float": "f64", "string": "str", "bool": "bool", "void": ""},
        "draft": True,
    },
    "csharp": {
        "extensions": (".cs",),
        "pattern": re.compile(r"(?m)^\s*(?:public\s+|private\s+|internal\s+|protected\s+)?(?:static\s+)?([A-Za-z_][\w<>,.\[\]?]*)\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*\{"),
        "types": {"int": "i64", "long": "i64", "double": "f64", "float": "f64", "string": "str", "bool": "bool", "void": ""},
        "draft": True,
        "ret_group": 1, "name_group": 2, "param_group": 3,
    },
    "kotlin": {
        "extensions": (".kt",),
        "pattern": re.compile(r"(?m)^\s*(?:public\s+|private\s+|internal\s+)?fun\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*(?::\s*([\w<>?]+))?\s*\{"),
        "types": {"Int": "i64", "Long": "i64", "Double": "f64", "Float": "f64", "String": "str", "Boolean": "bool", "Unit": ""},
        "draft": True,
    },
    "swift": {
        "extensions": (".swift",),
        "pattern": re.compile(r"(?m)^\s*(?:public\s+|private\s+|internal\s+)?func\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*(?:->\s*([\w?<>]+))?\s*\{"),
        "types": {"Int": "i64", "Int64": "i64", "Double": "f64", "Float": "f64", "String": "str", "Bool": "bool", "Void": ""},
        "draft": True,
    },
    "powershell": {
        "extensions": (".ps1",),
        "pattern": re.compile(r"(?mi)^\s*function\s+([A-Za-z_][\w-]*)\s*(?:\([^)]*\))?\s*\{"),
        "types": {},
        "draft": False,
    },
}


def _curated_clean_type(raw, language):
    raw = (raw or "").strip().lstrip("$").rstrip("?").replace("?", "")
    if raw.startswith("?"):
        raw = raw[1:]
    base = raw.split("<", 1)[0].split(".", 1)[-1].strip()
    return CURATED_BACKENDS[language]["types"].get(base)


def _curated_parse_params(language, params_raw):
    params = []
    types = []
    for item in (params_raw or "").split(","):
        item = item.strip()
        if not item:
            continue
        if language in ("php",):
            match = re.match(r"(?:(?P<type>[A-Za-z_\\][\w\\]*)\s+)?\$(?P<name>[A-Za-z_]\w*)(?:\s*=\s*[^,]+)?$", item)
            if not match:
                continue
            name = match.group("name")
            btype = _curated_clean_type(match.group("type") or "int", language) or "i64"
        elif language in ("kotlin", "swift"):
            match = re.match(r"(?P<name>[A-Za-z_]\w*)\s*:\s*(?P<type>[A-Za-z_][\w<>?]*)(?:\s*=\s*.+)?$", item)
            if not match:
                continue
            name = match.group("name")
            btype = _curated_clean_type(match.group("type"), language)
        else:
            match = re.match(r"(?:(?:ref|out|params|val|var)\s+)*(?P<type>[A-Za-z_][\w<>,.\[\]?]*)\s+(?P<name>[A-Za-z_]\w*)(?:\s*=\s*.+)?$", item)
            if not match:
                continue
            name = match.group("name")
            btype = _curated_clean_type(match.group("type"), language)
        if not btype:
            continue
        params.append(name)
        types.append(btype)
    return params, types


def curated_functions(source, language):
    spec = CURATED_BACKENDS.get(language)
    if not spec:
        return []
    found = []
    for match in spec["pattern"].finditer(source):
        if language == "powershell":
            name = match.group(1)
            params_raw = ""
            return_type = "int"
        elif language == "csharp":
            return_type = match.group(1).strip()
            name = match.group(2)
            params_raw = match.group(3)
        else:
            name = match.group(1)
            params_raw = match.group(2)
            return_type = match.group(3) or ""
        if name.startswith("__"):
            continue
        brace = source.find("{", match.end() - 1)
        if brace < 0:
            continue
        depth = 0
        end = len(source)
        for index in range(brace, len(source)):
            if source[index] == "{":
                depth += 1
            elif source[index] == "}":
                depth -= 1
                if depth == 0:
                    end = index + 1
                    break
        body_start = brace + 1
        body = source[body_start:end - 1]
        params, types = _curated_parse_params(language, params_raw)
        ret = _curated_clean_type(return_type, language) if return_type else "i64"
        if ret == "":
            ret = "i64"
        found.append({
            "name": name, "params": params, "arg_types": types, "return_type": ret or "i64",
            "body": body, "line": source[:match.start()].count("\n") + 1,
            "body_start": body_start, "end": end,
        })
    return found


def discover_curated_units(project, language):
    units = []
    spec = CURATED_BACKENDS[language]
    for path in sorted(project.rglob("*")):
        if not path.is_file() or path.suffix not in spec["extensions"]:
            continue
        rel = path.relative_to(project)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        try:
            text = path.read_text(errors="replace")
        except OSError:
            continue
        module = ".".join(rel.with_suffix("").parts)
        for fn in curated_functions(text, language):
            units.append({
                "key": f"{module}:{fn['name']}", "module": module, "func": fn["name"],
                "file": str(rel), "line": fn["line"], "language": language, "backend": language,
                "params": fn["params"], "arg_types": fn["arg_types"], "return_type": fn["return_type"],
                "async": False,
            })
    return units


def _curated_tool(language):
    return {"php": ("php",), "csharp": ("dotnet",), "kotlin": ("kotlinc",), "swift": ("swiftc",), "powershell": ("pwsh", "powershell")}[language]


def record_curated_units(project, language, extra, timeout=60, only=None):
    units = discover_curated_units(project, language)
    tool = next((name for name in _curated_tool(language) if shutil.which(name)), None)
    if not tool:
        return {}, {unit["key"]: f"{language} runtime not installed ({_curated_tool(language)[0]} missing)" for unit in units}
    reasons = {}
    infos = {}
    for unit in units:
        if only and unit["key"] != only:
            continue
        reasons[unit["key"]] = f"{language} runtime '{tool}' found but source-level harness recording is not implemented; use adapter or manual records"
    return infos, reasons


def curated_draft_source(language, source):
    functions = curated_functions(source, language)
    if not functions:
        raise UnsupportedDraft("no supported function found")
    fn = functions[0]
    if language == "powershell":
        raise UnsupportedDraft("PowerShell draft parser not available")
    if language == "php":
        body = re.sub(r"\$([A-Za-z_]\w*)", r"\1", fn["body"])
    else:
        body = fn["body"]
    param_map = {name: name for name in fn["params"]}
    js_body = c_like_body_to_js(body, byte_length=False)
    try:
        stmts = JsParser(js_body, param_map).program()
    except Exception as error:
        raise UnsupportedDraft(f"{language} draft parse failed: {error}")
    template = ast.parse(f"def f({', '.join(fn['params'])}):\n    pass\n").body[0]
    template.body = stmts
    type_map = {name: btype for name, btype in zip(fn["params"], fn["arg_types"])}
    type_map["__fn_name__"] = sanitize_ident(f"{language}_{fn['name']}")
    try:
        code = PyTranslator(type_map, fn["return_type"]).translate(template)
    except UnsupportedDraft as error:
        raise UnsupportedDraft(f"{language} draft failed: {error}")
    return code


def scan_units(project):
    units = []
    for unit in discover_units(project):
        units.append({
            "key": unit["key"], "module": unit["module"], "func": unit["func"],
            "file": unit["file"], "line": unit["line"], "language": "python",
            "async": unit.get("async", False), "kind": unit.get("kind", "module"),
        })
    units.extend(scan_js_units(project))
    units.extend(scan_go_units(project))
    units.extend(scan_c_units(project))
    units.extend(scan_rust_units(project))
    units.extend(scan_ruby_units(project))
    units.extend(scan_cpp_units(project))
    units.extend(scan_java_units(project))
    units.extend(scan_bash_units(project))
    units.extend(scan_lua_units(project))
    units.extend(scan_perl_units(project))
    units.extend(scan_awk_units(project))
    for language in CURATED_BACKENDS:
        for unit in discover_curated_units(project, language):
            units.append({"key": unit["key"], "module": unit["module"], "func": unit["func"], "file": unit["file"], "line": unit["line"], "language": language, "async": False})
    return units


def analyze_payload(project, adapter=None):
    discovered = scan_units(project)
    state = None
    state_path = project / STATE_DIR / STATE_FILE
    if state_path.exists():
        state = load_state(project)
    recorded = (state or {}).get("units", {})
    skipped = (state or {}).get("skipped") or {}
    port_path = project / "blood/port.blood"
    port_text = port_path.read_text() if port_path.exists() else ""
    unported = dict(unported_units(port_text, state)) if state is not None and port_path.exists() else {}
    stale = set(stale_units(project, state)) if state is not None and state.get("schema") == SCHEMA else set()
    rows = []
    for unit in discovered:
        key = unit["key"]
        info = recorded.get(key)
        reason = None
        if key in skipped and info is None:
            status = "skipped"
            readiness = "blocked"
            reason = skipped[key]
        elif info is None:
            status = "unrecorded"
            readiness = "ready"
        elif key in stale:
            status = "stale"
            readiness = "ready"
        elif key in unported:
            status = "stub" if unported[key] == "stub" else "missing"
            readiness = "ready"
        else:
            status = "ported"
            readiness = "done"
        rows.append({
            "key": key,
            "file": unit.get("file"),
            "line": unit.get("line"),
            "language": unit.get("language"),
            "async": bool(unit.get("async")),
            "status": status,
            "readiness": readiness,
            "cases": len(info.get("records", [])) if info else 0,
            "errors": len(info.get("errors", [])) if info else 0,
            "reason": reason,
        })
    order = {"unrecorded": 0, "stale": 1, "stub": 2, "missing": 3, "skipped": 4, "ported": 5}
    rows.sort(key=lambda row: (order.get(row["status"], 9), row["key"]))
    by_language = {}
    for row in rows:
        language = row.get("language") or "unknown"
        by_language[language] = by_language.get(language, 0) + 1
    summary = {
        "total": len(rows),
        "ported": sum(1 for row in rows if row["status"] == "ported"),
        "stubs": sum(1 for row in rows if row["status"] in ("stub", "missing")),
        "stale": sum(1 for row in rows if row["status"] == "stale"),
        "skipped": sum(1 for row in rows if row["status"] == "skipped"),
        "unrecorded": sum(1 for row in rows if row["status"] == "unrecorded"),
        "by_language": dict(sorted(by_language.items())),
    }
    if summary["stale"]:
        next_step = f"blood-anything transfuse {project} --refresh"
    elif summary["unrecorded"]:
        next_step = f"blood-anything transfuse {project}"
    elif summary["stubs"]:
        next_step = f"blood-anything draft {project} && blood-anything gate {project}"
    elif summary["total"] == 0:
        next_step = f"blood-anything scan {project}"
    else:
        next_step = f"blood-anything gate {project}"
    return {
        "project": str(project),
        "tool_version": __version__,
        "schema": (state or {}).get("schema"),
        "mode": (state or {}).get("mode"),
        "adapter": bool(adapter or (state or {}).get("adapter")),
        "summary": summary,
        "next_step": next_step,
        "units": rows,
    }


def cmd_analyze(args):
    project = Path(args.project).resolve()
    payload = analyze_payload(project, adapter_command(project, getattr(args, "adapter", None)))
    include = getattr(args, "include", None)
    exclude = getattr(args, "exclude", None)
    ready_only = getattr(args, "ready", False)
    status_filter = getattr(args, "status", None)
    language_filter = getattr(args, "language", None)
    blocked_only = getattr(args, "blocked", False)
    if include or exclude or ready_only or status_filter or language_filter or blocked_only:
        rows = []
        for row in payload["units"]:
            hay = f"{row['key']} {row.get('file') or ''}"
            if include and include not in hay:
                continue
            if exclude and exclude in hay:
                continue
            if ready_only and row["readiness"] != "ready":
                continue
            if status_filter and row["status"] != status_filter:
                continue
            if language_filter and row.get("language") != language_filter:
                continue
            if blocked_only and row["readiness"] != "blocked":
                continue
            rows.append(row)
        payload = dict(payload)
        payload["units"] = rows
        payload["filtered"] = len(rows)
    limit = getattr(args, "limit", None)
    if limit is not None:
        payload = dict(payload)
        payload["units"] = payload["units"][:max(0, limit)]
    order = getattr(args, "sort", None)
    if order:
        rows = list(payload["units"])
        if order == "key":
            rows.sort(key=lambda row: row["key"])
        elif order in ("status", "readiness", "backend"):
            rows.sort(key=lambda row: (str(row.get(order) or ""), row["key"]))
        else:
            rows.sort(key=lambda row: (-row[order], row["key"]))
        payload = dict(payload)
        payload["units"] = rows
        payload["sort"] = order
    if getattr(args, "summary_only", False):
        payload = dict(payload)
        payload.pop("units", None)
    out = getattr(args, "out", None)
    if out:
        out_path = write_json_out(out, payload)
        if not getattr(args, "json", False):
            print(f"wrote analyze: {out_path}")
            return 0
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    summary = payload["summary"]
    print(f"analyze {payload['project']}: {summary['total']} units, {summary['ported']} ported, {summary['stubs']} stubs, {summary['stale']} stale, {summary['unrecorded']} unrecorded, {summary['skipped']} skipped")
    for row in payload.get("units") or []:
        note = f" ({row['reason']})" if row.get("reason") else ""
        print(f"{row['status']:10} {row['readiness']:7} {row['key']}  {row['file']}:{row['line']}  {row['cases']} cases, {row['errors']} errors{note}")
    return 0


def ci_workflow_text():
    return (
        "name: Blood Anything\n"
        "on:\n"
        "  push:\n"
        "    branches: [main]\n"
        "  pull_request:\n"
        "jobs:\n"
        "  gate:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - uses: actions/checkout@v4\n"
        "      - uses: actions/setup-python@v5\n"
        "        with:\n"
        "          python-version: \"3.14\"\n"
        "      - uses: actions/setup-node@v4\n"
        "        with:\n"
        "          node-version: \"22\"\n"
        "      - name: Install Blood\n"
        "        run: |\n"
        "          curl -fsSL https://blood-lang.org/install.sh | sh\n"
        "          echo \"$HOME/.blood/bin\" >> \"$GITHUB_PATH\"\n"
        "      - name: Install blood-anything\n"
        f"        run: pip install \"git+https://github.com/lw-xiong/blood-anything@v{__version__}\"\n"
        "      - name: Gate\n"
        "        run: blood-anything gate .\n"
    )


def cmd_ci(args):
    project = Path(args.project).resolve()
    text = ci_workflow_text()
    target = project / ".github/workflows/blood-anything.yml"
    if getattr(args, "check", False):
        if not target.exists():
            print(f"ci check failed: {target} missing")
            return 1
        if target.read_text() != text:
            print(f"ci check failed: {target} differs from current template")
            return 1
        print(f"ci check: {target} is current")
        return 0
    if not getattr(args, "write", False):
        sys.stdout.write(text)
        return 0
    if target.exists() and not getattr(args, "force", False):
        print(f"kept existing {target} (pass --force to overwrite)")
        return 0
    write_text(target, text)
    print(f"wrote {target}")
    return 0


def report_payload(project):
    state_path = project / STATE_DIR / STATE_FILE
    if not state_path.exists():
        raise SystemExit("report failed: missing .blood-anything/state.json; run transfuse first")
    state = load_state(project)
    analyze = analyze_payload(project)
    coverage = coverage_payload(project)
    return {
        "project": str(project),
        "tool_version": __version__,
        "mode": state.get("mode"),
        "schema": state.get("schema"),
        "summary": analyze["summary"],
        "coverage": {
            "percent": coverage["percent"],
            "discovered": coverage["discovered"],
            "recorded": coverage["recorded"],
            "recorded_in_scan": coverage["recorded_in_scan"],
        },
        "last_gate": state.get("last_gate"),
        "gate_history": list(state.get("gate_history") or []),
        "confidence": confidence_payload(project)["level"],
        "rules": load_rules(project),
        "skipped": coverage["skipped"],
        "units": analyze["units"],
    }


def filter_report_by_language(payload, language):
    rows = [row for row in payload.get("units", []) if row.get("language") == language]
    summary = dict(payload["summary"])
    summary["total"] = len(rows)
    summary["ported"] = sum(1 for row in rows if row.get("status") == "ported")
    summary["stubs"] = sum(1 for row in rows if row.get("status") in ("stub", "missing"))
    summary["stale"] = sum(1 for row in rows if row.get("status") == "stale")
    summary["unrecorded"] = sum(1 for row in rows if row.get("status") == "unrecorded")
    summary["skipped"] = sum(1 for row in rows if row.get("status") == "skipped")
    summary["by_language"] = {language: len(rows)} if rows else {}
    filtered = dict(payload)
    filtered["units"] = rows
    filtered["summary"] = summary
    return filtered


def filter_report_by_status(payload, status):
    rows = [row for row in payload.get("units", []) if row.get("status") == status]
    summary = dict(payload["summary"])
    summary["total"] = len(rows)
    summary["ported"] = sum(1 for row in rows if row.get("status") == "ported")
    summary["stubs"] = sum(1 for row in rows if row.get("status") in ("stub", "missing"))
    summary["stale"] = sum(1 for row in rows if row.get("status") == "stale")
    summary["unrecorded"] = sum(1 for row in rows if row.get("status") == "unrecorded")
    summary["skipped"] = sum(1 for row in rows if row.get("status") == "skipped")
    by_language = {}
    for row in rows:
        language = row.get("language") or "unknown"
        by_language[language] = by_language.get(language, 0) + 1
    summary["by_language"] = dict(sorted(by_language.items()))
    filtered = dict(payload)
    filtered["units"] = rows
    filtered["summary"] = summary
    return filtered


def report_markdown(payload):
    summary = payload["summary"]
    coverage = payload["coverage"]
    heading = payload.get("title") or f"Blood Anything report: {payload['project']}"
    lines = [
        f"# {heading}",
        "",
        f"- Tool: blood-anything {payload['tool_version']} (schema {payload['schema']})",
        f"- Mode: {payload['mode'] or 'unknown'}",
        f"- Units: {summary['total']} total, {summary['ported']} ported, {summary['stubs']} stubs, {summary['stale']} stale, {summary['unrecorded']} unrecorded, {summary['skipped']} skipped",
        f"- Coverage: {coverage['percent']}% ({coverage['recorded_in_scan']}/{coverage['discovered']} discovered units recorded; {coverage['recorded']} total recorded)",
        f"- Confidence: {payload.get('confidence')}",
    ]
    by_language = summary.get("by_language") or {}
    if by_language:
        lines.append("- Languages: " + ", ".join(f"{name}: {count}" for name, count in sorted(by_language.items())))
    gate = payload.get("last_gate")
    if gate:
        lines.append(f"- Last gate: {gate.get('tests') or 'passed'} (seed {gate.get('seed')}, held-out {gate.get('held_out')})")
    else:
        lines.append("- Last gate: not run")
    lines += ["", "| Status | Readiness | Unit | Location | Cases | Errors | Reason |", "| --- | --- | --- | --- | ---: | ---: | --- |"]
    for row in payload.get("units") or []:
        location = f"{row['file']}:{row['line']}" if row.get("file") else ""
        lines.append(f"| {row['status']} | {row['readiness']} | `{row['key']}` | {location} | {row['cases']} | {row['errors']} | {row.get('reason') or ''} |")
    lines.append("")
    return "\n".join(lines)


def cmd_report(args):
    project = Path(args.project).resolve()
    payload = report_payload(project)
    language = getattr(args, "language", None)
    if language:
        payload = filter_report_by_language(payload, language)
    status = getattr(args, "status", None)
    if status:
        payload = filter_report_by_status(payload, status)
    if getattr(args, "no_history", False):
        payload = dict(payload)
        payload.pop("gate_history", None)
    if getattr(args, "title", None):
        payload = dict(payload)
        payload["title"] = args.title
    if getattr(args, "no_units", False):
        payload = dict(payload)
        payload.pop("units", None)
    if getattr(args, "json", False):
        text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    else:
        text = report_markdown(payload)
    out = getattr(args, "out", None)
    if out:
        target = Path(out).resolve()
        write_text(target, text)
        print(f"wrote {target}")
        return 0
    sys.stdout.write(text)
    return 0


def projects_payload(folder):
    folder = Path(folder).resolve()
    rows = []
    for child in sorted(folder.iterdir()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        units = scan_units(child)
        state_path = child / STATE_DIR / STATE_FILE
        state = None
        if state_path.exists():
            try:
                state = load_state(child)
            except SystemExit:
                state = None
        if not units and state is None:
            continue
        languages = sorted({unit.get("language", "unknown") for unit in units})
        rows.append({
            "name": child.name,
            "path": str(child),
            "units": len(units),
            "languages": languages,
            "recorded": len((state or {}).get("units", {})),
            "skipped": len((state or {}).get("skipped") or {}),
            "mode": (state or {}).get("mode"),
            "last_gate": (state or {}).get("last_gate"),
            "confidence": confidence_payload(child)["level"] if state else None,
        })
    return {"folder": str(folder), "tool_version": __version__, "projects": rows}


def cmd_projects(args):
    payload = projects_payload(args.folder)
    text = getattr(args, "filter", None)
    if text:
        payload = dict(payload)
        payload["projects"] = [row for row in payload["projects"] if text in row["name"] or text in row["path"]]
    order = getattr(args, "sort", None)
    if order:
        rows = list(payload["projects"])
        if order == "name":
            rows.sort(key=lambda row: row["name"])
        elif order == "units":
            rows.sort(key=lambda row: (-row["units"], row["name"]))
        elif order == "recorded":
            rows.sort(key=lambda row: (-row["recorded"], row["name"]))
        else:
            rank = {"unverified": 0, "partial": 1, "gated": 2}
            rows.sort(key=lambda row: (-rank.get(row.get("confidence"), -1), row["name"]))
        payload = dict(payload)
        payload["projects"] = rows
    limit = getattr(args, "limit", None)
    if limit is not None:
        payload = dict(payload)
        payload["projects"] = payload["projects"][:max(0, limit)]
    language = getattr(args, "language", None)
    if language:
        payload = dict(payload)
        payload["projects"] = [row for row in payload["projects"] if language in row["languages"]]
    minimum_units = getattr(args, "min_units", None)
    if minimum_units is not None:
        payload = dict(payload)
        payload["projects"] = [row for row in payload["projects"] if row["units"] >= minimum_units]
    if getattr(args, "summary", False):
        rows = payload["projects"]
        totals = {
            "projects": len(rows),
            "units": sum(row["units"] for row in rows),
            "recorded": sum(row["recorded"] for row in rows),
            "skipped": sum(row["skipped"] for row in rows),
        }
        summary_payload = {"folder": payload["folder"], "tool_version": __version__, "summary": totals}
        if getattr(args, "json", False):
            print(json.dumps(summary_payload, indent=2, sort_keys=True))
        else:
            print(f"projects: {totals['projects']} projects, {totals['units']} units, {totals['recorded']} recorded, {totals['skipped']} skipped")
        return 0
    out = getattr(args, "out", None)
    if out:
        out_path = write_json_out(out, payload)
        if not getattr(args, "json", False):
            print(f"wrote projects: {out_path}")
            return 0
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    if not payload["projects"]:
        print(f"projects: no projects found under {payload['folder']}")
        return 0
    for row in payload["projects"]:
        langs = ",".join(row["languages"]) or "unknown"
        print(f"{row['name']:24} {row['units']:4} units  {row['recorded']:4} recorded  {row['skipped']:3} skipped  {langs}  {row['path']}")
    return 0


def cmd_worth_it(args):
    project = Path(args.project).resolve()
    matched, total = profile_workload(project, args.workload, args.timeout)
    if not matched:
        raise SystemExit("worth-it: no project function matched the workload")
    rows = []
    for item in matched[: max(1, getattr(args, "limit", 5))]:
        remaining = total - item["tottime"]
        ceiling = round(total / remaining, 2) if remaining > 0 else None
        unit = item["unit"]
        rows.append({
            "key": unit["key"],
            "file": unit["file"],
            "line": unit.get("line"),
            "time_ms": round(item["tottime"] * 1000, 3),
            "share_percent": round(item["tottime"] / total * 100, 1) if total else 0.0,
            "ceiling_speedup": ceiling,
        })
    hot = rows[0]
    target = getattr(args, "target", 1.5)
    state_path = project / STATE_DIR / STATE_FILE
    estimate_cases = 0
    estimate_lines = 0
    if state_path.exists():
        try:
            st = load_state(project)
            estimate_cases = sum(len(info.get("records", [])) + len(info.get("errors", [])) for info in st.get("units", {}).values())
            source_file = project / (st.get("units", {}).get(hot["key"], {}).get("file") or "")
            if source_file.is_file():
                estimate_lines = len(source_file.read_text().splitlines())
        except Exception:
            pass
    estimated_tokens = 600 + estimate_cases * 60 + min(estimate_lines, 400) * 8
    payload = {
        "project": str(project),
        "tool_version": __version__,
        "workload": args.workload,
        "target": target,
        "hot_unit": hot["key"],
        "hot_time_ms": hot["time_ms"],
        "hot_share_percent": hot["share_percent"],
        "project_time_ms": round(sum(item["tottime"] for item in matched) * 1000, 3),
        "workload_time_ms": round(total * 1000, 3),
        "ceiling_speedup": hot["ceiling_speedup"],
        "meets_target": bool(hot["ceiling_speedup"] is not None and hot["ceiling_speedup"] >= target),
        "candidates": rows,
        "estimates": {
            "recorded_cases": estimate_cases,
            "source_lines": estimate_lines,
            "port_tokens_estimate": estimated_tokens,
            "port_minutes_estimate": round(estimated_tokens / 12000, 1),
            "basis": "rough planning estimate from recorded cases and source size; not a measured benchmark",
        },
    }
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    ceiling = "unbounded" if payload["ceiling_speedup"] is None else f"{payload['ceiling_speedup']}x"
    print(f"hot unit: {payload['hot_unit']} ({payload['hot_time_ms']} ms, {payload['hot_share_percent']}% of project time)")
    print(f"ceiling speedup if {payload['hot_unit']} becomes free: {ceiling}; target {target}x: {'met' if payload['meets_target'] else 'not met'}")
    for row in rows:
        row_ceiling = "unbounded" if row["ceiling_speedup"] is None else f"{row['ceiling_speedup']}x"
        print(f"  {row['time_ms']:9.3f} ms  {row['share_percent']:5.1f}%  {row_ceiling:>10}  {row['key']}")
    return 0


def languages_payload():
    return {
        "tool_version": __version__,
        "builtin": [
            {"name": "python", "extensions": [".py"], "recording": "built-in worker", "draft": True},
            {"name": "javascript", "extensions": [".js", ".mjs"], "recording": "node", "draft": True},
            {"name": "typescript", "extensions": [".ts", ".mts"], "recording": "node native type stripping (22.18+)", "draft": True},
            {"name": "go", "extensions": [".go"], "recording": "built-in go test harness", "draft": True},
            {"name": "c", "extensions": [".c"], "recording": "built-in C harness", "draft": True},
            {"name": "rust", "extensions": [".rs"], "recording": "built-in rustc harness", "draft": True},
            {"name": "ruby", "extensions": [".rb"], "recording": "built-in ruby harness", "draft": True},
            {"name": "cpp", "extensions": [".cpp", ".cc", ".cxx"], "recording": "built-in C++ harness", "draft": True},
            {"name": "java", "extensions": [".java"], "recording": "built-in javac harness", "draft": True},
            {"name": "bash", "extensions": [".sh", ".bash"], "recording": "built-in bash harness", "draft": False},
            {"name": "lua", "extensions": [".lua"], "recording": "built-in lua harness", "draft": True},
            {"name": "perl", "extensions": [".pl", ".pm"], "recording": "built-in perl harness", "draft": True},
            {"name": "awk", "extensions": [".awk"], "recording": "built-in awk harness", "draft": False},
            {"name": "php", "extensions": [".php"], "recording": "curated discovery + toolchain", "draft": True},
            {"name": "csharp", "extensions": [".cs"], "recording": "curated discovery + toolchain", "draft": True},
            {"name": "kotlin", "extensions": [".kt"], "recording": "curated discovery + toolchain", "draft": True},
            {"name": "swift", "extensions": [".swift"], "recording": "curated discovery + toolchain", "draft": True},
            {"name": "powershell", "extensions": [".ps1"], "recording": "curated discovery + toolchain", "draft": False},
        ],
        "adapter": {
            "protocol": "docs/adapters.md",
            "recording": "JSON adapter executable in .blood-anything/adapter",
            "draft_languages": [],
            "note": "any language can record through the adapter protocol",
        },
    }


def language_toolchains():
    node = shutil.which("node")
    typescript_available = False
    if node:
        try:
            version = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=10).stdout.strip().lstrip("v").split(".")
            typescript_available = (int(version[0]), int(version[1])) >= (22, 18)
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            typescript_available = False
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    cpp = shutil.which("g++") or shutil.which("clang++")
    javac = shutil.which("javac")
    java = shutil.which("java")
    lua = shutil.which("lua") or shutil.which("lua5.4") or shutil.which("lua5.3")
    return {
        "python": (sys.executable, True),
        "javascript": (node, bool(node)),
        "typescript": (node, typescript_available),
        "go": (shutil.which("go"), bool(shutil.which("go"))),
        "c": (cc, bool(cc)),
        "cpp": (cpp, bool(cpp)),
        "rust": (shutil.which("rustc"), bool(shutil.which("rustc"))),
        "ruby": (shutil.which("ruby"), bool(shutil.which("ruby"))),
        "java": (javac, bool(javac and java)),
        "bash": (shutil.which("bash"), bool(shutil.which("bash"))),
        "lua": (lua, bool(lua)),
        "perl": (shutil.which("perl"), bool(shutil.which("perl"))),
        "awk": (shutil.which("awk") or shutil.which("gawk") or shutil.which("mawk"), bool(shutil.which("awk") or shutil.which("gawk") or shutil.which("mawk"))),
        "php": (shutil.which("php"), bool(shutil.which("php"))),
        "csharp": (shutil.which("dotnet"), bool(shutil.which("dotnet"))),
        "kotlin": (shutil.which("kotlinc"), bool(shutil.which("kotlinc"))),
        "swift": (shutil.which("swiftc"), bool(shutil.which("swiftc"))),
        "powershell": (shutil.which("pwsh") or shutil.which("powershell"), bool(shutil.which("pwsh") or shutil.which("powershell"))),
    }


def cmd_languages(args):
    payload = languages_payload()
    if getattr(args, "check", False):
        tools = language_toolchains()
        payload = dict(payload)
        enriched = []
        for row in payload["builtin"]:
            row = dict(row)
            path, available = tools.get(row["name"], (None, False))
            row["toolchain"] = path
            row["available"] = bool(available)
            enriched.append(row)
        payload["builtin"] = enriched
        payload["toolchain_summary"] = {
            "available": sorted(row["name"] for row in enriched if row["available"]),
            "missing": sorted(row["name"] for row in enriched if not row["available"]),
        }
    language = getattr(args, "language", None)
    if language:
        payload = dict(payload)
        payload["builtin"] = [row for row in payload["builtin"] if row["name"] == language]
        if not payload["builtin"] and language != "adapter":
            raise SystemExit(f"languages failed: unknown language {language}")
    ext = getattr(args, "ext", None)
    if ext:
        ext = ext if ext.startswith(".") else "." + ext
        payload = dict(payload)
        payload["builtin"] = [row for row in payload["builtin"] if ext in row["extensions"]]
    if "toolchain_summary" in payload and (language or ext):
        payload = dict(payload)
        payload["toolchain_summary"] = {
            "available": sorted(row["name"] for row in payload["builtin"] if row["available"]),
            "missing": sorted(row["name"] for row in payload["builtin"] if not row["available"]),
        }
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    for row in payload["builtin"]:
        suffix = ""
        if getattr(args, "check", False):
            suffix = f"  [{'available: ' + str(row.get('toolchain')) if row.get('available') else 'not found'}]"
        print(f"{row['name']:12} {', '.join(row['extensions']):12} {row['recording']}{suffix}")
    print(f"adapter      {payload['adapter']['protocol']} (draft: {', '.join(payload['adapter']['draft_languages'])}; any language via adapter)")
    if getattr(args, "check", False):
        summary = payload.get("toolchain_summary") or {"available": [], "missing": []}
        missing = f", missing: {', '.join(summary['missing'])}" if summary["missing"] else ""
        print(f"toolchains: {len(summary['available'])}/{len(payload['builtin'])} available{missing}")
    return 0


def history_payload(project, limit=10):
    state_path = project / STATE_DIR / STATE_FILE
    if not state_path.exists():
        raise SystemExit("history failed: missing .blood-anything/state.json; run transfuse first")
    state = load_state(project)
    history = list(state.get("gate_history") or [])
    if not history and state.get("last_gate"):
        history = [state["last_gate"]]
    return {
        "project": str(project),
        "tool_version": __version__,
        "history": history[-limit:] if limit > 0 else history,
    }


def cmd_history(args):
    project = Path(args.project).resolve()
    payload = history_payload(project, getattr(args, "limit", 10))
    if getattr(args, "reverse", False):
        payload = dict(payload)
        payload["history"] = list(reversed(payload["history"]))
    if getattr(args, "latest", False):
        payload = dict(payload)
        payload["history"] = payload["history"][-1:] if payload["history"] else []
    if getattr(args, "count", False):
        count = len(payload["history"])
        if getattr(args, "json", False):
            print(json.dumps({"project": str(project), "tool_version": __version__, "count": count}, indent=2, sort_keys=True))
        else:
            print(count)
        return 0
    out = getattr(args, "out", None)
    if out:
        out_path = Path(out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        if not getattr(args, "json", False):
            print(f"wrote history: {out_path}")
            return 0
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    if not payload["history"]:
        print("history: no passing gates recorded yet")
        return 0
    for entry in payload["history"]:
        print(f"seed={entry.get('seed')} held_out={entry.get('held_out')} tool={entry.get('tool_version')} tests={entry.get('tests')}")
    return 0


def drift_payload(project, timeout=60):
    state_path = project / STATE_DIR / STATE_FILE
    if not state_path.exists():
        raise SystemExit("drift failed: missing .blood-anything/state.json; run transfuse first")
    state = load_state(project)
    extra = {}
    for key, info in state["units"].items():
        cases = [record["args"] for record in info.get("records", [])]
        cases += [error["args"] for error in info.get("errors", [])]
        if cases:
            extra[key] = cases
    if not extra:
        return {"project": str(project), "tool_version": __version__, "changed": False, "stale": [], "summary": {"units": 0, "changed": 0, "checked_cases": 0}, "units": []}
    infos = collect_heldout(project, state, extra, timeout)
    rows = []
    for key in sorted(extra):
        info = state["units"][key]
        current = infos.get(key)
        differences = []
        if current is None:
            differences.append({"args": None, "recorded": "recorded", "current": "recording failed"})
        else:
            recorded_map = {}
            for record in info.get("records", []):
                label = json.dumps(record["args"], sort_keys=True)
                recorded_map[label] = {"result": record.get("result"), "result_type": record.get("result_type")}
            for error in info.get("errors", []):
                label = json.dumps(error["args"], sort_keys=True)
                recorded_map[label] = {"error": error.get("error")}
            current_map = {}
            for record in current.get("records", []):
                label = json.dumps(record["args"], sort_keys=True)
                current_map[label] = {"result": record.get("result"), "result_type": record.get("result_type")}
            for error in current.get("errors", []):
                label = json.dumps(error["args"], sort_keys=True)
                current_map[label] = {"error": error.get("error")}
            for label in sorted(set(recorded_map) | set(current_map)):
                if recorded_map.get(label) != current_map.get(label):
                    differences.append({"args": json.loads(label), "recorded": recorded_map.get(label), "current": current_map.get(label)})
        rows.append({"key": key, "changed": bool(differences), "checked": len(extra[key]), "differences": differences[:20]})
    changed_count = sum(1 for row in rows if row["changed"])
    return {
        "project": str(project),
        "tool_version": __version__,
        "changed": changed_count > 0,
        "stale": stale_units(project, state) if state.get("schema") == SCHEMA else [],
        "summary": {"units": len(rows), "changed": changed_count, "checked_cases": sum(row["checked"] for row in rows)},
        "units": rows,
    }


def cmd_drift(args):
    project = Path(args.project).resolve()
    payload = drift_payload(project, getattr(args, "timeout", 60))
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 1 if payload["changed"] else 0
    summary = payload["summary"]
    if not payload["changed"]:
        print(f"drift: no behavior changes across {summary['units']} units, {summary['checked_cases']} cases")
        return 0
    print(f"drift: {summary['changed']}/{summary['units']} units changed across {summary['checked_cases']} cases")
    for row in payload["units"]:
        if not row["changed"]:
            continue
        print(f"  {row['key']}: {len(row['differences'])} differences")
        for diff in row["differences"][:5]:
            print(f"    args={diff['args']} recorded={diff['recorded']} current={diff['current']}")
    return 1


def cases_payload(project, unit=None):
    state_path = project / STATE_DIR / STATE_FILE
    if not state_path.exists():
        raise SystemExit("cases failed: missing .blood-anything/state.json; run transfuse first")
    state = load_state(project)
    keys = sorted(state["units"])
    if unit is not None:
        if unit not in state["units"]:
            raise SystemExit(f"cases failed: unknown unit {unit}")
        keys = [unit]
    units = {}
    total_records = 0
    total_errors = 0
    for key in keys:
        info = state["units"][key]
        records = [{"args": record.get("args"), "result": record.get("result"), "result_type": record.get("result_type")} for record in info.get("records", [])]
        errors = [{"args": error.get("args"), "error": error.get("error")} for error in info.get("errors", [])]
        total_records += len(records)
        total_errors += len(errors)
        units[key] = {
            "blood_fn": info.get("blood_fn"),
            "counts": {"records": len(records), "errors": len(errors)},
            "result_types": sorted({record.get("result_type") for record in records if record.get("result_type")}),
            "records": records,
            "errors": errors,
        }
    return {
        "project": str(project),
        "tool_version": __version__,
        "summary": {"units": len(units), "records": total_records, "errors": total_errors},
        "units": units,
    }


def cmd_cases(args):
    project = Path(args.project).resolve()
    payload = cases_payload(project, getattr(args, "unit", None))
    limit = getattr(args, "limit", None)
    if limit is not None:
        for info in payload["units"].values():
            info["records"] = info["records"][:max(0, limit)]
            info["errors"] = info["errors"][:max(0, limit)]
    search = getattr(args, "search", None)
    if search:
        needle = search.lower()
        units = {}
        for key, info in payload["units"].items():
            hay = key + " " + json.dumps({"records": info["records"], "errors": info["errors"]}, sort_keys=True)
            if needle in hay.lower():
                units[key] = info
        payload = dict(payload)
        payload["units"] = units
        payload["summary"] = {
            "units": len(units),
            "records": sum(info["counts"]["records"] for info in units.values()),
            "errors": sum(info["counts"]["errors"] for info in units.values()),
        }
    if getattr(args, "errors", False):
        units = {key: info for key, info in payload["units"].items() if info["counts"]["errors"] > 0}
        payload = dict(payload)
        payload["units"] = units
        payload["summary"] = {
            "units": len(units),
            "records": sum(info["counts"]["records"] for info in units.values()),
            "errors": sum(info["counts"]["errors"] for info in units.values()),
        }
    result_type = getattr(args, "result_type", None)
    if result_type:
        filtered = {}
        for key, info in payload["units"].items():
            records = [record for record in info["records"] if record.get("result_type") == result_type]
            if records:
                copy_info = dict(info)
                copy_info["records"] = records
                copy_info["counts"] = {"records": len(records), "errors": info["counts"]["errors"]}
                filtered[key] = copy_info
        payload = dict(payload)
        payload["units"] = filtered
        payload["summary"] = {
            "units": len(filtered),
            "records": sum(info["counts"]["records"] for info in filtered.values()),
            "errors": sum(info["counts"]["errors"] for info in filtered.values()),
        }
    order = getattr(args, "sort", None)
    if order:
        units = payload["units"]
        if order == "key":
            items = sorted(units.items())
        else:
            items = sorted(units.items(), key=lambda pair: (-pair[1]["counts"][order], pair[0]))
        payload = dict(payload)
        payload["units"] = dict(items)
        payload["sort"] = order
    out = getattr(args, "out", None)
    if out:
        out_path = write_json_out(out, payload)
        if not getattr(args, "json", False):
            print(f"wrote cases: {out_path}")
    if getattr(args, "summary_only", False):
        payload = dict(payload)
        payload.pop("units", None)
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    summary = payload["summary"]
    print(f"cases: {summary['units']} units, {summary['records']} records, {summary['errors']} errors")
    for key, info in (payload.get("units") or {}).items():
        counts = info["counts"]
        types = ",".join(info["result_types"]) or "-"
        print(f"{key}: {counts['records']} records, {counts['errors']} errors, types {types}")
        if getattr(args, "show", False):
            for record in info["records"]:
                print(f"  args={record['args']} -> {record['result']!r} ({record['result_type']})")
            for error in info["errors"]:
                print(f"  args={error['args']} -> raises {error['error']}")
    return 0


def contract_payload(project):
    state_path = project / STATE_DIR / STATE_FILE
    if not state_path.exists():
        raise SystemExit("contract failed: missing .blood-anything/state.json; run transfuse first")
    state = load_state(project)
    files = {}
    for rel in (f"{STATE_DIR}/{STATE_FILE}", "blood/port.blood", "blood/port_tests.blood"):
        path = project / rel
        if path.is_file():
            files[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    for info in state.get("units", {}).values():
        rel = info.get("file")
        if rel and rel not in files:
            path = project / rel
            if path.is_file():
                files[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    meta = state.get("adapter")
    if meta and meta.get("path") and meta["path"] not in files:
        path = project / meta["path"]
        if path.is_file():
            files[meta["path"]] = hashlib.sha256(path.read_bytes()).hexdigest()
    canonical = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    digest = hashlib.sha256(canonical).hexdigest()
    return {"project": str(project), "tool_version": __version__, "digest": digest, "files": files}


def cmd_contract(args):
    project = Path(args.project).resolve()
    payload = contract_payload(project)
    if getattr(args, "out", None):
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        if not getattr(args, "json", False):
            print(f"wrote contract: {out_path}")
    check = getattr(args, "check", None)
    if check:
        try:
            expected = json.loads(Path(check).read_text()).get("digest")
        except (OSError, json.JSONDecodeError) as error:
            raise SystemExit(f"contract failed: cannot read manifest {check}: {error}")
        payload["check"] = {"expected": expected, "matches": expected == payload["digest"]}
    diff_file = getattr(args, "diff", None)
    diff_changed = False
    if diff_file:
        try:
            manifest = json.loads(Path(diff_file).read_text())
        except (OSError, json.JSONDecodeError) as error:
            raise SystemExit(f"contract failed: cannot read manifest {diff_file}: {error}")
        expected_files = manifest.get("files", {}) if isinstance(manifest, dict) else {}
        if not isinstance(expected_files, dict):
            raise SystemExit("contract failed: manifest files must be an object")
        changed = sorted(path for path in set(expected_files) | set(payload["files"]) if expected_files.get(path) != payload["files"].get(path))
        payload["diff"] = {"changed": changed}
        diff_changed = bool(changed)
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        ok = (not check or payload["check"]["matches"]) and not diff_changed
        return 0 if ok else 1
    print(f"contract: {payload['digest']}")
    for rel, digest in payload["files"].items():
        print(f"  {digest}  {rel}")
    if check:
        match = payload["check"]["matches"]
        print(f"check: {'matches' if match else 'mismatch'} {check}")
        return 0 if match and not diff_changed else 1
    if diff_file:
        for path in payload["diff"]["changed"]:
            print(f"changed: {path}")
        if not payload["diff"]["changed"]:
            print(f"diff: no changed files against {diff_file}")
        return 0 if not diff_changed else 1
    return 0


EXPLAIN_TOPICS = {
    "stale_recordings": ("Stale recordings", "A recorded source file or adapter changed after recording. Run `blood-anything transfuse <project> --refresh` to re-record existing units while keeping the Blood port, then gate again."),
    "unported_units": ("Unported units", "blood/port.blood still has a stub or is missing a recorded function. Run `blood-anything draft <project>` for supported functions or fill the stub by hand, then run gate."),
    "tests_failed": ("Failing tests", "The Blood port differs from recorded or held-out cases. Run `blood-anything gate <project> --json` and inspect `tests.failures` and `diagnostics`; categories split syntax, types, ownership, stdlib and other errors."),
    "ownership": ("Ownership errors", "Blood rejects borrowed views that escape a scope. Clone string elements when pushing/indexing lists, clone map keys/values on insert, and avoid returning views borrowed from locals."),
    "types": ("Type mapping", "Python int maps to i64, float to f64, str to str, bool to bool; lists map to Vec<T>, dicts to Map<str, T>, and scalar tuples to Blood tuples. Mixed int/float expressions promote to float."),
    "exceptions": ("Exceptions", "Recorded exception kinds replay as Blood tests; explicit Python `raise Kind(...)` drafts into `fail PortError.Failed { kind: \"...\" }` and functions with recorded exceptions get `fails { PortError }`."),
    "held_out": ("Held-out inputs", "Every gate run adds fresh seeded inputs from the live original (default 8) to catch memorized ports. Use `--held-out 0` to replay only stored cases, or `fuzz --cases N --seed S` for a larger sweep."),
    "drift": ("Behavior drift", "`blood-anything drift <project>` re-asks the original for every stored input and reports result or exception changes since recording; exit code 1 means the original changed."),
    "coverage": ("Coverage", "`blood-anything coverage <project> --json` lists discovered units as recorded, skipped (with reason), or not_recorded, and `--fail-under N` turns low coverage into exit code 1."),
    "draft": ("Drafting", "`draft` translates a subset of Python, JavaScript, TypeScript, Go, C, C++, Rust, Ruby, Java, Lua and Perl into Blood stubs; every drafted function still must pass gate. Use `--dry-run --json` to preview and `--only module:func` for one unit."),
    "report": ("Reports", "`blood-anything report <project>` prints a Markdown migration report with summary counts, coverage, confidence, last gate and a unit status table; `--json` returns the payload and `--out PATH` writes it for CI artifacts."),
    "ci": ("CI workflow", "`blood-anything ci <project> --write` writes `.github/workflows/blood-anything.yml` that installs Blood and the matching blood-anything tag, then runs `gate .`; existing files are kept unless `--force` is passed."),
    "confidence": ("Confidence levels", "`confidence` reports `unverified` before any passing gate, `partial` when stubs, stale or unrecorded units remain, and `gated` when all discovered units are ported and a passing gate exists. It is evidence, not a proof of equivalence."),
    "rules": ("Project rules", "`rules <project> --add \"<rule>\"` stores corrected behavior notes in `.blood-anything/rules.json`; rules appear in reports and are listed by `rules <project>`."),
    "contract": ("Contract digest", "`contract <project>` hashes state, port, tests, recorded sources and adapter into a canonical manifest digest plus per-file SHA-256 values so two machines can confirm they share the same migration boundary."),
    "snippet": ("Pasted snippets", "`snippet --language <lang> [--gate] [--json]` reads a function from stdin, records it in a temporary project and prints the drafted Blood; `translate - --language <lang>` is the same entry point and MCP exposes `snippet`."),
    "convert": ("One-shot conversion", "`convert <project>` runs transfuse, draft and gate in sequence; add `--json` for combined output and MCP exposes the same as the `convert` tool."),
    "agent_status": ("Compact agent status", "`status <project> --agent` prints one-line JSON with summary counts, paths, unported keys, skipped reasons and the suggested next command."),
    "languages": ("Supported languages", "Built-in discovery, recording, drafting and gated checks cover Python, JavaScript/TypeScript, Go, C, C++, Rust, Ruby, Java, Bash, Lua and Perl. `scan --summary` or `languages --check` lists what this machine can execute."),
    "go": ("Go backend", "Go support records native functions with `go test` and drafts common `strings`, `strconv`, `math`, `fmt.Sprintf` helpers plus range loops and map keys."),
    "rust": ("Rust backend", "Rust support records functions with `rustc` and drafts string/collection helpers including `Vec`, `String` constructors, iterators, `trim*`, case conversions and numeric predicates."),
}


def cmd_explain(args):
    topic = getattr(args, "topic", None)
    if not topic:
        topics = sorted(EXPLAIN_TOPICS)
        search = getattr(args, "search", None)
        if search:
            needle = search.lower()
            topics = [name for name in topics if needle in name.lower() or needle in EXPLAIN_TOPICS[name][0].lower() or needle in EXPLAIN_TOPICS[name][1].lower()]
        if getattr(args, "count", False):
            if getattr(args, "json", False):
                print(json.dumps({"tool_version": __version__, "count": len(topics)}, indent=2, sort_keys=True))
            else:
                print(len(topics))
            return 0
        if getattr(args, "json", False):
            payload = {"tool_version": __version__, "topics": topics}
            if search:
                payload["search"] = search
            print(json.dumps(payload, indent=2, sort_keys=True))
            return 0
        print("topics: " + (", ".join(topics) if topics else "none"))
        return 0
    if topic not in EXPLAIN_TOPICS:
        print(f"explain failed: unknown topic {topic}; topics: {', '.join(sorted(EXPLAIN_TOPICS))}")
        return 1
    title, text = EXPLAIN_TOPICS[topic]
    if getattr(args, "json", False):
        print(json.dumps({"tool_version": __version__, "topic": topic, "title": title, "text": text}, indent=2, sort_keys=True))
        return 0
    print(f"{title}\n\n{text}")
    return 0


def cmd_next(args):
    project = Path(args.project).resolve()
    analyze = analyze_payload(project)
    language = getattr(args, "language", None)
    status_filter = getattr(args, "status", None)
    if language or status_filter:
        analyze = dict(analyze)
        rows = analyze["units"]
        if language:
            rows = [row for row in rows if row.get("language") == language]
        if status_filter:
            rows = [row for row in rows if row.get("status") == status_filter]
        analyze["units"] = rows
    top = analyze["units"][0] if analyze["units"] else None
    payload = {
        "project": str(project),
        "tool_version": __version__,
        "next_step": analyze["next_step"],
        "summary": analyze["summary"],
        "top_unit": top,
    }
    if getattr(args, "all", False):
        payload["units"] = analyze["units"]
    elif getattr(args, "limit", None) is not None:
        payload["units"] = analyze["units"][:max(0, args.limit)]
    out = getattr(args, "out", None)
    if out:
        out_path = write_json_out(out, payload)
        if not getattr(args, "json", False):
            print(f"wrote next: {out_path}")
            return 0
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    if getattr(args, "quiet", False):
        print(payload["next_step"])
        return 0
    print(f"next: {payload['next_step']}")
    if top:
        note = f" ({top['reason']})" if top.get("reason") else ""
        print(f"top unit: {top['key']} [{top['status']}/{top['readiness']}]{note}")
    if getattr(args, "all", False) or getattr(args, "limit", None) is not None:
        for row in payload["units"]:
            note = f" ({row['reason']})" if row.get("reason") else ""
            print(f"  {row['key']} [{row['status']}/{row['readiness']}]{note}")
    return 0


def map_payload(project):
    analyze = analyze_payload(project)
    state_path = project / STATE_DIR / STATE_FILE
    state = load_state(project) if state_path.exists() else None
    recorded = (state or {}).get("units", {})
    rows = []
    for row in analyze["units"]:
        info = recorded.get(row["key"], {})
        rows.append({
            "key": row["key"],
            "status": row["status"],
            "readiness": row["readiness"],
            "blood_fn": info.get("blood_fn"),
            "file": row.get("file"),
            "line": row.get("line"),
            "backend": info.get("backend", "python"),
            "cases": row.get("cases", 0),
            "errors": row.get("errors", 0),
            "reason": row.get("reason"),
        })
    return {"project": str(project), "tool_version": __version__, "summary": analyze["summary"], "units": rows}


def cmd_map(args):
    project = Path(args.project).resolve()
    payload = map_payload(project)
    status = getattr(args, "status", None)
    if status:
        payload["units"] = [row for row in payload["units"] if row["status"] == status]
    language = getattr(args, "language", None)
    if language:
        payload["units"] = [row for row in payload["units"] if row.get("backend") == language]
    if getattr(args, "ready", False):
        payload["units"] = [row for row in payload["units"] if row["readiness"] == "ready"]
    if getattr(args, "errors", False):
        payload["units"] = [row for row in payload["units"] if row["errors"] > 0]
    minimum_cases = getattr(args, "cases_min", None)
    if minimum_cases is not None:
        payload["units"] = [row for row in payload["units"] if row["cases"] >= minimum_cases]
    order = getattr(args, "sort", None)
    if order:
        rows = list(payload["units"])
        if order == "key":
            rows.sort(key=lambda row: row["key"])
        elif order in ("status", "readiness", "backend"):
            rows.sort(key=lambda row: (str(row.get(order) or ""), row["key"]))
        else:
            rows.sort(key=lambda row: (-row[order], row["key"]))
        payload["units"] = rows
    if getattr(args, "open", False):
        payload["units"] = [row for row in payload["units"] if row["status"] != "ported"]
    search = getattr(args, "search", None)
    if search:
        payload["units"] = [row for row in payload["units"] if search in row["key"] or search in str(row.get("file") or "")]
    limit = getattr(args, "limit", None)
    if limit is not None:
        payload["units"] = payload["units"][:max(0, limit)]
    if getattr(args, "summary", False):
        counts = {}
        for row in payload["units"]:
            counts[row["status"]] = counts.get(row["status"], 0) + 1
        payload = dict(payload)
        payload["shown"] = len(payload["units"])
        payload["counts"] = counts
        if getattr(args, "json", False):
            print(json.dumps(payload, indent=2, sort_keys=True))
        else:
            print(f"map: {payload['shown']} units")
            for status, count in sorted(counts.items()):
                print(f"{status:12} {count}")
        return 0
    out = getattr(args, "out", None)
    if out:
        out_path = write_json_out(out, payload)
        if not getattr(args, "json", False):
            print(f"wrote map: {out_path}")
            return 0
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    for row in payload["units"]:
        fn = row["blood_fn"] or "-"
        print(f"{row['status']:10} {row['key']:28} {fn:24} {row['cases']:4} cases  {row['errors']:3} errors")
    return 0


def cmd_diff(args):
    import contextlib
    import io
    project = Path(args.project).resolve()
    state_path = project / STATE_DIR / STATE_FILE
    if not state_path.exists():
        raise SystemExit("diff failed: missing .blood-anything/state.json; run transfuse first")
    original_state = state_path.read_text()
    state = load_state(project)
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = run_gate(project, state, timeout=getattr(args, "timeout", 120), held_out=0, seed=0, as_json=True)
    try:
        report = json.loads(buffer.getvalue())
    except json.JSONDecodeError:
        report = {"passed": False, "reason": "invalid_gate_output"}
    if state_path.exists():
        state_path.write_text(original_state)
    tests = report.get("tests") or {}
    payload = {
        "project": str(project),
        "tool_version": __version__,
        "passed": code == 0 and bool(report.get("passed")),
        "reason": report.get("reason"),
        "stale": report.get("stale", []),
        "unported": report.get("unported", []),
        "failures": tests.get("failures", []),
        "diagnostics": report.get("diagnostics", []),
        "categories": report.get("categories", {}),
        "tests": tests,
    }
    unit = getattr(args, "unit", None)
    if unit:
        payload["failures"] = [item for item in payload["failures"] if unit in str(item)]
        payload["diagnostics"] = [item for item in payload["diagnostics"] if unit in str(item)]
        payload["unit"] = unit
        payload["passed"] = not payload["failures"] and not payload["diagnostics"]
    category = getattr(args, "category", None)
    if category:
        payload["diagnostics"] = [item for item in payload["diagnostics"] if str(item.get("category", "")).lower() == category.lower()]
        payload["category"] = category
    known_file = getattr(args, "known_failures", None)
    if known_file:
        try:
            known = json.loads(Path(known_file).read_text())
        except (OSError, json.JSONDecodeError) as error:
            raise SystemExit(f"diff failed: cannot read known failures {known_file}: {error}")
        if not isinstance(known, list):
            raise SystemExit("diff failed: known failures file must be a JSON list")
        before = len(payload["failures"])
        payload["failures"] = [item for item in payload["failures"] if item not in set(known)]
        payload["known_matches"] = before - len(payload["failures"])
        if not payload["failures"] and not payload["diagnostics"]:
            payload["passed"] = True
    prune_file = getattr(args, "prune_known_failures", None)
    if prune_file:
        try:
            existing = json.loads(Path(prune_file).read_text())
        except (OSError, json.JSONDecodeError) as error:
            raise SystemExit(f"diff failed: cannot read known failures {prune_file}: {error}")
        if not isinstance(existing, list):
            raise SystemExit("diff failed: known failures file must be a JSON list")
        current = set(payload["failures"])
        pruned = [item for item in existing if item in current]
        Path(prune_file).write_text(json.dumps(pruned, indent=2) + "\n")
        payload["pruned_known"] = len(existing) - len(pruned)
    write_known = getattr(args, "write_known_failures", None)
    if write_known:
        known_path = Path(write_known)
        known_path.parent.mkdir(parents=True, exist_ok=True)
        known_path.write_text(json.dumps(payload["failures"], indent=2) + "\n")
    payload["summary"] = {"failures": len(payload["failures"]), "diagnostics": len(payload["diagnostics"])}
    out = getattr(args, "failures_out", None)
    if out:
        out_path = Path(out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps({"failures": payload["failures"], "diagnostics": payload["diagnostics"]}, indent=2, sort_keys=True) + "\n")
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0 if payload["passed"] else 1
    if getattr(args, "summary", False):
        print(f"diff: {'passed' if payload['passed'] else 'failed'}: {payload['summary']['failures']} failures, {payload['summary']['diagnostics']} diagnostics")
        return 0 if payload["passed"] else 1
    if payload["passed"]:
        print("diff: no differences across recorded cases")
        return 0
    if payload["reason"]:
        print(f"diff failed: {payload['reason']}")
    for failure in payload["failures"]:
        print(failure)
    for item in payload["diagnostics"]:
        print(f"{item.get('category')}: {item.get('file')}:{item.get('line')}:{item.get('column')} {item.get('message')}")
    return 1


def rules_path(project):
    return project / STATE_DIR / "rules.json"


def load_rules(project):
    path = rules_path(project)
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError:
        raise SystemExit(f"rules failed: invalid JSON in {path}")
    if not isinstance(data, list) or not all(isinstance(item, str) for item in data):
        raise SystemExit(f"rules failed: {path} must contain a JSON list of strings")
    return data


def cmd_rules(args):
    project = Path(args.project).resolve()
    rules = load_rules(project)
    added = None
    if getattr(args, "add", None):
        added = args.add.strip()
        if not added:
            raise SystemExit("rules failed: --add text is empty")
        if added not in rules:
            rules.append(added)
            write_text(rules_path(project), json.dumps(rules, indent=2) + "\n")
    removed = None
    if getattr(args, "remove", None):
        removed = args.remove.strip()
        if not removed:
            raise SystemExit("rules failed: --remove text is empty")
        if removed in rules:
            rules.remove(removed)
            write_text(rules_path(project), json.dumps(rules, indent=2) + "\n")
    cleared = None
    if getattr(args, "clear", False):
        cleared = len(rules)
        rules = []
        write_text(rules_path(project), json.dumps(rules, indent=2) + "\n")
    imported = None
    if getattr(args, "import_path", None):
        source = Path(args.import_path)
        try:
            incoming = json.loads(source.read_text())
        except (OSError, json.JSONDecodeError) as error:
            raise SystemExit(f"rules failed: cannot read {source}: {error}")
        if not isinstance(incoming, list) or not all(isinstance(item, str) for item in incoming):
            raise SystemExit(f"rules failed: {source} must contain a JSON list of strings")
        imported = 0
        for item in incoming:
            text = item.strip()
            if text and text not in rules:
                rules.append(text)
                imported += 1
        write_text(rules_path(project), json.dumps(rules, indent=2) + "\n")
    if getattr(args, "count", False):
        if getattr(args, "json", False):
            print(json.dumps({"project": str(project), "tool_version": __version__, "count": len(rules)}, indent=2, sort_keys=True))
        else:
            print(len(rules))
        return 0
    has = getattr(args, "has", None)
    found = None
    if has is not None:
        found = has.strip() in rules
    payload = {"project": str(project), "tool_version": __version__, "rules": rules}
    if found is not None:
        payload["has"] = has.strip()
        payload["found"] = found
    if imported is not None:
        payload["imported"] = imported
    if getattr(args, "export", None):
        out_path = Path(args.export)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(rules, indent=2) + "\n")
        payload["exported"] = str(out_path)
    if added is not None:
        payload["added"] = added
    if cleared is not None:
        payload["cleared"] = cleared
    if removed is not None:
        payload["removed"] = removed
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 1 if found is False else 0
    if found is not None:
        print(f"rule {'found' if found else 'missing'}: {has.strip()}")
    if added is not None:
        print(f"added rule: {added}")
    if removed is not None:
        print(f"removed rule: {removed}")
    if cleared is not None:
        print(f"cleared {cleared} rules")
    if not rules:
        print("rules: none recorded")
        return 0
    for index, rule in enumerate(rules, 1):
        print(f"{index}. {rule}")
    return 1 if found is False else 0


def confidence_payload(project):
    state_path = project / STATE_DIR / STATE_FILE
    if not state_path.exists():
        raise SystemExit("confidence failed: missing .blood-anything/state.json; run transfuse first")
    state = load_state(project)
    analyze = analyze_payload(project)
    coverage = coverage_payload(project)
    history = list(state.get("gate_history") or [])
    if not history and state.get("last_gate"):
        history = [state["last_gate"]]
    records = sum(len(info.get("records", [])) for info in state.get("units", {}).values())
    errors = sum(len(info.get("errors", [])) for info in state.get("units", {}).values())
    summary = analyze["summary"]
    if not history:
        level = "unverified"
    elif summary["stubs"] or summary["stale"] or summary["unrecorded"]:
        level = "partial"
    else:
        level = "gated"
    return {
        "project": str(project),
        "tool_version": __version__,
        "level": level,
        "evidence": {
            "units": summary["total"],
            "ported": summary["ported"],
            "stubs": summary["stubs"],
            "stale": summary["stale"],
            "unrecorded": summary["unrecorded"],
            "skipped": summary["skipped"],
            "records": records,
            "errors": errors,
            "coverage_percent": coverage["percent"],
            "passing_gates": len(history),
            "last_gate": history[-1] if history else None,
        },
    }


def cmd_confidence(args):
    project = Path(args.project).resolve()
    payload = confidence_payload(project)
    if getattr(args, "units", False):
        payload = dict(payload)
        payload["units"] = map_payload(project)["units"]
    minimum = getattr(args, "min", None)
    below = False
    if minimum:
        rank = {"unverified": 0, "partial": 1, "gated": 2}
        below = rank[payload["level"]] < rank[minimum]
        payload["required_level"] = minimum
        payload["meets_minimum"] = not below
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 1 if below else 0
    ev = payload["evidence"]
    print(f"confidence: {payload['level']}")
    print(f"  units: {ev['units']} total, {ev['ported']} ported, {ev['stubs']} stubs, {ev['stale']} stale, {ev['unrecorded']} unrecorded, {ev['skipped']} skipped")
    print(f"  evidence: {ev['records']} records, {ev['errors']} errors, coverage {ev['coverage_percent']}%, {ev['passing_gates']} passing gates")
    if getattr(args, "units", False):
        for row in payload["units"]:
            print(f"  {row['status']:10} {row['readiness']:7} {row['key']} ({row['cases']} cases, {row['errors']} errors)")
    if below:
        print(f"confidence failed: {payload['level']} is below required {minimum}")
    return 1 if below else 0


def cmd_scan(args):
    project = Path(args.project).resolve()
    units = scan_units(project)
    include = getattr(args, "include", None)
    exclude = getattr(args, "exclude", None)
    if include or exclude:
        units = [unit for unit in units if (not include or include in f"{unit['key']} {unit.get('file') or ''}") and not (exclude and exclude in f"{unit['key']} {unit.get('file') or ''}")]
    language = getattr(args, "language", None)
    if language:
        units = [unit for unit in units if unit.get("language") == language]
    sort_by = getattr(args, "sort", None)
    if sort_by in ("key", "file", "language"):
        units = sorted(units, key=lambda unit: (str(unit.get(sort_by) or ""), unit.get("key") or ""))
    if getattr(args, "async_only", False):
        units = [unit for unit in units if unit.get("async")]
    limit = getattr(args, "limit", None)
    if limit is not None:
        units = units[:max(0, limit)]
    adapter = adapter_command(project, getattr(args, "adapter", None))
    if getattr(args, "files", False):
        file_counts = {}
        for unit in units:
            path = unit.get("file") or "unknown"
            file_counts[path] = file_counts.get(path, 0) + 1
        if getattr(args, "json", False):
            print(json.dumps({"project": str(project), "tool_version": __version__, "files": file_counts}, indent=2, sort_keys=True))
        else:
            for path, count in sorted(file_counts.items()):
                print(f"{count:4} {path}")
            if not file_counts:
                print("files: none")
        return 0
    by_language = {}
    for unit in units:
        language = unit.get("language", "unknown")
        by_language[language] = by_language.get(language, 0) + 1
    summary = {"total": len(units), "async": sum(1 for unit in units if unit.get("async")), "by_language": by_language}
    payload = {"project": str(project), "tool_version": __version__, "summary": summary, "units": units, "adapter": bool(adapter)}
    out = getattr(args, "out", None)
    if out:
        out_path = write_json_out(out, payload)
        if not getattr(args, "json", False):
            print(f"wrote scan: {out_path}")
            return 0
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2))
        return 0
    if getattr(args, "summary", False):
        counts = {}
        for unit in units:
            language = unit.get("language", "unknown")
            counts[language] = counts.get(language, 0) + 1
        for language, count in sorted(counts.items()):
            print(f"{language:10} {count} units")
        print(f"{len(units)} static candidates; nothing was executed")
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


def generic_type_supported(btype):
    if btype in ("i64", "f64", "str", "bool"):
        return True
    if isinstance(btype, str) and btype.startswith("list<") and btype.endswith(">"):
        return btype[5:-1] in ("i64", "f64", "str", "bool")
    if isinstance(btype, str) and btype.startswith("map<str, ") and btype.endswith(">"):
        return btype[9:-1] in ("i64", "f64", "str", "bool")
    parts = tuple_parts(btype)
    if parts is not None:
        return len(parts) >= 2 and all(part in ("i64", "f64", "str", "bool") for part in parts)
    return False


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
        if any(not generic_type_supported(btype) for btype in unit["arg_types"]):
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
            normalized = []
            for arg, expected in zip(args, unit["arg_types"]):
                if isinstance(expected, str) and tuple_parts(expected) is not None and isinstance(arg, list):
                    arg = tuple(arg)
                normalized.append(arg)
            args = tuple(normalized)
            if not all(safe_value(arg) for arg in args):
                continue
            ok = True
            for arg, expected in zip(args, unit["arg_types"]):
                actual = type_name(arg)
                if actual == expected:
                    continue
                if isinstance(expected, str) and expected.startswith("list<") and actual == "list<unknown>":
                    continue
                if isinstance(expected, str) and expected.startswith("map<") and actual == "map<unknown>":
                    continue
                if expected == "f64" and actual == "i64":
                    continue
                ok = False
                break
            if not ok:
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
            expected = unit.get("return_type")
            if isinstance(expected, str) and tuple_parts(expected) is not None and isinstance(value, list) and len(value) == len(tuple_parts(expected)):
                value = tuple(value)
            rtype = type_name(value)
            if rtype is None or not safe_value(value):
                skipped += 1
                continue
            if expected and rtype != expected:
                if expected == "f64" and rtype == "i64":
                    value = float(value)
                    rtype = "f64"
                elif expected.startswith("list<") and rtype == "list<unknown>":
                    rtype = expected
                elif expected.startswith("map<str, ") and rtype == "map<unknown>":
                    rtype = expected
                else:
                    skipped += 1
                    continue
            records.append({"args": request["args"], "result": value, "result_type": rtype})
        if not records:
            reasons[unit["key"]] = "no scalar results"
            continue
        return_types = {record["result_type"] for record in records}
        if return_types <= {"i64", "f64"} and "f64" in return_types:
            for record in records:
                if record["result_type"] == "i64":
                    record["result"] = float(record["result"])
                    record["result_type"] = "f64"
            return_types = {"f64"}
        if unit.get("return_type"):
            ret = unit["return_type"]
        elif len(return_types) == 1:
            ret = return_types.pop()
        else:
            reasons[unit["key"]] = "mixed return types"
            continue
        info = dict(unit)
        info["return_type"] = ret
        info["records"] = records
        info["errors"] = errors
        info["skipped"] = skipped
        infos[unit["key"]] = info
    return infos, reasons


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


def load_module(project, unit):
    path = project / unit["file"]
    name = f"_ba_{hashlib.md5(str(path).encode()).hexdigest()}"
    sys.path.insert(0, str(project))
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    source = path.read_bytes()
    exec(compile(source, str(path), "exec"), module.__dict__)
    return module


def normalize_structured(value):
    import dataclasses as _dataclasses
    import enum as _enum
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (bytes, bytearray)):
        return list(value)
    if isinstance(value, _enum.Enum):
        return normalize_structured(value.value)
    if isinstance(value, (set, frozenset)):
        items = [normalize_structured(item) for item in value]
        try:
            return sorted(items)
        except TypeError:
            return sorted(items, key=lambda item: (type(item).__name__, repr(item)))
    if isinstance(value, dict):
        return {normalize_structured(key): normalize_structured(item) for key, item in value.items()}
    if _dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {field.name: normalize_structured(getattr(value, field.name)) for field in _dataclasses.fields(value)}
    if isinstance(value, tuple):
        if hasattr(value, "_fields"):
            return {field: normalize_structured(getattr(value, field)) for field in value._fields}
        return tuple(normalize_structured(item) for item in value)
    if isinstance(value, list):
        return [normalize_structured(item) for item in value]
    return value


def type_name(value):
    if value is None:
        return "option<unknown>"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "i64" if -(2 ** 63) <= value < 2 ** 63 else None
    if isinstance(value, float):
        return "f64" if math.isfinite(value) else None
    if isinstance(value, str):
        return "str"
    if isinstance(value, list):
        if not value:
            return "list<unknown>"
        inner = type_name(value[0])
        if inner is None or inner in ("list<unknown>", "map<unknown>", "option<unknown>"):
            return None
        if any(type_name(item) != inner for item in value[1:]):
            return None
        return f"list<{inner}>"
    if isinstance(value, dict):
        if not value:
            return "map<unknown>"
        key_type = None
        inner = None
        for key, item in value.items():
            ktype = type_name(key)
            if ktype not in ("str", "i64", "bool"):
                return None
            itype = type_name(item)
            if itype is None or itype in ("list<unknown>", "map<unknown>", "option<unknown>"):
                return None
            if key_type is None:
                key_type = ktype
            elif ktype != key_type:
                return None
            if inner is None:
                inner = itype
            elif itype != inner:
                return None
        return f"map<{key_type}, {inner}>"
    if isinstance(value, tuple):
        if len(value) < 2:
            return None
        parts = []
        for item in value:
            itype = type_name(item)
            if itype not in ("i64", "f64", "str", "bool"):
                return None
            parts.append(itype)
        return "tuple<" + ", ".join(parts) + ">"
    return None


def snapshot_instance(instance):
    try:
        data = vars(instance)
    except TypeError:
        return None
    snapshot = {}
    for key, value in data.items():
        if isinstance(key, str) and type_name(value) is not None and safe_value(value):
            snapshot[key] = value
    return snapshot or None


def snapshot_project_files(project):
    import os
    root = Path(project)
    snapshot = {}
    skip_dirs = {".blood-anything", "blood", "__pycache__", ".git", ".venv", "node_modules"}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(name for name in dirnames if name not in skip_dirs)
        for filename in sorted(filenames):
            path = Path(dirpath) / filename
            try:
                stat = path.stat()
            except OSError:
                continue
            snapshot[path.relative_to(root).as_posix()] = (stat.st_size, stat.st_mtime_ns)
            if len(snapshot) >= 2000:
                return snapshot
    return snapshot


def diff_file_effects(before, after):
    effects = []
    for path in sorted(set(before) | set(after)):
        if path not in before:
            effects.append({"path": path, "action": "created"})
        elif path not in after:
            effects.append({"path": path, "action": "deleted"})
        elif before[path] != after[path]:
            effects.append({"path": path, "action": "modified"})
    return effects


def tuple_parts(btype):
    if isinstance(btype, str) and btype.startswith("tuple<") and btype.endswith(">"):
        inner = btype[6:-1]
        return inner.split(", ") if inner else []
    return None


def split_types(inner):
    parts = []
    depth = 0
    start = 0
    for index, ch in enumerate(inner):
        if ch in "<([":
            depth += 1
        elif ch in ">)]":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(inner[start:index].strip())
            start = index + 1
    parts.append(inner[start:].strip())
    return parts


def map_parts(btype):
    if not (isinstance(btype, str) and btype.startswith("map<") and btype.endswith(">")):
        return None
    inner = btype[4:-1]
    parts = split_types(inner)
    if len(parts) == 2:
        return parts[0], parts[1]
    return "str", inner


def map_inner(btype):
    parts = map_parts(btype)
    return parts[1] if parts else None


def option_inner(btype):
    if isinstance(btype, str) and btype.startswith("option<") and btype.endswith(">"):
        return btype[7:-1]
    return None


def coerce_map_key(raw, key_type):
    if key_type == "i64":
        return int(raw)
    if key_type == "bool":
        if isinstance(raw, bool):
            return raw
        return str(raw).lower() in ("true", "1")
    return str(raw)


def blood_type(btype):
    if btype == "builder":
        return "std.bytes.Bytes"
    if btype.startswith("list<") and btype.endswith(">"):
        return f"Vec<{blood_type(btype[5:-1])}>"
    if btype.startswith("option<") and btype.endswith(">"):
        return f"Option<{blood_type(option_inner(btype))}>"
    if btype.startswith("map<"):
        key_type, value_type = map_parts(btype)
        return f"Map<{blood_type(key_type)}, {blood_type(value_type)}>"
    parts = tuple_parts(btype)
    if parts is not None:
        return "(" + ", ".join(blood_type(part) for part in parts) + ")"
    return btype


def safe_str(value):
    return isinstance(value, str)


def safe_value(value):
    if value is None:
        return True
    if isinstance(value, str):
        return safe_str(value)
    if isinstance(value, list):
        return all(safe_value(item) for item in value)
    if isinstance(value, dict):
        return all(type_name(key) in ("str", "i64", "bool") and safe_value(item) for key, item in value.items())
    if isinstance(value, tuple):
        return all(safe_value(item) for item in value)
    return type_name(value) is not None


def safe_args(args):
    return isinstance(args, list) and all(safe_value(arg) for arg in args)


def type_from_annotation(annotation):
    origin = typing.get_origin(annotation)
    if origin in (typing.Union, types.UnionType):
        args = typing.get_args(annotation)
        if len(args) == 2 and type(None) in args:
            inner = type_from_annotation(args[0] if args[1] is type(None) else args[1])
            return f"option<{inner}>" if inner else None
        return None
    if annotation is bool:
        return "bool"
    if annotation is int:
        return "i64"
    if annotation is float:
        return "f64"
    if annotation is str:
        return "str"
    if typing.get_origin(annotation) in (list, typing.List):
        args = typing.get_args(annotation)
        if len(args) == 1:
            inner = type_from_annotation(args[0])
            if inner:
                return f"list<{inner}>"
    if typing.get_origin(annotation) in (dict, typing.Dict):
        args = typing.get_args(annotation)
        if len(args) == 2:
            key_type = type_from_annotation(args[0])
            inner = type_from_annotation(args[1])
            if key_type in ("str", "i64", "bool") and inner:
                return f"map<{key_type}, {inner}>"
    if typing.get_origin(annotation) is tuple:
        args = typing.get_args(annotation)
        if len(args) >= 2:
            parts = [type_from_annotation(arg) for arg in args]
            if all(part in ("i64", "f64", "str", "bool") for part in parts):
                return "tuple<" + ", ".join(parts) + ">"
    if hasattr(annotation, "__supertype__"):
        return type_from_annotation(annotation.__supertype__)
    if annotation is bytes:
        return "list<i64>"
    origin = typing.get_origin(annotation)
    origin_name = getattr(origin, "__name__", "")
    if origin_name in ("Iterator", "Iterable", "Generator", "AsyncIterator", "AsyncGenerator"):
        args = typing.get_args(annotation)
        if args:
            inner = type_from_annotation(args[0])
            for candidate in args:
                maybe = type_from_annotation(candidate)
                if maybe in ("i64", "f64", "str", "bool"):
                    inner = maybe
                    break
            if inner in ("i64", "f64", "str", "bool"):
                return f"list<{inner}>"
    if typing.get_origin(annotation) in (set, frozenset, typing.Set, typing.FrozenSet):
        args = typing.get_args(annotation)
        if len(args) == 1:
            inner = type_from_annotation(args[0])
            if inner in ("i64", "f64", "str", "bool"):
                return f"list<{inner}>"
    if isinstance(annotation, type):
        import dataclasses as _dataclasses
        import enum as _enum
        if issubclass(annotation, _enum.Enum):
            values = [member.value for member in annotation]
            if values:
                normalized = [normalize_structured(item) for item in values]
                inner = type_name(normalized[0])
                if inner in ("i64", "str", "bool", "f64") and all(type_name(item) == inner for item in normalized):
                    return inner
        fields = {}
        if _dataclasses.is_dataclass(annotation):
            fields = {field.name: field.type for field in _dataclasses.fields(annotation)}
        elif hasattr(annotation, "_fields") and hasattr(annotation, "__annotations__"):
            fields = dict(annotation.__annotations__)
        elif getattr(annotation, "__annotations__", None):
            fields = dict(annotation.__annotations__)
        if fields:
            field_types = [type_from_annotation(item) for item in fields.values()]
            if all(item in ("i64", "f64", "str", "bool") for item in field_types) and len(set(field_types)) == 1:
                return f"map<str, {field_types[0]}>"
    return None


def samples_for(btype):
    if btype.startswith("option<") and btype.endswith(">"):
        inner = option_inner(btype)
        values = [None]
        if inner != "unknown":
            values.extend(samples_for(inner)[:3])
        return values
    if btype.startswith("list<") and btype.endswith(">"):
        inner = btype[5:-1]
        if inner == "unknown":
            return [[]]
        base = samples_for(inner)
        nonempty = next((item for item in base if item is not None and item != [] and item != {}), base[0] if base else None)
        allowed = [item for item in base if item is not None and item != [] and item != {}]
        values = [[]]
        if nonempty is not None:
            values.append([nonempty])
        if len(allowed) > 1:
            values.append([allowed[1], allowed[0]])
        if len(allowed) > 2:
            values.append([allowed[2], allowed[1], allowed[0]])
        return values
    if btype.startswith("map<") and btype.endswith(">"):
        key_type, inner = map_parts(btype)
        if inner == "unknown":
            return [{}]
        base = [item for item in samples_for(inner) if item is not None and item != [] and item != {}]
        sample_keys = {"str": ["a", "b", "c"], "i64": [0, 1, -1], "bool": [False, True]}.get(key_type, [0, 1, -1])
        values = [{}]
        if base:
            values.append({sample_keys[0]: base[0]})
        if len(base) > 1 and len(sample_keys) > 1:
            values.append({sample_keys[1]: base[1], sample_keys[0]: base[0]})
        if len(base) > 2 and len(sample_keys) > 2:
            values.append({sample_keys[2]: base[2], sample_keys[0]: base[1], sample_keys[1]: base[0]})
        return values
    parts = tuple_parts(btype)
    if parts is not None:
        if not parts:
            return []
        option_lists = [samples_for(part)[:2] for part in parts]
        values = [tuple(combo) for combo in itertools.product(*option_lists)]
        return values[:8]
    return {
        "i64": [0, 1, -1, 2, 10, 100],
        "f64": [0.0, 1.5, -2.5, 10.25],
        "str": ["", "a", "hello", "a@b", "  padded  ", "Hello World", "Café"],
        "bool": [True, False],
    }[btype]


def blood_literal(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, list):
        return "[" + ", ".join(blood_literal(item) for item in value) + "]"
    if isinstance(value, tuple):
        return "(" + ", ".join(blood_literal(item) for item in value) + ")"
    parts = []
    for ch in value:
        if ch == "\\":
            parts.append("\\\\")
        elif ch == '"':
            parts.append('\\"')
        elif ch == "\n":
            parts.append("\\n")
        elif ch == "\r":
            parts.append("\\r")
        elif ch == "\t":
            parts.append("\\t")
        elif ch == "$":
            parts.append("$$")
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            parts.append(f"\\x{ord(ch):02x}")
        else:
            parts.append(ch)
    return '"' + "".join(parts) + '"'


def blood_literal_typed(value, btype):
    if isinstance(btype, str):
        if btype.startswith("option<") and btype.endswith(">"):
            inner = option_inner(btype)
            if value is None:
                return f"Option<{blood_type(inner)}>.None"
            return f"Option<{blood_type(inner)}>.Some({blood_literal_typed(value, inner)})"
        if btype.startswith("list<") and btype.endswith(">"):
            inner = btype[5:-1]
            return "[" + ", ".join(blood_literal_typed(item, inner) for item in value) + "]"
        if tuple_parts(btype) is not None and isinstance(value, (list, tuple)):
            parts = tuple_parts(btype)
            return "(" + ", ".join(blood_literal_typed(item, part) for item, part in zip(value, parts)) + ")"
    if value is None:
        return "Option<i64>.None"
    return blood_literal(value)


def blood_default_literal(btype, value):
    if btype == "f64" and isinstance(value, int) and not isinstance(value, bool):
        return repr(float(value))
    if isinstance(btype, str) and btype.startswith(("option<", "list<", "tuple<")):
        return blood_literal_typed(value, btype)
    return blood_literal(value)


def scalar_args(args):
    return all(type_name(arg) is not None and safe_value(arg) for arg in args)


def record_unit(project, unit, extra, samples=True):
    try:
        module = load_module(project, unit)
    except BaseException as error:
        if isinstance(error, _RecorderTimeout):
            raise
        if isinstance(error, (KeyboardInterrupt, SystemExit)) and isinstance(error, KeyboardInterrupt):
            raise
        return None, f"import failed: {type(error).__name__}"
    params = []
    snapshots = []
    return_annotation = inspect.Parameter.empty

    def parse_params(sig, drop_first=False):
        entries = list(sig.parameters.values())
        if drop_first and entries and entries[0].name in ("self", "cls"):
            entries = entries[1:]
        return entries

    def split_values(param_list, values):
        positional = []
        keywords = {}
        for index, param in enumerate(param_list):
            if index < len(values):
                value = values[index]
            elif param.default is not inspect.Parameter.empty:
                value = param.default
            else:
                raise TypeError("missing argument")
            if param.kind is param.VAR_POSITIONAL:
                positional.extend(value)
            elif param.kind is param.VAR_KEYWORD:
                keywords.update(value)
            elif param.kind is param.KEYWORD_ONLY:
                keywords[param.name] = value
            else:
                positional.append(value)
        return positional, keywords

    owner = None
    method_name = None
    kind = None
    if unit.get("class"):
        owner = getattr(module, unit["class"], None)
        method_name = unit.get("method")
        method_attr = getattr(owner, method_name, None) if owner is not None and method_name else None
        if method_attr is None or not callable(method_attr):
            return None, "not callable"
        kind = unit.get("kind", "instance")
        if kind == "instance":
            try:
                ctor_params = list(inspect.signature(owner).parameters.values())
            except (TypeError, ValueError):
                ctor_params = []
            try:
                method_sig = inspect.signature(method_attr)
            except (TypeError, ValueError):
                return None, "no signature"
            method_params = parse_params(method_sig, drop_first=True)
            return_annotation = method_sig.return_annotation
            params = ctor_params + method_params

            def invoke(values):
                ctor_values = values[:len(ctor_params)]
                method_values = values[len(ctor_params):]
                ctor_pos, ctor_kw = split_values(ctor_params, ctor_values)
                method_pos, method_kw = split_values(method_params, method_values)
                instance = owner(*ctor_pos, **ctor_kw)
                before = snapshot_instance(instance)
                result = getattr(instance, method_name)(*method_pos, **method_kw)
                after = snapshot_instance(instance)
                snapshots.append((before, after))
                return result
        else:
            try:
                sig = inspect.signature(method_attr)
            except (TypeError, ValueError):
                return None, "no signature"
            params = parse_params(sig, drop_first=False)
            return_annotation = sig.return_annotation

            def invoke(values):
                positional, keywords = split_values(params, values)
                return method_attr(*positional, **keywords)
    else:
        fn = getattr(module, unit["func"], None)
        if fn is None or not callable(fn):
            return None, "not callable"
        try:
            sig = inspect.signature(fn)
        except (TypeError, ValueError):
            return None, "no signature"
        params = parse_params(sig, drop_first=False)
        return_annotation = sig.return_annotation

        def invoke(values):
            positional, keywords = split_values(params, values)
            return fn(*positional, **keywords)
    param_types = []
    for param in params:
        inner = type_from_annotation(param.annotation)
        if param.kind is param.VAR_POSITIONAL:
            param_types.append(f"list<{inner}>" if inner else None)
        elif param.kind is param.VAR_KEYWORD:
            param_types.append(f"map<str, {inner}>" if inner else None)
        else:
            param_types.append(inner)
    raw_extra = extra.get(unit["key"]) or extra.get(unit["func"]) or []
    extra_cases = []
    extra_fixtures = {}
    for case in raw_extra:
        if isinstance(case, list):
            extra_cases.append(list(case))
        elif isinstance(case, dict) and isinstance(case.get("args"), list):
            args_value = list(case["args"])
            extra_cases.append(args_value)
            files_value = case.get("files")
            if isinstance(files_value, dict) and files_value:
                extra_fixtures[json.dumps(args_value, sort_keys=True)] = files_value
    if not samples:
        if not extra_cases:
            return None, "no cases"
        first = extra_cases[0]
        if len(first) != len(params):
            return None, "unsupported values"
        fallback_types = unit.get("arg_types") or []
        inferred = []
        for index, arg in enumerate(first):
            t = type_name(arg)
            if index < len(fallback_types) and isinstance(fallback_types[index], str):
                fb = fallback_types[index]
                if t in ("list<unknown>", "map<unknown>", "option<unknown>") and fb.startswith(t.split("<")[0] + "<"):
                    t = fb
                elif tuple_parts(fb) is not None and isinstance(arg, list):
                    t = fb
            inferred.append(t)
        if any(t is None or t in ("list<unknown>", "map<unknown>", "option<unknown>") for t in inferred):
            return None, "mixed argument types"
        if not all(safe_value(tuple(arg) if tuple_parts(t) is not None and isinstance(arg, list) else arg) for arg, t in zip(first, inferred)):
            return None, "unsupported values"
        choices = [inferred]
        param_types = inferred
    elif any(t is None for t in param_types):
        fallback_types = ("i64", "str", "bool", "f64", "list<i64>", "list<str>", "list<bool>", "list<f64>", "map<str, i64>", "map<str, str>", "map<str, bool>", "map<str, f64>")
        if len(params) == 2:
            choices = [[first, second] for first in fallback_types for second in fallback_types]
        else:
            choices = [[t] * len(params) for t in fallback_types]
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
                defaults = []
                for index, param in enumerate(params):
                    default = param.default
                    if default is inspect.Parameter.empty or not safe_value(default):
                        continue
                    if index < len(choice):
                        btype = choice[index]
                        if type_name(default) == btype:
                            defaults.append((index, default))
                        elif btype.startswith("option<") and (default is None or type_name(default) == option_inner(btype)):
                            defaults.append((index, default))
                if defaults and combos:
                    extra_combos = []
                    for base in combos[:4]:
                        for index, default in defaults:
                            extra_combos.append(base[:index] + (default,) + base[index + 1:])
                    trailing_defaults = 0
                    default_indices = {index for index, _default in defaults}
                    for index in range(len(params) - 1, -1, -1):
                        if index in default_indices and params[index].kind not in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
                            trailing_defaults += 1
                        else:
                            break
                    if trailing_defaults:
                        for base in combos[:4]:
                            if len(base) == len(params):
                                for cut in range(1, trailing_defaults + 1):
                                    extra_combos.append(base[:len(params) - cut])
                    combos.extend(extra_combos)
            else:
                combos = [()]
        else:
            combos = []
        for case in extra_cases:
            combos.insert(0, tuple(case))
        def invoke_with_fixtures(values, fixtures):
            if not fixtures:
                return invoke(values)
            old_cwd = os.getcwd()
            with tempfile.TemporaryDirectory() as fixture_dir:
                for rel, content in fixtures.items():
                    target = Path(fixture_dir) / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if isinstance(content, dict) and "b64" in content:
                        target.write_bytes(base64.b64decode(content["b64"]))
                    elif isinstance(content, str):
                        target.write_text(content)
                    else:
                        target.write_text(str(content))
                os.chdir(fixture_dir)
                try:
                    return invoke(values)
                finally:
                    os.chdir(old_cwd)

        seen = set()
        records = []
        errors = []
        transitions = []
        file_effects = []
        skipped = 0
        for args in combos:
            if not isinstance(args, tuple):
                args = tuple(args)
            args = tuple(tuple(arg) if tuple_parts(t) is not None and isinstance(arg, list) else arg for arg, t in zip(args, choice))
            if len(args) > len(params):
                skipped += 1
                continue
            if len(args) < len(params):
                missing = params[len(args):]
                if any(entry.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD) or entry.default is inspect.Parameter.empty for entry in missing):
                    skipped += 1
                    continue
            if not scalar_args(args):
                skipped += 1
                continue
            key = json.dumps(args, sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            before_files = snapshot_project_files(project)
            try:
                raw_result = invoke_with_fixtures(args, extra_fixtures.get(key))
                if inspect.iscoroutine(raw_result):
                    import asyncio
                    raw_result = asyncio.run(raw_result)
                if inspect.isgenerator(raw_result) or inspect.isasyncgen(raw_result):
                    collected = []
                    for item in raw_result:
                        collected.append(item)
                        if len(collected) >= 1000:
                            break
                    raw_result = collected
                result = normalize_structured(raw_result)
                if snapshots:
                    before_state, after_state = snapshots.pop()
                    if before_state is not None and after_state is not None and before_state != after_state:
                        transitions.append({"args": list(args), "before": before_state, "after": after_state})
                effects = diff_file_effects(before_files, snapshot_project_files(project))
                if effects:
                    file_effects.append({"args": list(args), "effects": effects})
            except Exception as exc:
                effects = diff_file_effects(before_files, snapshot_project_files(project))
                if effects:
                    file_effects.append({"args": list(args), "effects": effects})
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
        if score >= 2:
            break
    if best is None:
        return None, "no JSON-serializable calls"
    _score, arg_types, records, errors, skipped = best
    if not records:
        return None, "no scalar results"
    param_defaults = {}
    for index, entry in enumerate(params):
        default = entry.default
        if default is inspect.Parameter.empty or not safe_value(default):
            continue
        btype = arg_types[index]
        if btype.startswith("option<"):
            inner = option_inner(btype)
            if default is None or type_name(default) == inner:
                param_defaults[entry.name] = default
            continue
        if btype not in ("i64", "f64", "str", "bool"):
            continue
        if type_name(default) == btype:
            value = default
        elif btype == "f64" and isinstance(default, int) and not isinstance(default, bool):
            value = float(default)
        else:
            continue
        param_defaults[entry.name] = value
    for index, _param in enumerate(params):
        for record in records + errors:
            if index >= len(record["args"]):
                continue
            actual = type_name(record["args"][index])
            if actual != arg_types[index]:
                if str(arg_types[index]).startswith("option<") and actual in ("option<unknown>", option_inner(str(arg_types[index]))):
                    continue
                if arg_types[index] == "f64" and actual == "i64":
                    record["args"][index] = float(record["args"][index])
                elif str(arg_types[index]).startswith("list<") and actual == "list<unknown>":
                    continue
                elif str(arg_types[index]).startswith("map<") and actual == "map<unknown>":
                    continue
                else:
                    return None, "mixed argument types"
    unknown_results = ("list<unknown>", "map<unknown>", "option<unknown>")
    annotated_return = type_from_annotation(return_annotation)
    explicit_types = {record["result_type"] for record in records if record["result_type"] not in unknown_results}
    if annotated_return and annotated_return.startswith("option<"):
        return_type = annotated_return
    else:
        if explicit_types <= {"i64", "f64"} and "f64" in explicit_types:
            for record in records:
                if record["result_type"] == "i64":
                    record["result"] = float(record["result"])
                    record["result_type"] = "f64"
            explicit_types = {"f64"}
        if len(explicit_types) > 1:
            return None, "mixed return types"
        if explicit_types:
            return_type = explicit_types.pop()
            if any(record["result_type"] in unknown_results for record in records) and not return_type.startswith(("list<", "map<")):
                return None, "mixed return types"
        elif annotated_return and (annotated_return.startswith(("list<", "map<")) or tuple_parts(annotated_return) is not None):
            return_type = annotated_return
        else:
            return None, "no typed results"
    for record in records:
        record["result_type"] = return_type
    return {
        "params": [param.name for param in params],
        "arg_types": arg_types,
        "return_type": return_type,
        "param_defaults": param_defaults,
        "state_transitions": transitions,
        "file_effects": file_effects,
        "records": records,
        "errors": errors,
        "skipped": skipped,
        "backend": "python",
        "class": unit.get("class"),
        "method": unit.get("method"),
        "kind": unit.get("kind"),
    }, None


def _apply_determinism(pin_clock=False, seed=None, env=None, clock=1704067200.0):
    import datetime as _datetime
    import random as _random
    import time as _time
    if pin_clock:
        _time.time = lambda: clock
        _time.time_ns = lambda: int(clock * 1_000_000_000)
        class _FixedDateTime(_datetime.datetime):
            @classmethod
            def now(cls, tz=None):
                base = cls.fromtimestamp(clock)
                return base if tz is None else base.astimezone(tz)
            @classmethod
            def utcnow(cls):
                return cls.fromtimestamp(clock, _datetime.timezone.utc).replace(tzinfo=None)
            @classmethod
            def today(cls):
                return cls.fromtimestamp(clock)
        _datetime.datetime = _FixedDateTime
    if seed is not None:
        _random.seed(seed)
    for key, value in (env or {}).items():
        os.environ[str(key)] = str(value)


class _RecorderTimeout(BaseException):
    pass


def _descendant_pids(root):
    children = {}
    try:
        entries = os.listdir("/proc")
    except OSError:
        return []
    for entry in entries:
        if not entry.isdigit():
            continue
        try:
            stat = Path(f"/proc/{entry}/stat").read_text()
        except OSError:
            continue
        parts = stat.rsplit(")", 1)[-1].split()
        if len(parts) > 1:
            children.setdefault(int(parts[1]), []).append(int(entry))
    pids = []
    stack = list(children.get(root, []))
    while stack:
        pid = stack.pop()
        pids.append(pid)
        stack.extend(children.get(pid, []))
    return pids


def _recorder_timeout_handler(signum, frame):
    for pid in _descendant_pids(os.getpid()):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    raise _RecorderTimeout()


def python_worker_main(config_path):
    config = json.loads(Path(config_path).read_text())
    _apply_determinism(bool(config.get("pin_clock")), config.get("seed"), config.get("env"))
    project = Path(config["project"])
    unit_timeout = config.get("unit_timeout")
    timed = bool(unit_timeout) and hasattr(signal, "SIGALRM")
    if timed:
        signal.signal(signal.SIGALRM, _recorder_timeout_handler)
    out = {"infos": {}, "reasons": {}}
    for unit in config.get("units", []):
        try:
            if timed:
                signal.alarm(max(1, int(round(unit_timeout))))
            info, reason = record_unit(project, unit, config.get("extra") or {}, samples=config.get("samples", True))
        except _RecorderTimeout:
            info, reason = None, f"recorder timed out after {unit_timeout}s"
        except BaseException as error:
            info, reason = None, f"recorder error: {type(error).__name__}"
        finally:
            if timed:
                signal.alarm(0)
        if info is None:
            out["reasons"][unit["key"]] = reason or "unknown"
        else:
            out["infos"][unit["key"]] = info
    Path(config["result"]).write_text(json.dumps(out))


def record_python_units(project, units, extra, timeout=60, samples=True, pin_clock=False, seed=None, env=None):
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
            "pin_clock": bool(pin_clock),
            "seed": seed,
            "env": env or {},
            "unit_timeout": timeout,
            "result": str(result_path),
        }))
        file_dir = str(Path(__file__).resolve().parent)
        script = (
            "import sys; sys.path.insert(0, "
            + repr(file_dir)
            + "); import blood_anything as ba; ba.python_worker_main(sys.argv[1])"
        )
        completed = run_command([sys.executable, "-c", script, str(config_path)], project, timeout * (len(units) + 1))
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


def blood_zero(btype):
    if btype.startswith("list<") and btype.endswith(">"):
        return f"Vec.new<{blood_type(btype[5:-1])}>()"
    if btype.startswith("option<") and btype.endswith(">"):
        return f"Option<{blood_type(option_inner(btype))}>.None"
    if btype.startswith("map<") and btype.endswith(">"):
        key_type, value_type = map_parts(btype)
        return f"Map.new<{blood_type(key_type)}, {blood_type(value_type)}>()"
    parts = tuple_parts(btype)
    if parts is not None:
        return "(" + ", ".join(blood_zero(part) for part in parts) + ")"
    return {"i64": "0", "f64": "0.0", "str": '""', "bool": "false"}[btype]


def stub_for(info):
    defaults = info.get("param_defaults") or {}
    args = ", ".join(
        f"{name}: {blood_type(btype)}" + (f" = {blood_default_literal(btype, defaults[name])}" if name in defaults else "")
        for name, btype in zip(info["params"], info["arg_types"])
    )
    ret = info["return_type"]
    zero = blood_zero(ret)
    fails = " fails { PortError }" if info.get("errors") else ""
    return f"pub fn {info['blood_fn']}({args}) -> {blood_type(ret)}{fails} {{\n    // stub\n    {zero}\n}}"


def map_setup(args, arg_types, prefix):
    lines = []
    values = []
    for position, (arg, btype) in enumerate(zip(args, arg_types)):
        if isinstance(btype, str) and btype.startswith("map<") and btype.endswith(">"):
            key_type, value_type = map_parts(btype)
            variable = f"{prefix}_{position}"
            lines.append(f"    let {variable} = Map.new<{blood_type(key_type)}, {blood_type(value_type)}>()")
            for raw_key in sorted(arg.keys(), key=lambda key: str(key)):
                map_key = coerce_map_key(raw_key, key_type)
                lines.append(f"    {variable}.insert({blood_literal_typed(map_key, key_type)}, {blood_literal_typed(arg[raw_key], value_type)})")
            values.append(variable)
        elif isinstance(btype, str) and tuple_parts(btype) is not None and isinstance(arg, list):
            values.append(blood_literal_typed(arg, btype))
        elif isinstance(btype, str) and btype.startswith(("option<", "list<")):
            values.append(blood_literal_typed(arg, btype))
        else:
            values.append(blood_literal(arg))
    return lines, ", ".join(values)


def tests_for_entry(key, info):
    fn = info["blood_fn"]
    fails = bool(info.get("errors"))
    arg_types = info.get("arg_types") or []
    return_type = info.get("return_type", "")
    map_result = isinstance(return_type, str) and return_type.startswith("map<") and return_type.endswith(">")
    blocks = []
    for index, record in enumerate(info.get("records", []), start=1):
        title = blood_literal(f"{key} case {index}")
        setup, args = map_setup(record["args"], arg_types, f"a{index}")
        call = f"{fn}({args})?{'' if False else ''}"
        if fails:
            call = f"{fn}({args})?"
        else:
            call = f"{fn}({args})"
        if map_result:
            variable = f"got_{index}"
            key_type, value_type = map_parts(return_type)
            lines = [f"test {title} {{"] + setup
            lines.append(f"    let {variable} = {call}")
            lines.append(f"    assert {variable}.len() == {len(record['result'])}")
            for raw_key in sorted(record["result"].keys(), key=lambda key: str(key)):
                map_key = coerce_map_key(raw_key, key_type)
                lines.append(f"    assert {variable}.get({blood_literal_typed(map_key, key_type)})? == {blood_literal_typed(record['result'][raw_key], value_type)}")
            lines.append("}")
            blocks.append("\n".join(lines))
        else:
            expected = blood_literal_typed(record["result"], return_type)
            lines = [f"test {title} {{"] + setup + [f"    assert {call} == {expected}", "}"]
            blocks.append("\n".join(lines))
    for index, error in enumerate(info.get("errors", []), start=1):
        title = blood_literal(f"{key} error {index}")
        setup, args = map_setup(error["args"], arg_types, f"e{index}")
        kind = blood_literal(error["error"])
        lines = [f"test {title} {{"] + setup
        lines.extend([
            "    try {",
            f"        let _ = {fn}({args})?",
            "        assert false",
            "    } catch {",
            f"        PortError.Failed {{ kind }} => assert kind == {kind}",
            "    }",
            "}",
        ])
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def tests_text(state):
    parts = [f"namespace {NAMESPACE}"]
    for key in sorted(state["units"]):
        text = tests_for_entry(key, state["units"][key])
        if text:
            parts.append(text)
    return "\n\n".join(parts) + "\n"


def write_tests(project, state):
    write_text(project / "blood/port_tests.blood", tests_text(state))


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

Use `blood-anything audit .`, `canary . --strict`, `diff . --summary`, `contract . --check`, `rules .` and `verifier .` to inspect the migration before cutover.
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
        "param_defaults": info.get("param_defaults", {}),
        "state_transitions": info.get("state_transitions", []),
        "file_effects": info.get("file_effects", []),
        "records": info.get("records", []),
        "errors": info.get("errors", []),
        "cases": len(info.get("records", [])),
        "errors_count": len(info.get("errors", [])),
        "skipped": info.get("skipped", 0),
        "stub": stub,
        "source_sha256": file_sha(project, unit.get("file", "")),
        "backend": info.get("backend", "python"),
        "class": unit.get("class") or info.get("class"),
        "method": unit.get("method") or info.get("method"),
        "kind": unit.get("kind") or info.get("kind"),
    }
    write_tests(project, state)


def function_body_index(text, start):
    i = start
    while i < len(text):
        ch = text[i]
        if ch == '"':
            i += 1
            while i < len(text):
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == '"':
                    break
                i += 1
        elif ch == "/" and i + 1 < len(text) and text[i + 1] == "/":
            newline = text.find("\n", i)
            i = len(text) if newline < 0 else newline
            continue
        elif any(
            text.startswith(clause, i)
            and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_"))
            and (i + len(clause) >= len(text) or not (text[i + len(clause)].isalnum() or text[i + len(clause)] == "_"))
            for clause in ("ensures", "fails", "needs")
        ):
            keyword_end = i
            while keyword_end < len(text) and (text[keyword_end].isalnum() or text[keyword_end] == "_"):
                keyword_end += 1
            brace = text.find("{", keyword_end)
            if brace < 0:
                return -1
            depth = 0
            j = brace
            while j < len(text):
                if text[j] == "{":
                    depth += 1
                elif text[j] == "}":
                    depth -= 1
                    if depth == 0:
                        i = j + 1
                        break
                j += 1
            else:
                return -1
            continue
        elif ch == "{":
            return i
        i += 1
    return -1


def extract_function(text, name):
    match = re.search(rf"\bpub\s+fn\s+{re.escape(name)}\s*\(", text)
    if not match:
        return None
    body_start = function_body_index(text, match.end())
    if body_start < 0:
        return None
    i = body_start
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


def heldout_key(key_type, rng):
    if key_type == "i64":
        return rng.randint(-1000, 1000)
    if key_type == "bool":
        return rng.choice([True, False])
    return "".join(rng.choice(SAFE_CHARS) for _ in range(rng.randint(0, 6)))


def heldout_value(btype, rng):
    if btype.startswith("option<") and btype.endswith(">"):
        if rng.random() < 0.25:
            return None
        return heldout_value(option_inner(btype), rng)
    if btype.startswith("list<") and btype.endswith(">"):
        inner = btype[5:-1]
        return [heldout_value(inner, rng) for _ in range(rng.randint(0, 4))]
    if btype.startswith("map<") and btype.endswith(">"):
        key_type, inner = map_parts(btype)
        result = {}
        for _ in range(rng.randint(0, 3)):
            key = heldout_key(key_type, rng)
            result[key] = heldout_value(inner, rng)
        return result
    parts = tuple_parts(btype)
    if parts is not None:
        return tuple(heldout_value(part, rng) for part in parts)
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
    awk_keys = set()
    adapter_keys = set()
    for key, info in state["units"].items():
        if key not in extra:
            continue
        backend = info.get("backend") or ("js" if str(info.get("file", "")).endswith((".js", ".mjs", ".ts", ".mts")) else "python")
        if backend == "python":
            py_units.append({
                "key": key,
                "module": info.get("module", ""),
                "func": info.get("func", ""),
                "file": info.get("file", ""),
                "line": info.get("line", 0),
                "arg_types": info.get("arg_types") or [],
                "return_type": info.get("return_type"),
                "class": info.get("class"),
                "method": info.get("method"),
                "kind": info.get("kind"),
            })
        elif backend == "js":
            js_keys.add(key)
        elif backend == "awk":
            awk_keys.add(key)
        else:
            adapter_keys.add(key)
    if py_units:
        sub_extra = {u["key"]: extra[u["key"]] for u in py_units}
        found, _reasons = record_python_units(project, py_units, sub_extra, timeout, samples=False)
        infos.update(found)
    if js_keys:
        found, _reasons = record_js_units(project, {k: extra[k] for k in js_keys}, timeout, only=js_keys, samples=False, arg_types={k: state["units"][k].get("arg_types") or [] for k in js_keys})
        for key, info in found.items():
            if key in js_keys:
                infos[key] = info
    if awk_keys:
        found, _reasons = record_awk_units(project, {k: extra[k] for k in awk_keys}, timeout, only=awk_keys, samples=False)
        for key, info in found.items():
            if key in awk_keys:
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


WASM_TARGETS = ("wasm32-unknown", "wasm32-wasi")


def wasm_target_checks(project, timeout=120):
    blood_dir = Path(project) / "blood"
    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for source in blood_dir.glob("*.blood"):
            shutil.copy2(source, work / source.name)
        manifest_path = work / "package.blood"
        manifest = manifest_path.read_text() if manifest_path.exists() else 'Package {\n    name: "blood_port"\n    version: "0.1.0"\n}\n'
        manifest = re.sub(r"^\s*entry\s*:.*\n", "", manifest, flags=re.M)
        manifest = re.sub(r"\}\s*$", '    entry: "blood_anything_wasm.main"\n}\n', manifest, count=1)
        manifest_path.write_text(manifest)
        (work / "blood_anything_wasm.blood").write_text("namespace blood_anything_wasm\n\npub fn main() -> () {\n}\n")
        for target in WASM_TARGETS:
            output_path = work / f"{target}.wasm"
            entry = {"target": target, "ok": False, "output": ""}
            try:
                completed = subprocess.run([blood_bin(), "build", "--target", target, "-o", str(output_path)], cwd=work, capture_output=True, text=True, timeout=timeout)
                entry["output"] = (completed.stdout + completed.stderr).strip()[-1000:]
                entry["ok"] = completed.returncode == 0 and output_path.exists()
            except subprocess.TimeoutExpired:
                entry["output"] = f"timed out after {timeout}s"
            except BaseException as error:
                entry["output"] = str(error)
            results[target] = entry
    return results


def run_gate(project, state, timeout=120, held_out=8, seed=0, as_json=False, wasm=False, accept_known_failures=None, base=None, junit=None, sarif=None):
    report = {
        "passed": False,
        "tool_version": __version__,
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
        if junit or sarif:
            write_gate_artifacts(project, report, code, message, reason, junit, sarif)
        if as_json:
            print(json.dumps(report, indent=2, sort_keys=True))
        elif message:
            print(message)
        return code

    try:
        compiler = check_compiler()
    except BaseException as error:
        report["error"] = str(error)
        return emit(1, f"gate failed: {error}", "unsupported_compiler")
    report["compiler"] = compiler
    report["tool_version"] = __version__
    report["backend_version"] = BLOOD_BACKEND_VERSION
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
    if base:
        try:
            baseline = load_gate_baseline(project, base)
        except Exception as error:
            return emit(1, f"gate failed: baseline {base} unavailable: {error}", "base_unavailable")
        current = gate_baseline_metrics(project, state)
        report["base"] = {"ref": base, "metrics": baseline, "current": current}
        if any(current[name] < baseline.get(name, 0) for name in ("units", "cases", "clauses")):
            return emit(1, "gate failed: current gate is weaker than base", "base_weaker")
    spec_path = project / STATE_DIR / "spec.json"
    if spec_path.exists():
        try:
            spec_data = json.loads(spec_path.read_text())
        except json.JSONDecodeError as error:
            return emit(1, f"gate failed: invalid spec.json: {error}", "invalid_spec")
        if not isinstance(spec_data, dict) or not spec_data.get("approved"):
            return emit(1, "gate failed: spec is not approved; run spec approve first", "spec_unapproved")
        if not spec_data.get("examples") or not spec_data.get("rules"):
            return emit(1, "gate failed: approved spec needs examples and rules", "incomplete_spec")
    contract_errors = contracts_gate_errors(project, state, port_text)
    report["contracts"] = {"ok": not contract_errors, "errors": contract_errors}
    if contract_errors:
        return emit(1, "gate failed: contracts are not satisfied by the port:\n" + "\n".join(f"  {e}" for e in contract_errors), "contracts_failed")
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
        diagnostics = parse_diagnostics(output, port_text, state)
        report["diagnostics"] = diagnostics
        report["categories"] = diagnostics_by_category(diagnostics)
        failures = report["tests"]["failures"]
        failure_names = [line for line in failures if line.startswith(NAMESPACE + ".")]
        failure_count = len(failure_names) or len(failures)
        failure_hash = hashlib.sha256("\n".join(failure_names if failure_names else failures).encode()).hexdigest() if failures else ""
        manifest_path = project / STATE_DIR / "known-failures.json"
        accepted_limit = accept_known_failures
        manifest = None
        if manifest_path.exists():
            try:
                manifest = json.loads(manifest_path.read_text())
            except json.JSONDecodeError:
                manifest = None
        accepted = False
        reviewed = False
        if failure_count > 0 and accepted_limit is not None and failure_count <= accepted_limit:
            manifest_path.write_text(json.dumps({"count": failure_count, "accepted_max": accepted_limit, "hash": failure_hash, "failures": failures}, indent=2, sort_keys=True) + "\n")
            accepted = True
            reviewed = True
        elif failure_count > 0 and isinstance(manifest, dict) and manifest.get("hash") == failure_hash and failure_count <= manifest.get("accepted_max", manifest.get("count", 0)):
            accepted = True
        if accepted:
            report["passed"] = True
            report["clean"] = False
            report["reason"] = "known_failures"
            report["known_failures"] = {"count": failure_count, "hash": failure_hash, "reviewed_now": reviewed}
            message = f"gate passed with {failure_count} known failures (hash {failure_hash[:12]}); this is not a clean pass"
            if as_json:
                print(json.dumps(report, indent=2, sort_keys=True))
                return 0
            print(message)
            return 0
        if not as_json and output:
            print("\n".join(output.splitlines()[-40:]))
        return emit(1, "gate failed: blood test did not pass", "tests_failed")
    report["units"] = len(state["units"])
    report["cases"] = sum(len(info.get("records", [])) + len(info.get("errors", [])) for info in tests_state["units"].values())
    state["compiler"] = compiler_metadata()
    gate_entry = {
        "seed": seed,
        "held_out": held_out,
        "compiler": compiler,
        "tool_version": __version__,
        "backend_version": BLOOD_BACKEND_VERSION,
        "tests": summary,
    }
    state["last_gate"] = gate_entry
    history = list(state.get("gate_history") or [])
    history.append(dict(gate_entry))
    state["gate_history"] = history[-20:]
    save_state(project, state)
    save_last_good(project, state)
    if wasm:
        report["wasm"] = wasm_target_checks(project, timeout)
        if not all(item.get("ok") for item in report["wasm"].values()):
            return emit(1, "gate failed: wasm target checks did not pass", "wasm_target_failed")
    report["seed"] = seed
    report["held_out"] = held_out
    return emit(0, f"gate passed: {report['units']} units, {report['cases']} cases match recorded and held-out behavior (seed {seed})")


def save_last_good(project, state):
    good = project / STATE_DIR / "last-good"
    good.mkdir(parents=True, exist_ok=True)
    for rel in ("blood/port.blood", "blood/port_tests.blood", f"{STATE_DIR}/{STATE_FILE}"):
        source = project / rel
        if source.is_file():
            target = good / source.name
            shutil.copy2(source, target)
    (good / "report.json").write_text(json.dumps({
        "compiler": state.get("compiler"),
        "last_gate": state.get("last_gate"),
        "tool_version": __version__,
    }, indent=2, sort_keys=True) + "\n")


def cmd_ir(args):
    project = Path(args.project).resolve()
    state = load_state(project)
    print(json.dumps(build_ir(state), indent=2, sort_keys=True))
    return 0


def cmd_upgrade(args):
    project = Path(args.project).resolve()
    state_path = project / STATE_DIR / STATE_FILE
    port_path = project / "blood/port.blood"
    tests_path = project / "blood/port_tests.blood"
    report = {
        "project": str(project),
        "tool_version": __version__,
        "backend_version": BLOOD_BACKEND_VERSION,
        "compiler": {"current": None, "recorded": None, "supported": False},
        "compile": {"ok": False, "diagnostics": [], "categories": diagnostics_by_category([]), "repaired": False},
        "behavior": {"run": False, "passed": False},
        "stale": [],
        "unported": [],
        "unsupported_constructs": {},
        "stdlib": {"recorded_profile": None, "current_profile": None, "changes": []},
        "wasm": {},
        "ir_version": 1,
        "known_limitations": list(KNOWN_LIMITATIONS),
        "preserved_previous": False,
        "passed": False,
    }

    def finish():
        report_dir = project / STATE_DIR
        if report_dir.exists():
            (report_dir / "compatibility-report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        if getattr(args, "json", False):
            print(json.dumps(report, indent=2, sort_keys=True))
        else:
            print(f"compiler: current {report['compiler']['current'] or 'unknown'}, recorded {report['compiler']['recorded'] or 'unknown'}")
            print(f"compile: {'ok' if report['compile']['ok'] else 'failed'}" + (" (repaired)" if report["compile"]["repaired"] else ""))
            for item in report["compile"]["diagnostics"]:
                print(f"  {item['category']}: {item['file']}:{item['line']}:{item['column']} {item['message']}")
            if report["behavior"].get("run"):
                print(f"behavioral tests: {'passed' if report['behavior']['passed'] else 'failed'}")
            elif report["behavior"].get("reason"):
                print(f"behavioral tests: skipped ({report['behavior']['reason']})")
            if report["preserved_previous"]:
                print("previous migration preserved")
        return 0 if report["passed"] else 1

    try:
        state = load_state(project)
    except SystemExit as error:
        print(f"upgrade failed: {error}")
        return 1
    if state.get("schema") != SCHEMA:
        print(f"upgrade failed: state schema {state.get('schema')} is old; run transfuse --refresh")
        return 1
    report["compiler"]["recorded"] = (state.get("compiler") or {}).get("version")
    report["stale"] = stale_units(project, state)
    report["unsupported_constructs"] = state.get("skipped", {})
    if not port_path.exists():
        print("upgrade failed: blood/port.blood missing")
        report["compile"]["diagnostics"] = []
        return finish()
    try:
        compiler = check_compiler()
    except BaseException as error:
        report["compile"]["diagnostics"] = []
        report["behavior"] = {"run": False, "passed": False, "reason": "unsupported_compiler"}
        report["error"] = str(error)
        return finish()
    report["compiler"]["current"] = compiler
    report["compiler"]["supported"] = True
    recorded_version = report["compiler"]["recorded"]
    report["stdlib"] = {
        "recorded_profile": (state.get("compiler") or {}).get("stdlib_profile"),
        "current_profile": compiler_metadata()["stdlib_profile"],
        "changes": stdlib_changes(recorded_version, compiler),
    }
    originals = {}
    for path in (port_path, tests_path, state_path):
        originals[path] = path.read_text() if path.exists() else None

    def restore():
        changed = False
        for path, content in originals.items():
            current = path.read_text() if path.exists() else None
            if content is None:
                if path.exists():
                    path.unlink()
                    changed = True
            elif current != content:
                path.write_text(content)
                changed = True
        return changed

    port_text = port_path.read_text()
    state_before = copy.deepcopy(state)

    def run_check():
        try:
            completed = subprocess.run([blood_bin(), "check"], cwd=project / "blood", capture_output=True, text=True, timeout=args.timeout)
        except subprocess.TimeoutExpired:
            return 1, "blood check timed out"
        return completed.returncode, (completed.stdout + completed.stderr).strip()

    code, output = run_check()
    diagnostics = parse_diagnostics(output, port_text, state) if code != 0 else []
    compile_ok = code == 0
    repaired = False
    if not compile_ok and getattr(args, "repair", False):
        for _ in range(3):
            fixed = re.sub(r"\blet\s+mut\s+", "let ", port_text)
            if fixed == port_text:
                break
            port_path.write_text(fixed)
            port_text = fixed
            repaired = True
            code, output = run_check()
            diagnostics = parse_diagnostics(output, port_text, state) if code != 0 else []
            compile_ok = code == 0
            if compile_ok:
                break
    report["compile"] = {
        "ok": compile_ok,
        "diagnostics": diagnostics,
        "categories": diagnostics_by_category(diagnostics),
        "repaired": repaired,
    }
    unported = unported_units(port_text, state)
    report["unported"] = [key for key, _reason in unported]
    if compile_ok and unported:
        report["behavior"] = {"run": False, "passed": False, "reason": "unported_units"}
    elif compile_ok:
        import contextlib
        import io
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            gate_code = run_gate(project, state, timeout=args.timeout, held_out=args.held_out, seed=args.seed, as_json=True, wasm=bool(getattr(args, "wasm", False)))
        try:
            gate_report = json.loads(buffer.getvalue())
        except json.JSONDecodeError:
            gate_report = {"passed": False, "reason": "invalid_gate_output"}
        behavior = {
            "run": True,
            "passed": gate_code == 0 and bool(gate_report.get("passed")),
            "seed": args.seed,
            "held_out": args.held_out,
            "tests": gate_report.get("tests"),
            "reason": gate_report.get("reason"),
        }
        report["behavior"] = behavior
        if getattr(args, "wasm", False):
            report["wasm"] = wasm_target_checks(project, args.timeout)
            if not all(item.get("ok") for item in report["wasm"].values()):
                behavior["passed"] = False
                behavior["reason"] = "wasm_target_failed"
        if not behavior["passed"]:
            restore()
            report["preserved_previous"] = True
    else:
        restore()
        report["preserved_previous"] = True
        report["compile"]["repaired"] = False
    if compile_ok and report["behavior"]["passed"]:
        # run_gate saved state/last-good; keep repaired port/tests, save updated compiler provenance
        current_state = load_state(project)
        ensure_state(current_state)
        current_state["compiler"] = compiler_metadata()
        save_state(project, current_state)
        report["passed"] = True
    elif repaired and not report["passed"] and not report["preserved_previous"]:
        restore()
        report["preserved_previous"] = True
    return finish()


def cmd_doctor(args):
    blood = blood_bin()
    version = subprocess.run([blood, "--version"], capture_output=True, text=True).stdout.strip()
    node = shutil.which("node")
    node_version = None
    typescript = None
    if node:
        node_version = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip()
        parts = node_version.lstrip("v").split(".")
        try:
            ts_supported = (int(parts[0]), int(parts[1])) >= (22, 18)
        except (IndexError, ValueError):
            ts_supported = False
        typescript = "native type stripping available" if ts_supported else "needs Node 22.18+"
    cc = shutil.which("cc") or shutil.which("gcc")
    cpp = shutil.which("g++") or shutil.which("clang++")
    go = shutil.which("go")
    rustc = shutil.which("rustc")
    ruby = shutil.which("ruby")
    bash = shutil.which("bash")
    javac = shutil.which("javac")
    java = shutil.which("java")
    lua = shutil.which("lua") or shutil.which("lua5.4") or shutil.which("lua5.3")
    perl = shutil.which("perl")

    def probe_version(command, args=None):
        if not command:
            return None
        try:
            completed = subprocess.run([command] + list(args or ["--version"]), capture_output=True, text=True, timeout=10)
            text = (completed.stdout or completed.stderr).strip().splitlines()
            return text[0].strip() if text else None
        except (OSError, subprocess.SubprocessError):
            return None

    toolchains = {
        "python": {"path": sys.executable, "version": sys.version.split()[0]},
        "javascript": {"path": node, "version": node_version},
        "typescript": {"path": node, "version": node_version, "available": bool(typescript and "available" in typescript)},
        "go": {"path": go, "version": probe_version(go, ["version"])},
        "c": {"path": cc, "version": probe_version(cc)},
        "cpp": {"path": cpp, "version": probe_version(cpp)},
        "rust": {"path": rustc, "version": probe_version(rustc)},
        "ruby": {"path": ruby, "version": probe_version(ruby, ["--version"])},
        "java": {"path": javac, "runtime": java, "version": probe_version(javac, ["-version"])},
        "bash": {"path": bash, "version": probe_version(bash, ["--version"])},
        "lua": {"path": lua, "version": probe_version(lua, ["-v"])},
        "perl": {"path": perl, "version": probe_version(perl, ["-v"])},
    }
    for name in ("php", "csharp", "kotlin", "swift", "powershell"):
        tool_names = _curated_tool(name)
        path = next((shutil.which(tool) for tool in tool_names if shutil.which(tool)), None)
        toolchains[name] = {"path": path, "version": probe_version(path, ["--version"] if name != "powershell" else ["-Version"]), "available": bool(path)}
    toolchain_available = sorted(name for name, info in toolchains.items() if info.get("path") and info.get("available", True))
    toolchain_missing = sorted(name for name in toolchains if name not in toolchain_available)
    git = shutil.which("git")
    git_version = None
    if git:
        git_version = subprocess.run([git, "--version"], capture_output=True, text=True).stdout.strip()
    compiler = {"supported": False}
    code = 1
    try:
        supported = check_compiler()
        compiler = {"supported": True, "version": supported, "backend": BLOOD_BACKEND_VERSION, "stdlib_profile": stdlib_profile(supported)["text_push_i64"]}
        code = 0
    except BaseException as error:
        compiler = {"supported": False, "error": str(error)}
    report = {
        "tool_version": __version__,
        "blood": blood,
        "version": version,
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "node": {"path": node, "version": node_version, "typescript": typescript} if node else None,
        "git": {"path": git, "version": git_version} if git else None,
        "cc": cc,
        "compiler": compiler,
        "toolchains": toolchains,
        "toolchain_summary": {"available": toolchain_available, "missing": toolchain_missing},
    }
    out = getattr(args, "out", None)
    if out:
        out_path = Path(out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        if not getattr(args, "json", False):
            print(f"wrote doctor: {out_path}")
    if getattr(args, "json", False):
        print(json.dumps(report, indent=2, sort_keys=True))
        return code
    print(f"blood: {blood}")
    print(version)
    print(f"blood-anything: {__version__}")
    print(f"python: {sys.version.split()[0]}")
    print(f"platform: {sys.platform}")
    if node:
        print(f"node: {node_version} ({node})")
        print(f"typescript: {typescript}")
    else:
        print("node: not found (needed for JavaScript projects)")
    print(f"git: {git_version} ({git})" if git else "git: not found (optional)")
    print(f"cc: {cc}" if cc else "cc: not found (needed for C host bridge builds)")
    for name, info in toolchains.items():
        if name in ("python", "javascript", "typescript"):
            continue
        if info["path"]:
            print(f"{name}: {info['path']} ({info.get('version') or 'version unknown'})")
        else:
            print(f"{name}: not found (built-in {name} backend unavailable)")
    missing_text = f", missing: {', '.join(toolchain_missing)}" if toolchain_missing else ""
    print(f"toolchains: {len(toolchain_available)}/{len(toolchains)} available{missing_text}")
    if compiler["supported"]:
        print(f"compiler check: supported ({compiler['version']}, backend {compiler['backend']}, stdlib profile {compiler['stdlib_profile']})")
    else:
        print(f"compiler check: unsupported ({compiler['error']})")
    return code


def record_one(project, unit, extra, adapter=None, timeout=60):
    if str(unit["file"]).endswith((".js", ".mjs", ".ts", ".mts")):
        infos, reasons = record_js_units(project, extra, timeout, only={unit["key"]})
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    if str(unit["file"]).endswith(".go") and not (adapter and "arg_types" in unit):
        infos, reasons = record_go_units(project, extra, timeout, only={unit["key"]})
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    if str(unit["file"]).endswith(".c") and not (adapter and "arg_types" in unit):
        infos, reasons = record_c_units(project, extra, timeout, only={unit["key"]})
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    if str(unit["file"]).endswith(".rs") and not (adapter and "arg_types" in unit):
        infos, reasons = record_rust_units(project, extra, timeout, only={unit["key"]})
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    if str(unit["file"]).endswith(".rb"):
        infos, reasons = record_ruby_units(project, extra, timeout, only={unit["key"]})
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    if str(unit["file"]).endswith((".cpp", ".cc", ".cxx")):
        infos, reasons = record_cpp_units(project, extra, timeout, only={unit["key"]})
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    if str(unit["file"]).endswith(".java"):
        infos, reasons = record_java_units(project, extra, timeout, only={unit["key"]})
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    if str(unit["file"]).endswith((".sh", ".bash")):
        infos, reasons = record_bash_units(project, extra, timeout, only={unit["key"]})
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    if str(unit["file"]).endswith(".lua"):
        infos, reasons = record_lua_units(project, extra, timeout, only={unit["key"]})
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    if str(unit["file"]).endswith((".pl", ".pm")):
        infos, reasons = record_perl_units(project, extra, timeout, only={unit["key"]})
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
        for go_unit in discover_go_units(project):
            if go_unit["key"] == args.unit:
                matches.append(go_unit)
        for c_unit in discover_c_units(project):
            if c_unit["key"] == args.unit:
                matches.append(c_unit)
        for rust_unit in discover_rust_units(project):
            if rust_unit["key"] == args.unit:
                matches.append(rust_unit)
        for ruby_unit in discover_ruby_units(project):
            if ruby_unit["key"] == args.unit:
                matches.append(ruby_unit)
        for cpp_unit in discover_cpp_units(project):
            if cpp_unit["key"] == args.unit:
                matches.append(cpp_unit)
        for java_unit in discover_java_units(project):
            if java_unit["key"] == args.unit:
                matches.append(java_unit)
        for bash_unit in discover_bash_units(project):
            if bash_unit["key"] == args.unit:
                matches.append(bash_unit)
        for lua_unit in discover_lua_units(project):
            if lua_unit["key"] == args.unit:
                matches.append(lua_unit)
        for perl_unit in discover_perl_units(project):
            if perl_unit["key"] == args.unit:
                matches.append(perl_unit)
        if not matches and adapter:
            matches = [u for u in generic_units(project, adapter, timeout) if u["key"] == args.unit]
        if not matches:
            raise SystemExit(f"unit not found: {args.unit}")
        unit = matches[0]
    else:
        unit = profile_hot(project, args.workload, timeout)
    if unit["key"] in state["units"] and not args.refresh and not args.inputs:
        if getattr(args, "json", False):
            print(json.dumps({"key": unit["key"], "already_prepared": True, "tool_version": __version__}, indent=2, sort_keys=True))
        else:
            print(f"{unit['key']} already prepared")
        return 0
    info, reason = record_one(project, unit, extra, adapter, timeout)
    if info is None:
        raise SystemExit(f"cannot record {unit['key']}: {reason}")
    if adapter:
        record_adapter_meta(project, state, adapter)
    prepare(project, state, unit, info)
    save_state(project, state)
    entry = state["units"][unit["key"]]
    fn = entry["blood_fn"]
    if getattr(args, "json", False):
        print(json.dumps({
            "key": unit["key"],
            "blood_fn": fn,
            "cases": len(info["records"]),
            "errors": len(info.get("errors", [])),
            "skipped": info.get("skipped", 0),
            "port": str(project / "blood/port.blood"),
            "tool_version": __version__,
            "tests": str(project / "blood/port_tests.blood"),
        }, indent=2, sort_keys=True))
        return 0
    print(f"bled {unit['key']} ({len(info['records'])} cases, {len(info.get('errors', []))} errors, {info['skipped']} skipped)")
    print(f"port:  {project / 'blood/port.blood'}")
    print(f"tests: {project / 'blood/port_tests.blood'}")
    print(f"next: fill {fn} in blood/port.blood, then run blood-anything gate {project}")
    return 0


_TEST_CAPTURE_SITECUSTOMIZE = r"""import atexit, json, os, random, sys, time
_cfg_path = os.environ.get("BA_TEST_CAPTURE_CONFIG")
if _cfg_path:
    try:
        with open(_cfg_path, encoding="utf-8") as _f:
            _cfg = json.load(_f)
    except Exception:
        _cfg = {}
    if _cfg.get("pin_clock"):
        _fixed = float(_cfg.get("clock", 1704067200.0))
        time.time = lambda: _fixed
        time.time_ns = lambda: int(_fixed * 1000000000)
        import datetime as _dt
        class _FixedDateTime(_dt.datetime):
            @classmethod
            def now(cls, tz=None):
                base = cls.fromtimestamp(_fixed)
                return base if tz is None else base.astimezone(tz)
            @classmethod
            def utcnow(cls):
                return cls.fromtimestamp(_fixed, _dt.timezone.utc).replace(tzinfo=None)
            @classmethod
            def today(cls):
                return cls.fromtimestamp(_fixed)
        _dt.datetime = _FixedDateTime
    if _cfg.get("seed") is not None:
        random.seed(_cfg.get("seed"))
    for _key, _value in (_cfg.get("env") or {}).items():
        os.environ[str(_key)] = str(_value)
    _log = open(_cfg["python_log"], "a", encoding="utf-8")
    _targets = {(os.path.realpath(t["file"]), t["qualname"]): t["key"] for t in _cfg.get("python_targets", [])}
    _active = {}
    _cache = {}
    def _safe(value, depth=0):
        if depth > 8:
            raise ValueError("too deep")
        if value is None or isinstance(value, (bool, int, float, str)):
            return value
        if isinstance(value, (list, tuple)):
            return [_safe(item, depth + 1) for item in value]
        if isinstance(value, dict):
            out = {}
            for key, item in value.items():
                if not isinstance(key, str):
                    raise ValueError("non-string key")
                out[key] = _safe(item, depth + 1)
            return out
        raise ValueError("unsupported")
    def _profile(frame, event, arg):
        code = frame.f_code
        if event == "call":
            marker = (code.co_filename, code.co_name)
            if marker in _cache:
                key = _cache[marker]
            elif code.co_flags & 0x04 or code.co_flags & 0x08:
                _cache[marker] = None
                key = None
            else:
                key = _targets.get((os.path.realpath(code.co_filename), getattr(code, "co_qualname", code.co_name)))
                _cache[marker] = key
            if key:
                try:
                    names = list(code.co_varnames[:code.co_argcount + code.co_kwonlyargcount])
                    values = [frame.f_locals.get(name) for name in names]
                    if names and names[0] in ("self", "cls"):
                        values = values[1:]
                    _active[id(frame)] = (key, _safe(values))
                except Exception:
                    pass
        elif event == "return":
            item = _active.pop(id(frame), None)
            if item:
                try:
                    _log.write(json.dumps({"unit": item[0], "args": item[1], "result": _safe(arg)}) + "\n")
                    _log.flush()
                except Exception:
                    pass
        elif event == "exception":
            _active.pop(id(frame), None)
    sys.setprofile(_profile)
    atexit.register(lambda: (sys.setprofile(None), _log.close()))
"""

_TEST_CAPTURE_NODE = r"""const fs = require("fs"), path = require("path"), Module = require("module");
let fileURLToPath = null;
try { fileURLToPath = require("node:url").fileURLToPath; } catch (e) {}
let cfg = {};
try { cfg = JSON.parse(fs.readFileSync(process.env.BA_TEST_CAPTURE_CONFIG, "utf8")); } catch (e) {}
if (cfg.pin_clock) {
  const clockMs = Math.floor(cfg.clock * 1000);
  Date.now = () => clockMs;
  const OriginalDate = Date;
  global.Date = class extends OriginalDate {
    constructor(...args) { if (args.length === 0) super(clockMs); else super(...args); }
    static now() { return clockMs; }
  };
}
if (cfg.seed !== null && cfg.seed !== undefined) {
  let state = (Number(cfg.seed) >>> 0) || 1;
  Math.random = () => { state = (1664525 * state + 1013904223) >>> 0; return state / 4294967296; };
}
for (const [k, v] of Object.entries(cfg.env || {})) process.env[k] = String(v);
const log = cfg.node_log ? fs.createWriteStream(cfg.node_log, { flags: "a" }) : null;
function safe(value) {
  if (value === undefined) return null;
  return JSON.parse(JSON.stringify(value));
}
function logEntry(unitKey, args, result) {
  try { if (log) log.write(JSON.stringify({ unit: unitKey, args: safe(args), result: safe(result) }) + "\n"); } catch (e) {}
}
globalThis.__baLog = logEntry;
function wrap(obj, name, key) {
  if (!obj || typeof obj[name] !== "function" || obj[name].__ba_capture) return;
  const original = obj[name];
  const wrapped = function (...args) {
    const result = original.apply(this, args);
    logEntry(key, args, result);
    return result;
  };
  try { wrapped.__ba_capture = true; obj[name] = wrapped; } catch (e) {}
}
const targets = cfg.node_targets || [];
const byFile = {};
for (const target of targets) {
  const file = path.resolve(target.file);
  if (!byFile[file]) byFile[file] = [];
  byFile[file].push(target);
}
const originalLoad = Module._load;
Module._load = function (request, parent, isMain) {
  const mod = originalLoad.apply(this, arguments);
  let resolved = "";
  try { resolved = path.resolve(Module._resolveFilename(request, parent, isMain)); } catch (e) {}
  for (const target of (byFile[resolved] || [])) {
    wrap(mod.exports, target.func, target.key);
    wrap(mod.exports && mod.exports.default, target.func, target.key);
  }
  return mod;
};
if (typeof Module.registerHooks === "function" && fileURLToPath) {
  Module.registerHooks({
    load(url, context, nextLoad) {
      const out = nextLoad(url, context);
      let filename = "";
      try { if (url.startsWith("file:")) filename = path.resolve(fileURLToPath(url)); } catch (e) {}
      const fileTargets = byFile[filename] || [];
      if (!fileTargets.length || !out || !out.source) return out;
      let source = String(out.source);
      const names = fileTargets.map(t => t.func);
      const byName = Object.fromEntries(fileTargets.map(t => [t.func, t]));
      const escaped = names.map(n => n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|");
      const pattern = new RegExp("export\\s+(async\\s+)?function\\s+(" + escaped + ")\\s*\\(", "g");
      const wrappers = [];
      if (pattern.test(source)) {
        source = source.replace(pattern, (match, asyncFlag, name) => {
          wrappers.push({ name, asyncFlag: Boolean(asyncFlag), key: byName[name].key });
          return "function __ba_orig_" + name + "(";
        });
        for (const wrapper of wrappers) {
          source += "\nexport " + (wrapper.asyncFlag ? "async " : "") + "function " + wrapper.name + "(...__ba_args) { const __ba_r = " + (wrapper.asyncFlag ? "await " : "") + "__ba_orig_" + wrapper.name + "(...__ba_args); globalThis.__baLog(" + JSON.stringify(wrapper.key) + ", __ba_args, __ba_r); return __ba_r; }\n";
        }
        return Object.assign({}, out, { source });
      }
      return out;
    }
  });
}
"""


def _parse_env_pairs(pairs):
    result = {}
    for item in pairs or []:
        if "=" not in item:
            raise SystemExit(f"invalid --env value (expected KEY=VALUE): {item}")
        key, value = item.split("=", 1)
        result[key] = value
    return result


def capture_cases_from_tests(project, python_units, js_units, args, base_extra=None):
    workload = getattr(args, "workload", None) or []
    command = list(workload) if workload else shlex.split(getattr(args, "test_command", None) or "")
    if not command:
        raise SystemExit("from-tests requires a test command after --")
    timeout = float(getattr(args, "timeout", 60))
    pin_clock = bool(getattr(args, "pin_clock", False))
    seed = getattr(args, "seed", None)
    extra_env = _parse_env_pairs(getattr(args, "env", None) or [])
    py_targets = []
    for unit in python_units:
        if unit.get("class") or not str(unit.get("file", "")).endswith(".py"):
            continue
        py_targets.append({"file": str((project / unit["file"]).resolve()), "qualname": unit["func"], "key": unit["key"]})
    node_targets = []
    try:
        js_scan = scan_js_units(project)
    except Exception:
        js_scan = []
    for unit in js_scan:
        if "." in str(unit.get("func", "")):
            continue
        node_targets.append({"file": str((project / unit["file"]).resolve()), "func": unit["func"], "key": unit["key"]})
    (project / STATE_DIR).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=project / STATE_DIR) as tmp:
        hook_dir = Path(tmp)
        (hook_dir / "sitecustomize.py").write_text(_TEST_CAPTURE_SITECUSTOMIZE)
        (hook_dir / "capture.cjs").write_text(_TEST_CAPTURE_NODE)
        runs = []
        exit_codes = []
        for run_index in (1, 2):
            py_log = hook_dir / f"python-{run_index}.jsonl"
            node_log = hook_dir / f"node-{run_index}.jsonl"
            cfg = {
                "python_log": str(py_log), "node_log": str(node_log),
                "python_targets": py_targets, "node_targets": node_targets,
                "pin_clock": pin_clock, "seed": seed, "env": extra_env, "clock": 1704067200.0,
            }
            cfg_path = hook_dir / f"config-{run_index}.json"
            cfg_path.write_text(json.dumps(cfg))
            env = os.environ.copy()
            env.update(extra_env)
            env["BA_TEST_CAPTURE_CONFIG"] = str(cfg_path)
            python_path = env.get("PYTHONPATH")
            env["PYTHONPATH"] = str(hook_dir) + (os.pathsep + python_path if python_path else "")
            current_node = env.get("NODE_OPTIONS", "")
            env["NODE_OPTIONS"] = (current_node + " " if current_node else "") + "--require " + json.dumps(str(hook_dir / "capture.cjs"))
            if pin_clock:
                env["BLOOD_PIN_CLOCK"] = "1"
            if seed is not None:
                env["BLOOD_SEED"] = str(seed)
            try:
                completed = subprocess.run(command, cwd=project, env=env, capture_output=True, text=True, timeout=timeout)
                exit_codes.append(completed.returncode)
            except subprocess.TimeoutExpired:
                exit_codes.append(124)
            entries = []
            for log_path in (py_log, node_log):
                if log_path.exists():
                    for line in log_path.read_text().splitlines():
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            entries.append(json.loads(line))
                        except json.JSONDecodeError:
                            pass
            runs.append(entries)
        by_key = []
        for entries in runs:
            mapping = {}
            for entry in entries:
                unit = entry.get("unit")
                if not isinstance(unit, str):
                    continue
                args_key = json.dumps(entry.get("args"), sort_keys=True)
                mapping.setdefault(unit, {})[args_key] = {"args": entry.get("args"), "result": json.dumps(entry.get("result"), sort_keys=True)}
            by_key.append(mapping)
        stable = {}
        unstable = []
        all_units = set(by_key[0]) | set(by_key[1])
        for unit in sorted(all_units):
            first = by_key[0].get(unit, {})
            second = by_key[1].get(unit, {})
            for args_key in sorted(set(first) | set(second)):
                one = first.get(args_key)
                two = second.get(args_key)
                args_value = (one or two)["args"]
                if one and two and one["result"] == two["result"]:
                    stable.setdefault(unit, []).append(args_value)
                else:
                    unstable.append({"unit": unit, "args": args_value, "run_results": [one["result"] if one else None, two["result"] if two else None]})
        merged = copy.deepcopy(base_extra or {})
        for unit, cases in stable.items():
            existing = merged.setdefault(unit, [])
            seen = {json.dumps(item.get("args") if isinstance(item, dict) else item, sort_keys=True) for item in existing}
            for case_args in cases:
                marker = json.dumps(case_args, sort_keys=True)
                if marker not in seen:
                    existing.append({"args": case_args})
                    seen.add(marker)
        summary = {
            "command": command,
            "runs": 2,
            "test_exit_codes": exit_codes,
            "captured": sum(len(first) for first in by_key),
            "stable": sum(len(value) for value in stable.values()),
            "quarantined": len(unstable),
            "pin_clock": pin_clock,
            "seed": seed,
            "units": sorted(stable),
        }
        quarantine_path = project / STATE_DIR / "quarantine.json"
        write_text(quarantine_path, json.dumps({"schema": 1, "summary": summary, "unstable": unstable}, indent=2, sort_keys=True) + "\n")
        if summary["captured"] == 0:
            raise SystemExit("from-tests captured no test calls; check the test command and project functions")
        return merged, summary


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
    update_existing = args.refresh or bool(args.inputs) or bool(getattr(args, "from_tests", False))
    units = discover_units(project)
    js_units = discover_js_units(project)
    pin_env = _parse_env_pairs(getattr(args, "env", None) or [])
    test_capture = None
    if getattr(args, "from_tests", False):
        extra, test_capture = capture_cases_from_tests(project, units, js_units, args, extra)
        state["test_capture"] = test_capture
    go_units = discover_go_units(project)
    c_units = discover_c_units(project)
    rust_units = discover_rust_units(project)
    ruby_units = discover_ruby_units(project)
    cpp_units = discover_cpp_units(project)
    java_units = discover_java_units(project)
    bash_units = discover_bash_units(project)
    lua_units = discover_lua_units(project)
    perl_units = discover_perl_units(project)
    awk_units = discover_awk_units(project)
    curated_units = {lang: discover_curated_units(project, lang) for lang in CURATED_BACKENDS}
    adapter = adapter_command(project, getattr(args, "adapter", None))
    if not units and not js_units and not go_units and not c_units and not rust_units and not ruby_units and not cpp_units and not java_units and not bash_units and not lua_units and not perl_units and not awk_units and not any(curated_units.values()) and not adapter:
        raise SystemExit("no Python, JavaScript, Go, C, Rust, Ruby, C++, Java, Bash, Lua, Perl or AWK functions found and no .blood-anything/adapter present")
    prepared = 0
    skipped = {}
    only = getattr(args, "only", None)
    python_targets = units if update_existing else [u for u in units if u["key"] not in state["units"]]
    if only:
        python_targets = [u for u in python_targets if u["key"] == only]
    if python_targets:
        infos, reasons = record_python_units(project, python_targets, extra, timeout, pin_clock=bool(getattr(args, "pin_clock", False)), seed=getattr(args, "seed", None), env=pin_env)
        for unit in python_targets:
            if unit["key"] in infos:
                prepare(project, state, unit, infos[unit["key"]])
                prepared += 1
            else:
                skipped[unit["key"]] = reasons.get(unit["key"], "skipped")
    js_infos, js_reasons = record_js_units(project, extra, timeout, only={only} if only else None)
    for key, info in js_infos.items():
        if not update_existing and key in state["units"]:
            continue
        prepare(project, state, info, info)
        prepared += 1
    skipped.update(js_reasons)
    go_infos = {}
    if go_units:
        go_infos, go_reasons = record_go_units(project, extra, timeout, only={only} if only else None)
        for key, info in go_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, info, info)
            prepared += 1
        skipped.update(go_reasons)
    c_infos = {}
    if c_units:
        c_infos, c_reasons = record_c_units(project, extra, timeout, only={only} if only else None)
        for key, info in c_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, info, info)
            prepared += 1
        skipped.update(c_reasons)
    rust_infos = {}
    if rust_units:
        rust_infos, rust_reasons = record_rust_units(project, extra, timeout, only={only} if only else None)
        for key, info in rust_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, info, info)
            prepared += 1
        skipped.update(rust_reasons)
    ruby_infos = {}
    if ruby_units:
        ruby_infos, ruby_reasons = record_ruby_units(project, extra, timeout, only={only} if only else None)
        for key, info in ruby_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, info, info)
            prepared += 1
        skipped.update(ruby_reasons)
    cpp_infos = {}
    if cpp_units:
        cpp_infos, cpp_reasons = record_cpp_units(project, extra, timeout, only={only} if only else None)
        for key, info in cpp_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, info, info)
            prepared += 1
        skipped.update(cpp_reasons)
    java_infos = {}
    if java_units:
        java_infos, java_reasons = record_java_units(project, extra, timeout, only={only} if only else None)
        for key, info in java_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, info, info)
            prepared += 1
        skipped.update(java_reasons)
    bash_infos = {}
    if bash_units:
        bash_infos, bash_reasons = record_bash_units(project, extra, timeout, only={only} if only else None)
        for key, info in bash_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, info, info)
            prepared += 1
        skipped.update(bash_reasons)
    lua_infos = {}
    if lua_units:
        lua_infos, lua_reasons = record_lua_units(project, extra, timeout, only={only} if only else None)
        for key, info in lua_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, info, info)
            prepared += 1
        skipped.update(lua_reasons)
    perl_infos = {}
    if perl_units:
        perl_infos, perl_reasons = record_perl_units(project, extra, timeout, only={only} if only else None)
        for key, info in perl_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, info, info)
            prepared += 1
        skipped.update(perl_reasons)
    awk_infos = {}
    if awk_units:
        awk_infos, awk_reasons = record_awk_units(project, extra, timeout, only={only} if only else None)
        for key, info in awk_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, info, info)
            prepared += 1
        skipped.update(awk_reasons)
    curated_infos = {}
    for lang in CURATED_BACKENDS:
        if not curated_units.get(lang):
            continue
        lang_infos, lang_reasons = record_curated_units(project, lang, extra, timeout, only=only)
        for key, info in lang_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, {**next((u for u in curated_units[lang] if u["key"] == key), {}), **info}, info)
            prepared += 1
        skipped.update(lang_reasons)
    g_infos = {}
    if adapter:
        g_infos, g_reasons = record_generic(project, adapter, extra, timeout=timeout, only=only)
        for key, info in g_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, info, info)
            prepared += 1
        skipped.update(g_reasons)
        record_adapter_meta(project, state, adapter)
    if update_existing:
        discovered = {u["key"] for u in units} | set(js_infos) | set(go_infos) | set(c_infos) | set(rust_infos) | set(ruby_infos) | set(cpp_infos) | set(java_infos) | set(bash_infos) | set(lua_infos) | set(perl_infos) | set(g_infos) | {u["key"] for items in curated_units.values() for u in items}
        if only:
            state["skipped"].update(skipped)
        else:
            state["units"] = {k: v for k, v in state["units"].items() if k in discovered}
            state["skipped"] = skipped
    else:
        state["skipped"].update(skipped)
    if only and prepared == 0 and only not in state["units"]:
        raise SystemExit(f"no recordable unit matched --only {only}")
    save_state(project, state)
    write_tests(project, state)
    if getattr(args, "json", False):
        payload = {
            "prepared": prepared,
            "recorded": len(state["units"]),
            "skipped": skipped,
            "port": str(project / "blood/port.blood"),
            "tool_version": __version__,
        }
        if test_capture is not None:
            payload["test_capture"] = test_capture
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    print(f"prepared {prepared} units, {len(state['units'])} total recorded")
    if test_capture is not None:
        print(f"from-tests: {test_capture['stable']} stable captured cases, {test_capture['quarantined']} quarantined")
    for key, reason in sorted(skipped.items()):
        print(f"skipped {key}: {reason}")
    print(f"port:  {project / 'blood/port.blood'}")
    print(f"next: fill each function in blood/port.blood, then run blood-anything gate {project}")
    return 0


def cmd_context(args):
    project = Path(args.project).resolve()
    payload = context_payload(project)
    unit = getattr(args, "unit", None)
    if unit:
        if unit not in payload["units"]:
            raise SystemExit(f"context failed: unknown unit {unit}")
        payload = dict(payload)
        payload["units"] = {unit: payload["units"][unit]}
    if getattr(args, "summary", False):
        payload = dict(payload)
        payload.pop("units", None)
        payload.pop("skipped", None)
    out = getattr(args, "out", None)
    if out:
        out_path = write_json_out(out, payload)
        print(f"wrote context: {out_path}")
        return 0
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


def cmd_gate(args):
    if getattr(args, "history", False):
        return cmd_history(argparse.Namespace(project=args.project, limit=getattr(args, "limit", 10), json=getattr(args, "json", False)))
    project = Path(args.project).resolve()
    return run_gate(project, load_state(project), timeout=args.timeout, held_out=args.held_out, seed=args.seed, as_json=args.json, wasm=bool(getattr(args, "wasm", False)), accept_known_failures=getattr(args, "accept_known_failures", None), base=getattr(args, "base", None), junit=getattr(args, "junit", None), sarif=getattr(args, "sarif", None))


def cmd_convert(args):
    project = args.project
    common = argparse.Namespace(project=project, inputs=getattr(args, "inputs", None), adapter=getattr(args, "adapter", None), refresh=bool(getattr(args, "refresh", False)), timeout=getattr(args, "timeout", 120), only=getattr(args, "only", None))
    if getattr(args, "json", False):
        record_buf = io.StringIO()
        with contextlib.redirect_stdout(record_buf):
            cmd_transfuse(argparse.Namespace(**{**vars(common), "json": True}))
        draft_buf = io.StringIO()
        with contextlib.redirect_stdout(draft_buf):
            cmd_draft(argparse.Namespace(project=project, json=True, dry_run=False, only=None, limit=None))
        gate_buf = io.StringIO()
        with contextlib.redirect_stdout(gate_buf):
            gate_rc = cmd_gate(argparse.Namespace(project=project, timeout=getattr(args, "timeout", 120), held_out=getattr(args, "held_out", 8), seed=getattr(args, "seed", 0), json=True, history=False, limit=10))
        def parse_or_text(buf):
            text = buf.getvalue().strip()
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return {"output": text}
        payload = {
            "transfuse": parse_or_text(record_buf),
            "draft": parse_or_text(draft_buf),
            "gate": parse_or_text(gate_buf),
            "ok": gate_rc == 0,
            "tool_version": __version__,
        }
        print(json.dumps(payload, indent=2, sort_keys=True))
        return gate_rc
    cmd_transfuse(common)
    cmd_draft(argparse.Namespace(project=project, json=False, dry_run=False, only=None, limit=None))
    return cmd_gate(argparse.Namespace(project=project, timeout=getattr(args, "timeout", 120), held_out=getattr(args, "held_out", 8), seed=getattr(args, "seed", 0), json=False, history=False, limit=10))


def cmd_status(args):
    project = Path(args.project).resolve()
    state = load_state(project)
    port_path = project / "blood/port.blood"
    port_text = port_path.read_text() if port_path.exists() else ""
    unported = dict(unported_units(port_text, state))
    stale = set(stale_units(project, state))
    if state.get("schema") != SCHEMA and not getattr(args, "json", False) and not getattr(args, "agent", False):
        print("warning: state schema is old; run transfuse --refresh")
    only = getattr(args, "unit", None)
    if only and only not in state["units"]:
        raise SystemExit(f"status failed: unknown unit {only}")
    language = getattr(args, "language", None)
    rows = []
    for key, info in sorted(state["units"].items()):
        if only and key != only:
            continue
        if language and info.get("backend") != language:
            continue
        if key in stale:
            mark = "stale"
        elif key in unported:
            mark = "stub" if unported[key] == "stub" else "missing"
        else:
            mark = "ported"
        rows.append({
            "key": key,
            "status": mark,
            "backend": info.get("backend"),
            "file": info.get("file"),
            "stale": key in stale,
            "cases": len(info.get("records", [])),
            "errors": len(info.get("errors", [])),
            "return_type": info.get("return_type"),
        })
    if getattr(args, "stale_only", False):
        rows = [row for row in rows if row["status"] == "stale"]
    order = getattr(args, "sort", None)
    if order:
        if order == "key":
            rows.sort(key=lambda row: row["key"])
        elif order == "status":
            rows.sort(key=lambda row: (row["status"], row["key"]))
        else:
            rows.sort(key=lambda row: (-row[order], row["key"]))
    if not getattr(args, "json", False) and not getattr(args, "agent", False):
        for row in rows:
            print(f"{row['status']:7} {row['key']} ({row['cases']} cases, {row['errors']} errors, {row['return_type']})")
    by_language = {}
    for row in rows:
        backend = row.get("backend") or "unknown"
        by_language[backend] = by_language.get(backend, 0) + 1
    summary = {
        "total": len(rows),
        "ported": sum(1 for row in rows if row["status"] == "ported"),
        "stub": sum(1 for row in rows if row["status"] == "stub"),
        "missing": sum(1 for row in rows if row["status"] == "missing"),
        "stale": sum(1 for row in rows if row["status"] == "stale"),
        "by_language": dict(sorted(by_language.items())),
    }
    if getattr(args, "summary_only", False):
        if getattr(args, "json", False):
            print(json.dumps({"project": str(project), "tool_version": __version__, "summary": summary}, indent=2, sort_keys=True))
        else:
            print(f"status: {summary['total']} total, {summary['ported']} ported, {summary['stub']} stub, {summary['missing']} missing, {summary['stale']} stale")
        if getattr(args, "strict", False) and any(row["status"] != "ported" for row in rows):
            return 1
        return 0
    if getattr(args, "agent", False):
        if summary["stale"]:
            next_step = f"blood-anything transfuse {project} --refresh"
        elif summary["missing"] or summary["stub"]:
            next_step = f"blood-anything draft {project}"
        elif summary["total"] == 0:
            next_step = f"blood-anything transfuse {project}"
        else:
            next_step = f"blood-anything gate {project}"
        compact = {
            "project": str(project),
            "tool_version": __version__,
            "summary": summary,
            "next": next_step,
            "paths": {
                "port": str(port_path),
                "tests": str(project / "blood/port_tests.blood"),
                "state": str(project / STATE_DIR / STATE_FILE),
            },
            "unported": [row["key"] for row in rows if row["status"] != "ported"],
            "skipped": dict(sorted((state.get("skipped") or {}).items())),
        }
        out = getattr(args, "out", None)
        if out:
            write_json_out(out, compact)
        print(json.dumps(compact, separators=(",", ":"), sort_keys=True))
        if getattr(args, "strict", False) and any(row["status"] != "ported" for row in rows):
            return 1
        return 0
    report = {
        "project": str(project),
        "tool_version": __version__,
        "backend_version": BLOOD_BACKEND_VERSION,
        "schema": state.get("schema"),
        "compiler": state.get("compiler"),
        "summary": summary,
        "stale": sorted(stale),
        "skipped": dict(sorted((state.get("skipped") or {}).items())),
        "units": rows,
    }
    out = getattr(args, "out", None)
    if out:
        out_path = write_json_out(out, report)
        if not getattr(args, "json", False):
            print(f"wrote status: {out_path}")
    if getattr(args, "json", False):
        print(json.dumps(report, indent=2, sort_keys=True))
    if getattr(args, "strict", False) and any(row["status"] != "ported" for row in rows):
        return 1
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


def context_payload(project):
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
            "backend": info.get("backend", "python"),
            "signature": f"{info.get('blood_fn')}({args_text}) -> {info.get('return_type')}{fails}",
            "cases": len(info.get("records", [])),
            "errors": len(info.get("errors", [])),
            "skipped": info.get("skipped", 0),
            "ported": key not in unported,
            "stale": key in stale,
        }
    by_language = {}
    for info in state["units"].values():
        backend = info.get("backend", "python")
        by_language[backend] = by_language.get(backend, 0) + 1
    return {
        "project": str(project),
        "schema": state.get("schema"),
        "tool_version": state.get("tool_version"),
        "mode": state.get("mode"),
        "adapter": state.get("adapter"),
        "compiler": state.get("compiler"),
        "last_gate": state.get("last_gate"),
        "stubs_remaining": len(unported),
        "stale": stale,
        "coverage": {
            "recorded_units": len(state["units"]),
            "skipped_units": len(state.get("skipped") or {}),
            "ported_units": sum(1 for u in units.values() if u["ported"]),
        },
        "skipped": state.get("skipped") or {},
        "confidence": confidence_payload(project)["level"],
        "rules": load_rules(project),
        "by_language": dict(sorted(by_language.items())),
        "units": units,
    }


def coverage_payload(project):
    state = load_state(project)
    discovered = scan_units(project)
    recorded = state.get("units", {})
    skipped = state.get("skipped") or {}
    unit_rows = []
    files = {}
    recorded_in_scan = 0
    for unit in discovered:
        key = unit["key"]
        if key in recorded:
            status = "recorded"
            recorded_in_scan += 1
        elif key in skipped:
            status = f"skipped: {skipped[key]}"
        else:
            status = "not_recorded"
        row = {"key": key, "file": unit["file"], "line": unit["line"], "language": unit["language"], "status": status}
        unit_rows.append(row)
        bucket = files.setdefault(unit["file"], {"discovered": 0, "recorded": 0})
        bucket["discovered"] += 1
        if key in recorded:
            bucket["recorded"] += 1
    extra_discovered = 0
    if state.get("adapter"):
        for key, info in sorted(recorded.items()):
            if any(row["key"] == key for row in unit_rows):
                continue
            unit_rows.append({"key": key, "file": info.get("file", ""), "line": 0, "language": info.get("backend", "adapter"), "status": "recorded"})
            bucket = files.setdefault(info.get("file", ""), {"discovered": 0, "recorded": 0})
            bucket["discovered"] += 1
            bucket["recorded"] += 1
            recorded_in_scan += 1
            extra_discovered += 1
        for key, reason in sorted(skipped.items()):
            if any(row["key"] == key for row in unit_rows):
                continue
            unit_rows.append({"key": key, "file": "", "line": 0, "language": "adapter", "status": f"skipped: {reason}"})
            extra_discovered += 1
    for key, reason in sorted(skipped.items()):
        if not any(row["key"] == key for row in unit_rows):
            unit_rows.append({"key": key, "file": "", "line": 0, "language": "unknown", "status": f"skipped: {reason}"})
    total = len(discovered) + extra_discovered
    by_language = {}
    for row in unit_rows:
        language = row.get("language") or "unknown"
        by_language[language] = by_language.get(language, 0) + 1
    percent = round((recorded_in_scan / total) * 100, 1) if total else (100.0 if recorded else 0.0)
    return {
        "project": str(project),
        "tool_version": __version__,
        "schema": state.get("schema"),
        "discovered": total,
        "recorded": len(recorded),
        "recorded_in_scan": recorded_in_scan,
        "percent": percent,
        "files": files,
        "by_language": dict(sorted(by_language.items())),
        "units": unit_rows,
        "skipped": skipped,
        "stale": stale_units(project, state) if state.get("schema") == SCHEMA else [],
    }


def filter_coverage_by_language(payload, language):
    rows = [row for row in payload["units"] if row.get("language") == language]
    keys = {row["key"] for row in rows}
    files = {}
    for row in rows:
        bucket = files.setdefault(row["file"], {"discovered": 0, "recorded": 0})
        bucket["discovered"] += 1
        if row["status"] == "recorded":
            bucket["recorded"] += 1
    recorded = sum(1 for row in rows if row["status"] == "recorded")
    discovered = len(rows)
    filtered = dict(payload)
    filtered["units"] = rows
    filtered["files"] = files
    filtered["discovered"] = discovered
    filtered["recorded"] = recorded
    filtered["recorded_in_scan"] = recorded
    filtered["percent"] = round((recorded / discovered) * 100, 1) if discovered else (100.0 if recorded else 0.0)
    filtered["skipped"] = {key: reason for key, reason in payload.get("skipped", {}).items() if key in keys}
    filtered["stale"] = [key for key in payload.get("stale", []) if key in keys]
    filtered["by_language"] = {language: discovered} if discovered else {}
    return filtered


def cmd_coverage(args):
    project = Path(args.project).resolve()
    payload = coverage_payload(project)
    language = getattr(args, "language", None)
    if language:
        payload = filter_coverage_by_language(payload, language)
    if payload.get("schema") != SCHEMA:
        print(f"warning: state schema {payload.get('schema')} is old; run `blood-anything transfuse {project} --refresh`", file=sys.stderr)
    out = getattr(args, "out", None)
    if out:
        out_path = write_json_out(out, payload)
        if not getattr(args, "json", False) and not any(getattr(args, flag, False) for flag in ("stale", "skipped", "missing", "files", "recorded")):
            print(f"wrote coverage: {out_path}")
    if getattr(args, "stale", False):
        stale = payload.get("stale", [])
        if getattr(args, "json", False):
            print(json.dumps({"project": str(project), "tool_version": __version__, "stale": stale}, indent=2, sort_keys=True))
        else:
            print("stale: " + (", ".join(stale) if stale else "none"))
        return 0
    if getattr(args, "skipped", False):
        skipped = payload.get("skipped", {})
        if getattr(args, "json", False):
            print(json.dumps({"project": str(project), "tool_version": __version__, "skipped": skipped}, indent=2, sort_keys=True))
        else:
            for key, reason in sorted(skipped.items()):
                print(f"skipped: {key} ({reason})")
            if not skipped:
                print("skipped: none")
        return 0
    if getattr(args, "missing", False):
        missing = [row["key"] for row in payload["units"] if row["status"] == "not_recorded"]
        if getattr(args, "json", False):
            print(json.dumps({"project": str(project), "tool_version": __version__, "missing": missing}, indent=2, sort_keys=True))
        else:
            print("missing: " + (", ".join(missing) if missing else "none"))
        return 0
    if getattr(args, "recorded", False):
        recorded = sorted(row["key"] for row in payload["units"] if row["status"] == "recorded")
        if getattr(args, "json", False):
            print(json.dumps({"project": str(project), "tool_version": __version__, "recorded": recorded}, indent=2, sort_keys=True))
        else:
            for key in recorded:
                print(f"recorded: {key}")
            if not recorded:
                print("recorded: none")
        return 0
    if getattr(args, "files", False):
        files = payload.get("files", {})
        if getattr(args, "json", False):
            print(json.dumps({"project": str(project), "tool_version": __version__, "files": files}, indent=2, sort_keys=True))
        else:
            for path, bucket in sorted(files.items()):
                print(f"{bucket['recorded']:4}/{bucket['discovered']:<4} {path}")
        return 0
    threshold = getattr(args, "fail_under", None)
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        for row in payload["units"]:
            location = f"{row['file']}:{row['line']}" if row["file"] else "adapter"
            print(f"{row['language']:10} {location:24} {row['key']}  [{row['status']}]")
        print(f"coverage: {payload['recorded_in_scan']}/{payload['discovered']} discovered units recorded ({payload['percent']}%), {payload['recorded']} total recorded, {len(payload['skipped'])} skipped")
    if threshold is not None and payload["percent"] < threshold:
        print(f"coverage failed: {payload['percent']}% is below required {threshold}%", file=sys.stderr)
        return 1
    minimum = getattr(args, "min_recorded", None)
    if minimum is not None and payload["recorded_in_scan"] < minimum:
        print(f"coverage failed: {payload['recorded_in_scan']} recorded units is below required {minimum}", file=sys.stderr)
        return 1
    max_skipped = getattr(args, "max_skipped", None)
    if max_skipped is not None and len(payload["skipped"]) > max_skipped:
        print(f"coverage failed: {len(payload['skipped'])} skipped units exceeds allowed {max_skipped}", file=sys.stderr)
        return 1
    return 0


def cmd_fuzz(args):
    import contextlib
    import io
    project = Path(args.project).resolve()
    journal = getattr(args, "journal", None)
    if not journal:
        return run_gate(project, load_state(project), timeout=args.timeout, held_out=args.cases, seed=args.seed, as_json=args.json)
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = run_gate(project, load_state(project), timeout=args.timeout, held_out=args.cases, seed=args.seed, as_json=True)
    try:
        report = json.loads(buffer.getvalue())
    except json.JSONDecodeError:
        report = {"raw": buffer.getvalue()}
    entry = {"project": str(project), "tool_version": __version__, "cases": args.cases, "seed": args.seed, "passed": code == 0, "report": report}
    journal_path = Path(journal)
    journal_path.parent.mkdir(parents=True, exist_ok=True)
    with journal_path.open("a") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")
    if getattr(args, "json", False):
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"fuzz: {'passed' if code == 0 else 'failed'} (journal {journal_path})")
    return code


SETUP_SKILL = """---
name: blood-anything
description: Move code from any language into Blood with verified recordings and replay tests.
---

# Blood Anything

1. Run `blood-anything scan <project> --json` or `blood-anything analyze <project> --json` to list and rank candidates without executing code. `projects <folder> --json` surveys child projects, and `languages --json` shows backends. Built-in backends: Python, JavaScript, TypeScript, Go, C, C++, Rust, Ruby, Java, Bash, Lua and Perl; run `languages --check` for toolchain availability, or use `.blood-anything/adapter` for other languages.
2. Run `blood-anything transfuse <project>` or `blood-anything bleed <project> -- <workload>`. Use `profile <project> -- <workload> --json` for hot functions and `worth-it <project> -- <workload> --json` to estimate the speedup ceiling before porting.
3. Run `blood-anything context <project>` for JSON state, or `blood-anything status <project> --agent` for one-line JSON with summary counts, paths, unported keys, skipped reasons and the suggested next command. Run `blood-anything draft <project> --dry-run --json`, then `blood-anything draft <project>`, or fill stubs in `blood/port.blood` yourself.
4. Run `blood-anything gate <project> --json` until it passes. For `stale_recordings`, run `blood-anything transfuse <project> --refresh`. `history <project> --json` shows passing gate history.
5. Never edit `blood/port_tests.blood`; gate regenerates it from state.
6. Verification extras: `coverage --fail-under N`, `fuzz --cases N --seed S`, `mutate --limit N`, `bench --all --json`, `bridge`, `contracts`, `status --json`, `report <project> --json`, `mcp`, `verifier`, `canary --strict`, `audit --strict`.
7. Inspect evidence with `map`, `cases`, `confidence`, `drift`, `diff --summary`, `contract --check`, `rules`, and `obligations --check`.
8. Inspect migrations with `ir`, check compiler drift with `upgrade --json` (add `--repair` to apply safe syntax fixes), record one unit with `transfuse --only module:func`, and check the toolchain with `doctor`.
9. Set up agents with `init <project>` (or `setup --write`) and add CI with `ci <project> --write`.
"""


def cmd_setup(args):
    project = Path(args.project).resolve()
    skill_path = project / ".agents/skills/blood-anything/SKILL.md"
    if getattr(args, "check", False):
        issues = []
        if not skill_path.exists():
            issues.append(f"skill missing: {skill_path}")
        elif skill_path.read_text() != SETUP_SKILL:
            issues.append(f"skill differs from current template: {skill_path}")
        mcp_path = project / ".mcp.json"
        expected = {"command": "blood-anything", "args": ["mcp"]}
        if not mcp_path.exists():
            issues.append(f"mcp config missing: {mcp_path}")
        else:
            try:
                data = json.loads(mcp_path.read_text())
            except json.JSONDecodeError:
                issues.append(f"mcp config is not valid JSON: {mcp_path}")
            else:
                if (data.get("mcpServers") or {}).get("blood-anything") != expected:
                    issues.append(f"mcp config differs: {mcp_path}")
        for issue in issues:
            print(f"setup check: {issue}")
        if not issues:
            print("setup check: ok")
        return 1 if issues else 0
    if not skill_path.exists():
        write_text(skill_path, SETUP_SKILL)
        print(f"wrote {skill_path}")
    else:
        print(f"kept existing {skill_path}")
    config = {"mcpServers": {"blood-anything": {"command": "blood-anything", "args": ["mcp"]}}}
    if args.write:
        mcp_path = project / ".mcp.json"
        existing = {}
        if mcp_path.exists():
            try:
                existing = json.loads(mcp_path.read_text())
            except json.JSONDecodeError:
                existing = {}
        servers = existing.setdefault("mcpServers", {})
        servers["blood-anything"] = config["mcpServers"]["blood-anything"]
        write_text(mcp_path, json.dumps(existing, indent=2) + "\n")
        print(f"wrote {mcp_path}")
    print(json.dumps(config, indent=2))
    return 0


BRIDGE_CTYPES = {"i64": "ctypes.c_int64", "f64": "ctypes.c_double", "bool": "ctypes.c_bool"}


def bridge_manifest(path, symbols):
    text = path.read_text() if path.exists() else 'Package {\n    name: "blood_port"\n    version: "0.1.0"\n}\n'
    listing = ", ".join(f'"{name}"' for name in symbols)
    if re.search(r"ffi\s*:\s*Ffi\s*\{", text):
        if re.search(r"symbols\s*:\s*\[[^\]]*\]", text):
            text = re.sub(r"symbols\s*:\s*\[[^\]]*\]", f"symbols: [{listing}]", text, count=1)
        else:
            text = re.sub(r"(ffi\s*:\s*Ffi\s*\{)", f"\\1 symbols: [{listing}]", text, count=1)
    else:
        text = re.sub(r"(?s)^(Package\s*\{.*?)\n\}\s*$", f"\\1\n    ffi: Ffi {{ symbols: [{listing}] }}\n}}\n", text)
    write_text(path, text)


def cmd_bridge(args):
    project = Path(args.project).resolve()
    state = load_state(project)
    if state.get("schema") != SCHEMA:
        print("bridge failed: state schema is old; run transfuse --refresh")
        return 1
    port_path = project / "blood/port.blood"
    if not port_path.exists():
        print("bridge failed: blood/port.blood missing")
        return 1
    port_text = port_path.read_text()
    selected = getattr(args, "unit", None)
    if selected and selected not in state["units"]:
        print(f"bridge failed: unknown unit {selected}")
        return 1
    language = getattr(args, "language", None)
    exported = []
    skipped = {}
    for key in sorted(state["units"]):
        if selected and key != selected:
            continue
        info = state["units"][key]
        if language and info.get("backend", "python") != language:
            continue
        block = extract_function(port_text, info["blood_fn"])
        if block is None or normalize_block(block) == normalize_block(info["stub"]):
            skipped[key] = "stub not ported"
            continue
        if info.get("errors"):
            skipped[key] = "recorded exceptions need manual error handling"
            continue
        if re.search(r"\b(?:needs|fails)\s*\{", block):
            skipped[key] = "signatures with needs or fails clauses are not bridged"
            continue
        bridge_lists = {"list<i64>": "i64", "list<f64>": "f64", "list<bool>": "bool"}
        ret_type = info.get("return_type", "")
        arg_type_list = list(info.get("arg_types") or [])
        bridge_maps = {"map<str, i64>": ("i64", "c_int64"), "map<str, f64>": ("f64", "c_double"), "map<str, bool>": ("bool", "c_bool")}
        if ret_type not in BRIDGE_CTYPES and ret_type not in ("str", "list<str>") and ret_type not in bridge_lists and ret_type not in bridge_maps:
            skipped[key] = "C ABI bridge returns support i64, f64, bool, str, list<i64>, list<f64>, list<bool>, list<str> and numeric/bool string-keyed maps only"
            continue
        if any(btype not in BRIDGE_CTYPES and btype != "str" and btype not in bridge_lists and btype != "list<str>" and btype not in bridge_maps for btype in arg_type_list):
            skipped[key] = "C ABI bridge arguments support i64, f64, bool, str, list<i64>, list<f64>, list<bool>, list<str> and numeric/bool string-keyed maps only"
            continue
        exported.append(info)
    artifact_dir = project / ".blood-anything"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    bridge_source = [f"namespace {NAMESPACE}", ""]
    wrapper = [
        "import ctypes",
        "import pathlib",
        "",
        'LIB_PATH = pathlib.Path(__file__).with_name("' + ("libbridge.dylib" if sys.platform == "darwin" else "libbridge.so") + '")',
        "_lib = ctypes.CDLL(str(LIB_PATH))",
        "",
        "class BloodTrapError(RuntimeError):",
        "    pass",
        "",
        "def _check_trap(name):",
        '    trap = getattr(_lib, "blood_last_trap_code", None)',
        "    if trap is None:",
        "        return",
        "    trap.restype = ctypes.c_int32",
        "    code = trap()",
        "    if code:",
        '        raise BloodTrapError(f"blood trap {code} in {name}")',
        "",
    ]
    bridge_lists = {"list<i64>": ("i64", "c_int64"), "list<f64>": ("f64", "c_double"), "list<bool>": ("bool", "c_bool")}
    symbols = []
    for info in exported:
        stub = f"ba_{info['blood_fn']}"
        prefix = "_ba_"
        while any(name.startswith(prefix) for name in info["params"]):
            prefix = "_" + prefix
        ret = info["return_type"]
        str_ret = ret == "str"
        str_list_ret = ret == "list<str>"
        map_ret = bridge_maps.get(ret)
        list_ret = bridge_lists.get(ret)
        buffered_ret = str_ret or list_ret is not None or str_list_ret or map_ret is not None
        blood_params = []
        c_argtypes = []
        py_conversions = []
        py_call_args = []
        blood_setup = []
        call_parts = []
        for index, (name, btype) in enumerate(zip(info["params"], info["arg_types"])):
            if btype == "str":
                blood_params.append(f"p{index}: [u8]")
                py_conversions.append(f'    {prefix}data{index} = {name}.encode("utf-8") if isinstance({name}, str) else bytes({name})')
                py_call_args.extend([f"{prefix}data{index}", f"len({prefix}data{index})"])
                c_argtypes.extend(["ctypes.c_char_p", "ctypes.c_size_t"])
                blood_setup.append(f'    let s{index} = try {{ std.text.from_utf8_slice(p{index})? }} catch {{ std.Malformed {{ .. }} => "" }}')
                call_parts.append(f"s{index}")
            elif btype in bridge_lists:
                elem, ctype = bridge_lists[btype]
                blood_params.append(f"p{index}: [{elem}]")
                py_conversions.append(f"    {prefix}values{index} = list({name})")
                py_conversions.append(f"    {prefix}data{index} = (ctypes.{ctype} * len({prefix}values{index}))(*{prefix}values{index})")
                py_call_args.extend([f"{prefix}data{index}", f"len({prefix}data{index})"])
                c_argtypes.extend([f"ctypes.POINTER(ctypes.{ctype})", "ctypes.c_size_t"])
                blood_setup.extend([
                    f"    let v{index} = Vec.new<{elem}>()",
                    f"    for item{index} in p{index} {{",
                    f"        v{index}.push(item{index}.clone())",
                    "    }",
                ])
                call_parts.append(f"v{index}")
            elif btype == "list<str>":
                blood_params.append(f"p{index}: [u8]")
                blood_params.append(f"p{index}_lens: [u64]")
                py_conversions.append(f'    {prefix}parts{index} = [part.encode("utf-8") if isinstance(part, str) else bytes(part) for part in {name}]')
                py_conversions.append(f'    {prefix}data{index} = b"".join({prefix}parts{index})')
                py_conversions.append(f"    {prefix}buffer{index} = (ctypes.c_uint8 * max(len({prefix}data{index}), 1))(*{prefix}data{index})")
                py_conversions.append(f"    {prefix}lens{index} = (ctypes.c_uint64 * len({prefix}parts{index}))(*[len(part) for part in {prefix}parts{index}])")
                py_call_args.extend([f"{prefix}buffer{index}", f"len({prefix}data{index})", f"{prefix}lens{index}", f"len({prefix}lens{index})"])
                c_argtypes.extend(["ctypes.POINTER(ctypes.c_uint8)", "ctypes.c_size_t", "ctypes.POINTER(ctypes.c_uint64)", "ctypes.c_size_t"])
                blood_setup.extend([
                    f"    let v{index} = Vec.new<str>()",
                    f"    let off{index} = 0",
                    f"    for k{index} in 0..p{index}_lens.len() {{",
                    f"        let n{index} = p{index}_lens[k{index}]",
                    f'        let part{index} = try {{ std.text.from_utf8_slice(p{index}[off{index}..off{index} + n{index}])? }} catch {{ std.Malformed {{ .. }} => "" }}',
                    f"        v{index}.push(part{index})",
                    f"        off{index} = off{index} + n{index}",
                    "    }",
                ])
                call_parts.append(f"v{index}")
            elif btype in bridge_maps:
                elem, ctype = bridge_maps[btype]
                blood_params.append(f"p{index}: [u8]")
                blood_params.append(f"p{index}_lens: [u64]")
                blood_params.append(f"p{index}_values: [{elem}]")
                py_conversions.append(f"    {prefix}items{index} = list({name}.items())")
                py_conversions.append(f'    {prefix}keys{index} = [key.encode("utf-8") if isinstance(key, str) else bytes(key) for key, _ in {prefix}items{index}]')
                py_conversions.append(f'    {prefix}keydata{index} = b"".join({prefix}keys{index})')
                py_conversions.append(f"    {prefix}keybuffer{index} = (ctypes.c_uint8 * max(len({prefix}keydata{index}), 1))(*{prefix}keydata{index})")
                py_conversions.append(f"    {prefix}keylens{index} = (ctypes.c_uint64 * len({prefix}keys{index}))(*[len(key) for key in {prefix}keys{index}])")
                py_conversions.append(f"    {prefix}values{index} = (ctypes.{ctype} * len({prefix}items{index}))(*[value for _, value in {prefix}items{index}])")
                py_call_args.extend([f"{prefix}keybuffer{index}", f"len({prefix}keydata{index})", f"{prefix}keylens{index}", f"len({prefix}keylens{index})", f"{prefix}values{index}", f"len({prefix}values{index})"])
                c_argtypes.extend(["ctypes.POINTER(ctypes.c_uint8)", "ctypes.c_size_t", "ctypes.POINTER(ctypes.c_uint64)", "ctypes.c_size_t", f"ctypes.POINTER(ctypes.{ctype})", "ctypes.c_size_t"])
                blood_setup.extend([
                    f"    let m{index} = Map.new<str, {elem}>()",
                    f"    let off{index} = 0",
                    f"    for k{index} in 0..p{index}_lens.len() {{",
                    f"        let n{index} = p{index}_lens[k{index}]",
                    f'        let key{index} = try {{ std.text.from_utf8_slice(p{index}[off{index}..off{index} + n{index}])? }} catch {{ std.Malformed {{ .. }} => "" }}',
                    f"        m{index}.insert(key{index}, p{index}_values[k{index}])",
                    f"        off{index} = off{index} + n{index}",
                    "    }",
                ])
                call_parts.append(f"m{index}")
            else:
                blood_params.append(f"p{index}: {btype}")
                py_call_args.append(name)
                c_argtypes.append(BRIDGE_CTYPES[btype])
                call_parts.append(f"p{index}")
        if buffered_ret:
            if str_list_ret:
                blood_params.append("mut out: [u8]")
                blood_params.append("mut out_lens: [u64]")
                c_argtypes.extend(["ctypes.POINTER(ctypes.c_uint8)", "ctypes.c_size_t", "ctypes.POINTER(ctypes.c_uint64)", "ctypes.c_size_t"])
            elif map_ret is not None:
                map_elem, map_ctype = map_ret
                blood_params.append("mut out_keys: [u8]")
                blood_params.append("mut out_lens: [u64]")
                blood_params.append(f"mut out_values: [{map_elem}]")
                c_argtypes.extend(["ctypes.POINTER(ctypes.c_uint8)", "ctypes.c_size_t", "ctypes.POINTER(ctypes.c_uint64)", "ctypes.c_size_t", f"ctypes.POINTER(ctypes.{map_ctype})", "ctypes.c_size_t"])
            else:
                blood_params.append(f"mut out: [{'u8' if str_ret else list_ret[0]}]")
                c_argtypes.extend(["ctypes.POINTER(ctypes.c_uint8)" if str_ret else f"ctypes.POINTER(ctypes.{list_ret[1]})", "ctypes.c_size_t"])
        return_type_blood = "i64" if buffered_ret else ret
        bridge_source.append(f'@export("{stub}")')
        bridge_source.append(f"pub fn {stub}({', '.join(blood_params)}) -> {return_type_blood} {{")
        bridge_source.extend(blood_setup)
        if str_list_ret:
            bridge_source.append(f"    let result = {info['blood_fn']}({', '.join(call_parts)})")
            bridge_source.append("    let total: u64 = 0")
            bridge_source.append("    for i in 0..result.len() {")
            bridge_source.append("        total = total + result[i].len()")
            bridge_source.append("    }")
            bridge_source.append("    if result.len() > out_lens.len() || total > out.len() {")
            bridge_source.append("        return -(total + result.len()).to_i64()")
            bridge_source.append("    }")
            bridge_source.append("    let cursor: u64 = 0")
            bridge_source.append("    for i in 0..result.len() {")
            bridge_source.append("        out_lens[i] = result[i].len()")
            bridge_source.append("        for j in 0..result[i].len() {")
            bridge_source.append("            out[cursor] = result[i].byte(j)")
            bridge_source.append("            cursor = cursor + 1")
            bridge_source.append("        }")
            bridge_source.append("    }")
            bridge_source.append("    result.len().to_i64()")
        elif map_ret is not None:
            bridge_source.append(f"    let result = {info['blood_fn']}({', '.join(call_parts)})")
            bridge_source.append("    let entries = result.entries()")
            bridge_source.append("    let total: u64 = 0")
            bridge_source.append("    for i in 0..entries.len() {")
            bridge_source.append("        total = total + entries[i].0.len()")
            bridge_source.append("    }")
            bridge_source.append("    if entries.len() > out_lens.len() || entries.len() > out_values.len() || total > out_keys.len() {")
            bridge_source.append("        return -(total + entries.len()).to_i64()")
            bridge_source.append("    }")
            bridge_source.append("    let cursor: u64 = 0")
            bridge_source.append("    for i in 0..entries.len() {")
            bridge_source.append("        out_lens[i] = entries[i].0.len()")
            bridge_source.append("        out_values[i] = entries[i].1")
            bridge_source.append("        for j in 0..entries[i].0.len() {")
            bridge_source.append("            out_keys[cursor] = entries[i].0.byte(j)")
            bridge_source.append("            cursor = cursor + 1")
            bridge_source.append("        }")
            bridge_source.append("    }")
            bridge_source.append("    entries.len().to_i64()")
        elif buffered_ret:
            bridge_source.append(f"    let result = {info['blood_fn']}({', '.join(call_parts)})")
            bridge_source.append("    let needed = result.len()")
            bridge_source.append("    if needed > out.len() {")
            bridge_source.append("        return -needed.to_i64()")
            bridge_source.append("    }")
            bridge_source.append("    for i in 0..needed {")
            bridge_source.append("        out[i] = result.byte(i)" if str_ret else "        out[i] = result[i]")
            bridge_source.append("    }")
            bridge_source.append("    needed.to_i64()")
        else:
            bridge_source.append(f"    {info['blood_fn']}({', '.join(call_parts)})")
        bridge_source.append("}")
        bridge_source.append("")
        symbols.append(stub)
        py_signature = ", ".join(info["params"])
        wrapper.extend([
            f"_lib.{stub}.argtypes = [{', '.join(c_argtypes)}]",
            f"_lib.{stub}.restype = {'ctypes.c_int64' if buffered_ret else BRIDGE_CTYPES[ret]}",
            "",
            f"def {info['blood_fn']}({py_signature}):",
        ])
        wrapper.extend(py_conversions)
        if str_list_ret:
            wrapper.extend([
                f"    {prefix}bytes = 256",
                f"    {prefix}count = 32",
                "    while True:",
                f"        {prefix}buffer = (ctypes.c_uint8 * max({prefix}bytes, 1))()",
                f"        {prefix}lens = (ctypes.c_uint64 * max({prefix}count, 1))()",
                f"        {prefix}result = _lib.{stub}({', '.join(py_call_args + [prefix + 'buffer', prefix + 'bytes', prefix + 'lens', prefix + 'count'])} )".replace(" )", ")"),
                f'        _check_trap("{stub}")',
                f"        if {prefix}result < 0:",
                f"            {prefix}bytes = -{prefix}result",
                f"            {prefix}count = -{prefix}result",
                "            continue",
                f"        {prefix}out = []",
                f"        {prefix}offset = 0",
                f"        for {prefix}index in range({prefix}result):",
                f"            {prefix}length = {prefix}lens[{prefix}index]",
                f'            {prefix}out.append(bytes({prefix}buffer[{prefix}offset:{prefix}offset + {prefix}length]).decode("utf-8"))',
                f"            {prefix}offset += {prefix}length",
                f"        return {prefix}out",
            ])
        elif map_ret is not None:
            map_elem, map_ctype = map_ret
            wrapper.extend([
                f"    {prefix}bytes = 256",
                f"    {prefix}count = 32",
                "    while True:",
                f"        {prefix}keybuffer = (ctypes.c_uint8 * max({prefix}bytes, 1))()",
                f"        {prefix}keylens = (ctypes.c_uint64 * max({prefix}count, 1))()",
                f"        {prefix}valbuf = (ctypes.{map_ctype} * max({prefix}count, 1))()",
                f"        {prefix}result = _lib.{stub}({', '.join(py_call_args + [prefix + 'keybuffer', prefix + 'bytes', prefix + 'keylens', prefix + 'count', prefix + 'valbuf', prefix + 'count'])} )".replace(" )", ")"),
                f'        _check_trap("{stub}")',
                f"        if {prefix}result < 0:",
                f"            {prefix}bytes = -{prefix}result",
                f"            {prefix}count = -{prefix}result",
                "            continue",
                f"        {prefix}out = {{}}",
                f"        {prefix}offset = 0",
                f"        for {prefix}index in range({prefix}result):",
                f"            {prefix}length = {prefix}keylens[{prefix}index]",
                f'            {prefix}key = bytes({prefix}keybuffer[{prefix}offset:{prefix}offset + {prefix}length]).decode("utf-8")',
                f"            {prefix}out[{prefix}key] = {prefix}valbuf[{prefix}index]",
                f"            {prefix}offset += {prefix}length",
                f"        return {prefix}out",
            ])
        elif buffered_ret:
            buffer_ctype = "ctypes.c_uint8" if str_ret else f"ctypes.{list_ret[1]}"
            result_expr = f'bytes({prefix}buffer[:{prefix}result]).decode("utf-8")' if str_ret else f"list({prefix}buffer[:{prefix}result])"
            wrapper.extend([
                f"    {prefix}size = 256",
                "    while True:",
                f"        {prefix}buffer = ({buffer_ctype} * max({prefix}size, 1))()",
                f"        {prefix}result = _lib.{stub}({', '.join(py_call_args + [prefix + 'buffer', prefix + 'size'])})",
                f'        _check_trap("{stub}")',
                f"        if {prefix}result < 0:",
                f"            {prefix}size = -{prefix}result",
                "            continue",
                f"        return {result_expr}",
            ])
        else:
            wrapper.extend([
                f"    {prefix}result = _lib.{stub}({', '.join(py_call_args)})",
                f'    _check_trap("{stub}")',
                f"    return {prefix}result",
            ])
        wrapper.append("")
    if not exported:
        report = {"built": False, "exported": [], "skipped": skipped, "tool_version": __version__}
        if args.json:
            print(json.dumps(report, indent=2, sort_keys=True))
        else:
            print("bridge failed: no exportable units")
            for key, reason in skipped.items():
                print(f"skipped {key}: {reason}")
        return 1
    write_text(project / "blood/bridge.blood", "\n".join(bridge_source).rstrip() + "\n")
    bridge_manifest(project / "blood/package.blood", symbols)
    lib_name = "libbridge.dylib" if sys.platform == "darwin" else "libbridge.so"
    lib_path = artifact_dir / lib_name
    header_path = artifact_dir / "bridge.h"
    command = [blood_bin(), "build", ".", "--emit", "cdylib", "--emit-header", str(header_path), "-o", str(lib_path)]
    completed = subprocess.run(command, cwd=project / "blood", capture_output=True, text=True, timeout=args.timeout)
    if completed.returncode != 0:
        print("bridge failed: blood build rejected the bridge")
        print((completed.stderr or completed.stdout).strip())
        return 1
    write_text(artifact_dir / "bridge.py", "\n".join(wrapper).rstrip() + "\n")
    scalar_c = {"i64": "int64_t", "f64": "double", "bool": "bool"}
    rust_lines = ["#![allow(non_snake_case)]", "#[link(name = \"bridge\")]", "extern \"C\" {"]
    rust_wrappers = []
    go_lines = ["package bridge", "", "/*", "#cgo LDFLAGS: -L${SRCDIR} -lbridge", "#include \"bridge.h\"", "*/", "import \"C\"", ""]
    for info in exported:
        arg_types = info.get("arg_types") or []
        ret_type = info.get("return_type")
        if ret_type not in scalar_c or any(t not in scalar_c for t in arg_types):
            continue
        blood_fn = info["blood_fn"]
        params = [(name, btype) for name, btype in zip(info["params"], arg_types)]
        rust_args = ", ".join(f"{name}: {btype}" for name, btype in params)
        rust_call = ", ".join(name for name, _ in params)
        rust_lines.append(f"    fn ba_{blood_fn}({rust_args}) -> {ret_type};")
        rust_wrappers.append(f"pub fn {blood_fn}({rust_args}) -> {ret_type} {{ unsafe {{ ba_{blood_fn}({rust_call}) }} }}")
        go_name = "".join(part[:1].upper() + part[1:] for part in blood_fn.split("_") if part)
        c_args = ", ".join(f"C.{scalar_c[btype]}({name})" for name, btype in params)
        c_call = f"C.ba_{blood_fn}({c_args})"
        if ret_type == "bool":
            c_call = f"bool({c_call})"
        elif ret_type == "f64":
            c_call = f"float64({c_call})"
        else:
            c_call = f"int64({c_call})" if ret_type == "i64" else c_call
        go_args = ", ".join(f"{name} {('int64' if btype == 'i64' else 'float64' if btype == 'f64' else 'bool')}" for name, btype in params)
        go_lines.extend([f"func {go_name}({go_args}) {('int64' if ret_type == 'i64' else 'float64' if ret_type == 'f64' else 'bool')} {{", f"\treturn {c_call}", "}", ""])
    rust_lines.append("}")
    rust_lines.extend(rust_wrappers)
    write_text(artifact_dir / "bridge.rs", "\n".join(rust_lines) + "\n")
    write_text(artifact_dir / "bridge.go", "\n".join(go_lines).rstrip() + "\n")
    report = {"built": True, "library": str(lib_path), "module": str(artifact_dir / "bridge.py"), "rust": str(artifact_dir / "bridge.rs"), "go": str(artifact_dir / "bridge.go"), "exported": [info["blood_fn"] for info in exported], "skipped": skipped, "tool_version": __version__}
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"bridged {len(exported)} units: {', '.join(report['exported'])}")
        print(f"library {lib_path}")
        print(f"module {artifact_dir / 'bridge.py'}")
        for key, reason in skipped.items():
            print(f"skipped {key}: {reason}")
    return 0


def infer_contract_proposals(state):
    proposals = {}
    for key in sorted(state.get("units", {})):
        info = state["units"][key]
        if info.get("errors"):
            continue
        records = info.get("records") or []
        if not records:
            continue
        params = info.get("params") or [f"a{i}" for i in range(len(info.get("arg_types", [])))]
        requires = []
        ensures = []

        def is_int(value):
            return type(value) is int

        numeric_args = []
        for i, name in enumerate(params):
            vals = [r.get("args", [])[i] for r in records if len(r.get("args", [])) > i]
            if len(vals) == len(records) and vals and all(is_int(v) for v in vals):
                numeric_args.append((i, name, vals))
                requires.append(f"{name} >= {min(vals)}")
                requires.append(f"{name} <= {max(vals)}")
        for i, left, lvals in numeric_args:
            for j, right, rvals in numeric_args:
                if i == j:
                    continue
                pairs = list(zip(lvals, rvals))
                if all(a <= b for a, b in pairs) and any(a < b for a, b in pairs):
                    requires.append(f"{left} <= {right}")
                if all(a < b for a, b in pairs):
                    requires.append(f"{left} < {right}")
        results = [r.get("result") for r in records]
        if results and all(is_int(v) for v in results):
            ensures.append(f"r >= {min(results)}")
            ensures.append(f"r <= {max(results)}")
        requires = list(dict.fromkeys(requires))
        ensures = list(dict.fromkeys(ensures))
        if requires or ensures:
            proposals[key] = {
                "requires": requires,
                "ensures": ensures,
                "evidence": {"cases": len(records)},
                "review": "proposed; accept explicitly with contracts --accept",
            }
    return proposals


def contract_clause_list(value):
    if value is None:
        return []
    items = [value] if isinstance(value, str) else value
    return [item.strip() for item in items if isinstance(item, str) and item.strip()] if isinstance(items, list) else []


def contracts_gate_errors(project, state, port_text):
    path = Path(project) / STATE_DIR / "contracts.json"
    if not path.exists():
        return []
    try:
        spec = json.loads(path.read_text())
    except json.JSONDecodeError as error:
        return [f"contracts.json: {error}"]
    if not isinstance(spec, dict):
        return ["contracts.json must be an object"]
    errors = []
    for key, entry in sorted(spec.items()):
        if key not in state.get("units", {}):
            errors.append(f"{key}: unknown unit")
            continue
        if not isinstance(entry, dict):
            errors.append(f"{key}: contract entry must be an object")
            continue
        requires = contract_clause_list(entry.get("requires"))
        ensures = contract_clause_list(entry.get("ensures"))
        if not requires and not ensures:
            errors.append(f"{key}: no requires or ensures clauses")
            continue
        block = extract_function(port_text, state["units"][key].get("blood_fn", "")) or ""
        for clause in requires:
            if clause not in block:
                errors.append(f"{key}: requires clause missing from port: {clause}")
        for clause in ensures:
            if clause not in block:
                errors.append(f"{key}: ensures clause missing from port: {clause}")
    return errors


def gate_baseline_metrics(project, state):
    clauses = 0
    path = Path(project) / STATE_DIR / "contracts.json"
    if path.exists():
        try:
            spec = json.loads(path.read_text())
            if isinstance(spec, dict):
                for entry in spec.values():
                    if isinstance(entry, dict):
                        clauses += len(contract_clause_list(entry.get("requires"))) + len(contract_clause_list(entry.get("ensures")))
        except json.JSONDecodeError:
            pass
    units = state.get("units", {})
    return {
        "units": len(units),
        "cases": sum(len(info.get("records", [])) + len(info.get("errors", [])) for info in units.values()),
        "clauses": clauses,
    }


def load_gate_baseline(project, ref):
    candidate = Path(ref)
    if not candidate.is_absolute():
        candidate = Path(project) / candidate
    if candidate.is_file():
        data = json.loads(candidate.read_text())
        if isinstance(data, dict) and "units" in data and "cases" in data:
            return data
        if isinstance(data, dict) and isinstance(data.get("units"), dict):
            state = data
            return gate_baseline_metrics(project, state)
        raise ValueError("baseline file must contain gate metrics or state")
    root = subprocess.run(["git", "-C", str(project), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    dirname = root.stdout.strip() if root.returncode == 0 else str(project)
    rel = Path(project).resolve().relative_to(Path(dirname).resolve())
    blob = subprocess.run(["git", "-C", dirname, "show", f"{ref}:{(rel / STATE_DIR / STATE_FILE).as_posix()}"], capture_output=True, text=True)
    if blob.returncode != 0:
        raise ValueError(f"cannot read baseline {ref}: {blob.stderr.strip()}")
    state = json.loads(blob.stdout)
    metrics = gate_baseline_metrics(Path(dirname) / rel, state)
    contracts_blob = subprocess.run(["git", "-C", dirname, "show", f"{ref}:{(rel / STATE_DIR / 'contracts.json').as_posix()}"], capture_output=True, text=True)
    if contracts_blob.returncode == 0:
        try:
            spec = json.loads(contracts_blob.stdout)
            if isinstance(spec, dict):
                metrics["clauses"] = sum(len(contract_clause_list(e.get("requires"))) + len(contract_clause_list(e.get("ensures"))) for e in spec.values() if isinstance(e, dict))
        except json.JSONDecodeError:
            pass
    return metrics


def cmd_contracts(args):
    infer = bool(getattr(args, "infer", False))
    accept = getattr(args, "accept", None)
    if infer or accept is not None:
        project = Path(args.project).resolve()
        state = load_state(project)
        if state.get("schema") != SCHEMA:
            print("contracts failed: state schema is old; run transfuse --refresh")
            return 1
        spec_path = project / STATE_DIR / "contracts.json"
        if infer:
            proposals = infer_contract_proposals(state)
            out = getattr(args, "out", None)
            target = Path(out).resolve() if out else project / STATE_DIR / "contracts-proposed.json"
            write_text(target, json.dumps(proposals, indent=2, sort_keys=True) + "\n")
            if getattr(args, "json", False):
                print(json.dumps({"proposals": proposals, "out": str(target)}, indent=2, sort_keys=True))
            else:
                print(f"inferred contracts for {len(proposals)} units: {target}")
                for key, entry in proposals.items():
                    print(f"  {key}: {len(entry['requires'])} requires, {len(entry['ensures'])} ensures")
            return 0
        source = Path(accept) if accept else project / STATE_DIR / "contracts-proposed.json"
        if not source.is_absolute():
            source = (Path.cwd() / source) if (Path.cwd() / source).is_file() else project / source
        if not source.is_file():
            print(f"contracts failed: proposal file missing: {source}")
            return 1
        proposals = json.loads(source.read_text())
        if not isinstance(proposals, dict):
            print("contracts failed: proposals must map unit keys to contract objects")
            return 1
        spec = {}
        if spec_path.exists():
            try:
                spec = json.loads(spec_path.read_text())
            except json.JSONDecodeError as error:
                print(f"contracts failed: invalid JSON in {spec_path}: {error}")
                return 1
        if not isinstance(spec, dict):
            print("contracts failed: contracts.json must map unit keys to contract objects")
            return 1
        for key, entry in proposals.items():
            if not isinstance(entry, dict):
                continue
            current = spec.setdefault(key, {})
            current["requires"] = list(dict.fromkeys(contract_clause_list(current.get("requires")) + contract_clause_list(entry.get("requires"))))
            current["ensures"] = list(dict.fromkeys(contract_clause_list(current.get("ensures")) + contract_clause_list(entry.get("ensures"))))
        write_text(spec_path, json.dumps(spec, indent=2, sort_keys=True) + "\n")
        if not getattr(args, "json", False):
            print(f"accepted contracts for {len(proposals)} units into {spec_path}")
    project = Path(args.project).resolve()
    state = load_state(project)
    if state.get("schema") != SCHEMA:
        print("contracts failed: state schema is old; run transfuse --refresh")
        return 1
    port_path = project / "blood/port.blood"
    if not port_path.exists():
        print("contracts failed: blood/port.blood missing")
        return 1
    spec_path = project / STATE_DIR / "contracts.json"
    if not spec_path.exists():
        print(f"contracts failed: {spec_path} missing")
        print('example: {"app:clamp": {"requires": ["a1 <= a2"], "ensures": ["r >= a1 && r <= a2"]}}')
        return 1
    try:
        spec = json.loads(spec_path.read_text())
    except json.JSONDecodeError as error:
        print(f"contracts failed: invalid JSON in {spec_path}: {error}")
        return 1
    if not isinstance(spec, dict):
        print("contracts failed: contracts.json must map unit keys to contract objects")
        return 1
    port_text = port_path.read_text()
    applied = []
    skipped = {}

    def clean_clauses(value):
        if value is None:
            return []
        items = [value] if isinstance(value, str) else value
        if not isinstance(items, list):
            raise UnsupportedDraft("contract clauses must be strings or lists of strings")
        clauses = []
        for item in items:
            if not isinstance(item, str) or not item.strip():
                raise UnsupportedDraft("empty contract clause")
            clause = item.strip()
            if "\n" in clause or "{" in clause or "}" in clause:
                raise UnsupportedDraft("contract clause cannot contain newlines or braces")
            clauses.append(clause)
        return clauses

    for key in sorted(spec):
        if key not in state["units"]:
            skipped[key] = "unknown unit"
            continue
        info = state["units"][key]
        if info.get("errors"):
            skipped[key] = "fails clauses are not supported by contracts"
            continue
        entry = spec[key]
        if not isinstance(entry, dict):
            skipped[key] = "contract entry must be an object"
            continue
        try:
            requires = clean_clauses(entry.get("requires"))
            ensures = clean_clauses(entry.get("ensures"))
        except UnsupportedDraft as error:
            skipped[key] = error.reason
            continue
        if not requires and not ensures:
            skipped[key] = "no requires or ensures clauses"
            continue
        block = extract_function(port_text, info["blood_fn"])
        if block is None:
            skipped[key] = "function missing from port"
            continue
        body_start = function_body_index(block, 0)
        if body_start < 0:
            skipped[key] = "function body not found"
            continue
        args_text = ", ".join(f"{name}: {blood_type(btype)}" for name, btype in zip(info["params"], info["arg_types"]))
        signature = f"pub fn {info['blood_fn']}({args_text}) -> {blood_type(info['return_type'])}"
        lines = [signature]
        for clause in requires:
            lines.append(f"    requires {clause}")
        if ensures:
            expression = ensures[0] if len(ensures) == 1 else " && ".join(f"({clause})" for clause in ensures)
            lines.append(f"    ensures {{ r => {expression} }}")
        new_block = "\n".join(lines) + "\n" + block[body_start:]
        port_text = port_text.replace(block, new_block, 1)
        applied.append(key)
    port_path.write_text(port_text)
    if args.json:
        print(json.dumps({"applied": applied, "skipped": skipped, "tool_version": __version__}, indent=2, sort_keys=True))
    else:
        print(f"applied contracts to {len(applied)} units: {', '.join(applied) if applied else 'none'}")
        for key, reason in skipped.items():
            print(f"skipped {key}: {reason}")
    return 0


MCP_TOOLS = [
    {"name": "snippet", "description": "Record a pasted function from source text and return drafted Blood as JSON.", "inputSchema": {"type": "object", "properties": {"source": {"type": "string"}, "file": {"type": "string"}, "language": {"type": "string"}, "only": {"type": "string"}, "gate": {"type": "boolean"}, "timeout": {"type": "number"}, "out": {"type": "string"}}, "required": ["language"]}},
    {"name": "analyze", "description": "Return a ranked migration plan as JSON: unit status, readiness, case/error counts, skipped reasons and summary counts.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "adapter": {"type": "string"}, "language": {"type": "string"}, "status": {"type": "string"}, "ready": {"type": "boolean"}, "limit": {"type": "integer"}, "include": {"type": "string"}, "exclude": {"type": "string"}, "blocked": {"type": "boolean"}, "sort": {"type": "string"}, "summary_only": {"type": "boolean"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "profile", "description": "Profile a Python workload with cProfile and rank hot project functions as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "workload": {"type": "array", "items": {"type": "string"}}, "limit": {"type": "integer"}, "timeout": {"type": "number"}}, "required": ["project", "workload"]}},
    {"name": "worth_it", "description": "Estimate the speedup ceiling if the hottest project function became free, compared with a target.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "workload": {"type": "array", "items": {"type": "string"}}, "target": {"type": "number"}, "limit": {"type": "integer"}, "timeout": {"type": "number"}}, "required": ["project", "workload"]}},
    {"name": "report", "description": "Return a migration report as JSON: summary counts, coverage, last gate, skipped reasons and ranked unit rows.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "language": {"type": "string"}, "status": {"type": "string"}, "no_units": {"type": "boolean"}, "no_history": {"type": "boolean"}, "title": {"type": "string"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "projects", "description": "List child projects in a folder with unit counts, languages, recorded/skipped counts and mode as JSON.", "inputSchema": {"type": "object", "properties": {"folder": {"type": "string"}, "filter": {"type": "string"}, "sort": {"type": "string"}, "limit": {"type": "integer"}, "language": {"type": "string"}, "min_units": {"type": "integer"}, "summary": {"type": "boolean"}, "out": {"type": "string"}}, "required": ["folder"]}},
    {"name": "ci", "description": "Return the GitHub Actions workflow that runs blood-anything gate, or write it into the project.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "write": {"type": "boolean"}, "force": {"type": "boolean"}}, "required": ["project"]}},
    {"name": "languages", "description": "List built-in backends and adapter support as JSON.", "inputSchema": {"type": "object", "properties": {"check": {"type": "boolean"}}}},
    {"name": "bundle", "description": "Create a tar.gz archive of a project or list files inside an existing archive.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "out": {"type": "string"}, "list": {"type": "string"}}}},
    {"name": "selftest", "description": "Run the built-in selftest against the Blood compiler.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "bleed", "description": "Profile a workload and record only the hot functions it executes.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "unit": {"type": "string"}, "workload": {"type": "array", "items": {"type": "string"}}, "inputs": {"type": "string"}, "adapter": {"type": "string"}, "refresh": {"type": "boolean"}, "timeout": {"type": "number"}}, "required": ["project"]}},
    {"name": "setup", "description": "Install the agent skill and optionally merge .mcp.json into a project.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "write": {"type": "boolean"}, "check": {"type": "boolean"}}, "required": ["project"]}},
    {"name": "history", "description": "Return passing gate history from state as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "limit": {"type": "integer"}, "reverse": {"type": "boolean"}, "latest": {"type": "boolean"}, "count": {"type": "boolean"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "drift", "description": "Re-ask the original for every recorded input and report behavior changes as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "timeout": {"type": "number"}}, "required": ["project"]}},
    {"name": "cases", "description": "List recorded cases and errors from state as JSON, optionally filtered by unit.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "unit": {"type": "string"}, "errors": {"type": "boolean"}, "limit": {"type": "integer"}, "search": {"type": "string"}, "sort": {"type": "string"}, "result_type": {"type": "string"}, "summary_only": {"type": "boolean"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "contract", "description": "Return the SHA-256 manifest digest and file hashes for state, port, tests, sources and adapter.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "out": {"type": "string"}, "check": {"type": "string"}, "diff": {"type": "string"}}, "required": ["project"]}},
    {"name": "explain", "description": "Return offline guidance for a migration topic, or the topic list when omitted.", "inputSchema": {"type": "object", "properties": {"topic": {"type": "string"}, "search": {"type": "string"}, "count": {"type": "boolean"}}}},
    {"name": "next", "description": "Return the recommended next command and top-ranked unit from the analyze plan as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "language": {"type": "string"}, "status": {"type": "string"}, "all": {"type": "boolean"}, "limit": {"type": "integer"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "map", "description": "Return every unit with status, readiness, Blood function name, location, counts and skipped reason as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "language": {"type": "string"}, "status": {"type": "string"}, "ready": {"type": "boolean"}, "open": {"type": "boolean"}, "search": {"type": "string"}, "limit": {"type": "integer"}, "sort": {"type": "string"}, "errors": {"type": "boolean"}, "cases_min": {"type": "integer"}, "summary": {"type": "boolean"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "diff", "description": "Replay recorded cases against the port and return pass status, failures and diagnostics as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "timeout": {"type": "number"}, "unit": {"type": "string"}, "category": {"type": "string"}, "summary": {"type": "boolean"}, "failures_out": {"type": "string"}, "write_known_failures": {"type": "string"}, "known_failures": {"type": "string"}, "prune_known_failures": {"type": "string"}}, "required": ["project"]}},
    {"name": "rules", "description": "List, add, remove, clear, export, import or query project behavior rules stored in .blood-anything/rules.json.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "add": {"type": "string"}, "remove": {"type": "string"}, "clear": {"type": "boolean"}, "export": {"type": "string"}, "import": {"type": "string"}, "has": {"type": "string"}, "count": {"type": "boolean"}}, "required": ["project"]}},
    {"name": "confidence", "description": "Return the evidence/confidence summary as JSON: level and counts of units, records, errors, coverage and passing gates.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "min": {"type": "string"}, "units": {"type": "boolean"}}, "required": ["project"]}},
    {"name": "audit", "description": "Return migration health findings for stale, unported, unrecorded and skipped units.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "strict": {"type": "boolean"}, "summary_only": {"type": "boolean"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "obligations", "description": "List requires and ensures clauses from contracts.json as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "check": {"type": "boolean"}, "filter": {"type": "string"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "log", "description": "Return recent migration events from state as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "limit": {"type": "integer"}, "event": {"type": "string"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "verifier", "description": "Verify state schema, blood function names, parameter/type lengths and port files.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "canary", "description": "Check recorded cases are varied enough to catch wrong ports.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "unit": {"type": "string"}, "strict": {"type": "boolean"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "convert", "description": "Run transfuse, draft and gate on a project in one call and return combined JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "timeout": {"type": "number"}, "held_out": {"type": "integer"}, "seed": {"type": "integer"}, "inputs": {"type": "string"}, "only": {"type": "string"}, "adapter": {"type": "string"}, "refresh": {"type": "boolean"}}, "required": ["project"]}},
    {"name": "transfuse", "description": "Record every discoverable unit in a project and write state/port stubs as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "timeout": {"type": "number"}, "only": {"type": "string"}, "refresh": {"type": "boolean"}}, "required": ["project"]}},
    {"name": "scan", "description": "List discoverable functions across built-in languages without executing code.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "language": {"type": "string"}, "limit": {"type": "integer"}, "async_only": {"type": "boolean"}, "include": {"type": "string"}, "exclude": {"type": "string"}, "sort": {"type": "string"}, "summary": {"type": "boolean"}, "files": {"type": "boolean"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "context", "description": "Return project state as JSON: units, signatures, cases, errors, coverage, stale list, stubs remaining.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "unit": {"type": "string"}, "summary": {"type": "boolean"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "gate", "description": "Verify the Blood port against recorded, exception and held-out cases. Returns JSON report.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "held_out": {"type": "integer"}, "seed": {"type": "integer"}, "timeout": {"type": "number"}, "history": {"type": "boolean"}, "limit": {"type": "integer"}, "wasm": {"type": "boolean"}, "accept_known_failures": {"type": "integer"}, "base": {"type": "string"}, "junit": {"type": "string"}, "sarif": {"type": "string"}}, "required": ["project"]}},
    {"name": "ir", "description": "Return the migration IR as JSON: units with source metadata, signatures, cases, errors, skipped reasons and backend profile.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "bench", "description": "Compare process time of the original backend and the compiled Blood port as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "unit": {"type": "string"}, "runs": {"type": "integer"}, "timeout": {"type": "number"}, "all": {"type": "boolean"}}, "required": ["project"]}},
    {"name": "upgrade", "description": "Check an existing migration against the installed Blood compiler, report compatibility and diagnostics as JSON, and optionally apply safe repairs.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "repair": {"type": "boolean"}, "timeout": {"type": "number"}, "held_out": {"type": "integer"}, "seed": {"type": "integer"}, "wasm": {"type": "boolean"}}, "required": ["project"]}},
    {"name": "status", "description": "List each port unit as ported, stale, stub or missing.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "agent": {"type": "boolean"}, "language": {"type": "string"}, "strict": {"type": "boolean"}, "unit": {"type": "string"}, "sort": {"type": "string"}, "stale_only": {"type": "boolean"}, "summary_only": {"type": "boolean"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "coverage", "description": "Report which discovered functions are recorded, skipped or missing; optional fail_under (0-100) makes a lower percentage an error.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "fail_under": {"type": "number"}, "min_recorded": {"type": "integer"}, "max_skipped": {"type": "integer"}, "language": {"type": "string"}, "stale": {"type": "boolean"}, "missing": {"type": "boolean"}, "skipped": {"type": "boolean"}, "recorded": {"type": "boolean"}, "files": {"type": "boolean"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "draft", "description": "Auto-fill stubs with best-effort translated Blood drafts for supported Python functions.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "only": {"type": "string"}, "language": {"type": "string"}, "limit": {"type": "integer"}, "dry_run": {"type": "boolean"}}, "required": ["project"]}},
    {"name": "mutate", "description": "Run mutation testing on the Blood port and report surviving mutants.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "limit": {"type": "integer"}, "timeout": {"type": "number"}}, "required": ["project"]}},
    {"name": "doctor", "description": "Report Blood, Python, Node and C compiler availability as JSON.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "bridge", "description": "Build a shared library and Python ctypes wrapper calling the ported Blood functions.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "unit": {"type": "string"}, "language": {"type": "string"}, "timeout": {"type": "number"}}, "required": ["project"]}},
    {"name": "contracts", "description": "Infer, accept, or apply Blood requires/ensures clauses from contracts.json.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "infer": {"type": "boolean"}, "accept": {"type": "string"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "prove", "description": "Exhaustively check a bounded arithmetic claim over small integer assignments and return counterexample evidence as JSON.", "inputSchema": {"type": "object", "properties": {"claim": {"type": "string"}, "vars": {"type": "string"}, "range": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["claim"]}},
    {"name": "sync", "description": "Refresh recordings and draft new stubs while preserving hand-edited Blood functions as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "inputs": {"type": "string"}, "adapter": {"type": "string"}, "only": {"type": "string"}, "timeout": {"type": "number"}}, "required": ["project"]}},
    {"name": "export", "description": "Verify the gate and export a Blood bridge library/header (or entry binary) with SHA-256 manifest.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "out": {"type": "string"}, "binary": {"type": "boolean"}, "skip_gate": {"type": "boolean"}, "timeout": {"type": "number"}}, "required": ["project"]}},
    {"name": "jsonl_compare", "description": "Compare two arbitrary executables over a JSONL case protocol (args/stdin/exit/stdout/stderr).", "inputSchema": {"type": "object", "properties": {"cases": {"type": "string"}, "left": {"type": "string"}, "right": {"type": "string"}, "cwd": {"type": "string"}, "timeout": {"type": "number"}, "out": {"type": "string"}}, "required": ["cases", "left", "right"]}},
    {"name": "result", "description": "Page through recorded cases and errors with offset/limit pagination.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "unit": {"type": "string"}, "offset": {"type": "integer"}, "limit": {"type": "integer"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "pr_card", "description": "Render a concise Markdown PR review card with gate, coverage and confidence evidence.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "equiv", "description": "Compare two Blood ports or git refs on the recorded test suite and return equivalence evidence as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "left": {"type": "string"}, "right": {"type": "string"}, "timeout": {"type": "number"}}, "required": ["project", "left", "right"]}},
    {"name": "new", "description": "Start a spec-first Blood project with examples and rules before implementation.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "name": {"type": "string"}, "fn": {"type": "string"}, "params": {"type": "string"}, "returns": {"type": "string"}, "spec": {"type": "string"}, "examples": {"type": "string"}, "rules": {"type": "array", "items": {"type": "string"}}}, "required": ["project"]}},
    {"name": "spec", "description": "Check or approve a spec-first Blood project (approve requires failing tests against the empty stub).", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "action": {"type": "string", "enum": ["check", "approve"]}, "timeout": {"type": "number"}}, "required": ["project", "action"]}},
    {"name": "bench_sweep", "description": "Sweep batch/list sizes through the generated ctypes bridge and report per-call overhead as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "unit": {"type": "string"}, "sizes": {"type": "string"}, "repeats": {"type": "integer"}, "timeout": {"type": "number"}}, "required": ["project"]}},
    {"name": "fuzz", "description": "Run the gate with fresh seeded held-out inputs from the live original.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "cases": {"type": "integer"}, "seed": {"type": "integer"}, "timeout": {"type": "number"}, "journal": {"type": "string"}}, "required": ["project"]}},
]


def capture_call(func, *args, **kwargs):
    import contextlib
    import io
    buffer = io.StringIO()
    try:
        with contextlib.redirect_stdout(buffer):
            code = func(*args, **kwargs)
        return buffer.getvalue(), code != 0
    except SystemExit as error:
        return str(error), True


def mcp_tool_call(name, arguments, cwd):
    if name == "doctor":
        return capture_call(cmd_doctor, argparse.Namespace(json=True))
    if name == "languages":
        return capture_call(cmd_languages, argparse.Namespace(json=True, check=bool(arguments.get("check", False))))
    if name == "explain":
        return capture_call(cmd_explain, argparse.Namespace(topic=arguments.get("topic"), search=arguments.get("search"), count=bool(arguments.get("count", False)), json=True))
    if name == "projects":
        folder_arg = arguments.get("folder")
        if not isinstance(folder_arg, str) or not folder_arg:
            return "missing folder argument", True
        folder = Path(folder_arg)
        if not folder.is_absolute():
            folder = cwd / folder
        return capture_call(cmd_projects, argparse.Namespace(folder=str(folder.resolve()), json=True, filter=arguments.get("filter"), sort=arguments.get("sort"), limit=arguments.get("limit"), language=arguments.get("language"), min_units=arguments.get("min_units"), summary=bool(arguments.get("summary", False)), out=arguments.get("out")))
    if name == "snippet":
        source = arguments.get("source")
        file_arg = arguments.get("file")
        if (not isinstance(source, str) or not source.strip()) and isinstance(file_arg, str) and file_arg:
            file_path = Path(file_arg)
            if not file_path.is_absolute():
                file_path = cwd / file_path
            try:
                source = file_path.read_text()
            except OSError as error:
                return f"cannot read snippet file: {error}", True
        language = arguments.get("language")
        if not isinstance(source, str) or not source.strip() or not isinstance(language, str) or not language:
            return "missing source or language argument", True
        try:
            payload = snippet_payload(language, source, timeout=float(arguments.get("timeout", 60)), gate=bool(arguments.get("gate", False)), only=arguments.get("only"))
        except SystemExit as error:
            return str(error), True
        out = arguments.get("out")
        if isinstance(out, str) and out:
            target = Path(out).resolve()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(payload["blood"])
            payload["out"] = str(target)
        return json.dumps(payload, indent=2, sort_keys=True), False
    project_arg = arguments.get("project")
    if not isinstance(project_arg, str) or not project_arg:
        return "missing project argument", True
    project = Path(project_arg)
    if not project.is_absolute():
        project = cwd / project
    project = project.resolve()
    if name == "analyze":
        return capture_call(cmd_analyze, argparse.Namespace(project=str(project), adapter=arguments.get("adapter"), language=arguments.get("language"), status=arguments.get("status"), ready=bool(arguments.get("ready", False)), limit=arguments.get("limit"), include=arguments.get("include"), exclude=arguments.get("exclude"), blocked=bool(arguments.get("blocked", False)), sort=arguments.get("sort"), summary_only=bool(arguments.get("summary_only", False)), out=arguments.get("out"), json=True))
    if name == "profile":
        workload = list(arguments.get("workload") or [])
        if workload and workload[0] == "--":
            workload = workload[1:]
        return capture_call(cmd_profile, argparse.Namespace(project=str(project), workload=workload, limit=int(arguments.get("limit", 10)), timeout=float(arguments.get("timeout", 60)), json=True))
    if name == "worth_it":
        workload = list(arguments.get("workload") or [])
        if workload and workload[0] == "--":
            workload = workload[1:]
        return capture_call(cmd_worth_it, argparse.Namespace(project=str(project), workload=workload, target=float(arguments.get("target", 1.5)), limit=int(arguments.get("limit", 5)), timeout=float(arguments.get("timeout", 60)), json=True))
    if name == "report":
        return capture_call(cmd_report, argparse.Namespace(project=str(project), json=True, out=arguments.get("out"), language=arguments.get("language"), status=arguments.get("status"), no_units=bool(arguments.get("no_units", False)), no_history=bool(arguments.get("no_history", False)), title=arguments.get("title")))
    if name == "ci":
        return capture_call(cmd_ci, argparse.Namespace(project=str(project), write=bool(arguments.get("write", False)), force=bool(arguments.get("force", False))))
    if name == "bleed":
        workload = arguments.get("workload") or []
        if not isinstance(workload, list):
            return "workload must be a list of strings", True
        return capture_call(cmd_bleed, argparse.Namespace(project=str(project), unit=arguments.get("unit"), workload=[str(item) for item in workload], inputs=arguments.get("inputs"), adapter=arguments.get("adapter"), refresh=bool(arguments.get("refresh", False)), timeout=float(arguments.get("timeout", 120)), json=True))
    if name == "setup":
        return capture_call(cmd_setup, argparse.Namespace(project=str(project), write=bool(arguments.get("write", False)), check=bool(arguments.get("check", False))))
    if name == "bundle":
        return capture_call(cmd_bundle, argparse.Namespace(project=str(project), out=arguments.get("out"), list=arguments.get("list"), json=True))
    if name == "selftest":
        return capture_call(cmd_selftest, argparse.Namespace())
    if name == "history":
        return capture_call(cmd_history, argparse.Namespace(project=str(project), limit=int(arguments.get("limit", 10)), reverse=bool(arguments.get("reverse", False)), latest=bool(arguments.get("latest", False)), count=bool(arguments.get("count", False)), out=arguments.get("out"), json=True))
    if name == "drift":
        return capture_call(cmd_drift, argparse.Namespace(project=str(project), timeout=float(arguments.get("timeout", 60)), json=True))
    if name == "cases":
        return capture_call(cmd_cases, argparse.Namespace(project=str(project), unit=arguments.get("unit"), show=False, json=True, errors=bool(arguments.get("errors", False)), limit=arguments.get("limit"), search=arguments.get("search"), sort=arguments.get("sort"), result_type=arguments.get("result_type"), summary_only=bool(arguments.get("summary_only", False)), out=arguments.get("out")))
    if name == "contract":
        return capture_call(cmd_contract, argparse.Namespace(project=str(project), json=True, out=arguments.get("out"), check=arguments.get("check"), diff=arguments.get("diff")))
    if name == "next":
        return capture_call(cmd_next, argparse.Namespace(project=str(project), json=True, language=arguments.get("language"), status=arguments.get("status"), all=bool(arguments.get("all", False)), limit=arguments.get("limit"), out=arguments.get("out")))
    if name == "map":
        return capture_call(cmd_map, argparse.Namespace(project=str(project), json=True, language=arguments.get("language"), status=arguments.get("status"), ready=bool(arguments.get("ready", False)), open=bool(arguments.get("open", False)), search=arguments.get("search"), limit=arguments.get("limit"), sort=arguments.get("sort"), errors=bool(arguments.get("errors", False)), cases_min=arguments.get("cases_min"), summary=bool(arguments.get("summary", False)), out=arguments.get("out")))
    if name == "diff":
        return capture_call(cmd_diff, argparse.Namespace(project=str(project), timeout=float(arguments.get("timeout", 120)), unit=arguments.get("unit"), category=arguments.get("category"), summary=bool(arguments.get("summary", False)), failures_out=arguments.get("failures_out"), write_known_failures=arguments.get("write_known_failures"), known_failures=arguments.get("known_failures"), prune_known_failures=arguments.get("prune_known_failures"), json=True))
    if name == "rules":
        return capture_call(cmd_rules, argparse.Namespace(project=str(project), add=arguments.get("add"), remove=arguments.get("remove"), clear=bool(arguments.get("clear", False)), export=arguments.get("export"), import_path=arguments.get("import"), has=arguments.get("has"), count=bool(arguments.get("count", False)), json=True))
    if name == "confidence":
        return capture_call(cmd_confidence, argparse.Namespace(project=str(project), json=True, min=arguments.get("min"), units=bool(arguments.get("units", False))))
    if name == "audit":
        return capture_call(cmd_audit, argparse.Namespace(project=str(project), json=True, strict=bool(arguments.get("strict", False)), summary_only=bool(arguments.get("summary_only", False)), out=arguments.get("out")))
    if name == "obligations":
        return capture_call(cmd_obligations, argparse.Namespace(project=str(project), json=True, check=bool(arguments.get("check", False)), filter=arguments.get("filter"), out=arguments.get("out")))
    if name == "log":
        return capture_call(cmd_log, argparse.Namespace(project=str(project), limit=int(arguments.get("limit", 20)), event=arguments.get("event"), out=arguments.get("out"), json=True))
    if name == "verifier":
        return capture_call(cmd_verifier, argparse.Namespace(project=str(project), json=True, out=arguments.get("out")))
    if name == "canary":
        return capture_call(cmd_canary, argparse.Namespace(project=str(project), unit=arguments.get("unit"), strict=bool(arguments.get("strict", False)), out=arguments.get("out"), json=True))
    if name == "convert":
        return capture_call(cmd_convert, argparse.Namespace(project=str(project), inputs=arguments.get("inputs"), adapter=arguments.get("adapter"), refresh=bool(arguments.get("refresh", False)), timeout=float(arguments.get("timeout", 120)), only=arguments.get("only"), held_out=int(arguments.get("held_out", 8)), seed=int(arguments.get("seed", 0)), json=True))
    if name == "transfuse":
        return capture_call(cmd_transfuse, argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=bool(arguments.get("refresh", False)), only=arguments.get("only"), timeout=float(arguments.get("timeout", 60)), json=True))
    if name == "scan":
        units = scan_units(project)
        language = arguments.get("language")
        if isinstance(language, str) and language:
            units = [unit for unit in units if unit.get("language") == language]
        if arguments.get("async_only"):
            units = [unit for unit in units if unit.get("async")]
        include = arguments.get("include")
        exclude = arguments.get("exclude")
        if include or exclude:
            units = [unit for unit in units if (not include or include in f"{unit['key']} {unit.get('file') or ''}") and not (exclude and exclude in f"{unit['key']} {unit.get('file') or ''}")]
        sort_by = arguments.get("sort")
        if sort_by in ("key", "file", "language"):
            units = sorted(units, key=lambda unit: (str(unit.get(sort_by) or ""), unit.get("key") or ""))
        limit = arguments.get("limit")
        if isinstance(limit, int) and limit >= 0:
            units = units[:limit]
        adapter = adapter_command(project)
        payload = {"project": str(project), "adapter": bool(adapter), "summary": {"total": len(units), "async": sum(1 for u in units if u.get("async"))}, "tool_version": __version__}
        if arguments.get("files"):
            file_counts = {}
            for unit in units:
                path = unit.get("file") or "unknown"
                file_counts[path] = file_counts.get(path, 0) + 1
            payload["files"] = dict(sorted(file_counts.items()))
        if not arguments.get("summary"):
            payload["units"] = units
        out = arguments.get("out")
        if isinstance(out, str) and out:
            target = Path(out).resolve()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
            payload["out"] = str(target)
        return json.dumps(payload, indent=2), False
    if name == "ir":
        payload = build_ir(load_state(project))
        out = arguments.get("out")
        if isinstance(out, str) and out:
            target = Path(out).resolve()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
            payload["out"] = str(target)
        return json.dumps(payload, indent=2, sort_keys=True), False
    if name == "bench":
        return capture_call(cmd_bench, argparse.Namespace(
            project=str(project),
            unit=arguments.get("unit"),
            runs=int(arguments.get("runs", 3)),
            timeout=float(arguments.get("timeout", 120)),
            json=True,
            all=bool(arguments.get("all", False)),
        ))
    if name == "upgrade":
        return capture_call(cmd_upgrade, argparse.Namespace(
            project=str(project),
            repair=bool(arguments.get("repair", False)),
            json=True,
            timeout=float(arguments.get("timeout", 120)),
            held_out=int(arguments.get("held_out", 4)),
            seed=int(arguments.get("seed", 0)),
            wasm=bool(arguments.get("wasm", False)),
        ))
    if name == "context":
        payload = context_payload(project)
        unit = arguments.get("unit")
        if unit:
            if unit not in payload.get("units", {}):
                return f"context failed: unknown unit {unit}", True
            payload = dict(payload)
            payload["units"] = {unit: payload["units"][unit]}
        if arguments.get("summary"):
            payload = dict(payload)
            payload.pop("units", None)
            payload.pop("skipped", None)
        out = arguments.get("out")
        if isinstance(out, str) and out:
            target = Path(out).resolve()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
            payload["out"] = str(target)
        return json.dumps(payload, indent=2, sort_keys=True), False
    if name == "status":
        return capture_call(cmd_status, argparse.Namespace(project=str(project), json=True, agent=bool(arguments.get("agent", False)), language=arguments.get("language"), strict=bool(arguments.get("strict", False)), unit=arguments.get("unit"), sort=arguments.get("sort"), stale_only=bool(arguments.get("stale_only", False)), summary_only=bool(arguments.get("summary_only", False)), out=arguments.get("out")))
    if name == "coverage":
        return capture_call(cmd_coverage, argparse.Namespace(project=str(project), json=True, fail_under=arguments.get("fail_under"), min_recorded=arguments.get("min_recorded"), max_skipped=arguments.get("max_skipped"), language=arguments.get("language"), stale=bool(arguments.get("stale", False)), missing=bool(arguments.get("missing", False)), skipped=bool(arguments.get("skipped", False)), recorded=bool(arguments.get("recorded", False)), files=bool(arguments.get("files", False)), out=arguments.get("out")))
    if name == "draft":
        return capture_call(cmd_draft, argparse.Namespace(project=str(project), json=False, only=arguments.get("only"), language=arguments.get("language"), limit=arguments.get("limit"), dry_run=bool(arguments.get("dry_run", False))))
    if name == "mutate":
        return capture_call(cmd_mutate, argparse.Namespace(project=str(project), limit=int(arguments.get("limit", 30)), timeout=float(arguments.get("timeout", 120)), json=True))
    if name == "bridge":
        return capture_call(cmd_bridge, argparse.Namespace(project=str(project), json=True, timeout=float(arguments.get("timeout", 120)), unit=arguments.get("unit"), language=arguments.get("language")))
    if name == "contracts":
        return capture_call(cmd_contracts, argparse.Namespace(project=str(project), json=True, infer=bool(arguments.get("infer", False)), accept=arguments.get("accept"), out=arguments.get("out")))
    if name == "prove":
        return capture_call(cmd_prove, argparse.Namespace(claim=str(arguments.get("claim", "")), vars=str(arguments.get("vars", "a,b")), range=str(arguments.get("range", "3")), limit=int(arguments.get("limit", 200000)), json=True))
    if name == "sync":
        return capture_call(cmd_sync, argparse.Namespace(project=str(project), inputs=arguments.get("inputs"), adapter=arguments.get("adapter"), only=arguments.get("only"), timeout=float(arguments.get("timeout", 120)), json=True))
    if name == "export":
        out_arg = arguments.get("out")
        if isinstance(out_arg, str) and out_arg and not Path(out_arg).is_absolute():
            out_arg = str((cwd / out_arg).resolve())
        return capture_call(cmd_export, argparse.Namespace(project=str(project), out=out_arg, binary=bool(arguments.get("binary", False)), skip_gate=bool(arguments.get("skip_gate", False)), timeout=float(arguments.get("timeout", 120)), json=True))
    if name == "jsonl_compare":
        cases = arguments.get("cases")
        if not isinstance(cases, str) or not cases:
            return "missing cases argument", True
        cases_path = Path(cases)
        if not cases_path.is_absolute():
            cases_path = cwd / cases_path
        cwd_arg = arguments.get("cwd")
        return capture_call(cmd_jsonl_compare, argparse.Namespace(cases=str(cases_path), left=str(arguments.get("left", "")), right=str(arguments.get("right", "")), cwd=str((cwd / cwd_arg).resolve()) if isinstance(cwd_arg, str) and cwd_arg and not Path(cwd_arg).is_absolute() else cwd_arg, timeout=float(arguments.get("timeout", 30)), out=arguments.get("out"), json=True))
    if name == "result":
        return capture_call(cmd_result, argparse.Namespace(project=str(project), unit=arguments.get("unit"), offset=int(arguments.get("offset", 0)), limit=int(arguments.get("limit", 100)), out=arguments.get("out"), json=True))
    if name == "pr_card":
        return capture_call(cmd_pr_card, argparse.Namespace(project=str(project), out=arguments.get("out"), json=True))
    if name == "equiv":
        return capture_call(cmd_equiv, argparse.Namespace(project=str(project), left=str(arguments.get("left", "")), right=str(arguments.get("right", "")), timeout=float(arguments.get("timeout", 120)), json=True))
    if name == "new":
        spec_arg = arguments.get("spec")
        examples_arg = arguments.get("examples")
        if isinstance(spec_arg, str) and spec_arg and not Path(spec_arg).is_absolute():
            spec_arg = str((cwd / spec_arg).resolve())
        if isinstance(examples_arg, str) and examples_arg and not Path(examples_arg).is_absolute():
            examples_arg = str((cwd / examples_arg).resolve())
        rules = arguments.get("rules") or []
        if not isinstance(rules, list):
            rules = [str(rules)]
        return capture_call(cmd_new, argparse.Namespace(project=str(project), name=arguments.get("name"), fn=arguments.get("fn", "main"), params=arguments.get("params", ""), returns=arguments.get("returns", "i64"), spec=spec_arg, examples=examples_arg, rule=rules, json=True))
    if name == "spec":
        return capture_call(cmd_spec, argparse.Namespace(project=str(project), spec_command=str(arguments.get("action", "check")), timeout=float(arguments.get("timeout", 120)), json=True))
    if name == "bench_sweep":
        return capture_call(cmd_bench_sweep, argparse.Namespace(project=str(project), unit=arguments.get("unit"), sizes=str(arguments.get("sizes", "1,10,100")), repeats=int(arguments.get("repeats", 3)), timeout=float(arguments.get("timeout", 120)), json=True))
    if name == "fuzz":
        return capture_call(cmd_fuzz, argparse.Namespace(project=str(project), cases=int(arguments.get("cases", 64)), seed=int(arguments.get("seed", 0)), timeout=float(arguments.get("timeout", 120)), journal=arguments.get("journal"), json=True))
    if name == "gate":
        if arguments.get("history"):
            return capture_call(cmd_gate, argparse.Namespace(project=str(project), timeout=float(arguments.get("timeout", 120)), held_out=int(arguments.get("held_out", 8)), seed=int(arguments.get("seed", 0)), history=True, limit=int(arguments.get("limit", 10)), json=True, wasm=False))
        state = load_state(project)
        buffer = io.StringIO()
        import contextlib
        with contextlib.redirect_stdout(buffer):
            code = run_gate(project, state, timeout=float(arguments.get("timeout", 120)), held_out=int(arguments.get("held_out", 8)), seed=int(arguments.get("seed", 0)), as_json=True, wasm=bool(arguments.get("wasm", False)), accept_known_failures=int(arguments["accept_known_failures"]) if arguments.get("accept_known_failures") is not None else None, base=arguments.get("base"), junit=arguments.get("junit"), sarif=arguments.get("sarif"))
        return buffer.getvalue(), code != 0
    return f"unknown tool: {name}", True


def mcp_handle(request, cwd):
    method = request.get("method")
    req_id = request.get("id")
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}, "resources": {}, "prompts": {}}, "serverInfo": {"name": "blood-anything", "version": __version__}}}
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}
    if method == "resources/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"resources": [
            {"uri": f"blood-anything://docs/{name}", "name": name, "mimeType": "text/markdown", "description": f"Blood Anything documentation: {name}"}
            for name in ("reference.md", "how-it-works.md", "roadmap-research.md", "integrations.md")
        ]}}
    if method == "resources/read":
        params = request.get("params") or {}
        uri = str(params.get("uri", ""))
        name = uri.rsplit("/", 1)[-1]
        if not uri.startswith("blood-anything://docs/") or name not in ("reference.md", "how-it-works.md", "roadmap-research.md", "integrations.md"):
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": f"unknown resource: {uri}"}}
        doc_path = Path(__file__).resolve().parent / "docs" / name
        text = doc_path.read_text() if doc_path.is_file() else f"Documentation file {name} is not installed in this environment."
        return {"jsonrpc": "2.0", "id": req_id, "result": {"contents": [{"uri": uri, "mimeType": "text/markdown", "text": text}]}}
    if method == "prompts/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"prompts": [
            {"name": "migrate_project", "description": "Plan and verify a Blood migration for a project directory.", "arguments": [{"name": "project", "required": True}]},
            {"name": "review_pr", "description": "Summarize migration status and gate evidence as a PR review card.", "arguments": [{"name": "project", "required": True}]},
        ]}}
    if method == "prompts/get":
        params = request.get("params") or {}
        name = params.get("name")
        arguments = params.get("arguments") or {}
        project = arguments.get("project", ".")
        if name == "migrate_project":
            text = f"Use blood-anything status/analyze on {project}, then draft, gate (with --junit/--sarif when needed), and report the evidence. Never claim a verified port without a passing gate output."
        elif name == "review_pr":
            text = f"Run blood-anything pr-card {project} and blood-anything gate {project}; summarize changed units, test counts, stale/unported risks, and the exact gate summary."
        else:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": f"unknown prompt: {name}"}}
        return {"jsonrpc": "2.0", "id": req_id, "result": {"description": name, "messages": [{"role": "user", "content": {"type": "text", "text": text}}]}}
    if method == "tools/call":
        params = request.get("params") or {}
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            arguments = {}
        try:
            text, is_error = mcp_tool_call(name, arguments, cwd)
        except SystemExit as error:
            text, is_error = str(error), True
        except Exception as error:
            text, is_error = f"{type(error).__name__}: {error}", True
        return {"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": text}], "isError": bool(is_error)}}
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"method not found: {method}"}}


def cmd_mcp(args):
    cwd = Path.cwd()
    http_bind = getattr(args, "http", None)
    if http_bind:
        import http.server
        import socketserver
        bind = str(http_bind)
        if ":" in bind:
            host, port_text = bind.rsplit(":", 1)
            port = int(port_text)
        else:
            host, port = "127.0.0.1", int(bind)

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format, *values):
                return

            def _send_json(self, payload, status=200):
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path in ("/", "/health"):
                    return self._send_json({"name": "blood-anything", "version": __version__, "transport": "http+sse", "endpoints": {"mcp": "/mcp", "messages": "/messages", "sse": "/sse"}})
                if self.path == "/sse":
                    body = "event: endpoint\ndata: /mcp\n\nevent: message\ndata: " + json.dumps({"jsonrpc": "2.0", "method": "notifications/ready"}) + "\n\n"
                    raw = body.encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                self._send_json({"error": "not found"}, 404)

            def do_POST(self):
                if self.path not in ("/mcp", "/messages"):
                    return self._send_json({"error": "not found"}, 404)
                length = int(self.headers.get("Content-Length") or 0)
                try:
                    request = json.loads(self.rfile.read(length) or b"{}")
                    response = mcp_handle(request, cwd)
                except Exception as error:
                    return self._send_json({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(error)}}, 400)
                if response is None:
                    self.send_response(202)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                return self._send_json(response)

        server = socketserver.ThreadingTCPServer((host, port), Handler)
        server.allow_reuse_address = True
        actual_host, actual_port = server.server_address
        sys.stderr.write(f"blood-anything MCP HTTP listening on http://{actual_host}:{actual_port} (POST /mcp, GET /sse)\n")
        sys.stderr.flush()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
        return 0
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError as error:
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(error)}}
        else:
            response = mcp_handle(request, cwd)
        if response is not None:
            try:
                sys.stdout.write(json.dumps(response) + "\n")
                sys.stdout.flush()
            except BrokenPipeError:
                return 0
    return 0


class UnsupportedDraft(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def blood_interp(chunks):
    parts = ['"']
    for kind, value in chunks:
        if kind == "text":
            parts.append(value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t").replace("$", "$$"))
        else:
            parts.append("${" + value + "}")
    parts.append('"')
    return "".join(parts)


def signed_int_literal(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
        return node.value
    if (
        isinstance(node, ast.UnaryOp)
        and isinstance(node.op, ast.USub)
        and isinstance(node.operand, ast.Constant)
        and isinstance(node.operand.value, int)
        and not isinstance(node.operand.value, bool)
    ):
        return -node.operand.value
    return None


class PyTranslator:
    OPS = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Mod: "%"}
    CMP = {ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">="}

    def __init__(self, param_types, return_type, drop_first=0, fails=False, defaults=None, functions=None, constants=None):
        self.types = dict(param_types)
        self.params = {name for name in param_types if name != "__fn_name__"}
        self.ret = return_type
        self.declared = set()
        self.drop_first = drop_first
        self.fails = fails
        self.defaults = dict(defaults or {})
        self.functions = dict(functions or {})
        self.constants = dict(constants or {})

    def as_f64(self, node, code):
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            return f"{node.value}.0"
        if (
            isinstance(node, ast.UnaryOp)
            and isinstance(node.op, ast.USub)
            and isinstance(node.operand, ast.Constant)
            and isinstance(node.operand.value, int)
            and not isinstance(node.operand.value, bool)
        ):
            return f"-{node.operand.value}.0"
        return f"({code}.to_f64())"

    def strings_map_value(self, node):
        if isinstance(node, ast.Name) and node.id == "go_map_r":
            return "go_map_r"
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            value = node.value
            if value < 0:
                return f"(-{abs(value)}i64)"
            if 0 <= value <= 0x10FFFF and not (0xD800 <= value <= 0xDFFF):
                return f"({value}i64)"
        if (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub)
                and isinstance(node.operand, ast.Constant) and isinstance(node.operand.value, int)
                and not isinstance(node.operand.value, bool)):
            return f"(-{abs(node.operand.value)}i64)"
        raise UnsupportedDraft("unsupported strings.Map result")

    def coerce_return_constant(self, node, code, btype):
        if btype == "i64" and self.ret == "f64":
            value = None
            if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
                value = node.value
            elif (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub)
                    and isinstance(node.operand, ast.Constant) and isinstance(node.operand.value, int)
                    and not isinstance(node.operand.value, bool)):
                value = -node.operand.value
            if value is not None:
                return blood_literal(float(value)), "f64"
        return code, btype

    def return_value(self, node, code, btype):
        if isinstance(node, ast.Name) and node.id in self.params and (btype == "str" or btype.startswith(("list<", "map<"))):
            return f"{code}.clone()"
        return code

    def slice_bound(self, node):
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            if node.value < 0:
                raise UnsupportedDraft("negative slice bound")
            return f"{node.value}u64"
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant) and isinstance(node.operand.value, int) and not isinstance(node.operand.value, bool):
            raise UnsupportedDraft("negative slice bound")
        code, btype = self.expr(node)
        if btype != "i64":
            raise UnsupportedDraft("slice bound must be i64")
        return f"{code}.to_u64()"

    def expr(self, node):
        if isinstance(node, ast.Constant):
            value = node.value
            if value is None:
                raise UnsupportedDraft("unsupported nil value")
            if isinstance(value, bool):
                return ("true" if value else "false"), "bool"
            if isinstance(value, int):
                return str(value), "i64"
            if isinstance(value, float):
                return repr(value), "f64"
            if isinstance(value, str) and safe_str(value):
                return blood_literal(value), "str"
            raise UnsupportedDraft("unsupported constant")
        if isinstance(node, ast.Name):
            if node.id in self.types:
                return node.id, self.types[node.id]
            if node.id in self.constants:
                value = normalize_structured(self.constants[node.id])
                btype = type_name(value)
                if isinstance(value, dict) and isinstance(btype, str) and btype.startswith("map<str, ") and btype.endswith(">"):
                    inner = btype[9:-1]
                    if inner in ("i64", "f64", "bool", "str") and all(isinstance(key, str) for key in value) and all(type_name(item) == inner for item in value.values()):
                        lines = [f"let go_cm = Map.new<str, {blood_type(inner)}>()"]
                        for key, item in value.items():
                            item_code = blood_literal(item)
                            if inner == "str":
                                item_code += ".clone()"
                            lines.append(f"go_cm.insert({blood_literal(key)}, {item_code})")
                        return "({ " + "; ".join(lines) + "; go_cm })", btype
                if btype in ("i64", "f64", "str", "bool") or (isinstance(btype, str) and (btype.startswith("list<") or btype.startswith("map<"))):
                    return blood_literal(value), btype
            raise UnsupportedDraft(f"unknown name {node.id}")
        if isinstance(node, ast.UnaryOp):
            code, btype = self.expr(node.operand)
            if isinstance(node.op, ast.USub) and btype in ("i64", "f64"):
                return f"(-{code})", btype
            if isinstance(node.op, ast.UAdd) and btype in ("i64", "f64"):
                return code, btype
            if isinstance(node.op, ast.Not) and btype == "bool":
                return f"(!{code})", "bool"
            raise UnsupportedDraft("unsupported unary op")
        if isinstance(node, ast.BinOp):
            left, lt = self.expr(node.left)
            right, rt = self.expr(node.right)
            if isinstance(node.op, ast.Div):
                if lt not in ("i64", "f64") or rt not in ("i64", "f64"):
                    raise UnsupportedDraft("unsupported division")
                l = f"({left}.to_f64())" if lt == "i64" else left
                r = f"({right}.to_f64())" if rt == "i64" else right
                return f"({l} / {r})", "f64"
            if isinstance(node.op, ast.Pow):
                if lt not in ("i64", "f64") or rt not in ("i64", "f64") or (lt == "i64" and rt == "i64"):
                    raise UnsupportedDraft("unsupported power operands")
                l = self.as_f64(node.left, left) if lt == "i64" else left
                r = self.as_f64(node.right, right) if rt == "i64" else right
                return f"std.f64.pow({l}, {r})", "f64"
            if isinstance(node.op, ast.Mult) and lt == "str" and rt == "i64":
                count = f"{right}i64" if isinstance(node.right, ast.Constant) and isinstance(node.right.value, int) else right
                return f"(if {count} <= 0 {{ \"\" }} else {{ std.text.repeat({left}, {count}.to_u64()) }})", "str"
            if isinstance(node.op, ast.Mult) and lt == "i64" and rt == "str":
                count = f"{left}i64" if isinstance(node.left, ast.Constant) and isinstance(node.left.value, int) else left
                return f"(if {count} <= 0 {{ \"\" }} else {{ std.text.repeat({right}, {count}.to_u64()) }})", "str"
            if isinstance(node.op, ast.Add) and lt == "str" and rt == "str":
                chunks = []
                self.string_chunks(node.left, chunks)
                self.string_chunks(node.right, chunks)
                return blood_interp(chunks), "str"
            op = self.OPS.get(type(node.op))
            if not op:
                bitwise = {ast.LShift: "<<", ast.RShift: ">>", ast.BitAnd: "&", ast.BitOr: "|", ast.BitXor: "^"}
                if type(node.op) in bitwise:
                    if lt != "i64" or rt != "i64":
                        raise UnsupportedDraft("bitwise operands must be i64")
                    return f"({left} {bitwise[type(node.op)]} {right})", "i64"
                raise UnsupportedDraft("unsupported binary op")
            if lt == rt and lt in ("i64", "f64"):
                return f"({left} {op} {right})", lt
            if lt in ("i64", "f64") and rt in ("i64", "f64") and op in ("+", "-", "*"):
                l = f"({left}.to_f64())" if lt == "i64" else left
                r = f"({right}.to_f64())" if rt == "i64" else right
                return f"({l} {op} {r})", "f64"
            raise UnsupportedDraft("unsupported binary operand types")
        if isinstance(node, ast.BoolOp):
            op = "&&" if isinstance(node.op, ast.And) else "||"
            parts = []
            for value in node.values:
                code, btype = self.expr(value)
                if btype != "bool":
                    raise UnsupportedDraft("unsupported boolean operand")
                parts.append(code)
            return "(" + f" {op} ".join(parts) + ")", "bool"
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.In, ast.NotIn)):
            left_code, left_type = self.expr(node.left)
            right_code, right_type = self.expr(node.comparators[0])
            container = right_type if isinstance(right_type, str) else ""
            if container.startswith("map<str, ") and container.endswith(">") and left_type == "str":
                arg = left_code
            elif container.startswith("list<") and container.endswith(">") and left_type == container[5:-1]:
                arg = f"{left_code}.clone()" if left_type == "str" else left_code
            elif container == "str" and left_type == "str":
                arg = left_code
            else:
                raise UnsupportedDraft("unsupported membership test")
            test = f"{right_code}.contains({arg})"
            return (test if isinstance(node.ops[0], ast.In) else f"(!{test})"), "bool"
        if isinstance(node, ast.Compare):
            left_node = node.left
            chunks = []
            prev_code, prev_type = self.expr(left_node)
            prev_node = left_node
            for op, comparator in zip(node.ops, node.comparators):
                sym = self.CMP.get(type(op))
                if not sym:
                    raise UnsupportedDraft("unsupported comparison")
                if isinstance(comparator, ast.Constant) and comparator.value is None:
                    if prev_type != "bool":
                        raise UnsupportedDraft("unsupported nil value")
                    right_code, right_type = "true", "bool"
                else:
                    right_code, right_type = self.expr(comparator)
                if prev_type != right_type:
                    if not ({prev_type, right_type} <= {"i64", "f64"}):
                        raise UnsupportedDraft("comparison type mismatch")
                    if prev_type == "i64" and right_type == "f64":
                        prev_code = self.as_f64(prev_node, prev_code)
                    elif prev_type == "f64" and right_type == "i64":
                        right_code = self.as_f64(comparator, right_code)
                    prev_type = "f64"
                    right_type = "f64"
                chunks.append(f"({prev_code} {sym} {right_code})")
                prev_code, prev_type, prev_node = right_code, right_type, comparator
            return ("(" + " && ".join(chunks) + ")" if len(chunks) > 1 else chunks[0]), "bool"
        if isinstance(node, ast.IfExp):
            cond_code, cond_type = self.expr(node.test)
            if cond_type != "bool":
                raise UnsupportedDraft("if condition is not bool")
            a_code, a_type = self.expr(node.body)
            b_code, b_type = self.expr(node.orelse)
            if a_type != b_type:
                raise UnsupportedDraft("if branch type mismatch")
            return f"(if {cond_code} {{ {a_code} }} else {{ {b_code} }})", a_type
        if isinstance(node, ast.JoinedStr):
            chunks = []
            self.string_chunks(node, chunks)
            return blood_interp(chunks), "str"
        if isinstance(node, ast.Call):
            return self.call(node)
        if isinstance(node, ast.List):
            if not node.elts:
                if isinstance(self.ret, str) and self.ret.startswith("list<"):
                    return f"Vec.new<{blood_type(self.ret[5:-1])}>()", self.ret
                raise UnsupportedDraft("empty list type is unknown")
            parts = [self.expr(element) for element in node.elts]
            inner = parts[0][1]
            if inner.startswith("list<") or any(btype != inner for _, btype in parts):
                raise UnsupportedDraft("unsupported list element types")
            codes = []
            for (code, _btype), element in zip(parts, node.elts):
                if inner == "str" and not isinstance(element, ast.Constant):
                    code = f"{code}.clone()"
                codes.append(code)
            return "[" + ", ".join(codes) + "]", f"list<{inner}>"
        if isinstance(node, ast.Tuple):
            if len(node.elts) < 2:
                raise UnsupportedDraft("tuple literals need at least two elements")
            parts = []
            types = []
            for elt in node.elts:
                code, btype = self.expr(elt)
                if btype not in ("i64", "f64", "str", "bool"):
                    raise UnsupportedDraft("unsupported tuple element type")
                if btype == "str" and isinstance(elt, ast.Name):
                    code = f"{code}.clone()"
                parts.append(code)
                types.append(btype)
            return "(" + ", ".join(parts) + ")", "tuple<" + ", ".join(types) + ">"
        if isinstance(node, ast.Subscript):
            if isinstance(node.slice, ast.Slice):
                base_code, base_type = self.expr(node.value)
                if node.slice.step is not None:
                    raise UnsupportedDraft("list slicing is unsupported")
                lower = "0u64" if node.slice.lower is None else self.slice_bound(node.slice.lower)
                upper = f"{base_code}.len()" if node.slice.upper is None else self.slice_bound(node.slice.upper)
                if base_type == "str":
                    return f"({base_code}[{lower}..{upper}].clone())", "str"
                if isinstance(base_type, str) and base_type.startswith("list<") and base_type.endswith(">"):
                    return f"({base_code}[{lower}..{upper}].to_vec())", base_type
                raise UnsupportedDraft("list slicing is unsupported")
            base_code, base_type = self.expr(node.value)
            if base_type == "str":
                index_code, index_type = self.expr(node.slice)
                if index_type != "i64":
                    raise UnsupportedDraft("str index must be i64")
                if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, int) and not isinstance(node.slice.value, bool) and node.slice.value < 0:
                    raise UnsupportedDraft("negative str index")
                index_code = f"{node.slice.value}u64" if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, int) and not isinstance(node.slice.value, bool) else f"{index_code}.to_u64()"
                return f"({base_code}.byte({index_code}).to_i64())", "i64"
            if isinstance(base_type, str) and base_type.startswith("map<str, ") and base_type.endswith(">"):
                key_code, key_type = self.expr(node.slice)
                if key_type != "str":
                    raise UnsupportedDraft("map key must be str")
                inner = base_type[9:-1]
                zero = {"i64": "0", "f64": "0.0", "bool": "false", "str": "\"\""}.get(inner)
                if zero is None:
                    raise UnsupportedDraft("unsupported map subscript type")
                if inner == "str":
                    return f"({base_code}.get({key_code}) ?? {zero}).clone()", inner
                return f"({base_code}.get({key_code}) ?? {zero})", inner
            parts = tuple_parts(base_type)
            if parts is not None:
                if not isinstance(node.value, ast.Name) or not (isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, int) and not isinstance(node.slice.value, bool)):
                    raise UnsupportedDraft("tuple index must be a constant integer on a parameter")
                index = node.slice.value
                if not 0 <= index < len(parts):
                    raise UnsupportedDraft("tuple index out of range")
                part_type = parts[index]
                code = f"{base_code}.{index}"
                if part_type == "str":
                    code = f"{code}.clone()"
                return code, part_type
            if not (base_type.startswith("list<") and base_type.endswith(">")):
                raise UnsupportedDraft("unsupported subscript target")
            negative = (
                isinstance(node.slice, ast.Constant)
                and isinstance(node.slice.value, int)
                and not isinstance(node.slice.value, bool)
                and node.slice.value < 0
            ) or (
                isinstance(node.slice, ast.UnaryOp)
                and isinstance(node.slice.op, ast.USub)
                and isinstance(node.slice.operand, ast.Constant)
                and isinstance(node.slice.operand.value, int)
                and not isinstance(node.slice.operand.value, bool)
            )
            if negative:
                raise UnsupportedDraft("negative list index")
            index_code, index_type = self.expr(node.slice)
            if index_type != "i64":
                raise UnsupportedDraft("list index must be i64")
            if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, int) and not isinstance(node.slice.value, bool):
                index_code = f"{node.slice.value}u64"
            else:
                index_code = f"{index_code}.to_u64()"
            if base_type[5:-1] == "str":
                return f"({base_code}[{index_code}].clone())", "str"
            return f"({base_code}[{index_code}])", base_type[5:-1]
        raise UnsupportedDraft(f"unsupported expression {type(node).__name__}")

    def string_chunks(self, node, chunks):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and safe_str(node.value):
            chunks.append(("text", node.value))
            return
        if isinstance(node, ast.Name) and node.id in self.constants and isinstance(self.constants[node.id], str) and safe_str(self.constants[node.id]):
            chunks.append(("text", self.constants[node.id]))
            return
        if isinstance(node, ast.JoinedStr):
            for value in node.values:
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    chunks.append(("text", value.value))
                elif isinstance(value, ast.FormattedValue) and value.format_spec is None and value.conversion in (-1, 115):
                    code, btype = self.expr(value.value)
                    if btype not in ("i64", "f64", "str", "bool"):
                        raise UnsupportedDraft("unsupported f-string value")
                    chunks.append(("expr", code))
                else:
                    raise UnsupportedDraft("unsupported f-string part")
            return
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            self.string_chunks(node.left, chunks)
            self.string_chunks(node.right, chunks)
            return
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "str" and len(node.args) == 1 and not node.keywords:
            code, btype = self.expr(node.args[0])
            if btype == "i64":
                chunks.append(("expr", code))
                return
            full_code, full_type = self.expr(node)
            if full_type != "str":
                raise UnsupportedDraft("str() conversion supports i64 only")
            chunks.append(("expr", full_code))
            return
        code, btype = self.expr(node)
        if btype != "str":
            raise UnsupportedDraft("string concatenation needs str operands")
        chunks.append(("expr", code))

    def call(self, node):
        if (
            isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "math"
            and "math" not in self.types
            and len(node.args) in (1, 2)
            and not node.keywords
        ):
            method = node.func.attr
            if method == "pow" and len(node.args) == 2:
                return self.expr(ast.BinOp(left=node.args[0], op=ast.Pow(), right=node.args[1]))
            if method == "hypot" and len(node.args) == 2:
                a, b = node.args
                sq = lambda v: ast.BinOp(left=v, op=ast.Mult(), right=v)
                return self.expr(ast.Call(func=ast.Name(id="sqrt", ctx=ast.Load()), args=[ast.BinOp(left=sq(a), op=ast.Add(), right=sq(b))], keywords=[]))
            if method == "atan2" and len(node.args) == 2:
                return self.expr(ast.Call(func=ast.Name(id="atan2", ctx=ast.Load()), args=node.args, keywords=[]))
            if len(node.args) != 1:
                raise UnsupportedDraft(f"unsupported math.{method}")
            code, btype = self.expr(node.args[0])
            if method in ("floor", "ceil") and btype in ("i64", "f64"):
                if btype == "i64":
                    return code, "i64"
                return f"({code}.{method}().to_i64())", "i64"
            if method == "sqrt" and btype in ("i64", "f64"):
                value = code if btype == "f64" else f"({code}.to_f64())"
                return f"({value}.sqrt())", "f64"
            if method in ("sin", "cos", "tan") and btype in ("i64", "f64"):
                value = code if btype == "f64" else f"({code}.to_f64())"
                return f"({value}.{method}())", "f64"
            if method in ("exp", "log", "log2") and btype in ("i64", "f64"):
                value = code if btype == "f64" else f"({code}.to_f64())"
                mapped = "ln" if method == "log" else method
                return f"({value}.{mapped}())", "f64"
            if method == "trunc" and btype in ("i64", "f64"):
                return (code if btype == "i64" else f"({code}.to_i64())"), "i64"
            if method == "fabs" and btype in ("i64", "f64"):
                value = code if btype == "f64" else f"({code}.to_f64())"
                return f"(if {value} < 0.0 {{ (-{value}) }} else {{ {value} }})", "f64"
            raise UnsupportedDraft(f"unsupported math.{method}")
        if isinstance(node.func, ast.Name):
            name = node.func.id
            if name == "__go_byte" and len(node.args) == 1 and not node.keywords:
                code, btype = self.expr(node.args[0])
                if btype == "i64":
                    return f"(({code}) & 255i64)", "i64"
                if btype == "f64":
                    return f"(({code}.to_i64()) & 255i64)", "i64"
                raise UnsupportedDraft("byte conversion needs integer")
            if name == "__go_rune" and len(node.args) == 1 and not node.keywords:
                code, btype = self.expr(node.args[0])
                if btype == "i64":
                    base = "(" + code + ")"
                elif btype == "f64":
                    base = "(" + code + ".to_i64())"
                else:
                    raise UnsupportedDraft("rune conversion needs integer")
                return (
                    "{\n"
                    "    let go_rune_t: i64 = " + base + " & 4294967295i64\n"
                    "    (if go_rune_t >= 2147483648i64 { go_rune_t - 4294967296i64 } else { go_rune_t })\n"
                    "}",
                    "i64",
                )
            if name == "__go_runes" and len(node.args) == 1 and not node.keywords:
                s_code, s_type = self.expr(node.args[0])
                if s_type != "str":
                    raise UnsupportedDraft("[]rune conversion needs str input")
                return (
                    "({\n"
                    f"    let go_ru_s: str = ({s_code}).clone()\n"
                    "    let go_ru_out = Vec.new<i64>()\n"
                    "    for go_ru_ch in go_ru_s.chars() {\n"
                    "        let go_ru_u: u32 = go_ru_ch\n"
                    "        go_ru_out.push(go_ru_u.to_i64())\n"
                    "    }\n"
                    "    go_ru_out\n"
                    "})",
                    "list<i64>",
                )
            if name == "__go_strings_map" and len(node.args) == 1 and not node.keywords and hasattr(node, "go_map_cases"):
                s_code, s_type = self.expr(node.args[0])
                if s_type != "str":
                    raise UnsupportedDraft("strings.Map needs str input")
                if "go_map_r" in self.types:
                    raise UnsupportedDraft("nested strings.Map")
                saved_types = dict(self.types)
                saved_declared = set(self.declared)
                self.types["go_map_r"] = "i64"
                try:
                    translated_cases = []
                    for cond_node, val_node in node.go_map_cases:
                        cond_code, cond_type = self.expr(cond_node)
                        if cond_type != "bool":
                            raise UnsupportedDraft("strings.Map condition must be bool")
                        translated_cases.append((cond_code, self.strings_map_value(val_node)))
                    default_code = self.strings_map_value(node.go_map_default)
                finally:
                    self.types = saved_types
                    self.declared = saved_declared
                result = default_code
                for cond_code, val_code in reversed(translated_cases):
                    result = f"(if {cond_code} {{ {val_code} }} else {{ {result} }})"
                lines = [
                    "{",
                    "    let go_sm_s: str = (" + s_code + ").clone()",
                    "    let go_sm_out = std.bytes.Bytes.new()",
                    "    for go_sm_ch in go_sm_s.chars() {",
                    "        let go_sm_u: u32 = go_sm_ch",
                    "        let go_map_r: i64 = go_sm_u.to_i64()",
                    "        let go_sm_res: i64 = " + result,
                    "        if go_sm_res >= 0i64 {",
                    '            let go_sm_buf = ""',
                    "            std.text.push_char(mut go_sm_buf, std.text.Char(go_sm_res.to_u32()))",
                    "            go_sm_out.push_str(go_sm_buf)",
                    "        }",
                    "    }",
                    '    go_sm_out.to_str() ?? ""',
                    "}",
                ]
                return "(" + "\n".join(lines) + ")", "str"
            if name == "__go_replacer" and len(node.args) >= 3 and len(node.args) % 2 == 1 and not node.keywords:
                x_code, x_type = self.expr(node.args[0])
                if x_type != "str":
                    raise UnsupportedDraft("strings.NewReplacer needs str input")
                pairs = []
                for index in range(1, len(node.args), 2):
                    o_code, o_type = self.expr(node.args[index])
                    n_code, n_type = self.expr(node.args[index + 1])
                    if o_type != "str" or n_type != "str":
                        raise UnsupportedDraft("strings.NewReplacer needs str pairs")
                    old_node = node.args[index]
                    if isinstance(old_node, ast.Constant) and old_node.value == "":
                        raise UnsupportedDraft("unsupported empty NewReplacer old")
                    pairs.append((o_code, n_code))
                lines = [
                    "{",
                    "    let go_rp_s: str = (" + x_code + ").clone()",
                    "    let go_rp_out = std.bytes.Bytes.new()",
                    "    let go_rp_pos: i64 = 0",
                    "    let go_rp_len: i64 = go_rp_s.len().to_i64()",
                ]
                for index, (o_code, n_code) in enumerate(pairs):
                    lines.append(f"    let go_rp_o{index}: str = ({o_code}).clone()")
                    lines.append(f"    let go_rp_n{index}: str = ({n_code}).clone()")
                lines.append("    while go_rp_pos < go_rp_len {")
                lines.append("        let go_rp_next: i64 = -1")
                lines.append('        let go_rp_new: str = ""')
                for index in range(len(pairs)):
                    lines.append(
                        f"        if go_rp_next < 0 && go_rp_pos + go_rp_o{index}.len().to_i64() <= go_rp_len && go_rp_s.is_char_boundary(go_rp_pos.to_u64() + go_rp_o{index}.len()) && go_rp_s[go_rp_pos.to_u64()..(go_rp_pos.to_u64() + go_rp_o{index}.len())].clone() == go_rp_o{index} {{ go_rp_next = go_rp_pos + go_rp_o{index}.len().to_i64(); go_rp_new = go_rp_n{index}.clone() }}"
                    )
                lines.extend([
                    "        if go_rp_next >= 0 {",
                    "            if go_rp_new.len() > 0u64 { go_rp_out.push_str(go_rp_new) }",
                    "            go_rp_pos = go_rp_next",
                    "        } else {",
                    "            let go_rp_j: i64 = go_rp_pos + 1",
                    "            while go_rp_j < go_rp_len && !go_rp_s.is_char_boundary(go_rp_j.to_u64()) { go_rp_j = go_rp_j + 1 }",
                    "            go_rp_out.push_str(go_rp_s[go_rp_pos.to_u64()..go_rp_j.to_u64()].clone())",
                    "            go_rp_pos = go_rp_j",
                    "        }",
                    "    }",
                    '    go_rp_out.to_str() ?? ""',
                    "}",
                ])
                return "(" + "\n".join(lines) + ")", "str"
            if name == "__go_div" and len(node.args) == 2 and not node.keywords:
                left, lt = self.expr(node.args[0])
                right, rt = self.expr(node.args[1])
                if lt == "i64" and rt == "i64":
                    return f"({left} / {right})", "i64"
                if lt in ("i64", "f64") and rt in ("i64", "f64"):
                    l = f"({left}.to_f64())" if lt == "i64" else left
                    r = f"({right}.to_f64())" if rt == "i64" else right
                    return f"({l} / {r})", "f64"
                raise UnsupportedDraft("unsupported division")
            if name == "__go_index_byte" and len(node.args) == 2 and not node.keywords:
                s_code, s_type = self.expr(node.args[0])
                c_code, c_type = self.expr(node.args[1])
                if s_type != "str" or c_type != "i64":
                    raise UnsupportedDraft("strings.IndexByte needs str and integer arguments")
                return (
                    f"({{ let go_ib_s: str = ({s_code}).clone(); let go_ib_c: i64 = {c_code}; "
                    "let go_ib_res: i64 = -1; let go_ib_i: u64 = 0u64; "
                    "while go_ib_i < go_ib_s.len() { if go_ib_s.byte(go_ib_i).to_i64() == go_ib_c { go_ib_res = go_ib_i.to_i64(); break }; go_ib_i = go_ib_i + 1u64 }; go_ib_res })",
                    "i64",
                )
            if name == "__go_slices_index" and len(node.args) == 2 and not node.keywords:
                seq_code, seq_type = self.expr(node.args[0])
                elem_code, elem_type = self.expr(node.args[1])
                if not (isinstance(seq_type, str) and seq_type.startswith("list<") and seq_type.endswith(">")):
                    raise UnsupportedDraft("slices.Index needs a list")
                inner = seq_type[5:-1]
                if elem_type != inner or inner not in ("i64", "f64", "bool", "str"):
                    raise UnsupportedDraft("slices.Index element type")
                elem_suffix = ".clone()" if inner == "str" else ""
                lines = [
                    "{",
                    f"    let go_si_xs: {blood_type(seq_type)} = ({seq_code}).clone()",
                    f"    let go_si_v: {blood_type(inner)} = ({elem_code}){elem_suffix}",
                    "    let go_si_res: i64 = -1",
                    "    let go_si_i: i64 = 0",
                    "    while go_si_i < go_si_xs.len().to_i64() {",
                    f"        if go_si_xs[go_si_i.to_u64()]{elem_suffix} == go_si_v {{ go_si_res = go_si_i; break }}",
                    "        go_si_i = go_si_i + 1",
                    "    }",
                    "    go_si_res",
                    "}",
                ]
                return "(" + "\n".join(lines) + ")", "i64"
            if name == "__go_replace_one" and len(node.args) == 3 and not node.keywords:
                s_code, s_type = self.expr(node.args[0])
                o_code, o_type = self.expr(node.args[1])
                n_code, n_type = self.expr(node.args[2])
                if s_type != "str" or o_type != "str" or n_type != "str":
                    raise UnsupportedDraft("strings.Replace needs str arguments")
                lines = [
                    "{",
                    f"    let go_ro_s: str = ({s_code}).clone()",
                    f"    let go_ro_old: str = ({o_code}).clone()",
                    f"    let go_ro_new: str = ({n_code}).clone()",
                    "    if go_ro_old.len() == 0u64 {",
                    '        "${go_ro_new}${go_ro_s}"',
                    "    } else if std.text.contains(go_ro_s, go_ro_old) {",
                    "        let go_ro_i: u64 = std.text.find(go_ro_s, go_ro_old) ?? 0u64",
                    '        "${go_ro_s[0u64..go_ro_i].clone()}${go_ro_new}${go_ro_s[(go_ro_i + go_ro_old.len())..go_ro_s.len()].clone()}"',
                    "    } else { go_ro_s }",
                    "}",
                ]
                return "(" + "\n".join(lines) + ")", "str"
            if name == "__go_split_after" and len(node.args) == 2 and not node.keywords:
                s_code, s_type = self.expr(node.args[0])
                sep_code, sep_type = self.expr(node.args[1])
                if s_type != "str" or sep_type != "str":
                    raise UnsupportedDraft("strings.SplitAfter needs str arguments")
                lines = [
                    "{",
                    f"    let go_sa_s: str = ({s_code}).clone()",
                    f"    let go_sa_sep: str = ({sep_code}).clone()",
                    "    let go_sa_out = Vec.new<str>()",
                    "    let go_sa_rest: str = go_sa_s.clone()",
                    '    if go_sa_s.len() == 0u64 { go_sa_out.push("") }',
                    "    while std.text.contains(go_sa_rest, go_sa_sep) {",
                    "        let go_sa_i: u64 = std.text.find(go_sa_rest, go_sa_sep) ?? 0u64",
                    "        let go_sa_cut: u64 = go_sa_i + go_sa_sep.len()",
                    "        go_sa_out.push(go_sa_rest[0u64..go_sa_cut].clone())",
                    "        go_sa_rest = go_sa_rest[go_sa_cut..go_sa_rest.len()].clone()",
                    "    }",
                    "    if go_sa_rest.len() > 0u64 { go_sa_out.push(go_sa_rest.clone()) }",
                    "    go_sa_out",
                    "}",
                ]
                return "(" + "\n".join(lines) + ")", "list<str>"
            if name == "__go_index2" and len(node.args) == 2 and not node.keywords:
                base_code, base_type = self.expr(node.args[0])
                if not (isinstance(base_type, str) and base_type.startswith("map<str, ") and base_type.endswith(">")):
                    raise UnsupportedDraft("unsupported multiple assignment target")
                key_code, key_type = self.expr(node.args[1])
                if key_type != "str":
                    raise UnsupportedDraft("map key must be str")
                inner = base_type[9:-1]
                zero = {"i64": "0i64", "f64": "0.0", "bool": "false", "str": "\"\""}.get(inner)
                if zero is None:
                    raise UnsupportedDraft("unsupported map subscript type")
                absent = {"i64": "0i64", "f64": "0.0", "bool": "false", "str": "\"\""}[inner]
                if inner == "str":
                    return (
                        f"(if {base_code}.contains({key_code}) {{ (({base_code}.get({key_code}) ?? {zero}).clone(), true) }} else {{ ({absent}, false) }})",
                        "tuple<str, bool>",
                    )
                return (
                    f"(if {base_code}.contains({key_code}) {{ ({base_code}.get({key_code}) ?? {zero}, true) }} else {{ ({absent}, false) }})",
                    f"tuple<{inner}, bool>",
                )
            if name == "__go_cutlast" and len(node.args) == 2 and not node.keywords:
                s_code, s_type = self.expr(node.args[0])
                p_code, p_type = self.expr(node.args[1])
                if s_type != "str" or p_type != "str":
                    raise UnsupportedDraft("strings.CutLast needs str arguments")
                return (
                    "({\n"
                    f"    let go_cl_s: str = ({s_code}).clone()\n"
                    f"    let go_cl_p: str = ({p_code}).clone()\n"
                    "    let go_cl_i: i64 = go_cl_s.len().to_i64() - go_cl_p.len().to_i64()\n"
                    "    let go_cl_res: i64 = -1\n"
                    "    while go_cl_i >= 0 {\n"
                    "        if go_cl_s.is_char_boundary(go_cl_i.to_u64()) && go_cl_s.is_char_boundary(go_cl_i.to_u64() + go_cl_p.len()) && go_cl_s[go_cl_i.to_u64()..(go_cl_i.to_u64() + go_cl_p.len())].clone() == go_cl_p { go_cl_res = go_cl_i; break }\n"
                    "        go_cl_i = go_cl_i - 1\n"
                    "    }\n"
                    "    if go_cl_res >= 0 {\n"
                    "        (go_cl_s[0u64..go_cl_res.to_u64()].clone(), go_cl_s[(go_cl_res.to_u64() + go_cl_p.len())..go_cl_s.len()].clone(), true)\n"
                    "    } else {\n"
                    "        (go_cl_s.clone(), \"\", false)\n"
                    "    }\n"
                    "})",
                    "tuple<str, str, bool>",
                )
            if name == "__go_index_any" and len(node.args) == 2 and not node.keywords:
                s_code, s_type = self.expr(node.args[0])
                c_code, c_type = self.expr(node.args[1])
                if s_type != "str" or c_type != "str":
                    raise UnsupportedDraft("strings.IndexAny needs str arguments")
                return (
                    "({\n"
                    f"    let go_ia_s: str = ({s_code}).clone()\n"
                    f"    let go_ia_chars: str = ({c_code}).clone()\n"
                    "    let go_ia_res: i64 = -1\n"
                    "    for go_ia_pair in go_ia_s.char_indices() {\n"
                    "        let go_ia_idx: u64 = go_ia_pair.0\n"
                    "        let go_ia_ch: u32 = go_ia_pair.1\n"
                    "        for go_ib_pair in go_ia_chars.char_indices() {\n"
                    "            let go_ib_ch: u32 = go_ib_pair.1\n"
                    "            if go_ia_ch == go_ib_ch && go_ia_res < 0 { go_ia_res = go_ia_idx.to_i64() }\n"
                    "        }\n"
                    "    }\n"
                    "    go_ia_res\n"
                    "})",
                    "i64",
                )
            if name == "__go_contains_rune" and len(node.args) == 2 and not node.keywords:
                s_code, s_type = self.expr(node.args[0])
                r_code, r_type = self.expr(node.args[1])
                if s_type != "str" or r_type != "i64":
                    raise UnsupportedDraft("strings.ContainsRune needs str and rune arguments")
                return (
                    "({\n"
                    f"    let go_cr_s: str = ({s_code}).clone()\n"
                    f"    let go_cr_r: i64 = {r_code}\n"
                    "    let go_cr_found: bool = false\n"
                    "    for go_cr_pair in go_cr_s.char_indices() {\n"
                    "        let go_cr_ch: u32 = go_cr_pair.1\n"
                    "        if go_cr_ch.to_i64() == go_cr_r { go_cr_found = true }\n"
                    "    }\n"
                    "    go_cr_found\n"
                    "})",
                    "bool",
                )
            if name in ("__go_trim_cut_right", "__go_trim_cut_left") and len(node.args) == 2 and not node.keywords:
                s_code, s_type = self.expr(node.args[0])
                cut_code, cut_type = self.expr(node.args[1])
                if s_type != "str" or cut_type != "str":
                    raise UnsupportedDraft("strings.Trim needs str arguments")
                if name == "__go_trim_cut_right":
                    return (
                        "({\n"
                        f"    let go_tr_s: str = ({s_code}).clone()\n"
                        f"    let go_tr_cut: str = ({cut_code}).clone()\n"
                        "    let go_tr_end: i64 = 0\n"
                        "    for go_tr_pair in go_tr_s.char_indices() {\n"
                        "        let go_tr_idx: u64 = go_tr_pair.0\n"
                        "        let go_tr_ch: u32 = go_tr_pair.1\n"
                        "        let go_tr_in: bool = false\n"
                        "        for go_tc_pair in go_tr_cut.char_indices() {\n"
                        "            let go_tc_ch: u32 = go_tc_pair.1\n"
                        "            if go_tr_ch == go_tc_ch { go_tr_in = true }\n"
                        "        }\n"
                        "        if !go_tr_in {\n"
                        "            let go_tr_w: i64 = (if go_tr_ch.to_i64() < 128 { 1 } else if go_tr_ch.to_i64() < 2048 { 2 } else if go_tr_ch.to_i64() < 65536 { 3 } else { 4 })\n"
                        "            go_tr_end = go_tr_idx.to_i64() + go_tr_w\n"
                        "        }\n"
                        "    }\n"
                        "    go_tr_s[0u64..go_tr_end.to_u64()].clone()\n"
                        "})",
                        "str",
                    )
                return (
                    "({\n"
                    f"    let go_tl_s: str = ({s_code}).clone()\n"
                    f"    let go_tl_cut: str = ({cut_code}).clone()\n"
                    "    let go_tl_start: i64 = go_tl_s.len().to_i64()\n"
                    "    let go_tl_done: bool = false\n"
                    "    for go_tl_pair in go_tl_s.char_indices() {\n"
                    "        if !go_tl_done {\n"
                    "            let go_tl_idx: u64 = go_tl_pair.0\n"
                    "            let go_tl_ch: u32 = go_tl_pair.1\n"
                    "            let go_tl_in: bool = false\n"
                    "            for go_tlc_pair in go_tl_cut.char_indices() {\n"
                    "                let go_tlc_ch: u32 = go_tlc_pair.1\n"
                    "                if go_tl_ch == go_tlc_ch { go_tl_in = true }\n"
                    "            }\n"
                    "            if !go_tl_in { go_tl_start = go_tl_idx.to_i64(); go_tl_done = true }\n"
                    "        }\n"
                    "    }\n"
                    "    go_tl_s[go_tl_start.to_u64()..go_tl_s.len()].clone()\n"
                    "})",
                    "str",
                )
            if name == "__go_contains_any" and len(node.args) == 2 and not node.keywords:
                s_code, s_type = self.expr(node.args[0])
                c_code, c_type = self.expr(node.args[1])
                if s_type != "str" or c_type != "str":
                    raise UnsupportedDraft("strings.ContainsAny needs str arguments")
                return (
                    "({\n"
                    f"    let go_ca_s: str = ({s_code}).clone()\n"
                    f"    let go_ca_chars: str = ({c_code}).clone()\n"
                    "    let go_ca_found: bool = false\n"
                    "    for go_ca_ch in go_ca_s.chars() {\n"
                    "        let go_ca_u: u32 = go_ca_ch\n"
                    "        for go_cb_ch in go_ca_chars.chars() {\n"
                    "            let go_cb_u: u32 = go_cb_ch\n"
                    "            if go_ca_u == go_cb_u { go_ca_found = true }\n"
                    "        }\n"
                    "    }\n"
                    "    go_ca_found\n"
                    "})",
                    "bool",
                )
            if name == "__go_atoi" and len(node.args) == 1 and not node.keywords:
                s_code, s_type = self.expr(node.args[0])
                if s_type != "str":
                    raise UnsupportedDraft("strconv.Atoi needs str argument")
                return (
                    "({ \n"
                    f"    let go_atoi_s: str = ({s_code}).clone()\n"
                    "    let go_atoi_neg: bool = false\n"
                    "    let go_atoi_digits: i64 = 0\n"
                    "    let go_atoi_value: i64 = 0\n"
                    "    let go_atoi_ok: bool = go_atoi_s.len() > 0\n"
                    "    let go_atoi_pos: i64 = 0\n"
                    "    for go_atoi_ch in go_atoi_s.chars() {\n"
                    "        let go_atoi_u: u32 = go_atoi_ch\n"
                    "        let go_atoi_c: i64 = go_atoi_u.to_i64()\n"
                    "        if go_atoi_ok {\n"
                    "            if go_atoi_pos == 0 && (go_atoi_c == 43 || go_atoi_c == 45) {\n"
                    "                go_atoi_neg = go_atoi_c == 45\n"
                    "            } else if go_atoi_c >= 48 && go_atoi_c <= 57 {\n"
                    "                let go_atoi_d: i64 = go_atoi_c - 48\n"
                    "                if go_atoi_neg {\n"
                    "                    if go_atoi_value < -922337203685477580 || (go_atoi_value == -922337203685477580 && go_atoi_d > 8) { go_atoi_ok = false } else { go_atoi_value = go_atoi_value * 10 - go_atoi_d; go_atoi_digits = go_atoi_digits + 1 }\n"
                    "                } else {\n"
                    "                    if go_atoi_value > 922337203685477580 || (go_atoi_value == 922337203685477580 && go_atoi_d > 7) { go_atoi_ok = false } else { go_atoi_value = go_atoi_value * 10 + go_atoi_d; go_atoi_digits = go_atoi_digits + 1 }\n"
                    "                }\n"
                    "            } else {\n"
                    "                go_atoi_ok = false\n"
                    "            }\n"
                    "        }\n"
                    "        go_atoi_pos = go_atoi_pos + 1\n"
                    "    }\n"
                    "    if go_atoi_digits == 0 { go_atoi_ok = false }\n"
                    "    (go_atoi_value, go_atoi_ok)\n"
                    "})",
                    "tuple<i64, bool>",
                )
            if name == "__go_last_index" and len(node.args) == 2 and not node.keywords:
                s_code, s_type = self.expr(node.args[0])
                p_code, p_type = self.expr(node.args[1])
                if s_type != "str" or p_type != "str":
                    raise UnsupportedDraft("strings.LastIndex needs str arguments")
                return (
                    f"({{ let go_s: str = ({s_code}).clone(); let go_p: str = ({p_code}).clone(); "
                    f"let go_i: i64 = go_s.len().to_i64() - go_p.len().to_i64(); let go_res: i64 = -1; "
                    f"while go_i >= 0 {{ if go_s.is_char_boundary(go_i.to_u64()) && go_s.is_char_boundary(go_i.to_u64() + go_p.len()) && go_s[go_i.to_u64()..(go_i.to_u64() + go_p.len())].clone() == go_p {{ go_res = go_i; break }}; "
                    f"go_i = go_i - 1 }}; go_res }})",
                    "i64",
                )
            if name == "__go_builder_init" and not node.args and not node.keywords:
                return "std.bytes.Bytes.new()", "builder"
            if name == "__go_builder_str" and len(node.args) == 1 and not node.keywords:
                b_code, b_type = self.expr(node.args[0])
                if b_type != "builder":
                    raise UnsupportedDraft("unsupported Builder value")
                return f"({b_code}.to_str() ?? \"\")", "str"
            if name == "__go_builder_len" and len(node.args) == 1 and not node.keywords:
                b_code, b_type = self.expr(node.args[0])
                if b_type != "builder":
                    raise UnsupportedDraft("unsupported Builder value")
                return f"({b_code}.len().to_i64())", "i64"
            if name in ("__go_trim_right", "__go_trim_left") and len(node.args) == 2 and not node.keywords:
                s_code, s_type = self.expr(node.args[0])
                cut_code, cut_type = self.expr(node.args[1])
                if s_type != "str" or cut_type != "str":
                    raise UnsupportedDraft("strings.Trim needs str arguments")
                method = "ends_with" if name == "__go_trim_right" else "starts_with"
                strip = "strip_suffix" if name == "__go_trim_right" else "strip_prefix"
                return (
                    f"({{ let go_trim: str = {s_code}.clone(); while go_trim.{method}({cut_code}) "
                    f"{{ go_trim = std.text.{strip}(go_trim, {cut_code}) ?? go_trim }}; go_trim }})",
                    "str",
                )
            if name == "__go_make_vec_len" and len(node.args) == 2 and not node.keywords and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                btype = node.args[0].value
                if not (btype.startswith("list<") and btype.endswith(">")):
                    raise UnsupportedDraft("unsupported Go make type")
                inner = btype[5:-1]
                zero = {"i64": "0", "f64": "0.0", "bool": "false", "str": "\"\""}.get(inner)
                if zero is None:
                    raise UnsupportedDraft("unsupported Go make element type")
                n_code, n_type = self.expr(node.args[1])
                if n_type != "i64":
                    raise UnsupportedDraft("Go make length must be i64")
                return (
                    f"({{ let go_v = Vec.new<{blood_type(inner)}>(); let go_i: i64 = 0; let go_n: i64 = {n_code}; "
                    f"while go_i < go_n {{ go_v.push({zero}); go_i = go_i + 1 }}; go_v }})",
                    btype,
                )
            if name in ("__go_cut", "__go_cutprefix", "__go_cutsuffix") and len(node.args) == 2 and not node.keywords:
                s_code, s_type = self.expr(node.args[0])
                p_code, p_type = self.expr(node.args[1])
                if s_type != "str" or p_type != "str":
                    raise UnsupportedDraft("strings.Cut needs str arguments")
                if name == "__go_cut":
                    return (
                        f"(if std.text.contains({s_code}, {p_code}) {{ let go_cut: u64 = std.text.find({s_code}, {p_code}) ?? 0u64; "
                        f"({s_code}[0u64..go_cut].clone(), {s_code}[(go_cut + {p_code}.len())..{s_code}.len()].clone(), true) }} "
                        f"else {{ ({s_code}.clone(), \"\", false) }})",
                        "tuple<str, str, bool>",
                    )
                if name == "__go_cutprefix":
                    return (
                        f"(if std.text.starts_with({s_code}, {p_code}) {{ (std.text.strip_prefix({s_code}, {p_code}) ?? {s_code}.clone(), true) }} "
                        f"else {{ ({s_code}.clone(), false) }})",
                        "tuple<str, bool>",
                    )
                return (
                    f"(if std.text.ends_with({s_code}, {p_code}) {{ (std.text.strip_suffix({s_code}, {p_code}) ?? {s_code}.clone(), true) }} "
                    f"else {{ ({s_code}.clone(), false) }})",
                    "tuple<str, bool>",
                )
            if name in ("__go_make_vec", "__go_make_map") and len(node.args) == 1 and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                btype = node.args[0].value
                if name == "__go_make_vec" and btype.startswith("list<") and btype.endswith(">"):
                    return f"Vec.new<{blood_type(btype[5:-1])}>()", btype
                if name == "__go_make_map" and btype.startswith("map<str, ") and btype.endswith(">"):
                    return f"Map.new<str, {blood_type(btype[9:-1])}>()", btype
            args = [self.expr(arg) for arg in node.args]
            if name in ("__lua_len", "__rust_len", "__cpp_len", "__go_len") and len(args) == 1:
                return f"({args[0][0]}.len().to_i64())", "i64"
            if name == "__rust_is_empty" and len(args) == 1:
                return f"({args[0][0]}.len() == 0u64)", "bool"
            if name == "__rust_words" and len(args) == 1 and args[0][1] == "str":
                return f"std.text.split_whitespace({args[0][0]})", "list<str>"
            if name == "len" and len(args) == 1:
                parts = tuple_parts(args[0][1])
                if parts is not None:
                    return str(len(parts)), "i64"
                if args[0][1] == "str":
                    return f"(std.text.char_count({args[0][0]}).to_i64())", "i64"
                if str(args[0][1]).startswith(("list<", "map<")):
                    return f"({args[0][0]}.len().to_i64())", "i64"
            if name == "bool" and len(args) == 1 and args[0][1] in ("i64", "f64", "str"):
                code, btype = args[0]
                if btype == "str":
                    return f"({code}.len() != 0u64)", "bool"
                zero = "0" if btype == "i64" else "0.0"
                return f"({code} != {zero})", "bool"
            if name == "abs" and len(args) == 1 and args[0][1] in ("i64", "f64"):
                code, btype = args[0]
                zero = "0" if btype == "i64" else "0.0"
                return f"(if {code} < {zero} {{ (-{code}) }} else {{ {code} }})", btype
            if name in ("floor", "ceil") and len(args) == 1:
                if args[0][1] == "i64":
                    return args[0][0], "i64"
                if args[0][1] == "f64":
                    return f"({args[0][0]}.{name}().to_i64())", "i64"
            if name == "sqrt" and len(args) == 1 and args[0][1] in ("i64", "f64"):
                code = args[0][0] if args[0][1] == "f64" else f"{args[0][0]}.to_f64()"
                return f"({code}.sqrt())", "f64"
            if name in ("sin", "cos", "tan", "exp", "ln", "log2") and len(args) == 1 and args[0][1] in ("i64", "f64"):
                code = args[0][0] if args[0][1] == "f64" else f"{args[0][0]}.to_f64()"
                return f"({code}.{name}())", "f64"
            if name == "round" and len(args) == 1 and args[0][1] in ("i64", "f64"):
                code = args[0][0] if args[0][1] == "f64" else f"{args[0][0]}.to_f64()"
                return f"({code}.round())", "f64"
            if name == "is_nan" and len(args) == 1 and args[0][1] == "f64":
                return f"({{ let go_nan: f64 = {args[0][0]}; go_nan != go_nan }})", "bool"
            if name == "is_inf" and len(args) == 2 and args[0][1] == "f64" and args[1][1] == "i64":
                return (
                    f"({{ let go_inf_x: f64 = {args[0][0]}; let go_inf_s: i64 = {args[1][0]}; "
                    "let go_inf_pos: bool = go_inf_x > 1.7976931348623157e308; "
                    "let go_inf_neg: bool = go_inf_x < -1.7976931348623157e308; "
                    "(if go_inf_s > 0 { go_inf_pos } else if go_inf_s < 0 { go_inf_neg } else { go_inf_pos || go_inf_neg }) })",
                    "bool",
                )
            if name == "atan2" and len(args) == 2 and all(arg[1] in ("i64", "f64") for arg in args):
                code0 = args[0][0] if args[0][1] == "f64" else f"{args[0][0]}.to_f64()"
                code1 = args[1][0] if args[1][1] == "f64" else f"{args[1][0]}.to_f64()"
                return f"({code0}.atan2({code1}))", "f64"
            if name in ("min", "max") and len(args) >= 2 and all(arg[1] == args[0][1] for arg in args) and args[0][1] in ("i64", "f64", "str"):
                op = "<" if name == "min" else ">"
                expr = args[0][0]
                for code, _btype in args[1:]:
                    expr = f"(if {code} {op} {expr} {{ {code} }} else {{ {expr} }})"
                return expr, args[0][1]
            if name == "str" and len(args) == 1 and args[0][1] == "list<i64>":
                lines = [
                    "{",
                    f"    let go_rs_items = ({args[0][0]}).clone()",
                    "    let go_rs_out = std.bytes.Bytes.new()",
                    "    for go_rs_ch in go_rs_items {",
                    '        let go_rs_buf = ""',
                    "        if go_rs_ch >= 0i64 && go_rs_ch <= 1114111i64 && !(go_rs_ch >= 55296i64 && go_rs_ch <= 57343i64) {",
                    "            std.text.push_char(mut go_rs_buf, std.text.Char(go_rs_ch.to_u32()))",
                    "        } else {",
                    '            go_rs_buf = "�"',
                    "        }",
                    "        go_rs_out.push_str(go_rs_buf)",
                    "    }",
                    '    go_rs_out.to_str() ?? ""',
                    "}",
                ]
                return "(" + "\n".join(lines) + ")", "str"
            if name == "str" and len(args) == 1 and args[0][1] == "i64":
                return blood_interp([("expr", args[0][0])]), "str"
            if name == "str" and len(args) == 1 and args[0][1] == "str":
                return args[0]
            if name == "str" and len(args) == 1 and args[0][1] == "bool":
                return f'(if {args[0][0]} {{ "true" }} else {{ "false" }})', "str"
            if name == "int" and len(args) == 1 and args[0][1] == "f64":
                return f"({args[0][0]}.to_i64())", "i64"
            if name == "int" and len(args) == 1 and args[0][1] == "i64":
                return args[0]
            if name == "float" and len(args) == 1 and args[0][1] == "f64":
                return args[0]
            if name == "bool" and len(args) == 1 and args[0][1] == "bool":
                return args[0]
            if name == "float" and len(args) == 1 and args[0][1] in ("i64", "f64"):
                if args[0][1] == "f64":
                    return args[0][0], "f64"
                arg_node = node.args[0]
                if isinstance(arg_node, ast.Constant) and isinstance(arg_node.value, int) and not isinstance(arg_node.value, bool):
                    return f"(({arg_node.value}i64).to_f64())", "f64"
                return f"({args[0][0]}.to_f64())", "f64"
            if name == "trunc" and len(args) == 1 and args[0][1] in ("i64", "f64"):
                code = args[0][0] if args[0][1] == "i64" else f"({args[0][0]}.to_i64())"
                return code, "i64"
            if name == "set" and len(args) == 1 and isinstance(args[0][1], str) and args[0][1].startswith("list<"):
                return f"({args[0][0]}.clone())", args[0][1]
            if name in self.functions:
                fn_name, ret_type = self.functions[name]
                parts = []
                for code, btype in args:
                    if btype in ("str", "list<str>", "map<str, str>") or (isinstance(btype, str) and btype.startswith(("list<", "map<", "option<"))):
                        parts.append(f"{code}.clone()")
                    else:
                        parts.append(code)
                return f"{fn_name}({', '.join(parts)})", ret_type
            if name not in ("len", "bool", "abs", "sqrt", "atan2", "min", "max", "str", "int", "float", "trunc", "set", "range", "sum"):
                raise UnsupportedDraft(f"unresolved dependency: {name}")
            raise UnsupportedDraft(f"unsupported call {name}")
        if isinstance(node.func, ast.Attribute):
            recv_code, recv_type = self.expr(node.func.value)
            if isinstance(recv_type, str) and recv_type.startswith("map<str, ") and recv_type.endswith(">"):
                method = node.func.attr
                inner = recv_type[9:-1]
                if method == "copy" and not node.args and not node.keywords:
                    return f"{recv_code}.clone()", recv_type
                if method == "keys" and not node.args:
                    return f"{recv_code}.keys()", "list<str>"
                if method == "values" and not node.args and inner in ("i64", "f64", "bool"):
                    return f"{recv_code}.values()", f"list<{inner}>"
                if method == "get" and len(node.args) == 2:
                    key_code, key_type = self.expr(node.args[0])
                    if key_type != "str":
                        raise UnsupportedDraft("map key must be str")
                    default_code, default_type = self.expr(node.args[1])
                    if default_type != inner:
                        raise UnsupportedDraft("map default type mismatch")
                    if inner == "str" and not isinstance(node.args[1], ast.Constant):
                        default_code = f"{default_code}.clone()"
                    return f"({recv_code}.get({key_code}) ?? {default_code})", inner
                if method == "pop" and len(node.args) == 2 and not node.keywords:
                    if not (isinstance(node.func.value, ast.Name) and node.func.value.id in self.declared):
                        raise UnsupportedDraft("map pop requires a local map")
                    key_code, key_type = self.expr(node.args[0])
                    if key_type != "str":
                        raise UnsupportedDraft("map key must be str")
                    default_code, default_type = self.expr(node.args[1])
                    if default_type != inner:
                        raise UnsupportedDraft("map default type mismatch")
                    if inner == "str" and not isinstance(node.args[1], ast.Constant):
                        default_code = f"{default_code}.clone()"
                    return f"{recv_code}.take_or({key_code}, {default_code})", inner
                raise UnsupportedDraft(f"unsupported map method {method}")
            if isinstance(recv_type, str) and recv_type.startswith("list<") and recv_type.endswith(">"):
                method = node.func.attr
                if method == "copy" and not node.args and not node.keywords:
                    return f"{recv_code}.clone()", recv_type
                if method == "contains" and len(node.args) == 1:
                    arg_code, arg_type = self.expr(node.args[0])
                    inner = recv_type[5:-1]
                    if arg_type != inner:
                        raise UnsupportedDraft("list membership type mismatch")
                    if inner == "str":
                        arg_code = f"{arg_code}.clone()"
                    return f"({recv_code}.contains({arg_code}))", "bool"
                raise UnsupportedDraft(f"unsupported list method {method}")
            if recv_type == "str":
                method = node.func.attr
                args = [self.expr(arg) for arg in node.args]
                if method == "clone" and not args:
                    return f"({recv_code}.clone())", "str"
                simple = {"strip": "trim", "lstrip": "trim_start", "rstrip": "trim_end", "upper": "upper", "lower": "lower"}
                if method in simple and not args:
                    return f"({recv_code}.{simple[method]}())", "str"
                if method == "strip" and len(args) == 1 and args[0][1] == "str":
                    return f"std.text.trim_matches({recv_code}, {args[0][0]})", "str"
                if method in ("startswith", "endswith") and len(args) == 1 and args[0][1] == "str":
                    fn = "starts_with" if method == "startswith" else "ends_with"
                    return f"({recv_code}.{fn}({args[0][0]}))", "bool"
                if method == "contains" and len(args) == 1 and args[0][1] == "str" and not node.keywords:
                    return f"std.text.contains({recv_code}, {args[0][0]})", "bool"
                if method == "replace" and len(args) == 2 and all(a[1] == "str" for a in args):
                    return f"({recv_code}.replace({args[0][0]}, {args[1][0]}))", "str"
                if method in ("removeprefix", "removesuffix") and len(args) == 1 and args[0][1] == "str" and not node.keywords:
                    check = "starts_with" if method == "removeprefix" else "ends_with"
                    strip = "strip_prefix" if method == "removeprefix" else "strip_suffix"
                    return f"(if std.text.{check}({recv_code}, {args[0][0]}) {{ std.text.{strip}({recv_code}, {args[0][0]}) ?? {recv_code}.clone() }} else {{ {recv_code}.clone() }})", "str"
                if method == "find" and len(args) == 1 and args[0][1] == "str" and not node.keywords:
                    return f"(if std.text.contains({recv_code}, {args[0][0]}) {{ std.text.char_count({recv_code}[0u64..(std.text.find({recv_code}, {args[0][0]}) ?? 0u64)]).to_i64() }} else {{ -1i64 }})", "i64"
                if method == "index" and len(args) == 1 and args[0][1] == "str" and not node.keywords:
                    return f"std.text.char_count({recv_code}[0u64..(std.text.find({recv_code}, {args[0][0]}) ?? 0u64)]).to_i64()", "i64"
                if method == "splitlines" and not args and not node.keywords:
                    return f"std.text.lines({recv_code})", "list<str>"
                if method == "join" and len(args) == 1 and args[0][1] == "list<str>" and not node.keywords:
                    return f"std.text.join({args[0][0]}, {recv_code})", "str"
                if method == "split" and not args and not node.keywords:
                    return f"std.text.split_whitespace({recv_code})", "list<str>"
                if method == "rsplit" and not args and not node.keywords:
                    return f"std.text.split_whitespace({recv_code})", "list<str>"
                if method == "rsplit" and len(args) == 1 and args[0][1] == "str" and not node.keywords:
                    return f"std.text.split({recv_code}, {args[0][0]})", "list<str>"
                if method == "split" and len(args) == 1 and args[0][1] == "str":
                    return f"std.text.split({recv_code}, {args[0][0]})", "list<str>"
                if method == "split" and len(args) == 2 and args[0][1] == "str" and args[1][1] == "i64" and not node.keywords:
                    limit = None
                    arg_node = node.args[1]
                    if isinstance(arg_node, ast.Constant) and isinstance(arg_node.value, int) and not isinstance(arg_node.value, bool):
                        limit = arg_node.value
                    elif isinstance(arg_node, ast.UnaryOp) and isinstance(arg_node.op, ast.USub) and isinstance(arg_node.operand, ast.Constant) and isinstance(arg_node.operand.value, int) and not isinstance(arg_node.operand.value, bool):
                        limit = -arg_node.operand.value
                    if limit is not None:
                        if limit < 0:
                            return f"std.text.split({recv_code}, {args[0][0]})", "list<str>"
                        return f"std.text.splitn({recv_code}, {args[0][0]}, {limit + 1}u64)", "list<str>"
                    limit_code = args[1][0]
                    return f"(if {limit_code} < 0 {{ std.text.split({recv_code}, {args[0][0]}) }} else {{ std.text.splitn({recv_code}, {args[0][0]}, ({limit_code} + 1).to_u64()) }})", "list<str>"
                if method == "count" and len(args) == 1 and args[0][1] == "str":
                    needle = args[0][0]
                    return f"(if {needle}.len() == 0 {{ (std.text.char_count({recv_code}).to_i64() + 1) }} else {{ {recv_code}.count({needle}).to_i64() }})", "i64"
                raise UnsupportedDraft(f"unsupported string method {method}")
            raise UnsupportedDraft("unsupported method call")
        raise UnsupportedDraft("unsupported call")

    def append_text(self, stmt):
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call) and isinstance(stmt.value.func, ast.Name) and stmt.value.func.id == "__go_for_init_while":
            init_lines = self.stmt_lines([stmt.value.go_init])
            return "\n".join(init_lines + [self.while_text(stmt.value.go_while)])
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call) and isinstance(stmt.value.func, ast.Name) and stmt.value.func.id in ("__go_builder_str_push", "__go_builder_byte", "__go_builder_rune"):
            call = stmt.value
            if len(call.args) != 2 or call.keywords:
                raise UnsupportedDraft("bad Builder call")
            b_code, b_type = self.expr(call.args[0])
            if b_type != "builder":
                raise UnsupportedDraft("unsupported Builder value")
            if call.func.id == "__go_builder_str_push":
                s_code, s_type = self.expr(call.args[1])
                if s_type != "str":
                    raise UnsupportedDraft("Builder WriteString needs str")
                return f"{b_code}.push_str({s_code})"
            if call.func.id == "__go_builder_byte":
                node = call.args[1]
                if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool) and 0 <= node.value < 256:
                    return f"{b_code}.push_byte({node.value}u8)"
                c_code, c_type = self.expr(node)
                if c_type != "i64":
                    raise UnsupportedDraft("Builder WriteByte needs i64")
                return f"{b_code}.push_byte(({c_code}).to_u8())"
            node = call.args[1]
            if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool) and 0 <= node.value < 128:
                r_code = f"{node.value}u32"
            else:
                r_code_value, r_type = self.expr(node)
                if r_type != "i64":
                    raise UnsupportedDraft("Builder WriteRune needs i64")
                r_code = f"({r_code_value}).to_u32()"
            return f"let go_rune_buf = \"\"\nstd.text.push_char(mut go_rune_buf, std.text.Char({r_code}))\n{b_code}.push_str(go_rune_buf)"
        if not (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call) and isinstance(stmt.value.func, ast.Attribute)):
            return None
        call = stmt.value
        method = call.func.attr
        if isinstance(call.func.value, ast.Name) and method == "push" and self.types.get(call.func.value.id) == "str" and len(call.args) == 1 and not call.keywords:
            arg_code, arg_type = self.expr(call.args[0])
            if arg_type != "str":
                raise UnsupportedDraft("string push needs str argument")
            if not isinstance(call.args[0], ast.Constant):
                arg_code = f"{arg_code}.clone()"
            return f"{call.func.value.id}.push({arg_code})"
        if isinstance(call.func.value, ast.Name) and method == "clear" and not call.args:
            target_type = self.types.get(call.func.value.id)
            if isinstance(target_type, str) and target_type.startswith("map<") and target_type.endswith(">"):
                return f"{call.func.value.id}.clear()"
        if isinstance(call.func.value, ast.Name) and method == "update" and len(call.args) == 1 and not call.keywords:
            name = call.func.value.id
            map_type = self.types.get(name)
            if isinstance(map_type, str) and map_type.startswith("map<str, ") and map_type.endswith(">") and isinstance(call.args[0], ast.Dict):
                inner = map_type[9:-1]
                entries = []
                for key_node, value_node in zip(call.args[0].keys, call.args[0].values):
                    if key_node is None:
                        raise UnsupportedDraft("dict unpacking is unsupported")
                    key_code, key_type = self.expr(key_node)
                    if key_type != "str":
                        raise UnsupportedDraft("map key must be str")
                    val_code, val_type = self.expr(value_node)
                    if val_type != inner:
                        raise UnsupportedDraft("map update value type mismatch")
                    if not isinstance(key_node, ast.Constant):
                        key_code = f"{key_code}.clone()"
                    if inner == "str" and not isinstance(value_node, ast.Constant):
                        val_code = f"{val_code}.clone()"
                    entries.append(f"{name}.insert({key_code}, {val_code})")
                if not entries:
                    raise UnsupportedDraft("empty map update")
                return "\n".join(entries)
            if isinstance(map_type, str) and map_type.startswith("map<str, ") and map_type.endswith(">"):
                other_code, other_type = self.expr(call.args[0])
                if other_type == map_type:
                    inner = map_type[9:-1]
                    entry_var = "update_entry"
                    while entry_var in self.types or entry_var in self.params:
                        entry_var += "_"
                    val_expr = f"{entry_var}.1.clone()" if inner == "str" else f"{entry_var}.1"
                    return f"for {entry_var} in {other_code}.entries() {{\n    {name}.insert({entry_var}.0.clone(), {val_expr})\n}}"
            return None
        if not isinstance(call.func.value, ast.Name) or method not in ("append", "extend", "clear", "reverse", "sort"):
            return None
        name = call.func.value.id
        list_type = self.types.get(name)
        if not (isinstance(list_type, str) and list_type.startswith("list<") and list_type.endswith(">")):
            raise UnsupportedDraft(f"{method} target is not a list")
        inner = list_type[5:-1]
        if method == "append":
            if len(call.args) != 1:
                raise UnsupportedDraft("append takes one argument")
            arg_code, arg_type = self.expr(call.args[0])
            if arg_type != inner:
                raise UnsupportedDraft("append element type mismatch")
            if inner == "str":
                arg_code = f"{arg_code}.clone()"
            return f"{name}.push({arg_code})"
        if method == "extend" and len(call.args) == 1:
            arg_code, arg_type = self.expr(call.args[0])
            if arg_type != list_type:
                raise UnsupportedDraft("extend element type mismatch")
            item_var = "extend_item"
            while item_var in self.types or item_var in self.params:
                item_var += "_"
            item = f"{item_var}.clone()" if inner == "str" else item_var
            return f"for {item_var} in {arg_code} {{\n    {name}.push({item})\n}}"
        if method in ("clear", "reverse") and not call.args:
            return f"{name}.{method}()"
        if method == "sort" and not call.args and inner in ("i64", "str"):
            reverse = False
            valid = True
            for keyword in call.keywords:
                if keyword.arg == "reverse" and isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, bool):
                    reverse = keyword.value.value
                else:
                    valid = False
            if not valid:
                raise UnsupportedDraft("unsupported list sort keyword")
            if reverse:
                return f"{name}.sort()\n{name}.reverse()"
            return f"{name}.sort()"
        raise UnsupportedDraft(f"unsupported list method {method}")

    def assign_text(self, stmt):
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            name = stmt.targets[0].id
            if isinstance(stmt.value, ast.BinOp) and isinstance(stmt.value.op, ast.Add):
                left_code, left_type = self.expr(stmt.value.left)
                right_code, right_type = self.expr(stmt.value.right)
                if isinstance(left_type, str) and left_type.startswith("list<") and left_type.endswith(">") and left_type == right_type:
                    inner = left_type[5:-1]
                    if name in self.declared and self.types.get(name) != left_type:
                        raise UnsupportedDraft("list concat assignment type mismatch")
                    item_var = "concat_item"
                    while item_var in self.types or item_var in self.params:
                        item_var += "_"
                    pushed = f"{item_var}.clone()" if inner == "str" else item_var
                    if name not in self.declared:
                        self.declared.add(name)
                        self.types[name] = left_type
                        return f"let {name} = {left_code}.clone()\nfor {item_var} in {right_code} {{\n    {name}.push({pushed})\n}}"
                    temp = "concat_tmp"
                    while temp in self.types or temp in self.params or temp == item_var:
                        temp += "_"
                    return f"let {temp} = {left_code}.clone()\nfor {item_var} in {right_code} {{\n    {temp}.push({pushed})\n}}\n{name} = {temp}"
            if (
                isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Name)
                and stmt.value.func.id == "list"
                and len(stmt.value.args) == 1
                and not stmt.value.keywords
                and isinstance(stmt.value.args[0], ast.Call)
                and isinstance(stmt.value.args[0].func, ast.Name)
                and stmt.value.args[0].func.id == "reversed"
                and len(stmt.value.args[0].args) == 1
                and not stmt.value.args[0].keywords
            ):
                seq_code, seq_type = self.expr(stmt.value.args[0].args[0])
                if isinstance(seq_type, str) and seq_type in ("list<i64>", "list<str>"):
                    if name in self.declared and self.types.get(name) != seq_type:
                        raise UnsupportedDraft("reversed assignment type mismatch")
                    if name not in self.declared:
                        self.declared.add(name)
                        self.types[name] = seq_type
                        return f"let {name} = {seq_code}.clone()\n{name}.reverse()"
                    temp = "reversed_tmp"
                    while temp in self.types or temp in self.params:
                        temp += "_"
                    return f"let {temp} = {seq_code}.clone()\n{temp}.reverse()\n{name} = {temp}"
            if (
                isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Name)
                and stmt.value.func.id in ("min", "max")
                and len(stmt.value.args) == 1
                and not stmt.value.keywords
            ):
                seq_code, seq_type = self.expr(stmt.value.args[0])
                if isinstance(seq_type, str) and seq_type.startswith("list<") and seq_type.endswith(">") and seq_type[5:-1] in ("i64", "f64", "str"):
                    inner = seq_type[5:-1]
                    if name in self.declared and self.types.get(name) != inner:
                        raise UnsupportedDraft("min/max assignment type mismatch")
                    op = ">" if stmt.value.func.id == "max" else "<"
                    first = f"{seq_code}[0u64].clone()" if inner == "str" else f"{seq_code}[0u64]"
                    item_var = "best_item"
                    while item_var in self.types or item_var in self.params:
                        item_var += "_"
                    item_value = f"{item_var}.clone()" if inner == "str" else item_var
                    if name not in self.declared:
                        self.declared.add(name)
                        self.types[name] = inner
                        return (
                            f"let {name} = {first}\n"
                            f"for {item_var} in {seq_code} {{\n"
                            f"    if {item_var} {op} {name} {{\n"
                            f"        {name} = {item_value}\n"
                            f"    }}\n"
                            f"}}"
                        )
                    temp = "best_tmp"
                    while temp in self.types or temp in self.params or temp == item_var:
                        temp += "_"
                    return (
                        f"let {temp} = {first}\n"
                        f"for {item_var} in {seq_code} {{\n"
                        f"    if {item_var} {op} {temp} {{\n"
                        f"        {temp} = {item_value}\n"
                        f"    }}\n"
                        f"}}\n"
                        f"{name} = {temp}"
                    )
            if (
                isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Name)
                and stmt.value.func.id == "sorted"
                and len(stmt.value.args) == 1
            ):
                reverse = False
                valid_keywords = True
                for keyword in stmt.value.keywords:
                    if keyword.arg == "reverse" and isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, bool):
                        reverse = keyword.value.value
                    else:
                        valid_keywords = False
                if not valid_keywords:
                    raise UnsupportedDraft("unsupported sorted keyword")
                seq_code, seq_type = self.expr(stmt.value.args[0])
                if isinstance(seq_type, str) and seq_type in ("list<i64>", "list<str>"):
                    if name in self.declared and self.types.get(name) != seq_type:
                        raise UnsupportedDraft("sorted assignment type mismatch")
                    if name not in self.declared:
                        self.declared.add(name)
                        self.types[name] = seq_type
                        suffix = f"\n{name}.reverse()" if reverse else ""
                        return f"let {name} = {seq_code}.clone()\n{name}.sort(){suffix}"
                    temp = "sorted_tmp"
                    while temp in self.types or temp in self.params:
                        temp += "_"
                    suffix = f"\n{temp}.reverse()" if reverse else ""
                    return f"let {temp} = {seq_code}.clone()\n{temp}.sort(){suffix}\n{name} = {temp}"
            if (
                isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Name)
                and stmt.value.func.id == "sum"
                and len(stmt.value.args) in (1, 2)
                and not stmt.value.keywords
            ):
                seq_code, seq_type = self.expr(stmt.value.args[0])
                if isinstance(seq_type, str) and seq_type.startswith("list<") and seq_type.endswith(">") and seq_type[5:-1] in ("i64", "f64"):
                    inner = seq_type[5:-1]
                    if name in self.declared and self.types.get(name) != inner:
                        raise UnsupportedDraft("sum assignment type mismatch")
                    item_var = "sum_item"
                    while item_var in self.types or item_var in self.params:
                        item_var += "_"
                    zero = "0" if inner == "i64" else "0.0"
                    if len(stmt.value.args) == 2:
                        zero, start_type = self.expr(stmt.value.args[1])
                        if start_type != inner:
                            raise UnsupportedDraft("sum start type mismatch")
                    if name in self.declared:
                        acc = "sum_tmp"
                        while acc in self.types or acc in self.params:
                            acc += "_"
                        lines = [f"let {acc}: {blood_type(inner)} = {zero}"]
                        lines.append(f"for {item_var} in {seq_code} {{\n    {acc} = {acc} + {item_var}\n}}")
                        lines.append(f"{name} = {acc}")
                        return "\n".join(lines)
                    self.declared.add(name)
                    self.types[name] = inner
                    lines = [f"let {name}: {blood_type(inner)} = {zero}"]
                    lines.append(f"for {item_var} in {seq_code} {{\n    {name} = {name} + {item_var}\n}}")
                    return "\n".join(lines)
            if isinstance(stmt.value, ast.List) and not stmt.value.elts and isinstance(self.ret, str) and self.ret.startswith("list<") and name not in self.declared:
                self.declared.add(name)
                self.types[name] = self.ret
                return f"let {name} = Vec.new<{blood_type(self.ret[5:-1])}>()"
            if isinstance(stmt.value, ast.Dict) and not stmt.value.keys and name not in self.declared:
                if isinstance(self.ret, str) and self.ret.startswith("map<str, ") and self.ret.endswith(">"):
                    self.declared.add(name)
                    self.types[name] = self.ret
                    return f"let {name} = Map.new<str, {blood_type(self.ret[9:-1])}>()"
                raise UnsupportedDraft("empty map literal")
            if isinstance(stmt.value, ast.Dict) and name not in self.declared:
                entries = []
                inner = None
                for key_node, value_node in zip(stmt.value.keys, stmt.value.values):
                    if key_node is None:
                        raise UnsupportedDraft("dict unpacking is unsupported")
                    key_code, key_type = self.expr(key_node)
                    if key_type != "str":
                        raise UnsupportedDraft("map key must be str")
                    val_code, val_type = self.expr(value_node)
                    if val_type not in ("i64", "f64", "bool", "str"):
                        raise UnsupportedDraft("unsupported map value type in draft")
                    if inner is None:
                        inner = val_type
                    elif inner != val_type:
                        raise UnsupportedDraft("map value type mismatch")
                    key_value = f"{key_code}.clone()" if key_type == "str" and not isinstance(key_node, ast.Constant) else key_code
                    item_value = f"{val_code}.clone()" if val_type == "str" and not isinstance(value_node, ast.Constant) else val_code
                    entries.append((key_value, item_value))
                if inner is None:
                    raise UnsupportedDraft("empty map literal")
                code_lines = [f"let {name} = Map.new<str, {blood_type(inner)}>()"]
                for key_value, item_value in entries:
                    code_lines.append(f"{name}.insert({key_value}, {item_value})")
                self.declared.add(name)
                self.types[name] = f"map<str, {inner}>"
                return "\n".join(code_lines)
            code, btype = self.expr(stmt.value)
            if name in self.declared:
                if self.types.get(name) != btype and not ({self.types.get(name), btype} <= {"i64", "f64"}):
                    raise UnsupportedDraft("assignment type mismatch")
                return f"{name} = {code}"
            self.declared.add(name)
            self.types[name] = btype
            return f"let {name}: {blood_type(btype)} = {code}"
        if (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Subscript)
            and isinstance(stmt.targets[0].value, ast.Name)
            and not isinstance(stmt.targets[0].slice, ast.Slice)
        ):
            name = stmt.targets[0].value.id
            map_type = self.types.get(name)
            if isinstance(map_type, str) and map_type.startswith("map<str, ") and map_type.endswith(">"):
                inner = map_type[9:-1]
                key_code, key_type = self.expr(stmt.targets[0].slice)
                if key_type != "str":
                    raise UnsupportedDraft("map key must be str")
                value_code, value_type = self.expr(stmt.value)
                if value_type != inner:
                    raise UnsupportedDraft("map item type mismatch")
                if not isinstance(stmt.targets[0].slice, ast.Constant):
                    key_code = f"{key_code}.clone()"
                if inner == "str" and not isinstance(stmt.value, ast.Constant):
                    value_code = f"{value_code}.clone()"
                return f"{name}.insert({key_code}, {value_code})"
            if isinstance(map_type, str) and map_type.startswith("list<") and map_type.endswith(">"):
                inner = map_type[5:-1]
                if inner in ("i64", "f64", "bool", "str"):
                    index_code, index_type = self.expr(stmt.targets[0].slice)
                    if index_type != "i64":
                        raise UnsupportedDraft("list index must be i64")
                    value_code, value_type = self.expr(stmt.value)
                    if value_type != inner:
                        raise UnsupportedDraft("list item type mismatch")
                    if inner == "str" and not isinstance(stmt.value, ast.Constant):
                        value_code = f"{value_code}.clone()"
                    return f"{name}[{index_code}.to_u64()] = {value_code}"
        if isinstance(stmt, ast.AugAssign) and isinstance(stmt.target, ast.Name):
            name = stmt.target.id
            if name not in self.types or not isinstance(stmt.op, (ast.Add, ast.Sub, ast.Mult)):
                raise UnsupportedDraft("unsupported augmented assignment")
            code, btype = self.expr(stmt.value)
            left_type = self.types[name]
            if isinstance(left_type, str) and left_type.startswith("list<") and left_type.endswith(">") and isinstance(stmt.op, ast.Add):
                if btype != left_type:
                    raise UnsupportedDraft("list += element type mismatch")
                inner = left_type[5:-1]
                if isinstance(stmt.value, ast.List):
                    if not stmt.value.elts:
                        raise UnsupportedDraft("empty list += is unsupported")
                    pushes = []
                    for element in stmt.value.elts:
                        element_code, element_type = self.expr(element)
                        if element_type != inner:
                            raise UnsupportedDraft("list += element type mismatch")
                        if inner == "str" and not isinstance(element, ast.Constant):
                            element_code = f"{element_code}.clone()"
                        pushes.append(f"{name}.push({element_code})")
                    return "\n".join(pushes)
                item_var = "concat_item"
                while item_var in self.types or item_var in self.params:
                    item_var += "_"
                pushed = f"{item_var}.clone()" if inner == "str" else item_var
                return f"for {item_var} in {code} {{\n    {name}.push({pushed})\n}}"
            if left_type == "str" and btype == "str" and isinstance(stmt.op, ast.Add):
                chunks = [("expr", name)]
                if isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str) and safe_str(stmt.value.value):
                    chunks.append(("text", stmt.value.value))
                else:
                    self.string_chunks(stmt.value, chunks)
                return f"{name} = {blood_interp(chunks)}"
            sym = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*"}[type(stmt.op)]
            if left_type == btype and left_type in ("i64", "f64"):
                return f"{name} = {name} {sym} {code}"
            if left_type in ("i64", "f64") and btype in ("i64", "f64") and sym != "*":
                return f"{name} = {name} {sym} {code}"
            raise UnsupportedDraft("augmented assignment type mismatch")
        return None

    def tuple_assign_lines(self, stmt):
        if not (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], (ast.Tuple, ast.List))):
            return None
        targets = stmt.targets[0].elts
        if len(targets) < 2:
            return None
        if isinstance(stmt.value, (ast.Tuple, ast.List)) and len(targets) == len(stmt.value.elts):
            if not all(isinstance(target, ast.Name) for target in targets):
                raise UnsupportedDraft("unsupported multiple assignment target")
            evaluated = []
            value_types = []
            for target, value in zip(targets, stmt.value.elts):
                value_code, value_type = self.expr(value)
                if value_type not in ("i64", "f64", "bool", "str"):
                    raise UnsupportedDraft("unsupported multiple assignment target")
                if target.id != "_" and target.id in self.declared and self.types.get(target.id) != value_type:
                    raise UnsupportedDraft("multiple assignment type mismatch")
                if target.id != "_" and target.id in self.params and self.types.get(target.id) != value_type:
                    raise UnsupportedDraft("multiple assignment type mismatch")
                evaluated.append(value_code)
                value_types.append(value_type)
            lines = []
            temps = []
            for index, value_code in enumerate(evaluated):
                tmp = f"tmp_{index}"
                while tmp in self.types or tmp in self.params or tmp in temps:
                    tmp += "_"
                temps.append(tmp)
                lines.append(f"let {tmp} = {value_code}")
            for target, tmp, value_type in zip(targets, temps, value_types):
                if target.id == "_":
                    continue
                if target.id in self.declared or target.id in self.types:
                    lines.append(f"{target.id} = {tmp}")
                else:
                    self.declared.add(target.id)
                    self.types[target.id] = value_type
                    lines.append(f"let {target.id}: {blood_type(value_type)} = {tmp}")
            return lines
        if all(isinstance(target, ast.Name) for target in targets):
            value_code, value_type = self.expr(stmt.value)
            parts = tuple_parts(value_type)
            if parts is not None and len(parts) == len(targets) and all(part in ("i64", "f64", "bool", "str") for part in parts):
                lines = []
                tmp = "tuple_tmp"
                while tmp in self.types or tmp in self.params:
                    tmp += "_"
                lines.append(f"let {tmp} = {value_code}")
                for index, (target, part) in enumerate(zip(targets, parts)):
                    name = target.id
                    if name == "_":
                        continue
                    field = f"{tmp}.{index}.clone()" if part == "str" else f"{tmp}.{index}"
                    if name in self.declared or name in self.types:
                        if self.types.get(name) != part:
                            raise UnsupportedDraft("multiple assignment type mismatch")
                        lines.append(f"{name} = {field}")
                    else:
                        self.declared.add(name)
                        self.types[name] = part
                        lines.append(f"let {name}: {blood_type(part)} = {field}")
                return lines
        return None

    def stmt_lines(self, stmts):
        lines = []
        for stmt in stmts:
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                continue
            if isinstance(stmt, ast.Pass):
                continue
            tuple_lines = self.tuple_assign_lines(stmt)
            if tuple_lines is not None:
                lines.extend(tuple_lines)
                continue
            assign = self.assign_text(stmt)
            if assign is not None:
                lines.append(assign)
                continue
            if isinstance(stmt, ast.For):
                lines.append(self.for_text(stmt))
                continue
            if isinstance(stmt, ast.While):
                lines.append(self.while_text(stmt))
                continue
            if isinstance(stmt, ast.If):
                cond_code, cond_type = self.expr(stmt.test)
                if cond_type != "bool":
                    raise UnsupportedDraft("if condition is not bool")
                body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
                text = f"if {cond_code} {{\n{body}\n}}"
                if stmt.orelse:
                    other = "\n".join("    " + line for line in self.stmt_lines(stmt.orelse))
                    text = f"if {cond_code} {{\n{body}\n}} else {{\n{other}\n}}"
                lines.append(text)
                continue
            append = self.append_text(stmt)
            if append is not None:
                lines.append(append)
                continue
            if isinstance(stmt, ast.Return) and stmt.value is not None:
                if isinstance(stmt.value, ast.Constant) and stmt.value.value is None:
                    if isinstance(self.ret, str) and self.ret.startswith("list<") and self.ret.endswith(">"):
                        lines.append(f"return Vec.new<{blood_type(self.ret[5:-1])}>()")
                        continue
                    if isinstance(self.ret, str) and self.ret.startswith("map<str, ") and self.ret.endswith(">"):
                        lines.append(f"return Map.new<str, {blood_type(self.ret[9:-1])}>()")
                        continue
                code, btype = self.expr(stmt.value)
                code, btype = self.coerce_return_constant(stmt.value, code, btype)
                if btype != self.ret:
                    raise UnsupportedDraft("return type mismatch")
                lines.append(f"return {self.return_value(stmt.value, code, btype)}")
                continue
            if isinstance(stmt, ast.Break):
                lines.append("break")
                continue
            if isinstance(stmt, ast.Continue):
                lines.append("continue")
                continue
            if isinstance(stmt, ast.Raise):
                lines.append(self.raise_text(stmt))
                continue
            raise UnsupportedDraft("unsupported loop statement")
        return lines

    def while_text(self, stmt):
        if stmt.orelse:
            raise UnsupportedDraft("while else is unsupported")
        saved_types = dict(self.types)
        saved_declared = set(self.declared)
        try:
            body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
            if isinstance(stmt.test, ast.Constant) and stmt.test.value is True:
                return f"loop {{\n{body}\n}}"
            cond_code, cond_type = self.expr(stmt.test)
            if cond_type != "bool":
                raise UnsupportedDraft("while condition is not bool")
            return f"while {cond_code} {{\n{body}\n}}"
        finally:
            self.types = saved_types
            self.declared = saved_declared

    def iter_expr(self, node):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "__go_values" and len(node.args) == 1 and not node.keywords:
            code, typ = self.expr(node.args[0])
            if isinstance(typ, str) and typ.startswith("map<str, ") and typ.endswith(">"):
                return f"{code}.values()", typ[9:-1]
            if isinstance(typ, str) and typ.startswith("list<") and typ.endswith(">"):
                return code, typ[5:-1]
            raise UnsupportedDraft("unsupported Go range value source")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "range":
            args = node.args
            if len(args) == 1:
                start_code = "0"
                stop_code, stop_type = self.expr(args[0])
            elif len(args) in (2, 3):
                start_code, start_type = self.expr(args[0])
                stop_code, stop_type = self.expr(args[1])
                if start_type != "i64":
                    raise UnsupportedDraft("range start must be i64")
                if len(args) == 3:
                    if not (isinstance(args[2], ast.Constant) and args[2].value == 1):
                        raise UnsupportedDraft("only range step 1 is supported")
            else:
                raise UnsupportedDraft("unsupported range call")
            if stop_type != "i64":
                raise UnsupportedDraft("range bound must be i64")
            return f"{start_code}..{stop_code}", "i64"
        iter_code, iter_type = self.expr(node)
        if isinstance(iter_type, str) and iter_type.startswith("map<str, ") and iter_type.endswith(">"):
            return f"{iter_code}.keys()", "str"
        if not (isinstance(iter_type, str) and iter_type.startswith("list<") and iter_type.endswith(">")):
            raise UnsupportedDraft("unsupported for iterable")
        return iter_code, iter_type[5:-1]

    def enumerate_for(self, stmt):
        if not (
            isinstance(stmt.target, ast.Tuple)
            and len(stmt.target.elts) == 2
            and all(isinstance(element, ast.Name) for element in stmt.target.elts)
        ):
            raise UnsupportedDraft("unsupported for target")
        call = stmt.iter
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "enumerate"):
            raise UnsupportedDraft("unsupported for target")
        start_node = None
        if len(call.args) == 1 and not call.keywords:
            pass
        elif len(call.args) == 2 and not call.keywords:
            start_node = call.args[1]
        elif len(call.args) == 1 and len(call.keywords) == 1 and call.keywords[0].arg == "start":
            start_node = call.keywords[0].value
        else:
            raise UnsupportedDraft("unsupported for target")
        index_name = stmt.target.elts[0].id
        value_name = stmt.target.elts[1].id
        seq_code, seq_type = self.expr(call.args[0])
        if not (isinstance(seq_type, str) and seq_type.startswith("list<") and seq_type.endswith(">")):
            raise UnsupportedDraft("unsupported for iterable")
        value_type = seq_type[5:-1]
        start_code = None
        if start_node is not None:
            start_code, start_type = self.expr(start_node)
            if start_type != "i64":
                raise UnsupportedDraft("enumerate start must be i64")
        saved_types = dict(self.types)
        saved_declared = set(self.declared)
        try:
            self.types[index_name] = "i64"
            self.types[value_name] = value_type
            self.declared.add(index_name)
            self.declared.add(value_name)
            body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
        finally:
            self.types = saved_types
            self.declared = saved_declared
        index_var = f"{index_name}_index"
        while index_var in self.types or index_var in self.params:
            index_var += "_"
        access = f"{seq_code}[{index_var}.to_u64()]"
        if value_type == "str":
            access += ".clone()"
        start_lines = ""
        index_expr = index_var
        if start_code is not None:
            start_var = f"{index_name}_start"
            while start_var in self.types or start_var in self.params or start_var == index_var:
                start_var += "_"
            start_lines = f"let {start_var} = {start_code}\n"
            index_expr = f"{index_var} + {start_var}"
        return (
            f"{start_lines}for {index_var} in 0..({seq_code}.len().to_i64()) {{\n"
            f"    let {index_name} = {index_expr}\n"
            f"    let {value_name} = {access}\n"
            f"{body}\n}}"
        )

    def for_text(self, stmt):
        if isinstance(stmt.target, ast.Tuple):
            items_source = None
            if (
                len(stmt.target.elts) == 2
                and all(isinstance(element, ast.Name) for element in stmt.target.elts)
                and isinstance(stmt.iter, ast.Call)
                and isinstance(stmt.iter.func, ast.Attribute)
                and stmt.iter.func.attr == "items"
                and not stmt.iter.args
                and not stmt.iter.keywords
            ):
                items_source = stmt.iter.func.value
            elif (
                len(stmt.target.elts) == 2
                and all(isinstance(element, ast.Name) for element in stmt.target.elts)
                and isinstance(stmt.iter, ast.Call)
                and isinstance(stmt.iter.func, ast.Name)
                and stmt.iter.func.id == "__go_pairs"
                and len(stmt.iter.args) == 1
                and not stmt.iter.keywords
            ):
                items_source = stmt.iter.args[0]
            if items_source is not None:
                map_code, map_type = self.expr(items_source)
                if isinstance(map_type, str) and map_type.startswith("list<") and map_type.endswith(">"):
                    synthetic = ast.For(target=stmt.target, iter=ast.Call(func=ast.Name(id="enumerate", ctx=ast.Load()), args=[items_source], keywords=[]), body=stmt.body)
                    return self.enumerate_for(synthetic)
                if isinstance(map_type, str) and map_type.startswith("map<str, ") and map_type.endswith(">"):
                    key_name = stmt.target.elts[0].id
                    value_name = stmt.target.elts[1].id
                    value_type = map_type[9:-1]
                    entry_var = f"{key_name}_entry"
                    while entry_var in self.types or entry_var in self.params:
                        entry_var += "_"
                    saved_types = dict(self.types)
                    saved_declared = set(self.declared)
                    try:
                        self.types[key_name] = "str"
                        self.types[value_name] = value_type
                        self.declared.add(key_name)
                        self.declared.add(value_name)
                        body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
                    finally:
                        self.types = saved_types
                        self.declared = saved_declared
                    return (
                        f"for {entry_var} in {map_code}.entries() {{\n"
                        f"    let {key_name} = {entry_var}.0\n"
                        f"    let {value_name} = {entry_var}.1\n"
                        f"{body}\n}}"
                    )
                if map_type == "str":
                    index_name = stmt.target.elts[0].id
                    rune_name = stmt.target.elts[1].id
                    saved_types = dict(self.types)
                    saved_declared = set(self.declared)
                    try:
                        if index_name != "_":
                            self.types[index_name] = "i64"
                            self.declared.add(index_name)
                        if rune_name != "_":
                            self.types[rune_name] = "i64"
                            self.declared.add(rune_name)
                        body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
                    finally:
                        self.types = saved_types
                        self.declared = saved_declared
                    pair_var = "go_str_pair"
                    while pair_var in self.types or pair_var in self.params:
                        pair_var += "_"
                    index_decl = "" if index_name == "_" else f"    let {index_name}: i64 = {pair_var}_ix.to_i64()\n"
                    rune_decl = "" if rune_name == "_" else f"    let {rune_name}: i64 = {pair_var}_ch.to_i64()\n"
                    return (
                        f"for {pair_var} in {map_code}.char_indices() {{\n"
                        f"    let {pair_var}_ix: u64 = {pair_var}.0\n"
                        f"    let {pair_var}_ch: u32 = {pair_var}.1\n"
                        f"{index_decl}{rune_decl}"
                        f"{body}\n}}\n"
                    )
            return self.enumerate_for(stmt)
        if (
            isinstance(stmt.target, ast.Name)
            and isinstance(stmt.iter, ast.Call)
            and isinstance(stmt.iter.func, ast.Name)
            and stmt.iter.func.id == "range"
            and len(stmt.iter.args) == 3
            and not stmt.iter.keywords
            and signed_int_literal(stmt.iter.args[2]) is not None
            and signed_int_literal(stmt.iter.args[2]) not in (0, 1)
        ):
            start_code, start_type = self.expr(stmt.iter.args[0])
            stop_code, stop_type = self.expr(stmt.iter.args[1])
            if start_type != "i64" or stop_type != "i64":
                raise UnsupportedDraft("range bounds must be i64")
            target = stmt.target.id
            step = signed_int_literal(stmt.iter.args[2])
            comparison = "<" if step > 0 else ">"
            already_declared = target in self.declared
            saved_types = dict(self.types)
            saved_declared = set(self.declared)
            try:
                self.types[target] = "i64"
                self.declared.add(target)
                body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
            finally:
                self.types = saved_types
                self.declared = saved_declared
            stop_var = "range_stop"
            while stop_var in self.types or stop_var in self.params or stop_var == target:
                stop_var += "_"
            decl = f"{target} = {start_code}" if already_declared else f"let {target} = {start_code}"
            return (
                f"{decl}\n"
                f"let {stop_var} = {stop_code}\n"
                f"while {target} {comparison} {stop_var} {{\n"
                f"{body}\n"
                f"    {target} = {target} + {step}i64\n"
                f"}}"
            )
        if (
            isinstance(stmt.target, ast.Name)
            and isinstance(stmt.iter, ast.Call)
            and isinstance(stmt.iter.func, ast.Name)
            and stmt.iter.func.id == "__go_keys"
            and len(stmt.iter.args) == 1
            and not stmt.iter.keywords
        ):
            source = stmt.iter.args[0]
            map_code, map_type = self.expr(source)
            if isinstance(map_type, str) and map_type.startswith("map<str, ") and map_type.endswith(">"):
                target = stmt.target.id
                saved_types = dict(self.types)
                saved_declared = set(self.declared)
                try:
                    self.types[target] = "str"
                    body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
                finally:
                    self.types = saved_types
                    self.declared = saved_declared
                return f"for {target} in {map_code}.keys() {{\n{body}\n}}"
            if map_type == "i64":
                synthetic = ast.For(target=stmt.target, iter=ast.Call(func=ast.Name(id="range", ctx=ast.Load()), args=[ast.Constant(value=0), source], keywords=[]), body=stmt.body)
                return self.for_text(synthetic)
            synthetic = ast.For(target=stmt.target, iter=ast.Call(func=ast.Name(id="range", ctx=ast.Load()), args=[ast.Call(func=ast.Name(id="len", ctx=ast.Load()), args=[source], keywords=[])], keywords=[]), body=stmt.body)
            return self.for_text(synthetic)
        if (
            isinstance(stmt.target, ast.Name)
            and isinstance(stmt.iter, ast.Call)
            and isinstance(stmt.iter.func, ast.Name)
            and stmt.iter.func.id == "__go_values"
            and len(stmt.iter.args) == 1
            and not stmt.iter.keywords
        ):
            source = stmt.iter.args[0]
            source_code, source_type = self.expr(source)
            if source_type == "str":
                target = stmt.target.id
                ch_var = "go_char"
                u_var = "go_u32"
                while ch_var in self.types or ch_var in self.params:
                    ch_var += "_"
                while u_var in self.types or u_var in self.params or u_var == ch_var:
                    u_var += "_"
                saved_types = dict(self.types)
                saved_declared = set(self.declared)
                try:
                    self.types[target] = "i64"
                    self.declared.add(target)
                    body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
                finally:
                    self.types = saved_types
                    self.declared = saved_declared
                return (
                    f"for {ch_var} in {source_code}.chars() {{\n"
                    f"    let {u_var}: u32 = {ch_var}\n"
                    f"    let {target}: i64 = {u_var}.to_i64()\n"
                    f"{body}\n"
                    f"}}"
                )
        if not isinstance(stmt.target, ast.Name):
            raise UnsupportedDraft("unsupported for target")
        target = stmt.target.id
        saved_types = dict(self.types)
        saved_declared = set(self.declared)
        try:
            bounds, target_type = self.iter_expr(stmt.iter)
            self.types[target] = target_type
            body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
            return f"for {target} in {bounds} {{\n{body}\n}}"
        finally:
            self.types = saved_types
            self.declared = saved_declared

    def listcomp_return(self, node):
        if len(node.generators) != 1:
            raise UnsupportedDraft("only single-generator comprehensions are supported")
        gen = node.generators[0]
        if gen.is_async or not isinstance(gen.target, ast.Name):
            raise UnsupportedDraft("unsupported comprehension target")
        saved_types = dict(self.types)
        saved_declared = set(self.declared)
        try:
            bounds, target_type = self.iter_expr(gen.iter)
            self.types[gen.target.id] = target_type
            conditions = []
            for condition in gen.ifs:
                cond_code, cond_type = self.expr(condition)
                if cond_type != "bool":
                    raise UnsupportedDraft("comprehension condition is not bool")
                conditions.append(f"({cond_code})")
            code, btype = self.expr(node.elt)
            if btype.startswith("map<"):
                raise UnsupportedDraft("map comprehension is unsupported")
            result_type = f"list<{btype}>"
            if result_type != self.ret:
                raise UnsupportedDraft("return type mismatch")
            pushed = f"{code}.clone()" if isinstance(node.elt, ast.Name) and (btype == "str" or btype.startswith("list<")) else code
            body = f"out.push({pushed})"
            if conditions:
                body = f"if {' && '.join(conditions)} {{\n    {body}\n}}"
            return [
                ("stmt", f"let out = Vec.new<{blood_type(btype)}>()"),
                ("stmt", f"for {gen.target.id} in {bounds} {{\n    {body}\n}}"),
                ("expr", "out"),
            ]
        finally:
            self.types = saved_types
            self.declared = saved_declared

    def dictcomp_return(self, node):
        if len(node.generators) != 1:
            raise UnsupportedDraft("only single-generator comprehensions are supported")
        gen = node.generators[0]
        if gen.is_async or not isinstance(gen.target, ast.Name):
            raise UnsupportedDraft("unsupported comprehension target")
        expected_inner = self.ret[9:-1]
        saved_types = dict(self.types)
        saved_declared = set(self.declared)
        try:
            bounds, target_type = self.iter_expr(gen.iter)
            self.types[gen.target.id] = target_type
            conditions = []
            for condition in gen.ifs:
                cond_code, cond_type = self.expr(condition)
                if cond_type != "bool":
                    raise UnsupportedDraft("comprehension condition is not bool")
                conditions.append(f"({cond_code})")
            key_code, key_type = self.expr(node.key)
            if key_type != "str":
                raise UnsupportedDraft("map key must be str")
            value_code, value_type = self.expr(node.value)
            if value_type != expected_inner:
                raise UnsupportedDraft("comprehension value type mismatch")
            if isinstance(node.key, ast.Name) and key_type == "str":
                key_code = f"{key_code}.clone()"
            if expected_inner == "str" and isinstance(node.value, ast.Name):
                value_code = f"{value_code}.clone()"
            body = (
                f"let comp_key = {key_code}\n"
                f"    let comp_value = {value_code}\n"
                f"    out.insert(comp_key, comp_value)"
            )
            if conditions:
                body = f"if {' && '.join(conditions)} {{\n        {body}\n    }}"
            return [
                ("stmt", f"let out = Map.new<str, {blood_type(expected_inner)}>()"),
                ("stmt", f"for {gen.target.id} in {bounds} {{\n    {body}\n}}"),
                ("expr", "out"),
            ]
        finally:
            self.types = saved_types
            self.declared = saved_declared

    def block(self, stmts, final=True):
        lines = []
        for index, stmt in enumerate(stmts):
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                continue
            if isinstance(stmt, ast.Pass):
                continue
            if isinstance(stmt, ast.Return):
                if index != len(stmts) - 1 or stmt.value is None:
                    raise UnsupportedDraft("unsupported return placement")
                if isinstance(stmt.value, ast.Constant) and stmt.value.value is None:
                    if isinstance(self.ret, str) and self.ret.startswith("list<") and self.ret.endswith(">"):
                        lines.append(("expr", f"Vec.new<{blood_type(self.ret[5:-1])}>()"))
                        return lines
                    if isinstance(self.ret, str) and self.ret.startswith("map<str, ") and self.ret.endswith(">"):
                        lines.append(("expr", f"Map.new<str, {blood_type(self.ret[9:-1])}>()"))
                        return lines
                    raise UnsupportedDraft("unsupported nil return")
                if isinstance(stmt.value, ast.ListComp):
                    lines.extend(self.listcomp_return(stmt.value))
                    return lines
                if isinstance(stmt.value, ast.DictComp):
                    if not (isinstance(self.ret, str) and self.ret.startswith("map<str, ") and self.ret.endswith(">")):
                        raise UnsupportedDraft("return type mismatch")
                    lines.extend(self.dictcomp_return(stmt.value))
                    return lines
                if (
                    isinstance(stmt.value, ast.BinOp)
                    and isinstance(stmt.value.op, ast.Add)
                    and isinstance(self.ret, str)
                    and self.ret.startswith("list<")
                    and self.ret.endswith(">")
                    and not isinstance(stmt.value.left, ast.List)
                    and not isinstance(stmt.value.right, ast.List)
                ):
                    left_code, left_type = self.expr(stmt.value.left)
                    right_code, right_type = self.expr(stmt.value.right)
                    if left_type != self.ret or right_type != self.ret:
                        raise UnsupportedDraft("list concatenation type mismatch")
                    inner = self.ret[5:-1]
                    out_var = "concat_out"
                    while out_var in self.types or out_var in self.params:
                        out_var += "_"
                    item_var = "concat_item"
                    while item_var in self.types or item_var in self.params or item_var == out_var:
                        item_var += "_"
                    pushed = f"{item_var}.clone()" if inner == "str" else item_var
                    lines.append(("stmt", f"let {out_var} = {left_code}.clone()"))
                    lines.append(("stmt", f"for {item_var} in {right_code} {{\n    {out_var}.push({pushed})\n}}"))
                    lines.append(("expr", out_var))
                    return lines
                if (
                    isinstance(stmt.value, ast.BinOp)
                    and isinstance(stmt.value.op, ast.Add)
                    and isinstance(self.ret, str)
                    and self.ret.startswith("list<")
                    and self.ret.endswith(">")
                    and isinstance(stmt.value.left, ast.List)
                    and not isinstance(stmt.value.right, ast.List)
                ):
                    right_code, right_type = self.expr(stmt.value.right)
                    if right_type != self.ret:
                        raise UnsupportedDraft("list concatenation type mismatch")
                    inner = self.ret[5:-1]
                    lines.append(("stmt", f"let out = Vec.new<{blood_type(inner)}>()"))
                    for element in stmt.value.left.elts:
                        element_code, element_type = self.expr(element)
                        if element_type != inner:
                            raise UnsupportedDraft("list concatenation element type mismatch")
                        if inner == "str" and not isinstance(element, ast.Constant):
                            element_code = f"{element_code}.clone()"
                        lines.append(("stmt", f"out.push({element_code})"))
                    item_var = "concat_item"
                    while item_var in self.types or item_var in self.params:
                        item_var += "_"
                    pushed = f"{item_var}.clone()" if inner == "str" else item_var
                    lines.append(("stmt", f"for {item_var} in {right_code} {{\n    out.push({pushed})\n}}"))
                    lines.append(("expr", "out"))
                    return lines
                if (
                    isinstance(stmt.value, ast.BinOp)
                    and isinstance(stmt.value.op, ast.Add)
                    and isinstance(self.ret, str)
                    and self.ret.startswith("list<")
                    and self.ret.endswith(">")
                    and isinstance(stmt.value.right, ast.List)
                ):
                    left_code, left_type = self.expr(stmt.value.left)
                    if left_type != self.ret:
                        raise UnsupportedDraft("list concatenation type mismatch")
                    inner = self.ret[5:-1]
                    lines.append(("stmt", f"let out = {left_code}.clone()"))
                    for element in stmt.value.right.elts:
                        element_code, element_type = self.expr(element)
                        if element_type != inner:
                            raise UnsupportedDraft("list concatenation element type mismatch")
                        if inner == "str":
                            element_code = f"{element_code}.clone()"
                        lines.append(("stmt", f"out.push({element_code})"))
                    lines.append(("expr", "out"))
                    return lines
                if isinstance(stmt.value, ast.Dict):
                    if not (isinstance(self.ret, str) and self.ret.startswith("map<str, ") and self.ret.endswith(">")):
                        raise UnsupportedDraft("return type mismatch")
                    expected_inner = self.ret[9:-1]
                    entries = []
                    inner = None
                    for key_node, value_node in zip(stmt.value.keys, stmt.value.values):
                        if key_node is None:
                            raise UnsupportedDraft("dict unpacking is unsupported")
                        key_code, key_type = self.expr(key_node)
                        if key_type != "str":
                            raise UnsupportedDraft("map key must be str")
                        val_code, val_type = self.expr(value_node)
                        if val_type not in ("i64", "f64", "bool", "str"):
                            raise UnsupportedDraft("unsupported map value type in draft")
                        if inner is None:
                            inner = val_type
                        elif inner != val_type:
                            raise UnsupportedDraft("map value type mismatch")
                        key_value = f"{key_code}.clone()" if key_type == "str" and not isinstance(key_node, ast.Constant) else key_code
                        item_value = f"{val_code}.clone()" if val_type == "str" and not isinstance(value_node, ast.Constant) else val_code
                        entries.append((key_value, item_value))
                    if inner is not None and inner != expected_inner:
                        raise UnsupportedDraft("return type mismatch")
                    if not entries:
                        lines.append(("expr", f"Map.new<str, {blood_type(expected_inner)}>()"))
                        return lines
                    lines.append(("stmt", f"let out = Map.new<str, {blood_type(expected_inner)}>()"))
                    for key_code, val_code in entries:
                        lines.append(("stmt", f"out.insert({key_code}, {val_code})"))
                    lines.append(("expr", "out"))
                    return lines
                if (
                    isinstance(stmt.value, ast.Call)
                    and isinstance(stmt.value.func, ast.Name)
                    and stmt.value.func.id in ("min", "max")
                    and len(stmt.value.args) == 1
                    and not stmt.value.keywords
                    and self.ret in ("i64", "f64", "str")
                ):
                    seq_code, seq_type = self.expr(stmt.value.args[0])
                    if isinstance(seq_type, str) and seq_type.startswith("list<") and seq_type.endswith(">") and seq_type[5:-1] == self.ret:
                        best_var = "best_value"
                        while best_var in self.types or best_var in self.params:
                            best_var += "_"
                        item_var = "best_item"
                        while item_var in self.types or item_var in self.params or item_var == best_var:
                            item_var += "_"
                        op = ">" if stmt.value.func.id == "max" else "<"
                        first = f"{seq_code}[0u64].clone()" if self.ret == "str" else f"{seq_code}[0u64]"
                        item_value = f"{item_var}.clone()" if self.ret == "str" else item_var
                        lines.append(("stmt", f"let {best_var} = {first}"))
                        lines.append(("stmt", f"for {item_var} in {seq_code} {{\n    if {item_var} {op} {best_var} {{\n        {best_var} = {item_value}\n    }}\n}}"))
                        lines.append(("expr", best_var))
                        return lines
                if (
                    isinstance(stmt.value, ast.Call)
                    and isinstance(stmt.value.func, ast.Name)
                    and stmt.value.func.id == "list"
                    and len(stmt.value.args) == 1
                    and not stmt.value.keywords
                    and isinstance(self.ret, str)
                    and self.ret in ("list<i64>", "list<str>")
                    and isinstance(stmt.value.args[0], ast.Call)
                    and isinstance(stmt.value.args[0].func, ast.Name)
                    and stmt.value.args[0].func.id == "reversed"
                    and len(stmt.value.args[0].args) == 1
                    and not stmt.value.args[0].keywords
                ):
                    seq_code, seq_type = self.expr(stmt.value.args[0].args[0])
                    if seq_type == self.ret:
                        out_var = "reversed_out"
                        while out_var in self.types or out_var in self.params:
                            out_var += "_"
                        lines.append(("stmt", f"let {out_var} = {seq_code}.clone()"))
                        lines.append(("stmt", f"{out_var}.reverse()"))
                        lines.append(("expr", out_var))
                        return lines
                if (
                    isinstance(stmt.value, ast.Call)
                    and isinstance(stmt.value.func, ast.Name)
                    and stmt.value.func.id == "sorted"
                    and len(stmt.value.args) == 1
                    and isinstance(self.ret, str)
                    and self.ret in ("list<i64>", "list<str>")
                ):
                    reverse = False
                    valid_keywords = True
                    for keyword in stmt.value.keywords:
                        if keyword.arg == "reverse" and isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, bool):
                            reverse = keyword.value.value
                        else:
                            valid_keywords = False
                    if valid_keywords:
                        seq_code, seq_type = self.expr(stmt.value.args[0])
                        if seq_type == self.ret:
                            out_var = "sorted_out"
                            while out_var in self.types or out_var in self.params:
                                out_var += "_"
                            lines.append(("stmt", f"let {out_var} = {seq_code}.clone()"))
                            lines.append(("stmt", f"{out_var}.sort()"))
                            if reverse:
                                lines.append(("stmt", f"{out_var}.reverse()"))
                            lines.append(("expr", out_var))
                            return lines
                if (
                    isinstance(stmt.value, ast.Call)
                    and isinstance(stmt.value.func, ast.Name)
                    and stmt.value.func.id == "sum"
                    and len(stmt.value.args) in (1, 2)
                    and self.ret in ("i64", "f64")
                ):
                    start_node = stmt.value.args[1] if len(stmt.value.args) == 2 else None
                    valid_keywords = True
                    for keyword in stmt.value.keywords:
                        if keyword.arg == "start" and start_node is None:
                            start_node = keyword.value
                        else:
                            valid_keywords = False
                    if valid_keywords:
                        seq_code, seq_type = self.expr(stmt.value.args[0])
                        if isinstance(seq_type, str) and seq_type.startswith("list<") and seq_type.endswith(">") and seq_type[5:-1] == self.ret:
                            initial = "0" if self.ret == "i64" else "0.0"
                            if start_node is not None:
                                start_code, start_type = self.expr(start_node)
                                if start_type != self.ret:
                                    raise UnsupportedDraft("sum start type mismatch")
                                initial = start_code
                            total_var = "sum_total"
                            while total_var in self.types or total_var in self.params:
                                total_var += "_"
                            item_var = "sum_item"
                            while item_var in self.types or item_var in self.params or item_var == total_var:
                                item_var += "_"
                            lines.append(("stmt", f"let {total_var} = {initial}"))
                            lines.append(("stmt", f"for {item_var} in {seq_code} {{\n    {total_var} = {total_var} + {item_var}\n}}"))
                            lines.append(("expr", total_var))
                            return lines
                code, btype = self.expr(stmt.value)
                code, btype = self.coerce_return_constant(stmt.value, code, btype)
                if btype != self.ret:
                    raise UnsupportedDraft("return type mismatch")
                lines.append(("expr", self.return_value(stmt.value, code, btype)))
                return lines
            tuple_lines = self.tuple_assign_lines(stmt)
            if tuple_lines is not None:
                lines.extend(("stmt", text) for text in tuple_lines)
                continue
            assign = self.assign_text(stmt)
            if assign is not None:
                lines.append(("stmt", assign))
                continue
            if isinstance(stmt, ast.For):
                lines.append(("stmt", self.for_text(stmt)))
                continue
            if isinstance(stmt, ast.While):
                lines.append(("stmt", self.while_text(stmt)))
                continue
            if isinstance(stmt, ast.If) and index == len(stmts) - 1:
                cond_code, cond_type = self.expr(stmt.test)
                if cond_type != "bool":
                    raise UnsupportedDraft("if condition is not bool")
                body_lines = self.branch(stmt.body)
                else_lines = self.branch(stmt.orelse)
                lines.append(("expr", f"if {cond_code} {{\n        {body_lines}\n    }} else {{\n        {else_lines}\n    }}"))
                return lines
            if (
                isinstance(stmt, ast.If)
                and stmts[index + 1:]
                and self.terminates(stmt.body)
                and all(isinstance(s, (ast.If, ast.Return, ast.Raise)) for s in stmts[index + 1:])
                and not (stmt.orelse and self.terminates(stmt.orelse))
            ):
                combined = ast.If(test=stmt.test, body=stmt.body, orelse=stmt.orelse + stmts[index + 1:])
                lines.extend(self.block([combined]))
                return lines
            if isinstance(stmt, ast.If):
                lines.append(("stmt", self.stmt_lines([stmt])[0]))
                continue
            append = self.append_text(stmt)
            if append is not None:
                lines.append(("stmt", append))
                continue
            if isinstance(stmt, ast.Raise):
                lines.append(("stmt", self.raise_text(stmt)))
                continue
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                raise UnsupportedDraft("unsupported call statement")
            raise UnsupportedDraft(f"unsupported statement {type(stmt).__name__}")
        return lines

    def raise_text(self, stmt):
        exc = stmt.exc
        if isinstance(exc, ast.Call):
            exc = exc.func
        if not isinstance(exc, ast.Name) or not safe_str(exc.id):
            raise UnsupportedDraft("unsupported raise target")
        return f"fail PortError.Failed {{ kind: {blood_literal(exc.id)} }}"

    def terminates(self, stmts):
        if not stmts:
            return False
        last = stmts[-1]
        if isinstance(last, (ast.Return, ast.Raise)):
            return True
        if isinstance(last, ast.If) and last.orelse:
            return self.terminates(last.body) and self.terminates(last.orelse)
        return False

    def branch(self, stmts):
        if len(stmts) == 1 and isinstance(stmts[0], ast.Raise):
            return self.raise_text(stmts[0])
        if len(stmts) > 1 and isinstance(stmts[0], ast.If) and not stmts[0].orelse:
            return self.branch([ast.If(test=stmts[0].test, body=stmts[0].body, orelse=stmts[1:])])
        if len(stmts) == 1 and isinstance(stmts[0], ast.Return) and stmts[0].value is not None:
            lines = self.block(stmts)
            if len(lines) == 1:
                return lines[0][1]
            return "\n        ".join(text for _kind, text in lines)
        if len(stmts) == 1 and isinstance(stmts[0], ast.If):
            inner = self.block(stmts)
            return inner[0][1]
        lines = self.block(stmts)
        if lines and lines[-1][0] == "expr":
            return "\n        ".join(text for _kind, text in lines)
        raise UnsupportedDraft("unsupported branch body")

    def translate(self, node):
        args = []
        source_args = list(node.args.args) + list(node.args.kwonlyargs)
        if self.drop_first:
            source_args = source_args[self.drop_first:]
        for param in source_args:
            name = param.arg
            if name not in self.types:
                raise UnsupportedDraft("parameter type missing")
            arg_text = f"{name}: {blood_type(self.types[name])}"
            if name in self.defaults:
                arg_text += f" = {blood_default_literal(self.types[name], self.defaults[name])}"
            args.append(arg_text)
        assigned = set()
        for sub in ast.walk(node):
            if isinstance(sub, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
                targets = sub.targets if isinstance(sub, ast.Assign) else [sub.target]
                expanded = []
                for target in targets:
                    if isinstance(target, (ast.Tuple, ast.List)):
                        expanded.extend(target.elts)
                    else:
                        expanded.append(target)
                for target in expanded:
                    if isinstance(target, ast.Name) and target.id in self.params:
                        assigned.add(target.id)
        shadows = []
        for param in source_args:
            name = param.arg
            if name not in assigned:
                continue
            btype = self.types[name]
            if btype in ("i64", "f64", "bool"):
                shadows.append(f"    let {name} = {name}")
            elif btype == "str" or (isinstance(btype, str) and (btype.startswith("list<") or btype.startswith("map<"))):
                shadows.append(f"    let {name} = {name}.clone()")
            else:
                raise UnsupportedDraft("reassigns a parameter")
        body = self.block(node.body)
        lines = list(shadows)
        for kind, text in body:
            if kind == "stmt":
                lines.append("    " + text)
            else:
                lines.append("    " + text)
        fails = " fails { PortError }" if self.fails else ""
        header = f"pub fn {self.types['__fn_name__']}({', '.join(args)}) -> {blood_type(self.ret)}{fails} {{"
        return header + "\n" + "\n".join(lines) + "\n}"


def find_py_function(project, info):
    path = project / info["file"]
    tree = ast.parse(path.read_bytes())
    if info.get("class"):
        for node in tree.body:
            if not (isinstance(node, ast.ClassDef) and node.name == info["class"]):
                continue
            for method in node.body:
                if isinstance(method, ast.FunctionDef) and method.name == info.get("method"):
                    return method
        return None
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == info["func"] and not isinstance(node, ast.AsyncFunctionDef):
            return node
    return None


JS_TOKEN_RE = re.compile(
    r"\s*(?:(?P<num>\d+\.\d+|\d+)|(?P<str>\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*')|(?P<tpl>`(?:\\.|[^`\\])*`)|(?P<id>[A-Za-z_$][\w$]*)|(?P<op>===|!==|==|!=|<=|>=|&&|\|\||=>|\+\+|--|\+=|-=|\*=|/=|[+\-*/%<>!?:=(),;.{}&|[\]]))"
)


def parse_js_template(raw, param_map):
    body = raw[1:-1]
    values = []
    text = []
    escapes = {"n": "\n", "r": "\r", "t": "\t", "\\": "\\", "`": "`", "$": "$"}
    index = 0
    while index < len(body):
        ch = body[index]
        if ch == "\\":
            if index + 1 >= len(body) or body[index + 1] not in escapes:
                raise UnsupportedDraft("unsupported template escape")
            text.append(escapes[body[index + 1]])
            index += 2
            continue
        if ch == "$" and index + 1 < len(body) and body[index + 1] == "{":
            if text:
                values.append(ast.Constant(value="".join(text)))
                text = []
            depth = 1
            scan = index + 2
            while scan < len(body) and depth:
                if body[scan] == "{":
                    depth += 1
                elif body[scan] == "}":
                    depth -= 1
                scan += 1
            if depth:
                raise UnsupportedDraft("unterminated template expression")
            parser = JsParser(body[index + 2:scan - 1], param_map)
            expr = parser.expression()
            if parser.i != len(parser.tokens):
                raise UnsupportedDraft("unsupported template expression")
            values.append(ast.FormattedValue(value=expr, conversion=-1, format_spec=None))
            index = scan
            continue
        text.append(ch)
        index += 1
    if text:
        values.append(ast.Constant(value="".join(text)))
    if not values:
        values.append(ast.Constant(value=""))
    return ast.JoinedStr(values=values)


def tokenize_js(source):
    tokens = []
    index = 0
    while index < len(source):
        if source[index].isspace():
            index += 1
            continue
        if source.startswith("//", index):
            newline = source.find("\n", index)
            index = len(source) if newline < 0 else newline + 1
            continue
        match = JS_TOKEN_RE.match(source, index)
        if not match:
            raise UnsupportedDraft(f"unsupported JS token near {source[index:index + 12]!r}")
        kind = match.lastgroup
        tokens.append((kind, match.group(kind)))
        index = match.end()
    return tokens


def unescape_js_string(raw):
    quote = raw[0]
    body = raw[1:-1]
    out = []
    i = 0
    escapes = {"n": "\n", "r": "\r", "t": "\t", "\\": "\\", "'": "'", '"': '"', "0": "\0", "a": "\a", "b": "\b", "f": "\f", "v": "\v"}
    while i < len(body):
        ch = body[i]
        if ch == "\\":
            if i + 1 >= len(body):
                raise UnsupportedDraft("bad string escape")
            nxt = body[i + 1]
            if nxt in escapes:
                out.append(escapes[nxt])
                i += 2
                continue
            if nxt in ("x", "u"):
                width = 2 if nxt == "x" else 4
                digits = body[i + 2:i + 2 + width]
                if len(digits) == width and all(c in "0123456789abcdefABCDEF" for c in digits):
                    out.append(chr(int(digits, 16)))
                    i += 2 + width
                    continue
            raise UnsupportedDraft("unsupported string escape")
        out.append(ch)
        i += 1
    return "".join(out)


class JsParser:
    def __init__(self, source, param_map):
        self.tokens = tokenize_js(source)
        self.i = 0
        self.param_map = param_map

    def peek(self):
        return self.tokens[self.i] if self.i < len(self.tokens) else (None, None)

    def next(self):
        tok = self.peek()
        self.i += 1
        return tok

    def accept(self, value):
        kind, tok = self.peek()
        if tok == value and kind in ("op", "id"):
            self.i += 1
            return True
        return False

    def expect(self, value):
        if not self.accept(value):
            raise UnsupportedDraft(f"expected {value} in JS body")

    def statement(self):
        if self.accept(";"):
            return ast.Pass()
        if self.accept("return"):
            if self.accept(";"):
                return ast.Return(value=None)
            expr = self.expression()
            self.accept(";")
            return ast.Return(value=expr)
        if self.accept("let") or self.accept("const") or self.accept("var"):
            kind, name = self.next()
            if kind != "id":
                raise UnsupportedDraft("bad JS declaration")
            self.expect("=")
            expr = self.expression()
            self.accept(";")
            return ast.Assign(targets=[ast.Name(id=self.param_map.get(name, name), ctx=ast.Store())], value=expr)
        if self.accept("if"):
            return self.if_statement()
        if self.accept("for"):
            return self.for_statement()
        if self.accept("while"):
            self.expect("(")
            cond = self.expression()
            self.expect(")")
            body = self.branch()
            return ast.While(test=cond, body=body, orelse=[])
        if self.accept("break"):
            self.accept(";")
            return ast.Break()
        if self.accept("continue"):
            self.accept(";")
            return ast.Continue()
        kind, name = self.peek()
        if kind == "id":
            self.next()
            if self.accept("="):
                expr = self.expression()
                self.accept(";")
                return ast.Assign(targets=[ast.Name(id=self.param_map.get(name, name), ctx=ast.Store())], value=expr)
            aug = {"+=": ast.Add, "-=": ast.Sub, "*=": ast.Mult, "/=": ast.Div}
            for token, op in aug.items():
                if self.accept(token):
                    expr = self.expression()
                    self.accept(";")
                    if token == "/=":
                        raise UnsupportedDraft("unsupported JS augmented division")
                    return ast.AugAssign(target=ast.Name(id=self.param_map.get(name, name), ctx=ast.Store()), op=op(), value=expr)
            if self.accept("++"):
                self.accept(";")
                return ast.AugAssign(target=ast.Name(id=self.param_map.get(name, name), ctx=ast.Store()), op=ast.Add(), value=ast.Constant(value=1))
            if self.accept("--"):
                self.accept(";")
                return ast.AugAssign(target=ast.Name(id=self.param_map.get(name, name), ctx=ast.Store()), op=ast.Sub(), value=ast.Constant(value=1))
            if self.accept("."):
                kind2, method = self.next()
                if kind2 != "id" or method != "push":
                    raise UnsupportedDraft("unsupported JS method statement")
                self.expect("(")
                value = self.expression()
                self.expect(")")
                self.accept(";")
                return ast.Expr(value=ast.Call(func=ast.Attribute(value=ast.Name(id=self.param_map.get(name, name), ctx=ast.Load()), attr="append", ctx=ast.Load()), args=[value], keywords=[]))
            raise UnsupportedDraft("unsupported JS statement")
        raise UnsupportedDraft("unsupported JS statement")

    def if_statement(self):
        self.expect("(")
        cond = self.expression()
        self.expect(")")
        body = self.branch()
        orelse = []
        if self.accept("else"):
            if self.accept("if"):
                orelse = [self.if_statement()]
            else:
                orelse = self.branch()
        return ast.If(test=cond, body=body, orelse=orelse)

    def for_statement(self):
        self.expect("(")
        if self.accept("let") or self.accept("const") or self.accept("var"):
            kind, name = self.next()
            if kind != "id":
                raise UnsupportedDraft("bad JS loop variable")
            if self.accept("of"):
                iter_expr = self.expression()
                self.expect(")")
                body = self.branch()
                target = self.param_map.get(name, name)
                return ast.For(target=ast.Name(id=target, ctx=ast.Store()), iter=iter_expr, body=body)
            if not self.accept("="):
                raise UnsupportedDraft("unsupported JS for loop")
            start = self.expression()
            self.expect(";")
            cond = self.expression()
            self.expect(";")
            pkind, post = self.next()
            if pkind != "id" or post != name or not self.accept("++"):
                raise UnsupportedDraft("unsupported JS for post statement")
            self.expect(")")
            target = self.param_map.get(name, name)
            if not (isinstance(cond, ast.Compare) and len(cond.ops) == 1 and isinstance(cond.ops[0], (ast.Lt, ast.LtE)) and isinstance(cond.left, ast.Name) and cond.left.id == target):
                raise UnsupportedDraft("unsupported JS for condition")
            stop = cond.comparators[0]
            if isinstance(cond.ops[0], ast.LtE):
                stop = ast.BinOp(left=stop, op=ast.Add(), right=ast.Constant(value=1))
            body = self.branch()
            return ast.For(target=ast.Name(id=target, ctx=ast.Store()), iter=ast.Call(func=ast.Name(id="range", ctx=ast.Load()), args=[start, stop], keywords=[]), body=body)
        raise UnsupportedDraft("unsupported JS for loop")

    def branch(self):
        if self.accept("{"):
            stmts = []
            while not self.accept("}"):
                if self.i >= len(self.tokens):
                    raise UnsupportedDraft("unterminated JS block")
                stmts.append(self.statement())
            return stmts
        return [self.statement()]

    def program(self):
        stmts = []
        while self.i < len(self.tokens):
            if self.accept(";"):
                continue
            stmts.append(self.statement())
        return stmts

    def expression(self):
        return self.conditional()

    def conditional(self):
        cond = self.logical_or()
        if self.accept("?"):
            a = self.expression()
            self.expect(":")
            b = self.expression()
            return ast.IfExp(test=cond, body=a, orelse=b)
        return cond

    def logical_or(self):
        left = self.logical_and()
        while self.accept("||"):
            right = self.logical_and()
            left = ast.BoolOp(op=ast.Or(), values=[left, right])
        return left

    def logical_and(self):
        left = self.equality()
        while self.accept("&&"):
            right = self.equality()
            left = ast.BoolOp(op=ast.And(), values=[left, right])
        return left

    def equality(self):
        left = self.comparison()
        while True:
            if self.accept("==") or self.accept("==="):
                left = ast.Compare(left=left, ops=[ast.Eq()], comparators=[self.comparison()])
            elif self.accept("!=") or self.accept("!=="):
                left = ast.Compare(left=left, ops=[ast.NotEq()], comparators=[self.comparison()])
            else:
                return left

    def comparison(self):
        left = self.additive()
        while True:
            if self.accept("<"):
                left = ast.Compare(left=left, ops=[ast.Lt()], comparators=[self.additive()])
            elif self.accept("<="):
                left = ast.Compare(left=left, ops=[ast.LtE()], comparators=[self.additive()])
            elif self.accept(">"):
                left = ast.Compare(left=left, ops=[ast.Gt()], comparators=[self.additive()])
            elif self.accept(">="):
                left = ast.Compare(left=left, ops=[ast.GtE()], comparators=[self.additive()])
            else:
                return left

    def additive(self):
        left = self.multiplicative()
        while True:
            if self.accept("+"):
                left = ast.BinOp(left=left, op=ast.Add(), right=self.multiplicative())
            elif self.accept("-"):
                left = ast.BinOp(left=left, op=ast.Sub(), right=self.multiplicative())
            else:
                return left

    def multiplicative(self):
        left = self.unary()
        while True:
            if self.accept("*"):
                left = ast.BinOp(left=left, op=ast.Mult(), right=self.unary())
            elif self.accept("/"):
                left = ast.BinOp(left=left, op=ast.Div(), right=self.unary())
            elif self.accept("%"):
                left = ast.BinOp(left=left, op=ast.Mod(), right=self.unary())
            else:
                return left

    def unary(self):
        if self.accept("!"):
            return ast.UnaryOp(op=ast.Not(), operand=self.unary())
        if self.accept("-"):
            return ast.UnaryOp(op=ast.USub(), operand=self.unary())
        if self.accept("+"):
            return ast.UnaryOp(op=ast.UAdd(), operand=self.unary())
        return self.postfix()

    def args(self):
        self.expect("(")
        values = []
        if not self.accept(")"):
            while True:
                values.append(self.expression())
                if self.accept(")"):
                    break
                self.expect(",")
        return values

    def postfix(self):
        node = self.primary()
        while True:
            if self.accept("."):
                kind, name = self.next()
                if kind != "id":
                    raise UnsupportedDraft("bad JS member access")
                if name == "length":
                    node = ast.Call(func=ast.Name(id="len", ctx=ast.Load()), args=[node], keywords=[])
                    continue
                if name in ("trim", "trimStart", "trimEnd", "startsWith", "endsWith", "replace", "removeprefix", "removesuffix", "toUpperCase", "toLowerCase", "split"):
                    mapped = {"trim": "strip", "trimStart": "lstrip", "trimEnd": "rstrip", "startsWith": "startswith", "endsWith": "endswith", "replace": "replace", "removeprefix": "removeprefix", "removesuffix": "removesuffix", "toUpperCase": "upper", "toLowerCase": "lower", "split": "split"}[name]
                    values = self.args()
                    node = ast.Call(func=ast.Attribute(value=node, attr=mapped, ctx=ast.Load()), args=values, keywords=[])
                    continue
                if name == "push":
                    values = self.args()
                    node = ast.Call(func=ast.Attribute(value=node, attr="append", ctx=ast.Load()), args=values, keywords=[])
                    continue
                if name == "includes":
                    values = self.args()
                    node = ast.Call(func=ast.Attribute(value=node, attr="contains", ctx=ast.Load()), args=values, keywords=[])
                    continue
                if name == "join":
                    values = self.args()
                    if len(values) != 1:
                        raise UnsupportedDraft("unsupported JS join")
                    node = ast.Call(func=ast.Attribute(value=values[0], attr="join", ctx=ast.Load()), args=[node], keywords=[])
                    continue
                if name == "reverse" and self.peek()[1] == "(":
                    values = self.args()
                    if values:
                        raise UnsupportedDraft("unsupported JS reverse arguments")
                    reversed_call = ast.Call(func=ast.Name(id="reversed", ctx=ast.Load()), args=[node], keywords=[])
                    node = ast.Call(func=ast.Name(id="list", ctx=ast.Load()), args=[reversed_call], keywords=[])
                    continue
                if name == "find":
                    values = self.args()
                    if len(values) != 1:
                        raise UnsupportedDraft("unsupported JS find")
                    node = ast.Call(func=ast.Attribute(value=node, attr="find", ctx=ast.Load()), args=values, keywords=[])
                    continue
                raise UnsupportedDraft(f"unsupported JS method {name}")
            if self.accept("["):
                index = self.expression()
                self.expect("]")
                node = ast.Subscript(value=node, slice=index, ctx=ast.Load())
                continue
            break
        if self.accept("("):
            values = []
            if not self.accept(")"):
                while True:
                    values.append(self.expression())
                    if self.accept(")"):
                        break
                    self.expect(",")
            if isinstance(node, ast.Name) and node.id in ("abs", "min", "max", "__lua_len", "__cpp_len", "float"):
                node = ast.Call(func=ast.Name(id=node.id, ctx=ast.Load()), args=values, keywords=[])
            else:
                raise UnsupportedDraft("unsupported JS call")
        return node

    def primary(self):
        kind, tok = self.next()
        if kind == "num":
            if "." in tok:
                return ast.Constant(value=float(tok))
            return ast.Constant(value=int(tok))
        if kind == "str":
            return ast.Constant(value=unescape_js_string(tok))
        if kind == "tpl":
            return parse_js_template(tok, self.param_map)
        if kind == "id":
            if tok == "true":
                return ast.Constant(value=True)
            if tok == "false":
                return ast.Constant(value=False)
            if tok == "String":
                self.expect("(")
                value = self.expression()
                self.expect(")")
                return ast.Call(func=ast.Name(id="str", ctx=ast.Load()), args=[value], keywords=[])
            if tok == "Number":
                self.expect("(")
                value = self.expression()
                self.expect(")")
                return value
            if tok == "Math":
                self.expect(".")
                kind2, op = self.next()
                if kind2 != "id" or op not in ("abs", "min", "max", "floor", "ceil", "sqrt", "trunc", "pow", "signum", "hypot", "sin", "cos", "tan", "exp", "log", "log2", "atan2"):
                    raise UnsupportedDraft(f"unsupported Math.{op}")
                values = self.args()
                if op == "log":
                    op = "ln"
                if op == "pow":
                    if len(values) != 2:
                        raise UnsupportedDraft("unsupported Math.pow")
                    return ast.BinOp(left=values[0], op=ast.Pow(), right=values[1])
                if op == "signum":
                    if len(values) != 1:
                        raise UnsupportedDraft("unsupported Math.signum")
                    x = values[0]
                    gt = ast.Compare(left=x, ops=[ast.Gt()], comparators=[ast.Constant(value=0.0)])
                    lt = ast.Compare(left=x, ops=[ast.Lt()], comparators=[ast.Constant(value=0.0)])
                    return ast.IfExp(test=gt, body=ast.Constant(value=1.0), orelse=ast.IfExp(test=lt, body=ast.Constant(value=-1.0), orelse=ast.Constant(value=0.0)))
                if op == "hypot":
                    if len(values) != 2:
                        raise UnsupportedDraft("unsupported Math.hypot")
                    x, y = values
                    sqx = ast.BinOp(left=x, op=ast.Mult(), right=x)
                    sqy = ast.BinOp(left=y, op=ast.Mult(), right=y)
                    return ast.Call(func=ast.Name(id="sqrt", ctx=ast.Load()), args=[ast.BinOp(left=sqx, op=ast.Add(), right=sqy)], keywords=[])
                return ast.Call(func=ast.Name(id=op, ctx=ast.Load()), args=values, keywords=[])
            return ast.Name(id=self.param_map.get(tok, tok), ctx=ast.Load())
        if tok == "(":
            expr = self.expression()
            self.expect(")")
            return expr
        if tok == "[":
            values = []
            if not self.accept("]"):
                while True:
                    values.append(self.expression())
                    if self.accept("]"):
                        break
                    self.expect(",")
            return ast.List(elts=values, ctx=ast.Load())
        if tok == "{":
            keys = []
            values = []
            if not self.accept("}"):
                while True:
                    key_kind, key_tok = self.next()
                    if key_kind == "str":
                        key_name = unescape_js_string(key_tok)
                    elif key_kind == "id":
                        key_name = key_tok
                    else:
                        raise UnsupportedDraft("unsupported JS object key")
                    self.expect(":")
                    keys.append(ast.Constant(value=key_name))
                    values.append(self.expression())
                    if self.accept("}"):
                        break
                    self.expect(",")
            return ast.Dict(keys=keys, values=values)
        raise UnsupportedDraft("unsupported JS expression")


def find_js_function(project, info):
    source = (project / info["file"]).read_text(errors="replace")
    name = re.escape(info["func"])
    func_match = re.search(rf"export\s+(?:async\s+)?function\s+{name}\s*\(([^)]*)\)\s*(?::\s*[^{{]+)?\s*\{{", source)
    if func_match:
        params = [p.strip().split("=")[0].split(":")[0].strip() for p in func_match.group(1).split(",") if p.strip()]
        start = func_match.end() - 1
        depth = 0
        for index in range(start, len(source)):
            ch = source[index]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return params, source[start + 1:index]
        raise UnsupportedDraft("unterminated JS function")
    arrow_match = re.search(rf"export\s+(?:const|let|var)\s+{name}\s*=\s*(?:async\s*)?\(([^)]*)\)\s*(?::\s*[^=]+?)?=>\s*", source)
    if arrow_match:
        params = [p.strip().split("=")[0].split(":")[0].strip() for p in arrow_match.group(1).split(",") if p.strip()]
        rest = source[arrow_match.end():].lstrip()
        if rest.startswith("{"):
            start = source.find("{", arrow_match.end())
            depth = 0
            for index in range(start, len(source)):
                ch = source[index]
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        return params, source[start + 1:index]
            raise UnsupportedDraft("unterminated JS arrow body")
        end = source.find(";", arrow_match.end())
        if end < 0:
            end = len(source)
        return params, "return " + source[arrow_match.end():end].strip()
    raise UnsupportedDraft("JS function not found")


def parse_go_param_names(raw):
    parts = [part.strip() for part in raw.split(",") if part.strip()]
    names = []
    pending = None
    for part in reversed(parts):
        bits = part.split(None, 1)
        if len(bits) == 2:
            name, pending = bits[0].strip(), bits[1].strip()
            names.append(name)
        else:
            name = bits[0]
            if pending is None:
                raise UnsupportedDraft("unsupported Go parameter list")
            names.append(name)
    names.reverse()
    return names


def find_go_function(project, info):
    source = (project / info["file"]).read_text(errors="replace")
    for match in re.finditer(r"(?m)^\s*func\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*([^{]*)\{", source):
        normalize = lambda text: re.sub(r"[^a-z0-9]", "", str(text).lower())
        if normalize(match.group(1)) != normalize(info["func"]):
            continue
        returns = match.group(3).strip()
        if returns.startswith("("):
            raise UnsupportedDraft("Go multiple returns are unsupported")
        params = parse_go_param_names(match.group(2))
        start = match.end() - 1
        depth = 0
        quote = None
        i = start
        while i < len(source):
            ch = source[i]
            if quote:
                if ch == "\\" and quote != "`":
                    i += 2
                    continue
                if ch == quote:
                    quote = None
            elif ch in ('"', "`", "'"):
                quote = ch
            elif ch == "/" and i + 1 < len(source) and source[i + 1] == "/":
                newline = source.find("\n", i)
                i = len(source) if newline < 0 else newline
                continue
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return params, source[start + 1:i]
            i += 1
        raise UnsupportedDraft("unterminated Go function")
    raise UnsupportedDraft("Go function not found")


GO_TOKEN_RE = re.compile(
    r"(?:(?P<nl>\n)|(?P<skip>[ \t\r]+|//[^\n]*)|(?P<num>0[xX][0-9a-fA-F_]+|\d[\d_]*\.\d[\d_]*(?:[eE][+-]?\d+)?|\d[\d_]*[eE][+-]?\d+|\d[\d_]*)|(?P<str>\"(?:\\.|[^\"\\])*\"|`[^`]*`)|(?P<rune>'(?:\\.|[^'\\])*')|(?P<id>[A-Za-z_]\w*)|(?P<op>\+\+|--|:=|==|!=|<=|>=|&&|\|\||<<|>>|\+=|-=|\*=|/=|[+\-*/%<>!?:=(),;.\[\]{}&|^]))"
)


GO_KEYWORDS = {
    "break", "case", "chan", "const", "continue", "default", "defer", "else", "fallthrough",
    "for", "func", "go", "goto", "if", "import", "interface", "map", "package", "range",
    "return", "select", "struct", "switch", "type", "var",
}


def tokenize_go(source):
    tokens = []
    index = 0
    depth = 0
    while index < len(source):
        match = GO_TOKEN_RE.match(source, index)
        if not match:
            raise UnsupportedDraft(f"unsupported Go token near {source[index:index + 12]!r}")
        kind = match.lastgroup
        text = match.group(kind)
        if kind == "skip":
            pass
        elif kind == "nl":
            if depth == 0 and tokens and tokens[-1][1] != ";":
                prev_kind, prev_text = tokens[-1]
                if (
                    prev_kind in ("num", "str")
                    or (prev_kind == "id" and prev_text not in GO_KEYWORDS)
                    or prev_text in (")", "]", "}", "++", "--", "break", "continue", "fallthrough", "return")
                ):
                    tokens.append(("op", ";"))
        elif kind == "rune":
            inner = text[1:-1]
            if inner.startswith("\\") and len(inner) == 2 and inner[1] in "nrt\\'":
                inner = {"n": "\n", "r": "\r", "t": "\t", "\\": "\\", "'": "'"}[inner[1]]
            if len(inner) != 1:
                raise UnsupportedDraft("unsupported Go rune literal")
            tokens.append(("num", str(ord(inner))))
        else:
            tokens.append((kind, text))
            if kind == "op" and text in "([":
                depth += 1
            elif kind == "op" and text in ")]":
                depth = max(0, depth - 1)
        index = match.end()
    return tokens


class GoParser:
    def __init__(self, source, param_map):
        self.tokens = tokenize_go(source)
        self.i = 0
        self.param_map = param_map
        self.builder_vars = set()
        self.replacers = {}

    def peek(self):
        return self.tokens[self.i] if self.i < len(self.tokens) else (None, None)

    def next(self):
        token = self.peek()
        self.i += 1
        return token

    def accept(self, value):
        kind, text = self.peek()
        if text == value and kind in ("op", "id"):
            self.i += 1
            return True
        return False

    def expect(self, value):
        if not self.accept(value):
            raise UnsupportedDraft(f"expected {value} in Go body")

    def skip_seps(self):
        while self.accept(";"):
            pass

    def program(self):
        stmts = []
        while True:
            self.skip_seps()
            if self.i >= len(self.tokens):
                return stmts
            stmt = self.statement()
            if isinstance(stmt, list):
                stmts.extend(stmt)
            else:
                stmts.append(stmt)

    def block(self):
        self.expect("{")
        stmts = []
        while True:
            self.skip_seps()
            if self.accept("}"):
                return stmts
            if self.i >= len(self.tokens):
                raise UnsupportedDraft("unterminated Go block")
            stmt = self.statement()
            if isinstance(stmt, list):
                stmts.extend(stmt)
            else:
                stmts.append(stmt)

    def has_if_init(self):
        depth = 0
        for kind, text in self.tokens[self.i:]:
            if text in ("(", "["):
                depth += 1
            elif text in (")", "]"):
                depth -= 1
            elif depth == 0 and text == "{":
                return False
            elif depth == 0 and text == ";":
                return True
        return False

    def if_statement(self):
        init = None
        if self.has_if_init():
            init = self.statement()
        cond = self.expression()
        body = self.block()
        orelse = []
        self.skip_seps()
        if self.accept("else"):
            self.skip_seps()
            if self.accept("if"):
                nested = self.if_statement()
                orelse = nested if isinstance(nested, list) else [nested]
            else:
                orelse = self.block()
        node = ast.If(test=cond, body=body, orelse=orelse)
        if init is None:
            return node
        prelude = init if isinstance(init, list) else [init]
        return prelude + [node]

    def for_statement(self):
        kind, first = self.peek()
        if kind == "id" and first == "range" and self.tokens[self.i + 1][1] != ":=" and self.tokens[self.i + 1][1] != "=":
            self.next()
            iter_expr = self.expression()
            body = self.block()
            return ast.For(target=ast.Name(id="_", ctx=ast.Store()), iter=ast.Call(func=ast.Name(id="range", ctx=ast.Load()), args=[ast.Constant(value=0), iter_expr], keywords=[]), body=body)
        if kind == "id" and first == "_":
            self.next()
            self.expect(",")
            kind, var = self.next()
            if kind != "id":
                raise UnsupportedDraft("bad Go range loop")
            self.expect(":=")
            self.expect("range")
            iter_expr = self.expression()
            body = self.block()
            target = self.param_map.get(var, var)
            return ast.For(target=ast.Name(id=target, ctx=ast.Store()), iter=ast.Call(func=ast.Name(id="__go_values", ctx=ast.Load()), args=[iter_expr], keywords=[]), body=body)
        if kind == "id" and first != "_":
            save = self.i
            self.next()
            if self.accept(","):
                kind2, var = self.next()
                if kind2 == "id" and self.accept(":=") and self.accept("range"):
                    iter_expr = self.expression()
                    body = self.block()
                    target = ast.Tuple(elts=[
                        ast.Name(id=self.param_map.get(first, first), ctx=ast.Store()),
                        ast.Name(id=self.param_map.get(var, var), ctx=ast.Store()),
                    ], ctx=ast.Store())
                    return ast.For(target=target, iter=ast.Call(func=ast.Name(id="__go_pairs", ctx=ast.Load()), args=[iter_expr], keywords=[]), body=body)
                self.i = save
            elif self.accept(":="):
                if self.accept("range"):
                    iter_expr = self.expression()
                    body = self.block()
                    target = self.param_map.get(first, first)
                    return ast.For(target=ast.Name(id=target, ctx=ast.Store()), iter=ast.Call(func=ast.Name(id="__go_keys", ctx=ast.Load()), args=[iter_expr], keywords=[]), body=body)
                self.i = save
            else:
                self.i = save
        if first == "{":
            body = self.block()
            return ast.While(test=ast.Constant(value=True), body=body, orelse=[])
        kind, name = self.next()
        if kind != "id":
            raise UnsupportedDraft("unsupported Go for loop")
        if not self.accept(":="):
            self.i -= 1
            cond = self.expression()
            body = self.block()
            return ast.While(test=cond, body=body, orelse=[])
        start = self.expression()
        self.expect(";")
        cond = self.expression()
        self.expect(";")
        expected_var = self.param_map.get(name, name)
        if self.peek() == ("op", "{"):
            body = self.block()
            init = ast.Assign(targets=[ast.Name(id=expected_var, ctx=ast.Store())], value=start)
            node = ast.Call(func=ast.Name(id="__go_for_init_while", ctx=ast.Load()), args=[], keywords=[])
            node.go_init = init
            node.go_while = ast.While(test=cond, body=body, orelse=[])
            return ast.Expr(value=node)
        pkind, post = self.next()
        if pkind != "id" or post != name:
            raise UnsupportedDraft("unsupported Go for post statement")
        if self.accept("++"):
            step = 1
        elif self.accept("--"):
            step = -1
        else:
            raise UnsupportedDraft("unsupported Go for post statement")
        body = self.block()
        simple = (
            isinstance(cond, ast.Compare)
            and len(cond.ops) == 1
            and isinstance(cond.left, ast.Name)
            and cond.left.id == expected_var
            and ((step > 0 and isinstance(cond.ops[0], (ast.Lt, ast.LtE))) or (step < 0 and isinstance(cond.ops[0], (ast.Gt, ast.GtE))))
        )
        if not simple:
            if any(isinstance(node, ast.Continue) for node in ast.walk(ast.Module(body=body, type_ignores=[]))):
                raise UnsupportedDraft("unsupported Go for condition")
            delta = ast.Constant(value=1) if step > 0 else ast.Constant(value=-1)
            post_stmt = ast.Assign(
                targets=[ast.Name(id=expected_var, ctx=ast.Store())],
                value=ast.BinOp(left=ast.Name(id=expected_var, ctx=ast.Load()), op=ast.Add(), right=delta),
            )
            init = ast.Assign(targets=[ast.Name(id=expected_var, ctx=ast.Store())], value=start)
            node = ast.Call(func=ast.Name(id="__go_for_init_while", ctx=ast.Load()), args=[], keywords=[])
            node.go_init = init
            node.go_while = ast.While(test=cond, body=body + [post_stmt], orelse=[])
            return ast.Expr(value=node)
        if step > 0:
            stop = cond.comparators[0]
            if isinstance(cond.ops[0], ast.LtE):
                stop = ast.BinOp(left=stop, op=ast.Add(), right=ast.Constant(value=1))
            return ast.For(target=ast.Name(id=expected_var, ctx=ast.Store()), iter=ast.Call(func=ast.Name(id="range", ctx=ast.Load()), args=[start, stop], keywords=[]), body=body)
        stop = cond.comparators[0]
        if isinstance(cond.ops[0], ast.GtE):
            stop = ast.BinOp(left=stop, op=ast.Sub(), right=ast.Constant(value=1))
        return ast.For(target=ast.Name(id=expected_var, ctx=ast.Store()), iter=ast.Call(func=ast.Name(id="range", ctx=ast.Load()), args=[start, stop, ast.Constant(value=-1)], keywords=[]), body=body)

    def assignment_targets(self):
        targets = []
        while True:
            kind, name = self.peek()
            if kind != "id":
                return None
            self.next()
            node = ast.Name(id=self.param_map.get(name, name), ctx=ast.Store())
            while True:
                if self.accept("."):
                    k, attr = self.next()
                    if k != "id":
                        return None
                    node = ast.Attribute(value=node, attr=attr, ctx=ast.Store())
                elif self.accept("["):
                    index = self.expression()
                    self.expect("]")
                    node = ast.Subscript(value=node, slice=index, ctx=ast.Store())
                else:
                    break
            targets.append(node)
            if self.accept(","):
                continue
            break
        if self.accept(":=") or self.accept("="):
            return targets
        return None

    def case_body(self):
        stmts = []
        while True:
            self.skip_seps()
            if self.peek()[1] in ("case", "default", "}", None):
                return stmts
            stmt = self.statement()
            if isinstance(stmt, list):
                stmts.extend(stmt)
            else:
                stmts.append(stmt)

    def switch_statement(self):
        init = None
        if self.has_if_init():
            init = self.statement()
        if self.accept("{"):
            tag = None
        else:
            tag = self.expression()
            self.expect("{")
        branches = []
        default_body = None
        while True:
            self.skip_seps()
            if self.accept("}"):
                break
            if self.accept("case"):
                cases = [self.expression()]
                while self.accept(","):
                    cases.append(self.expression())
                self.expect(":")
                branches.append((cases, self.case_body()))
            elif self.accept("default"):
                self.expect(":")
                default_body = self.case_body()
            else:
                raise UnsupportedDraft("unsupported Go switch")
        result = default_body
        for cases, body in reversed(branches):
            if tag is None:
                test = cases[0]
            else:
                test = ast.Compare(left=tag, ops=[ast.Eq()], comparators=[cases[0]])
            for case in cases[1:]:
                op = ast.Compare(left=tag, ops=[ast.Eq()], comparators=[case]) if tag is not None else case
                test = ast.BoolOp(op=ast.Or(), values=[test, op])
            result = [ast.If(test=test, body=body, orelse=result or [])]
        if result is None:
            node = ast.Pass()
        else:
            node = result[0] if len(result) == 1 else ast.If(test=ast.Constant(value=True), body=result, orelse=[])
        if init is None:
            return node
        prelude = init if isinstance(init, list) else [init]
        return prelude + [node]

    def statement(self):
        if self.accept("if"):
            return self.if_statement()
        if self.accept("for"):
            return self.for_statement()
        if self.accept("switch"):
            return self.switch_statement()
        if self.accept("return"):
            if self.peek()[1] in (";", "}", None):
                self.accept(";")
                return ast.Return(value=None)
            expr = self.expression()
            self.accept(";")
            return ast.Return(value=expr)
        if self.accept("break"):
            self.accept(";")
            return ast.Break()
        if self.accept("continue"):
            self.accept(";")
            return ast.Continue()
        if self.accept("const"):
            if self.accept("("):
                consts = []
                while not self.accept(")"):
                    kind, name = self.next()
                    if kind != "id":
                        raise UnsupportedDraft("bad Go const declaration")
                    self.type_string_until({"=", ";", "}"})
                    if not self.accept("="):
                        raise UnsupportedDraft("unsupported Go const declaration")
                    expr = self.expression()
                    self.accept(";")
                    consts.append(ast.Assign(targets=[ast.Name(id=self.param_map.get(name, name), ctx=ast.Store())], value=expr))
                self.accept(";")
                return consts
            kind, name = self.next()
            if kind != "id":
                raise UnsupportedDraft("bad Go const declaration")
            self.type_string_until({"=", ";", "}"})
            if not self.accept("="):
                raise UnsupportedDraft("unsupported Go const declaration")
            expr = self.expression()
            self.accept(";")
            return ast.Assign(targets=[ast.Name(id=self.param_map.get(name, name), ctx=ast.Store())], value=expr)
        if self.accept("var"):
            kind, first = self.next()
            if kind != "id":
                raise UnsupportedDraft("bad Go var declaration")
            names = [first]
            while self.accept(","):
                extra_kind, extra_name = self.next()
                if extra_kind != "id":
                    raise UnsupportedDraft("bad Go var declaration")
                names.append(extra_name)
            type_text = self.type_string_until({"=", ";", "}"})
            init_exprs = []
            if self.accept("="):
                init_exprs.append(self.expression())
                while self.accept(","):
                    init_exprs.append(self.expression())
            if len(names) > 1 and init_exprs and len(init_exprs) != len(names):
                raise UnsupportedDraft("unsupported Go var declaration")
            if len(init_exprs) == len(names) and len(names) > 1:
                self.accept(";")
                return [ast.Assign(targets=[ast.Name(id=self.param_map.get(nm, nm), ctx=ast.Store())], value=val) for nm, val in zip(names, init_exprs)]
            expr = init_exprs[0] if init_exprs else None
            if expr is None:
                if type_text == "string":
                    expr = ast.Constant(value="")
                elif type_text == "bool":
                    expr = ast.Constant(value=False)
                elif type_text in ("int", "int8", "int16", "int32", "int64", "uint", "uint8", "uint16", "uint32", "uint64", "uintptr", "byte", "rune"):
                    expr = ast.Constant(value=0)
                elif type_text in ("float32", "float64"):
                    expr = ast.Constant(value=0.0)
                elif type_text == "strings.Builder":
                    for nm in names:
                        self.builder_vars.add(nm)
                    expr = ast.Call(func=ast.Name(id="__go_builder_init", ctx=ast.Load()), args=[], keywords=[])
                elif type_text.startswith("[]") or type_text.startswith("map["):
                    btype = go_blood_type(type_text)
                    if not btype:
                        raise UnsupportedDraft("unsupported Go var type")
                    synthetic = "__go_make_map" if btype.startswith("map<str, ") else "__go_make_vec"
                    expr = ast.Call(func=ast.Name(id=synthetic, ctx=ast.Load()), args=[ast.Constant(value=btype)], keywords=[])
                else:
                    raise UnsupportedDraft("unsupported Go var type")
            self.accept(";")
            return [ast.Assign(targets=[ast.Name(id=self.param_map.get(nm, nm), ctx=ast.Store())], value=expr) for nm in names]
        kind, peeked = self.peek()
        if kind == "id" and peeked in self.builder_vars:
            save = self.i
            self.next()
            if self.accept("."):
                k, method = self.next()
                if k == "id" and method in ("Grow", "Reset") and self.peek()[1] == "(":
                    self.args()
                    self.accept(";")
                    if method == "Grow":
                        return ast.Pass()
                    return ast.Assign(targets=[ast.Name(id=self.param_map.get(peeked, peeked), ctx=ast.Store())], value=ast.Call(func=ast.Name(id="__go_builder_init", ctx=ast.Load()), args=[], keywords=[]))
            self.i = save
        save = self.i
        targets = self.assignment_targets()
        if targets is not None:
            expr = self.expression()
            if len(targets) > 1 and self.accept(","):
                values = [expr, self.expression()]
                while self.accept(","):
                    values.append(self.expression())
                expr = ast.Tuple(elts=values, ctx=ast.Load())
            if (len(targets) == 1 and isinstance(targets[0], ast.Name) and isinstance(expr, ast.Call)
                    and isinstance(expr.func, ast.Name) and expr.func.id == "__go_new_replacer"
                    and len(expr.args) >= 2 and len(expr.args) % 2 == 0):
                self.replacers[targets[0].id] = list(expr.args)
                self.accept(";")
                return ast.Pass()
            if (len(targets) == 1 and isinstance(targets[0], ast.Name) and isinstance(expr, ast.Call)
                    and isinstance(expr.func, ast.Name) and expr.func.id == "append"
                    and len(expr.args) == 2 and isinstance(expr.args[0], ast.Name)
                    and expr.args[0].id == targets[0].id and not expr.keywords):
                self.accept(";")
                return ast.Expr(value=ast.Call(func=ast.Attribute(value=targets[0], attr="append", ctx=ast.Load()), args=[expr.args[1]], keywords=[]))
            if len(targets) == 2 and isinstance(expr, ast.Subscript) and not isinstance(expr.slice, ast.Slice) and all(isinstance(target, ast.Name) for target in targets):
                expr = ast.Call(func=ast.Name(id="__go_index2", ctx=ast.Load()), args=[expr.value, expr.slice], keywords=[])
            self.accept(";")
            if len(targets) == 1:
                return ast.Assign(targets=[targets[0]], value=expr)
            return ast.Assign(targets=[ast.Tuple(elts=targets, ctx=ast.Store())], value=expr)
        self.i = save
        kind, name = self.peek()
        if kind == "id":
            self.next()
            aug = {"+=": ast.Add, "-=": ast.Sub, "*=": ast.Mult}
            for token, op in aug.items():
                if self.accept(token):
                    expr = self.expression()
                    self.accept(";")
                    return ast.AugAssign(target=ast.Name(id=self.param_map.get(name, name), ctx=ast.Store()), op=op(), value=expr)
            for token, op in (("++", ast.Add), ("--", ast.Sub)):
                if self.accept(token):
                    self.accept(";")
                    return ast.AugAssign(target=ast.Name(id=self.param_map.get(name, name), ctx=ast.Store()), op=op(), value=ast.Constant(value=1))
            self.i = save
        node = self.expression()
        self.accept(";")
        if isinstance(node, ast.Call):
            return ast.Expr(value=node)
        raise UnsupportedDraft("unsupported Go statement")

    def expression(self):
        return self.logical_or()

    def logical_or(self):
        left = self.logical_and()
        while self.accept("||"):
            left = ast.BoolOp(op=ast.Or(), values=[left, self.logical_and()])
        return left

    def logical_and(self):
        left = self.equality()
        while self.accept("&&"):
            left = ast.BoolOp(op=ast.And(), values=[left, self.equality()])
        return left

    def equality(self):
        left = self.comparison()
        while True:
            if self.accept("=="):
                left = ast.Compare(left=left, ops=[ast.Eq()], comparators=[self.comparison()])
            elif self.accept("!="):
                left = ast.Compare(left=left, ops=[ast.NotEq()], comparators=[self.comparison()])
            else:
                return left

    def comparison(self):
        left = self.additive()
        while True:
            if self.accept("<"):
                left = ast.Compare(left=left, ops=[ast.Lt()], comparators=[self.additive()])
            elif self.accept("<="):
                left = ast.Compare(left=left, ops=[ast.LtE()], comparators=[self.additive()])
            elif self.accept(">"):
                left = ast.Compare(left=left, ops=[ast.Gt()], comparators=[self.additive()])
            elif self.accept(">="):
                left = ast.Compare(left=left, ops=[ast.GtE()], comparators=[self.additive()])
            else:
                return left

    def additive(self):
        left = self.multiplicative()
        while True:
            if self.accept("+"):
                left = ast.BinOp(left=left, op=ast.Add(), right=self.multiplicative())
            elif self.accept("-"):
                left = ast.BinOp(left=left, op=ast.Sub(), right=self.multiplicative())
            elif self.accept("|"):
                left = ast.BinOp(left=left, op=ast.BitOr(), right=self.multiplicative())
            elif self.accept("^"):
                left = ast.BinOp(left=left, op=ast.BitXor(), right=self.multiplicative())
            else:
                return left

    def multiplicative(self):
        left = self.unary()
        while True:
            if self.accept("*"):
                left = ast.BinOp(left=left, op=ast.Mult(), right=self.unary())
            elif self.accept("/"):
                left = ast.Call(func=ast.Name(id="__go_div", ctx=ast.Load()), args=[left, self.unary()], keywords=[])
            elif self.accept("%"):
                left = ast.BinOp(left=left, op=ast.Mod(), right=self.unary())
            elif self.accept("<<"):
                left = ast.BinOp(left=left, op=ast.LShift(), right=self.unary())
            elif self.accept(">>"):
                left = ast.BinOp(left=left, op=ast.RShift(), right=self.unary())
            elif self.accept("&"):
                left = ast.BinOp(left=left, op=ast.BitAnd(), right=self.unary())
            else:
                return left

    def unary(self):
        if self.accept("!"):
            return ast.UnaryOp(op=ast.Not(), operand=self.unary())
        if self.accept("-"):
            return ast.UnaryOp(op=ast.USub(), operand=self.unary())
        if self.accept("+"):
            return ast.UnaryOp(op=ast.UAdd(), operand=self.unary())
        return self.primary()

    def args(self):
        self.expect("(")
        values = []
        if not self.accept(")"):
            while True:
                values.append(self.expression())
                if self.accept(")"):
                    break
                self.expect(",")
                if self.accept(")"):
                    break
        return values

    def postfix(self, node):
        while True:
            if self.accept("."):
                kind, attr = self.next()
                if kind != "id":
                    raise UnsupportedDraft("bad Go selector")
                node = ast.Attribute(value=node, attr=attr, ctx=ast.Load())
            elif self.accept("["):
                if self.accept(":"):
                    upper = None if self.peek()[1] == "]" else self.expression()
                    self.expect("]")
                    node = ast.Subscript(value=node, slice=ast.Slice(lower=None, upper=upper, step=None), ctx=ast.Load())
                    continue
                lower = self.expression()
                if self.accept(":"):
                    upper = None if self.peek()[1] == "]" else self.expression()
                    self.expect("]")
                    node = ast.Subscript(value=node, slice=ast.Slice(lower=lower, upper=upper, step=None), ctx=ast.Load())
                else:
                    self.expect("]")
                    node = ast.Subscript(value=node, slice=lower, ctx=ast.Load())
            elif self.peek()[1] == "(":
                node = ast.Call(func=node, args=self.args(), keywords=[])
            else:
                return node

    def slice_element(self):
        if self.peek()[1] == "{":
            self.next()
            elts = []
            while True:
                self.skip_seps()
                if self.accept("}"):
                    return ast.List(elts=elts, ctx=ast.Load())
                elts.append(self.slice_element())
                self.skip_seps()
                if self.accept(","):
                    continue
                self.expect("}")
                return ast.List(elts=elts, ctx=ast.Load())
        return self.expression()

    def slice_literal(self):
        self.expect("]")
        while True:
            kind, token = self.peek()
            if token == "{":
                break
            if kind is None:
                raise UnsupportedDraft("unsupported Go slice type")
            if kind == "id" or token in ("*", ".", "[", "]"):
                self.next()
                continue
            raise UnsupportedDraft("unsupported Go slice type")
        self.expect("{")
        elts = []
        while True:
            self.skip_seps()
            if self.accept("}"):
                return ast.List(elts=elts, ctx=ast.Load())
            elts.append(self.slice_element())
            self.skip_seps()
            if self.accept(","):
                continue
            self.expect("}")
            return ast.List(elts=elts, ctx=ast.Load())

    def type_string_until(self, stops):
        parts = []
        depth = 0
        while True:
            kind, token = self.peek()
            if token is None:
                raise UnsupportedDraft("unsupported Go type")
            if depth == 0 and token in stops:
                return "".join(parts)
            if token in ("[", "("):
                depth += 1
            elif token in ("]", ")"):
                depth -= 1
            parts.append(self.next()[1])

    def make_call(self):
        self.expect("(")
        if self.accept("map"):
            self.expect("[")
            key_type = self.type_string_until({"]"})
            self.expect("]")
            value_type = self.type_string_until({",", ")"})
            if key_type != "string":
                raise UnsupportedDraft("unsupported Go map key type")
            if self.accept(","):
                self.expression()
            self.expect(")")
            btype = go_blood_type(f"map[{key_type}]{value_type}")
            if not btype:
                raise UnsupportedDraft("unsupported Go make type")
            return ast.Call(func=ast.Name(id="__go_make_map", ctx=ast.Load()), args=[ast.Constant(value=btype)], keywords=[])
        go_type = self.type_string_until({",", ")"})
        if not go_type.startswith("[]"):
            raise UnsupportedDraft("unsupported Go make type")
        self.expect(",")
        length = self.expression()
        if self.accept(","):
            self.expression()
        self.expect(")")
        btype = go_blood_type(go_type)
        if not btype:
            raise UnsupportedDraft("unsupported Go make type")
        if isinstance(length, ast.Constant) and isinstance(length.value, int) and not isinstance(length.value, bool) and length.value == 0:
            return ast.Call(func=ast.Name(id="__go_make_vec", ctx=ast.Load()), args=[ast.Constant(value=btype)], keywords=[])
        return ast.Call(func=ast.Name(id="__go_make_vec_len", ctx=ast.Load()), args=[ast.Constant(value=btype), length], keywords=[])

    def strings_map_value_check(self, node):
        if isinstance(node, ast.Name) and node.id == "go_map_r":
            return True
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            value = node.value
            return value < 0 or (0 <= value <= 0x10FFFF and not (0xD800 <= value <= 0xDFFF))
        if (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub)
                and isinstance(node.operand, ast.Constant) and isinstance(node.operand.value, int)
                and not isinstance(node.operand.value, bool)):
            return True
        return False

    def strings_map_block(self):
        self.expect("{")
        cases = []
        default = None
        while True:
            self.skip_seps()
            if self.accept("}"):
                break
            if self.accept("if"):
                cond = self.expression()
                self.expect("{")
                self.skip_seps()
                if not self.accept("return"):
                    raise UnsupportedDraft("unsupported strings.Map callback")
                val = self.expression()
                if not self.strings_map_value_check(val):
                    raise UnsupportedDraft("unsupported strings.Map callback result")
                self.accept(";")
                self.skip_seps()
                self.expect("}")
                self.accept(";")
                cases.append((cond, val))
                continue
            if self.accept("switch"):
                self.expect("{")
                while True:
                    self.skip_seps()
                    if self.accept("}"):
                        break
                    if self.accept("default"):
                        self.expect(":")
                        self.skip_seps()
                        if not self.accept("return"):
                            raise UnsupportedDraft("unsupported strings.Map callback")
                        val = self.expression()
                        if not self.strings_map_value_check(val) or default is not None:
                            raise UnsupportedDraft("unsupported strings.Map callback result")
                        default = val
                        self.accept(";")
                        continue
                    if not self.accept("case"):
                        raise UnsupportedDraft("unsupported strings.Map callback")
                    conds = [self.expression()]
                    while self.accept(","):
                        conds.append(self.expression())
                    self.expect(":")
                    self.skip_seps()
                    if not self.accept("return"):
                        raise UnsupportedDraft("unsupported strings.Map callback")
                    val = self.expression()
                    if not self.strings_map_value_check(val):
                        raise UnsupportedDraft("unsupported strings.Map callback result")
                    self.accept(";")
                    self.skip_seps()
                    for cond in conds:
                        cases.append((cond, val))
                self.accept(";")
                continue
            if self.accept("return"):
                val = self.expression()
                if not self.strings_map_value_check(val) or default is not None:
                    raise UnsupportedDraft("unsupported strings.Map callback result")
                default = val
                self.accept(";")
                continue
            raise UnsupportedDraft("unsupported strings.Map callback")
        if default is None:
            raise UnsupportedDraft("unsupported strings.Map callback")
        return cases, default

    def strings_map(self):
        self.expect("(")
        if not self.accept("func"):
            raise UnsupportedDraft("unsupported strings.Map callback")
        self.expect("(")
        kind, param = self.next()
        if kind != "id":
            raise UnsupportedDraft("unsupported strings.Map callback")
        ptype = self.type_string_until({")"})
        self.expect(")")
        rtype = self.type_string_until({"{"})
        if ptype not in ("rune", "int32") or rtype not in ("rune", "int32"):
            raise UnsupportedDraft("unsupported strings.Map callback type")
        saved = self.param_map.get(param)
        had = param in self.param_map
        self.param_map[param] = "go_map_r"
        try:
            cases, default = self.strings_map_block()
        finally:
            if had:
                self.param_map[param] = saved
            else:
                self.param_map.pop(param, None)
        self.expect(",")
        source = self.expression()
        self.expect(")")
        node = ast.Call(func=ast.Name(id="__go_strings_map", ctx=ast.Load()), args=[source], keywords=[])
        node.go_map_cases = cases
        node.go_map_default = default
        return node

    def primary(self):
        kind, tok = self.next()
        if kind == "num":
            number = tok.replace("_", "")
            if number[:2].lower() == "0x":
                return ast.Constant(value=int(number, 16))
            if "." in number or "e" in number or "E" in number:
                return ast.Constant(value=float(number))
            return ast.Constant(value=int(number))
        if kind == "str":
            if tok.startswith("`"):
                return ast.Constant(value=tok[1:-1])
            return ast.Constant(value=unescape_js_string(tok))
        if kind == "id":
            if tok == "true":
                return ast.Constant(value=True)
            if tok == "false":
                return ast.Constant(value=False)
            if tok == "nil":
                return ast.Constant(value=None)
            if tok in self.builder_vars and self.peek()[1] == ".":
                self.next()
                k, method = self.next()
                if k != "id" or self.peek()[1] != "(":
                    raise UnsupportedDraft("unsupported Builder field")
                args = self.args()
                builder = ast.Name(id=tok, ctx=ast.Load())
                if method == "String" and len(args) == 0:
                    return ast.Call(func=ast.Name(id="__go_builder_str", ctx=ast.Load()), args=[builder], keywords=[])
                if method == "Len" and len(args) == 0:
                    return ast.Call(func=ast.Name(id="__go_builder_len", ctx=ast.Load()), args=[builder], keywords=[])
                if method == "WriteString" and len(args) == 1:
                    return ast.Call(func=ast.Name(id="__go_builder_str_push", ctx=ast.Load()), args=[builder, args[0]], keywords=[])
                if method == "WriteByte" and len(args) == 1:
                    return ast.Call(func=ast.Name(id="__go_builder_byte", ctx=ast.Load()), args=[builder, args[0]], keywords=[])
                if method == "WriteRune" and len(args) == 1:
                    return ast.Call(func=ast.Name(id="__go_builder_rune", ctx=ast.Load()), args=[builder, args[0]], keywords=[])
                raise UnsupportedDraft(f"unsupported Builder method {method}")
            if tok == "map" and self.peek()[1] == "[":
                depth = 1
                self.next()
                while self.peek()[1] is not None:
                    _, token = self.next()
                    if token == "[":
                        depth += 1
                    elif token == "]":
                        depth -= 1
                        if depth == 0:
                            break
                while True:
                    kind, token = self.peek()
                    if token == "{":
                        break
                    if kind is None:
                        raise UnsupportedDraft("unsupported Go map type")
                    if kind == "id" or token in ("*", ".", "[", "]"):
                        self.next()
                        continue
                    raise UnsupportedDraft("unsupported Go map type")
                self.expect("{")
                keys, values = [], []
                while True:
                    self.skip_seps()
                    if self.accept("}"):
                        return ast.Dict(keys=keys, values=values)
                    keys.append(self.expression())
                    self.expect(":")
                    values.append(self.expression())
                    self.skip_seps()
                    if not self.accept(","):
                        self.skip_seps()
                        self.expect("}")
                        return ast.Dict(keys=keys, values=values)
            if tok == "make" and self.peek()[1] == "(":
                return self.make_call()
            if tok in ("min", "max") and self.peek()[1] == "(":
                return ast.Call(func=ast.Name(id=tok, ctx=ast.Load()), args=self.args(), keywords=[])
            if tok in ("len", "cap") and self.peek()[1] == "(":
                return ast.Call(func=ast.Name(id="__go_len", ctx=ast.Load()), args=self.args(), keywords=[])
            conversions = {"int": "int", "int8": "int", "int16": "int", "int32": "int", "int64": "int", "uint": "int", "uint8": "int", "uint16": "int", "uint32": "int", "uint64": "int", "uintptr": "int", "float32": "float", "float64": "float", "string": "str", "bool": "bool", "byte": "__go_byte", "rune": "__go_rune"}
            if tok in conversions and self.peek()[1] == "(":
                args = self.args()
                if len(args) != 1:
                    raise UnsupportedDraft("unsupported Go conversion")
                return ast.Call(func=ast.Name(id=conversions[tok], ctx=ast.Load()), args=args, keywords=[])
            if tok == "fmt" and self.peek()[1] == ".":
                self.next()
                _, name = self.next()
                if name != "Sprintf" or self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported fmt.{name}")
                call_args = self.args()
                if not call_args or not isinstance(call_args[0], ast.Constant) or not isinstance(call_args[0].value, str):
                    raise UnsupportedDraft("unsupported fmt.Sprintf format")
                text = call_args[0].value
                values = call_args[1:]
                parts, current, index = [], "", 0
                import re as _re
                while index < len(text):
                    if text[index] != "%":
                        current += text[index]
                        index += 1
                        continue
                    if index + 1 < len(text) and text[index + 1] == "%":
                        current += "%"
                        index += 2
                        continue
                    if index + 1 >= len(text) or text[index + 1] not in "sdfv":
                        raise UnsupportedDraft("unsupported fmt.Sprintf verb")
                    verb = text[index + 1]
                    if not values:
                        raise UnsupportedDraft("missing fmt.Sprintf value")
                    if current:
                        parts.append(ast.Constant(value=current))
                        current = ""
                    value = values.pop(0)
                    parts.append(value if verb == "s" else ast.Call(func=ast.Name(id="str", ctx=ast.Load()), args=[value], keywords=[]))
                    index += 2
                if current:
                    parts.append(ast.Constant(value=current))
                if values:
                    raise UnsupportedDraft("extra fmt.Sprintf value")
                if not parts:
                    return ast.Constant(value="")
                result = parts[0]
                for part in parts[1:]:
                    result = ast.BinOp(left=result, op=ast.Add(), right=part)
                return result
            if tok == "math" and self.peek()[1] == ".":
                self.next()
                _, name = self.next()
                math_constants = {
                    "MaxInt64": 9223372036854775807,
                    "MinInt64": -9223372036854775807 - 1,
                    "MaxInt32": 2147483647,
                    "MinInt32": -2147483648,
                    "MaxUint32": 4294967295,
                }
                if name in math_constants and self.peek()[1] != "(":
                    return ast.Constant(value=math_constants[name])
                if self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported math.{name}")
                if name == "Pow":
                    args = self.args()
                    if len(args) != 2:
                        raise UnsupportedDraft("unsupported math.Pow")
                    lhs = ast.Call(func=ast.Name(id="float", ctx=ast.Load()), args=[args[0]], keywords=[])
                    rhs = ast.Call(func=ast.Name(id="float", ctx=ast.Load()), args=[args[1]], keywords=[])
                    return ast.BinOp(left=lhs, op=ast.Pow(), right=rhs)
                mapping = {"Abs": "abs", "Max": "max", "Min": "min", "Floor": "floor", "Ceil": "ceil", "Trunc": "trunc", "Exp": "exp", "Log": "ln", "Log2": "log2", "Round": "round", "IsNaN": "is_nan", "IsInf": "is_inf"}
                if name not in mapping:
                    raise UnsupportedDraft(f"unsupported math.{name}")
                args = self.args()
                call = ast.Call(func=ast.Name(id=mapping[name], ctx=ast.Load()), args=args, keywords=[])
                if name in ("Floor", "Ceil", "Trunc"):
                    return ast.Call(func=ast.Name(id="float", ctx=ast.Load()), args=[call], keywords=[])
                return call
            if tok == "strconv" and self.peek()[1] == ".":
                self.next()
                _, name = self.next()
                if self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported strconv.{name}")
                args = self.args()
                if name == "Itoa" and len(args) == 1:
                    return ast.Call(func=ast.Name(id="str", ctx=ast.Load()), args=args, keywords=[])
                if name == "FormatBool" and len(args) == 1:
                    return ast.Call(func=ast.Name(id="str", ctx=ast.Load()), args=args, keywords=[])
                if name == "FormatInt" and len(args) == 2 and isinstance(args[1], ast.Constant) and args[1].value == 10:
                    return ast.Call(func=ast.Name(id="str", ctx=ast.Load()), args=[args[0]], keywords=[])
                if name == "Atoi" and len(args) == 1:
                    return ast.Call(func=ast.Name(id="__go_atoi", ctx=ast.Load()), args=[args[0]], keywords=[])
                if name == "ParseInt" and len(args) == 3:
                    base, bits = args[1], args[2]
                    base_ok = isinstance(base, ast.Constant) and isinstance(base.value, int) and not isinstance(base.value, bool) and base.value == 10
                    bits_ok = isinstance(bits, ast.Constant) and isinstance(bits.value, int) and not isinstance(bits.value, bool) and bits.value in (0, 64)
                    if base_ok and bits_ok:
                        return ast.Call(func=ast.Name(id="__go_atoi", ctx=ast.Load()), args=[args[0]], keywords=[])
                raise UnsupportedDraft(f"unsupported strconv.{name}")
            if tok == "strings" and self.peek()[1] == ".":
                self.next()
                _, name = self.next()
                if self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported strings.{name}")
                if name == "Map":
                    return self.strings_map()
                args = self.args()
                if name == "Join" and len(args) == 2:
                    return ast.Call(func=ast.Attribute(value=args[1], attr="join", ctx=ast.Load()), args=[args[0]], keywords=[])
                if name == "Split" and len(args) == 2:
                    return ast.Call(func=ast.Attribute(value=args[0], attr="split", ctx=ast.Load()), args=[args[1]], keywords=[])
                if name == "Repeat" and len(args) == 2:
                    return ast.BinOp(left=args[0], op=ast.Mult(), right=args[1])
                if name == "Fields" and len(args) == 1:
                    return ast.Call(func=ast.Attribute(value=args[0], attr="split", ctx=ast.Load()), args=[], keywords=[])
                if name == "Index" and len(args) == 2:
                    return ast.Call(func=ast.Attribute(value=args[0], attr="find", ctx=ast.Load()), args=[args[1]], keywords=[])
                if name == "SplitN" and len(args) == 3 and isinstance(args[2], ast.Constant) and isinstance(args[2].value, int):
                    n = args[2].value
                    if n == 0:
                        return ast.List(elts=[], ctx=ast.Load())
                    split_args = [args[1]] if n < 0 else [args[1], ast.Constant(value=n - 1)]
                    return ast.Call(func=ast.Attribute(value=args[0], attr="split", ctx=ast.Load()), args=split_args, keywords=[])
                unary = {"TrimSpace": "strip", "ToUpper": "upper", "ToLower": "lower", "ToTitle": "upper"}
                if name in unary and len(args) == 1:
                    return ast.Call(func=ast.Attribute(value=args[0], attr=unary[name], ctx=ast.Load()), args=[], keywords=[])
                if name in ("TrimRight", "TrimLeft") and len(args) == 2 and isinstance(args[1], ast.Constant) and isinstance(args[1].value, str) and set(args[1].value) <= set(" \t\r\n\v\f"):
                    method = "rstrip" if name == "TrimRight" else "lstrip"
                    return ast.Call(func=ast.Attribute(value=args[0], attr=method, ctx=ast.Load()), args=[], keywords=[])
                if name in ("TrimRight", "TrimLeft") and len(args) == 2:
                    synthetic = "__go_trim_cut_right" if name == "TrimRight" else "__go_trim_cut_left"
                    return ast.Call(func=ast.Name(id=synthetic, ctx=ast.Load()), args=args, keywords=[])
                if name == "EqualFold" and len(args) == 2:
                    left = ast.Call(func=ast.Attribute(value=args[0], attr="lower", ctx=ast.Load()), args=[], keywords=[])
                    right = ast.Call(func=ast.Attribute(value=args[1], attr="lower", ctx=ast.Load()), args=[], keywords=[])
                    return ast.Compare(left=left, ops=[ast.Eq()], comparators=[right])
                binary = {"Contains": "contains", "HasPrefix": "startswith", "HasSuffix": "endswith", "TrimPrefix": "removeprefix", "TrimSuffix": "removesuffix", "Trim": "strip", "Count": "count"}
                if name in binary and len(args) == 2:
                    return ast.Call(func=ast.Attribute(value=args[0], attr=binary[name], ctx=ast.Load()), args=[args[1]], keywords=[])
                if name == "ReplaceAll" and len(args) == 3:
                    return ast.Call(func=ast.Attribute(value=args[0], attr="replace", ctx=ast.Load()), args=[args[1], args[2]], keywords=[])
                if name == "IndexByte" and len(args) == 2:
                    return ast.Call(func=ast.Name(id="__go_index_byte", ctx=ast.Load()), args=args, keywords=[])
                if name == "SplitAfter" and len(args) == 2 and isinstance(args[1], ast.Constant) and isinstance(args[1].value, str) and len(args[1].value) > 0:
                    return ast.Call(func=ast.Name(id="__go_split_after", ctx=ast.Load()), args=args, keywords=[])
                if name in ("Cut", "CutPrefix", "CutSuffix", "CutLast") and len(args) == 2:
                    return ast.Call(func=ast.Name(id="__go_" + name.lower(), ctx=ast.Load()), args=args, keywords=[])
                if name == "IndexAny" and len(args) == 2:
                    return ast.Call(func=ast.Name(id="__go_index_any", ctx=ast.Load()), args=args, keywords=[])
                if name == "ContainsRune" and len(args) == 2:
                    return ast.Call(func=ast.Name(id="__go_contains_rune", ctx=ast.Load()), args=args, keywords=[])
                if name == "Replace" and len(args) == 4:
                    count = args[3]
                    negative_one = (
                        (isinstance(count, ast.Constant) and count.value == -1)
                        or (isinstance(count, ast.UnaryOp) and isinstance(count.op, ast.USub) and isinstance(count.operand, ast.Constant) and count.operand.value == 1)
                    )
                    if negative_one:
                        return ast.Call(func=ast.Attribute(value=args[0], attr="replace", ctx=ast.Load()), args=[args[1], args[2]], keywords=[])
                    positive_one = isinstance(count, ast.Constant) and isinstance(count.value, int) and not isinstance(count.value, bool) and count.value == 1
                    if positive_one:
                        return ast.Call(func=ast.Name(id="__go_replace_one", ctx=ast.Load()), args=[args[0], args[1], args[2]], keywords=[])
                if name == "ContainsAny" and len(args) == 2:
                    return ast.Call(func=ast.Name(id="__go_contains_any", ctx=ast.Load()), args=args, keywords=[])
                if name in ("LastIndex", "LastIndexByte") and len(args) == 2:
                    needle = args[1]
                    if name == "LastIndexByte":
                        if not (isinstance(needle, ast.Constant) and isinstance(needle.value, int) and not isinstance(needle.value, bool) and 0 <= needle.value < 128):
                            raise UnsupportedDraft("unsupported strings.LastIndexByte value")
                        needle = ast.Constant(value=chr(needle.value))
                    return ast.Call(func=ast.Name(id="__go_last_index", ctx=ast.Load()), args=[args[0], needle], keywords=[])
                if name == "NewReplacer" and len(args) >= 2 and len(args) % 2 == 0:
                    if self.peek()[1] == ".":
                        self.next()
                        mk, method = self.next()
                        if mk == "id" and method == "Replace" and self.peek()[1] == "(":
                            xargs = self.args()
                            if len(xargs) == 1:
                                return ast.Call(func=ast.Name(id="__go_replacer", ctx=ast.Load()), args=[xargs[0]] + args, keywords=[])
                    return ast.Call(func=ast.Name(id="__go_new_replacer", ctx=ast.Load()), args=args, keywords=[])
                raise UnsupportedDraft(f"unsupported strings.{name}")
            if tok == "slices" and self.peek()[1] == ".":
                self.next()
                _, name = self.next()
                if name == "Contains" and self.peek()[1] == "(":
                    args = self.args()
                    if len(args) == 2:
                        return ast.Call(func=ast.Attribute(value=args[0], attr="contains", ctx=ast.Load()), args=[args[1]], keywords=[])
                if name == "Index" and self.peek()[1] == "(":
                    args = self.args()
                    if len(args) == 2:
                        return ast.Call(func=ast.Name(id="__go_slices_index", ctx=ast.Load()), args=args, keywords=[])
                if name in ("Sort", "Clone") and self.peek()[1] == "(":
                    args = self.args()
                    if len(args) == 1:
                        attr = "sort" if name == "Sort" else "copy"
                        return ast.Call(func=ast.Attribute(value=args[0], attr=attr, ctx=ast.Load()), args=[], keywords=[])
                raise UnsupportedDraft(f"unsupported slices.{name}")
            if tok == "sort" and self.peek()[1] == ".":
                self.next()
                _, method = self.next()
                if self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported sort.{method}")
                sort_args = self.args()
                if method in ("Strings", "Ints") and len(sort_args) == 1:
                    return ast.Call(func=ast.Attribute(value=sort_args[0], attr="sort", ctx=ast.Load()), args=[], keywords=[])
                raise UnsupportedDraft(f"unsupported sort.{method}")
            mapped_name = self.param_map.get(tok, tok)
            if mapped_name in self.replacers and self.peek()[1] == ".":
                self.next()
                mk, method = self.next()
                if mk == "id" and method == "Replace" and self.peek()[1] == "(":
                    xargs = self.args()
                    if len(xargs) == 1:
                        return ast.Call(func=ast.Name(id="__go_replacer", ctx=ast.Load()), args=[xargs[0]] + self.replacers[mapped_name], keywords=[])
                raise UnsupportedDraft("unsupported Go replacer method")
            return self.postfix(ast.Name(id=mapped_name, ctx=ast.Load()))
        if tok == "[":
            if (self.peek() == ("op", "]") and self.i + 2 < len(self.tokens)
                    and self.tokens[self.i + 1] == ("id", "rune")
                    and self.tokens[self.i + 2] == ("op", "(")):
                self.next()
                self.next()
                self.next()
                value = self.expression()
                self.expect(")")
                return ast.Call(func=ast.Name(id="__go_runes", ctx=ast.Load()), args=[value], keywords=[])
            return self.slice_literal()
        if tok == "(":
            expr = self.expression()
            self.expect(")")
            return self.postfix(expr)
        raise UnsupportedDraft("unsupported Go expression")


RUST_TOKEN_RE = re.compile(
    r"(?:(?P<skip>\s+|//[^\n]*)|(?P<num>\d+\.\d+|\d+)|(?P<str>\"(?:\\.|[^\"\\])*\")|(?P<id>[A-Za-z_]\w*)|(?P<op>==|!=|<=|>=|&&|\|\||\.\.=|\.\.|\+=|-=|\*=|/=|[+\-*/%<>!?:=(),;.{}\[\]]))"
)


def tokenize_rust(source):
    tokens = []
    index = 0
    while index < len(source):
        match = RUST_TOKEN_RE.match(source, index)
        if not match:
            raise UnsupportedDraft(f"unsupported Rust token near {source[index:index + 12]!r}")
        kind = match.lastgroup
        text = match.group(kind)
        if kind != "skip":
            tokens.append((kind, text))
        index = match.end()
    return tokens


def find_rust_function(project, info):
    source = (project / info["file"]).read_text(errors="replace")
    for match in re.finditer(r"(?m)^\s*(?:pub\s+)?(?:async\s+)?fn\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*(?:->\s*([^{]+?))?\s*\{", source):
        if match.group(1) != info["func"] and match.group(1).lower() != str(info["func"]).lower():
            continue
        params = []
        for part in match.group(2).split(","):
            part = part.strip()
            if not part:
                continue
            if part.startswith("&") or part.startswith("self") or "self" == part:
                raise UnsupportedDraft("Rust methods are unsupported")
            part = re.sub(r"^mut\s+", "", part)
            if ":" not in part:
                raise UnsupportedDraft("unsupported Rust parameter list")
            params.append(part.split(":", 1)[0].strip())
        start = match.end() - 1
        depth = 0
        quote = None
        i = start
        while i < len(source):
            ch = source[i]
            if quote:
                if ch == "\\" and quote != "'":
                    i += 2
                    continue
                if ch == quote:
                    quote = None
            elif ch in ('"', "'"):
                quote = ch
            elif ch == "/" and i + 1 < len(source) and source[i + 1] == "/":
                newline = source.find("\n", i)
                i = len(source) if newline < 0 else newline
                continue
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return params, source[start + 1:i]
            i += 1
        raise UnsupportedDraft("unterminated Rust function")
    raise UnsupportedDraft("Rust function not found")


class RustParser:
    def __init__(self, source, param_map):
        self.tokens = tokenize_rust(source)
        self.i = 0
        self.param_map = param_map

    def peek(self):
        return self.tokens[self.i] if self.i < len(self.tokens) else (None, None)

    def next(self):
        token = self.peek()
        self.i += 1
        return token

    def accept(self, value):
        kind, text = self.peek()
        if text == value and kind in ("op", "id"):
            self.i += 1
            return True
        return False

    def expect(self, value):
        if not self.accept(value):
            raise UnsupportedDraft(f"expected {value} in Rust body")

    def skip_seps(self):
        while self.accept(";"):
            pass

    def program(self):
        stmts = []
        while True:
            self.skip_seps()
            if self.i >= len(self.tokens):
                return stmts
            stmt = self.statement()
            if stmt is not None:
                stmts.append(stmt)

    def block_items(self):
        stmts = []
        while True:
            self.skip_seps()
            if self.accept("}"):
                if not stmts:
                    raise UnsupportedDraft("empty Rust block")
                return stmts
            if self.i >= len(self.tokens):
                raise UnsupportedDraft("unterminated Rust block")
            stmt = self.statement()
            if stmt is not None:
                stmts.append(stmt)

    def if_statement(self):
        cond = self.expression()
        self.expect("{")
        body = self.block_items()
        orelse = []
        if self.accept("else"):
            if self.accept("if"):
                orelse = [self.if_statement()]
            else:
                self.expect("{")
                orelse = self.block_items()
        return ast.If(test=cond, body=body, orelse=orelse)

    def statement(self):
        if self.accept("return"):
            expr = self.expression()
            self.accept(";")
            return ast.Return(value=expr)
        if self.accept("let"):
            self.accept("mut")
            kind, name = self.next()
            if kind != "id":
                raise UnsupportedDraft("bad Rust let declaration")
            if self.accept(":"):
                while self.peek()[1] not in ("=", ";", None):
                    self.next()
            self.expect("=")
            expr = self.expression()
            self.accept(";")
            target = self.param_map.get(name, name)
            return ast.Assign(targets=[ast.Name(id=target, ctx=ast.Store())], value=expr)
        if self.accept("for"):
            return self.for_statement()
        if self.accept("break"):
            self.accept(";")
            return ast.Break()
        if self.accept("continue"):
            self.accept(";")
            return ast.Continue()
        if self.accept("while"):
            cond = self.expression()
            self.expect("{")
            body = self.block_items()
            return ast.While(test=cond, body=body, orelse=[])
        if self.accept("if"):
            return self.if_statement()
        kind, first = self.peek()
        if kind == "id" and first in ("loop", "match", "struct", "enum", "impl"):
            raise UnsupportedDraft("unsupported Rust statement")
        expr = self.expression()
        if isinstance(expr, ast.Name):
            if self.accept("="):
                rhs = self.expression()
                self.accept(";")
                return ast.Assign(targets=[ast.Name(id=expr.id, ctx=ast.Store())], value=rhs)
            for token, op in (("+=", ast.Add), ("-=", ast.Sub), ("*=", ast.Mult)):
                if self.accept(token):
                    rhs = self.expression()
                    self.accept(";")
                    return ast.AugAssign(target=ast.Name(id=expr.id, ctx=ast.Store()), op=op(), value=rhs)
        if self.accept(";"):
            return ast.Expr(value=expr)
        return ast.Return(value=expr)

    def for_statement(self):
        kind, var = self.next()
        if kind != "id":
            raise UnsupportedDraft("bad Rust loop variable")
        self.expect("in")
        start = self.expression()
        target = self.param_map.get(var, var)
        if self.accept("..="):
            stop = self.expression()
            stop = ast.BinOp(left=stop, op=ast.Add(), right=ast.Constant(value=1))
            self.expect("{")
            body = self.block_items()
            return ast.For(target=ast.Name(id=target, ctx=ast.Store()), iter=ast.Call(func=ast.Name(id="range", ctx=ast.Load()), args=[start, stop], keywords=[]), body=body)
        if self.accept(".."):
            stop = self.expression()
            self.expect("{")
            body = self.block_items()
            return ast.For(target=ast.Name(id=target, ctx=ast.Store()), iter=ast.Call(func=ast.Name(id="range", ctx=ast.Load()), args=[start, stop], keywords=[]), body=body)
        self.expect("{")
        body = self.block_items()
        return ast.For(target=ast.Name(id=target, ctx=ast.Store()), iter=start, body=body)

    def expression(self):
        return self.logical_or()

    def logical_or(self):
        left = self.logical_and()
        while self.accept("||"):
            left = ast.BoolOp(op=ast.Or(), values=[left, self.logical_and()])
        return left

    def logical_and(self):
        left = self.equality()
        while self.accept("&&"):
            left = ast.BoolOp(op=ast.And(), values=[left, self.equality()])
        return left

    def equality(self):
        left = self.comparison()
        while True:
            if self.accept("=="):
                left = ast.Compare(left=left, ops=[ast.Eq()], comparators=[self.comparison()])
            elif self.accept("!="):
                left = ast.Compare(left=left, ops=[ast.NotEq()], comparators=[self.comparison()])
            else:
                return left

    def comparison(self):
        left = self.additive()
        while True:
            if self.accept("<"):
                left = ast.Compare(left=left, ops=[ast.Lt()], comparators=[self.additive()])
            elif self.accept("<="):
                left = ast.Compare(left=left, ops=[ast.LtE()], comparators=[self.additive()])
            elif self.accept(">"):
                left = ast.Compare(left=left, ops=[ast.Gt()], comparators=[self.additive()])
            elif self.accept(">="):
                left = ast.Compare(left=left, ops=[ast.GtE()], comparators=[self.additive()])
            else:
                return left

    def additive(self):
        left = self.multiplicative()
        while True:
            if self.accept("+"):
                left = ast.BinOp(left=left, op=ast.Add(), right=self.multiplicative())
            elif self.accept("-"):
                left = ast.BinOp(left=left, op=ast.Sub(), right=self.multiplicative())
            else:
                return left

    def multiplicative(self):
        left = self.unary()
        while True:
            if self.accept("*"):
                left = ast.BinOp(left=left, op=ast.Mult(), right=self.unary())
            elif self.accept("/"):
                left = ast.BinOp(left=left, op=ast.Div(), right=self.unary())
            elif self.accept("%"):
                left = ast.BinOp(left=left, op=ast.Mod(), right=self.unary())
            else:
                return left

    def unary(self):
        if self.accept("!"):
            return ast.UnaryOp(op=ast.Not(), operand=self.unary())
        if self.accept("-"):
            return ast.UnaryOp(op=ast.USub(), operand=self.unary())
        if self.accept("+"):
            return ast.UnaryOp(op=ast.UAdd(), operand=self.unary())
        return self.postfix()

    def postfix(self):
        node = self.primary()
        while True:
            if self.accept("."):
                kind, name = self.next()
                if kind != "id":
                    raise UnsupportedDraft("bad Rust method")
                if name == "len" and self.accept("(") and self.accept(")"):
                    node = ast.Call(func=ast.Name(id="__rust_len", ctx=ast.Load()), args=[node], keywords=[])
                    continue
                if name == "sqrt" and self.accept("(") and self.accept(")"):
                    node = ast.Call(func=ast.Name(id="sqrt", ctx=ast.Load()), args=[node], keywords=[])
                    continue
                if name == "powf" and self.peek()[1] == "(":
                    values = self.args()
                    if len(values) != 1:
                        raise UnsupportedDraft("unsupported Rust powf")
                    node = ast.BinOp(left=node, op=ast.Pow(), right=values[0])
                    continue
                if name == "powi" and self.peek()[1] == "(":
                    values = self.args()
                    if len(values) != 1 or not (isinstance(values[0], ast.Constant) and isinstance(values[0].value, int)):
                        raise UnsupportedDraft("unsupported Rust powi")
                    node = ast.BinOp(left=node, op=ast.Pow(), right=ast.Constant(value=float(values[0].value)))
                    continue
                if name in ("sin", "cos", "tan", "exp", "ln", "log2") and self.accept("(") and self.accept(")"):
                    node = ast.Call(func=ast.Name(id=name, ctx=ast.Load()), args=[node], keywords=[])
                    continue
                if name == "atan2" and self.peek()[1] == "(":
                    values = self.args()
                    if len(values) != 1:
                        raise UnsupportedDraft("unsupported Rust atan2")
                    node = ast.Call(func=ast.Name(id="atan2", ctx=ast.Load()), args=[node, values[0]], keywords=[])
                    continue
                if name == "recip" and self.accept("(") and self.accept(")"):
                    node = ast.BinOp(left=ast.Constant(value=1.0), op=ast.Div(), right=node)
                    continue
                if name == "trunc" and self.accept("(") and self.accept(")"):
                    inner = ast.Call(func=ast.Name(id="trunc", ctx=ast.Load()), args=[node], keywords=[])
                    node = ast.Call(func=ast.Name(id="float", ctx=ast.Load()), args=[inner], keywords=[])
                    continue
                if name == "fract" and self.accept("(") and self.accept(")"):
                    inner = ast.Call(func=ast.Name(id="trunc", ctx=ast.Load()), args=[node], keywords=[])
                    truncated = ast.Call(func=ast.Name(id="float", ctx=ast.Load()), args=[inner], keywords=[])
                    node = ast.BinOp(left=node, op=ast.Sub(), right=truncated)
                    continue
                if name in ("abs", "floor", "ceil") and self.accept("(") and self.accept(")"):
                    call = ast.Call(func=ast.Name(id=name, ctx=ast.Load()), args=[node], keywords=[])
                    if name in ("floor", "ceil"):
                        node = ast.Call(func=ast.Name(id="float", ctx=ast.Load()), args=[call], keywords=[])
                    else:
                        node = call
                    continue
                if name in ("max", "min") and self.peek()[1] == "(":
                    values = self.args()
                    if len(values) != 1:
                        raise UnsupportedDraft("unsupported Rust max/min")
                    node = ast.Call(func=ast.Name(id=name, ctx=ast.Load()), args=[node, values[0]], keywords=[])
                    continue
                if name == "clamp" and self.peek()[1] == "(":
                    values = self.args()
                    if len(values) != 2:
                        raise UnsupportedDraft("unsupported Rust clamp")
                    inner = ast.Call(func=ast.Name(id="min", ctx=ast.Load()), args=[node, values[1]], keywords=[])
                    node = ast.Call(func=ast.Name(id="max", ctx=ast.Load()), args=[values[0], inner], keywords=[])
                    continue
                if name == "repeat" and self.peek()[1] == "(":
                    values = self.args()
                    if len(values) != 1:
                        raise UnsupportedDraft("unsupported Rust repeat")
                    node = ast.BinOp(left=node, op=ast.Mult(), right=values[0])
                    continue
                if name == "chars" and self.accept("(") and self.accept(")"):
                    self.expect(".")
                    kind, method = self.next()
                    self.expect("(")
                    self.expect(")")
                    if kind != "id" or method != "count":
                        raise UnsupportedDraft("unsupported Rust chars method")
                    node = ast.Call(func=ast.Name(id="len", ctx=ast.Load()), args=[node], keywords=[])
                    continue
                if name in ("trim", "trim_start", "trim_end", "to_uppercase", "to_lowercase", "to_ascii_uppercase", "to_ascii_lowercase", "to_string", "clone", "as_str", "to_owned") and self.accept("(") and self.accept(")"):
                    if name in ("to_string", "clone", "as_str", "to_owned"):
                        continue
                    mapped = {"trim": "strip", "trim_start": "lstrip", "trim_end": "rstrip", "to_uppercase": "upper", "to_lowercase": "lower", "to_ascii_uppercase": "upper", "to_ascii_lowercase": "lower"}[name]
                    node = ast.Call(func=ast.Attribute(value=node, attr=mapped, ctx=ast.Load()), args=[], keywords=[])
                    continue
                if name == "is_empty" and self.peek()[1] == "(":
                    values = self.args()
                    if values:
                        raise UnsupportedDraft("unsupported Rust is_empty arguments")
                    node = ast.Call(func=ast.Name(id="__rust_is_empty", ctx=ast.Load()), args=[node], keywords=[])
                    continue
                if name in ("starts_with", "ends_with", "contains", "replace") and self.peek()[1] == "(":
                    values = self.args()
                    mapped = {"starts_with": "startswith", "ends_with": "endswith", "contains": "contains", "replace": "replace"}[name]
                    node = ast.Call(func=ast.Attribute(value=node, attr=mapped, ctx=ast.Load()), args=values, keywords=[])
                    continue
                if name in ("iter", "into_iter") and self.peek()[1] == "(":
                    values = self.args()
                    if values:
                        raise UnsupportedDraft("unsupported Rust iter arguments")
                    continue
                if name == "join" and self.peek()[1] == "(":
                    values = self.args()
                    if len(values) != 1:
                        raise UnsupportedDraft("unsupported Rust join")
                    node = ast.Call(func=ast.Attribute(value=values[0], attr="join", ctx=ast.Load()), args=[node], keywords=[])
                    continue
                if name == "push" and self.peek()[1] == "(":
                    values = self.args()
                    if len(values) != 1:
                        raise UnsupportedDraft("unsupported Rust push arguments")
                    node = ast.Call(func=ast.Attribute(value=node, attr="append", ctx=ast.Load()), args=values, keywords=[])
                    continue
                if name == "split_whitespace" and self.peek()[1] == "(":
                    values = self.args()
                    if values:
                        raise UnsupportedDraft("unsupported Rust split_whitespace arguments")
                    node = ast.Call(func=ast.Name(id="__rust_words", ctx=ast.Load()), args=[node], keywords=[])
                    continue
                if name == "count" and self.peek()[1] == "(":
                    values = self.args()
                    if values:
                        raise UnsupportedDraft("unsupported Rust count arguments")
                    node = ast.Call(func=ast.Name(id="len", ctx=ast.Load()), args=[node], keywords=[])
                    continue
                raise UnsupportedDraft("unsupported Rust method")
            if self.accept("as"):
                kind, _type = self.next()
                if kind != "id":
                    raise UnsupportedDraft("bad Rust cast")
                continue
            break
        return node

    def args(self):
        self.expect("(")
        values = []
        if not self.accept(")"):
            while True:
                values.append(self.expression())
                if self.accept(")"):
                    break
                self.expect(",")
        return values

    def primary(self):
        kind, tok = self.next()
        if kind == "num":
            if "." in tok:
                return ast.Constant(value=float(tok))
            return ast.Constant(value=int(tok))
        if kind == "str":
            return ast.Constant(value=unescape_js_string(tok))
        if kind == "id":
            if tok == "true":
                return ast.Constant(value=True)
            if tok == "false":
                return ast.Constant(value=False)
            if tok == "vec" and self.accept("!"):
                self.expect("[")
                values = []
                if not self.accept("]"):
                    while True:
                        values.append(self.expression())
                        if self.accept("]"):
                            break
                        self.expect(",")
                return ast.List(elts=values, ctx=ast.Load())
            if tok in ("Vec", "String") and self.i + 1 < len(self.tokens) and self.tokens[self.i][1] == ":" and self.tokens[self.i + 1][1] == ":":
                self.i += 2
                _, member = self.next()
                if tok == "Vec" and member in ("new", "default"):
                    self.expect("(")
                    self.expect(")")
                    return ast.List(elts=[], ctx=ast.Load())
                if tok == "Vec" and member == "from":
                    self.expect("(")
                    value = self.expression()
                    self.expect(")")
                    return value
                if tok == "Vec" and member == "with_capacity":
                    self.expect("(")
                    self.expression()
                    self.expect(")")
                    return ast.List(elts=[], ctx=ast.Load())
                if tok == "String" and member == "from":
                    self.expect("(")
                    value = self.expression()
                    self.expect(")")
                    return value
                if tok == "String" and member in ("new", "default"):
                    self.expect("(")
                    self.expect(")")
                    return ast.Constant(value="")
                if tok == "String" and member == "with_capacity":
                    self.expect("(")
                    self.expression()
                    self.expect(")")
                    return ast.Constant(value="")
                raise UnsupportedDraft(f"unsupported Rust {tok}::{member}")
            if tok in ("min", "max") and self.peek()[1] == "(":
                return ast.Call(func=ast.Name(id=tok, ctx=ast.Load()), args=self.args(), keywords=[])
            return ast.Name(id=self.param_map.get(tok, tok), ctx=ast.Load())
        if tok == "(":
            expr = self.expression()
            self.expect(")")
            return expr
        if tok == "[":
            values = []
            if not self.accept("]"):
                while True:
                    values.append(self.expression())
                    if self.accept("]"):
                        break
                    self.expect(",")
            return ast.List(elts=values, ctx=ast.Load())
        raise UnsupportedDraft("unsupported Rust expression")


def preprocess_c(source):
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    source = re.sub(r"//[^\n]*", "", source)
    source = re.sub(
        r"\b(?:const\s+)?(?:unsigned\s+|signed\s+)?(?:long\s+long|long\s+int|long|int|short|double|float|size_t|ssize_t|int8_t|int16_t|int32_t|int64_t|uint8_t|uint16_t|uint32_t|uint64_t|bool)\s+([A-Za-z_]\w*)\s*=",
        r"let \1 =",
        source,
    )
    return source


def find_c_function(project, info):
    source = preprocess_c((project / info["file"]).read_text(errors="replace"))
    name = re.escape(info["func"])
    match = re.search(rf"(?m)^[^\n;{{}}]*\b{name}\s*\(([^)]*)\)\s*\{{", source)
    if not match:
        raise UnsupportedDraft("C function not found")
    params = []
    for part in match.group(1).split(","):
        part = part.strip()
        if not part or part == "void":
            continue
        names = re.findall(r"[A-Za-z_]\w*", part)
        if not names:
            raise UnsupportedDraft("unsupported C parameter list")
        params.append(names[-1])
    start = match.end() - 1
    depth = 0
    quote = None
    i = start
    while i < len(source):
        ch = source[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return params, source[start + 1:i]
        i += 1
    raise UnsupportedDraft("unterminated C function")


def c_like_body_to_js(body, byte_length=False):
    body = re.sub(r"\bstd::to_string\s*\(\s*([^()]*)\s*\)", r"String(\1)", body)
    body = re.sub(r"\bString\.valueOf\s*\(\s*([^()]*)\s*\)", r"String(\1)", body)
    body = re.sub(r"\b(?:Integer|Long)\.toString\s*\(\s*([^()]*)\s*\)", r"String(\1)", body)
    body = re.sub(r"([A-Za-z_]\w*)\.isBlank\s*\(\s*\)", r"(\1.trim().length == 0)", body)
    body = re.sub(r"\.stripLeading\s*\(\s*\)", ".trimStart()", body)
    body = re.sub(r'\bString\.join\s*\(\s*("[^"]*")\s*,\s*([^()]+?)\s*\)', r"\2.join(\1)", body)
    body = re.sub(r"([A-Za-z_]\w*)\.concat\s*\(\s*([^()]+)\s*\)", r"(\1 + \2)", body)
    body = re.sub(r"([A-Za-z_]\w*)\.repeat\s*\(\s*([^()]+)\s*\)", r"(\1 * \2)", body)
    body = re.sub(r"\.stripTrailing\s*\(\s*\)", ".trimEnd()", body)
    body = re.sub(r"\.strip\s*\(\s*\)", ".trim()", body)
    body = re.sub(r"\bstd::(min|max)\s*\(", r"\1(", body)
    body = re.sub(r"\bstd::(?:abs|fabs)\s*\(", "Math.abs(", body)
    body = re.sub(r"\bMath\.floor\s*\(\s*([A-Za-z_]\w*)\s*\)", r"float(Math.floor(\1))", body)
    body = re.sub(r"\bMath\.ceil\s*\(\s*([A-Za-z_]\w*)\s*\)", r"float(Math.ceil(\1))", body)
    body = re.sub(r"\bstd::sqrt\s*\(", "Math.sqrt(", body)
    body = re.sub(r"\bstd::floor\s*\(\s*([A-Za-z_]\w*)\s*\)", r"float(Math.floor(\1))", body)
    body = re.sub(r"\bstd::ceil\s*\(\s*([A-Za-z_]\w*)\s*\)", r"float(Math.ceil(\1))", body)
    body = re.sub(r"\bstd::pow\s*\(", "Math.pow(", body)
    body = re.sub(r"\bstd::(sin|cos|tan)\s*\(", r"Math.\1(", body)
    body = re.sub(r"\bstd::trunc\s*\(\s*([A-Za-z_]\w*)\s*\)", r"float(Math.trunc(\1))", body)
    body = re.sub(r"\bstd::hypot\s*\(", "Math.hypot(", body)
    body = re.sub(r"\bstd::fmax\s*\(", "max(", body)
    body = re.sub(r"\bstd::fmin\s*\(", "min(", body)
    body = re.sub(r"\bstd::(exp|log|log2|atan2)\s*\(", r"Math.\1(", body)
    body = re.sub(r"\.contains\s*\(", ".includes(", body)
    body = re.sub(r"\.indexOf\s*\(", ".find(", body)
    body = re.sub(r"([A-Za-z_]\w*)\.equals\s*\(\s*([^()]*)\s*\)", r"(\1 == \2)", body)
    body = re.sub(r"([A-Za-z_]\w*)\.equalsIgnoreCase\s*\(\s*([^()]*)\s*\)", r"(\1.toLowerCase() == \2.toLowerCase())", body)
    body = re.sub(r"([A-Za-z_]\w*)\.front\s*\(\s*\)", r"\1[0]", body)
    body = re.sub(r"([A-Za-z_]\w*)\.concat\s*\(\s*([^()]*)\s*\)", r"(\1 + \2)", body)
    if byte_length:
        body = re.sub(r"([A-Za-z_]\w*)\.(?:size|length)\s*\(\s*\)", r"__cpp_len(\1)", body)
    else:
        body = re.sub(r"([A-Za-z_]\w*)\.(?:size|length)\s*\(\s*\)", r"\1.length", body)
    body = re.sub(r"([A-Za-z_]\w*)\.(?:empty|isEmpty)\s*\(\s*\)", r"(\1.length == 0)", body)
    body = re.sub(
        r"(?m)^([ \t]*)(?:const\s+)?(?:long\s+long|long|int|short|double|float|bool|boolean|String|std::string|int64_t)\s+([A-Za-z_]\w*)\s*=",
        r"\1let \2 =",
        body,
    )
    body = re.sub(
        r"(?m)^([ \t]*)for\s*\(\s*(?:const\s+)?(?:long\s+long|long|int|double|float|bool|boolean|String|std::string|auto)\s+([A-Za-z_]\w*)\s*:\s*([^)]+)\)\s*\{",
        r"\1for (const \2 of \3) {",
        body,
    )
    return body

def go_const_literal(raw):
    raw = raw.strip().rstrip(",")
    if raw in ("true", "false"):
        return raw == "true"
    if raw.startswith("`") and raw.endswith("`") and len(raw) >= 2:
        return raw[1:-1]
    if raw.startswith('"') and raw.endswith('"') and len(raw) >= 2:
        try:
            return ast.literal_eval(raw)
        except (SyntaxError, ValueError):
            return None
    try:
        return int(raw, 0)
    except ValueError:
        pass
    try:
        return float(raw)
    except ValueError:
        return None


def go_balance_delta(text):
    depth = 0
    quote = None
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            if quote == "`":
                if ch == "`":
                    quote = None
            elif ch == "\\":
                i += 1
            elif ch == quote:
                quote = None
        else:
            if ch in ('"', "`"):
                quote = ch
            elif ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
        i += 1
    return depth


def strip_go_line_comment(line):
    out = []
    quote = None
    i = 0
    while i < len(line):
        ch = line[i]
        if quote:
            out.append(ch)
            if quote == "`":
                if ch == "`":
                    quote = None
            elif ch == "\\" and i + 1 < len(line):
                out.append(line[i + 1])
                i += 2
                continue
            elif ch == quote:
                quote = None
        else:
            if ch in ('"', "`"):
                quote = ch
                out.append(ch)
            elif ch == "/" and i + 1 < len(line) and line[i + 1] == "/":
                break
            else:
                out.append(ch)
        i += 1
    return "".join(out)


def go_gather_expr(lines, index, first):
    parts = [first]
    depth = go_balance_delta(first)
    while True:
        joined = " ".join(part.strip() for part in parts).strip()
        if depth <= 0 and not joined.endswith(("+", "-", "*", "/")):
            return joined, index + 1
        index += 1
        if index >= len(lines):
            return joined, index
        nxt = strip_go_line_comment(lines[index]).strip()
        if not nxt:
            continue
        depth += go_balance_delta(nxt)
        parts.append(nxt)


def go_decl_candidates(text):
    lines = text.splitlines()
    out = []
    i = 0
    while i < len(lines):
        raw = strip_go_line_comment(lines[i]).strip()
        if not raw:
            i += 1
            continue
        if re.match(r"^(?:const|var)\s*\($", raw):
            i += 1
            while i < len(lines):
                s = strip_go_line_comment(lines[i]).strip()
                if not s:
                    i += 1
                    continue
                if s.startswith(")"):
                    i += 1
                    break
                match = re.match(r"^([A-Za-z_]\w*)\s*(?:[^=]*?)\s*=\s*(.*)$", s)
                if match:
                    expr, i = go_gather_expr(lines, i, match.group(2))
                    out.append((match.group(1), expr))
                else:
                    i += 1
            continue
        match = re.match(r"^(?:const|var)\s+([A-Za-z_]\w*)\s*(?:[^=]*?)\s*=\s*(.*)$", raw)
        if match:
            expr, i = go_gather_expr(lines, i, match.group(2))
            out.append((match.group(1), expr))
            continue
        i += 1
    return out


class GoConstEval:
    def __init__(self, tokens, env):
        self.tokens = tokens
        self.i = 0
        self.env = env

    def peek(self):
        return self.tokens[self.i] if self.i < len(self.tokens) else (None, None)

    def next(self):
        token = self.peek()
        if token[0] is None:
            raise ValueError("unexpected end")
        self.i += 1
        return token

    def accept(self, kind, text):
        token = self.peek()
        if token == (kind, text):
            self.i += 1
            return True
        return False

    def expect(self, kind, text):
        if not self.accept(kind, text):
            raise ValueError("expected " + text)

    def add(self):
        left = self.term()
        while True:
            token = self.peek()
            if token not in (("op", "+"), ("op", "-"), ("op", "|"), ("op", "^")):
                return left
            self.i += 1
            right = self.term()
            if token[1] == "+" and isinstance(left, str) and isinstance(right, str):
                left = left + right
                continue
            if (isinstance(left, (int, float)) and isinstance(right, (int, float))
                    and not isinstance(left, bool) and not isinstance(right, bool)):
                if token[1] == "+":
                    left = left + right
                elif token[1] == "-":
                    left = left - right
                else:
                    if not (isinstance(left, int) and isinstance(right, int)):
                        raise ValueError("bitwise needs ints")
                    left = (left | right) if token[1] == "|" else (left ^ right)
                continue
            raise ValueError("bad concat")

    def term(self):
        left = self.unary()
        while True:
            token = self.peek()
            if token not in (("op", "*"), ("op", "/"), ("op", "%"), ("op", "<<"), ("op", ">>"), ("op", "&")):
                return left
            self.i += 1
            right = self.unary()
            if not (isinstance(left, (int, float)) and isinstance(right, (int, float))
                    and not isinstance(left, bool) and not isinstance(right, bool)):
                raise ValueError("bad arithmetic")
            if token[1] == "*":
                left = left * right
            elif token[1] == "/":
                if right == 0:
                    raise ValueError("divide by zero")
                if isinstance(left, int) and isinstance(right, int):
                    left = (abs(left) // abs(right)) * (1 if (left >= 0) == (right >= 0) else -1)
                else:
                    left = left / right
            elif token[1] == "%":
                if not (isinstance(left, int) and isinstance(right, int)) or right == 0:
                    raise ValueError("bad modulo")
                left = left - (abs(left) // abs(right)) * abs(right) * (1 if (left >= 0) == (right >= 0) else -1)
            else:
                if not (isinstance(left, int) and isinstance(right, int)) or right < 0:
                    raise ValueError("bad shift/bitand")
                if token[1] == "<<":
                    left = left << right
                elif token[1] == ">>":
                    left = left >> right
                else:
                    left = left & right

    def unary(self):
        if self.accept("op", "-"):
            value = self.unary()
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return -value
            raise ValueError("bad negation")
        if self.accept("op", "+"):
            return self.unary()
        return self.atom()

    def atom(self):
        kind, text = self.next()
        if kind == "str":
            if text.startswith("`"):
                return text[1:-1]
            return ast.literal_eval(text)
        if kind == "num":
            cleaned = text.replace("_", "")
            try:
                if re.search(r"[.eEpP]", cleaned):
                    return float(cleaned)
                return int(cleaned, 0)
            except ValueError:
                return float(cleaned)
        if kind == "id" and text != "map":
            if text == "true":
                return True
            if text == "false":
                return False
            if text in self.env:
                return self.env[text]
            raise ValueError("unknown " + text)
        if kind == "op" and text == "[":
            if self.accept("op", "]"):
                pass
            elif self.accept("op", "."):
                self.expect("op", ".")
                self.expect("op", ".")
                self.expect("op", "]")
            else:
                while self.peek()[0] == "num":
                    self.next()
                self.expect("op", "]")
            tkind, tname = self.next()
            if tkind != "id" or tname not in ("string", "bool", "int", "int64", "float64"):
                raise ValueError("bad slice type")
            self.expect("op", "{")
            items = []
            while not self.accept("op", "}"):
                item = self.add()
                if isinstance(item, (list, dict)) or isinstance(item, bool) and tname not in ("bool",):
                    if not (tname == "bool" and isinstance(item, bool)):
                        raise ValueError("nested slice element")
                items.append(item)
                if self.accept("op", ","):
                    continue
                self.expect("op", "}")
                break
            return items
        if kind == "id" and text == "map":
            self.expect("op", "[")
            kkind, kname = self.next()
            if kkind != "id" or kname != "string":
                raise ValueError("map key type")
            self.expect("op", "]")
            vkind, vname = self.next()
            if vkind != "id" or vname not in ("string", "bool", "int", "int64", "float64"):
                raise ValueError("map value type")
            self.expect("op", "{")
            out = {}
            while not self.accept("op", "}"):
                key = self.atom()
                if not isinstance(key, str):
                    raise ValueError("map key")
                self.expect("op", ":")
                value = self.add()
                if isinstance(value, (list, dict)):
                    raise ValueError("nested map value")
                out[key] = value
                if self.accept("op", ","):
                    continue
                self.expect("op", "}")
                break
            return out
        raise ValueError("bad atom")


def go_const_eval(expr, env):
    try:
        tokens = tokenize_go(expr)
    except Exception:
        return None
    if not tokens:
        return None
    parser = GoConstEval(tokens, env)
    try:
        value = parser.add()
        if parser.i != len(tokens):
            return None
        if isinstance(value, list) and not value:
            return None
        if isinstance(value, dict) and not value:
            return None
        return value
    except Exception:
        return None


def go_source_constants(text, base=None):
    env = dict(base or {})
    decls = go_decl_candidates(text)
    for _pass in range(4):
        changed = False
        for name, expr in decls:
            if name in env:
                continue
            value = go_const_eval(expr, env)
            if value is not None:
                env[name] = value
                changed = True
        if not changed:
            break
    return env


GO_LOOKUP_CACHE = {}


def go_module_lookups(project, info):
    try:
        stamp = os.path.getmtime(project / STATE_DIR / STATE_FILE)
    except OSError:
        stamp = None
    key = (str(project), info.get("module"), stamp)
    if key in GO_LOOKUP_CACHE:
        return GO_LOOKUP_CACHE[key]
    functions = {}
    constants = {}
    directory = (project / info["file"]).parent
    texts = {}
    for path in sorted(directory.glob("*.go")):
        if path.name.endswith("_test.go"):
            continue
        try:
            texts[path.name] = path.read_text(errors="replace")
        except OSError:
            continue
    names_by_file = {
        name: {re.sub(r"[^a-z0-9]", "", m.group(1).lower()): m.group(1)
               for m in re.finditer(r"(?m)^\s*func\s+([A-Za-z_]\w*)\s*\(", text)}
        for name, text in texts.items()
    }
    try:
        state_units = load_state(project).get("units", {})
    except BaseException:
        state_units = {}
    for unit in state_units.values():
        if unit.get("module") != info.get("module"):
            continue
        file_name = Path(str(unit.get("file", ""))).name
        normalized = re.sub(r"[^a-z0-9]", "", str(unit.get("func", "")).lower())
        go_name = names_by_file.get(file_name, {}).get(normalized)
        if go_name:
            functions[go_name] = (unit.get("blood_fn"), unit.get("return_type"))
    decls = []
    for text in texts.values():
        decls.extend(go_decl_candidates(text))
    known = {}
    for _pass in range(4):
        changed = False
        for name, expr in decls:
            if name in known:
                continue
            value = go_const_eval(expr, known)
            if value is not None:
                known[name] = value
                changed = True
        if not changed:
            break
    for name, value in known.items():
        constants.setdefault(name, value)
    GO_LOOKUP_CACHE[key] = (functions, constants)
    return functions, constants


def draft_unit(project, info):
    backend = info.get("backend", "python")
    for btype in info.get("arg_types") or []:
        simple = isinstance(btype, str) and (btype in ("i64", "f64", "str", "bool") or (btype.startswith("list<") and btype.endswith(">") and btype[5:-1] in ("i64", "f64", "str", "bool")) or (btype.startswith("map<str, ") and btype.endswith(">") and btype[9:-1] in ("i64", "f64", "str", "bool")) or (tuple_parts(btype) is not None and all(part in ("i64", "f64", "str", "bool") for part in tuple_parts(btype))))
        if not simple:
            return None, "unsupported parameter type"
    if info.get("errors") and backend != "python":
        return None, "functions with recorded exceptions need manual fails"
    return_type = info.get("return_type")
    list_return = isinstance(return_type, str) and return_type.startswith("list<") and return_type.endswith(">") and return_type[5:-1] in ("i64", "f64", "str", "bool")
    map_return = isinstance(return_type, str) and return_type.startswith("map<str, ") and return_type.endswith(">") and return_type[9:-1] in ("i64", "f64", "bool", "str")
    tuple_return = isinstance(return_type, str) and tuple_parts(return_type) is not None and len(tuple_parts(return_type)) >= 2 and all(part in ("i64", "f64", "str", "bool") for part in tuple_parts(return_type))
    if not (return_type in ("i64", "f64", "str", "bool") or list_return or map_return or tuple_return):
        return None, "unsupported return type"
    if backend == "python":
        drop_first = 1 if info.get("class") and info.get("kind") in ("class", "instance") else 0
        node = find_py_function(project, info)
        if node is None:
            return None, "source function not found"
        if node.args.vararg or node.args.kwarg:
            return None, "unsupported parameter shape"
        if len(node.args.args) + len(node.args.kwonlyargs) - drop_first != len(info["params"]):
            return None, "parameter count mismatch"
        if info.get("errors"):
            raised = set()
            for sub in ast.walk(node):
                if isinstance(sub, ast.Raise) and sub.exc is not None:
                    target = sub.exc.func if isinstance(sub.exc, ast.Call) else sub.exc
                    if isinstance(target, ast.Name):
                        raised.add(target.id)
            if any(error.get("error") not in raised for error in info["errors"]):
                return None, "functions with recorded exceptions need manual fails"
        type_map = {name: btype for name, btype in zip(info["params"], info["arg_types"])}
        type_map["__fn_name__"] = info["blood_fn"]
        functions = {}
        constants = {}
        extra_defs = []
        try:
            state_units = load_state(project).get("units", {})
        except BaseException:
            state_units = {}
        for unit_info in state_units.values():
            if unit_info.get("module") == info.get("module") and unit_info.get("func"):
                functions[unit_info["func"]] = (unit_info.get("blood_fn"), unit_info.get("return_type"))
        source_path = project / info["file"]
        module_funcs = {}
        try:
            module_tree = ast.parse(source_path.read_bytes())
        except (OSError, SyntaxError):
            module_tree = None
        if module_tree is not None:
            for item in module_tree.body:
                if isinstance(item, ast.FunctionDef):
                    module_funcs[item.name] = item
                elif isinstance(item, ast.Assign) and len(item.targets) == 1 and isinstance(item.targets[0], ast.Name):
                    try:
                        literal = ast.literal_eval(item.value)
                    except Exception:
                        continue
                    literal = normalize_structured(literal)
                    if type_name(literal) in ("i64", "f64", "str", "bool"):
                        constants[item.targets[0].id] = literal

        def ann_type(annotation):
            if isinstance(annotation, ast.Name):
                return {"int": "i64", "str": "str", "float": "f64", "bool": "bool"}.get(annotation.id)
            if isinstance(annotation, ast.Subscript) and isinstance(annotation.value, ast.Name):
                inner_node = annotation.slice
                if isinstance(inner_node, ast.Tuple) and annotation.value.id in ("dict", "Dict"):
                    parts = inner_node.elts
                    if len(parts) == 2:
                        key_t, val_t = ann_type(parts[0]), ann_type(parts[1])
                        if key_t in ("str", "i64", "bool") and val_t in ("i64", "f64", "str", "bool"):
                            return f"map<{key_t}, {val_t}>"
                    return None
                inner = ann_type(inner_node)
                if annotation.value.id in ("list", "List") and inner in ("i64", "f64", "str", "bool"):
                    return f"list<{inner}>"
                if annotation.value.id in ("set", "Set", "frozenset") and inner in ("i64", "f64", "str", "bool"):
                    return f"list<{inner}>"
            return None

        def translate_dep(name, depth=0):
            if name in functions or name in constants:
                return
            if name in state_units:
                return
            helper = module_funcs.get(name)
            if helper is None or depth > 2 or helper.args.vararg or helper.args.kwarg or helper.args.kwonlyargs:
                return
            if not helper.args.args or helper.args.defaults:
                return
            helper_params = [arg.arg for arg in helper.args.args]
            helper_types = [ann_type(arg.annotation) for arg in helper.args.args]
            helper_ret = ann_type(helper.returns) if helper.returns is not None else None
            if helper_ret is None or any(item is None for item in helper_types):
                return
            for sub in ast.walk(helper):
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name):
                    translate_dep(sub.func.id, depth + 1)
            function_map = {"__fn_name__": "dep_" + sanitize_ident(name), **dict(zip(helper_params, helper_types))}
            try:
                helper_code = PyTranslator(function_map, helper_ret, functions=functions, constants=constants).translate(helper)
            except UnsupportedDraft:
                return
            extra_defs.append(helper_code)
            functions[name] = ("dep_" + sanitize_ident(name), helper_ret)

        for call in ast.walk(node):
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name):
                translate_dep(call.func.id)
        translator = PyTranslator(type_map, info["return_type"], drop_first=drop_first, fails=bool(info.get("errors")), defaults=info.get("param_defaults"), functions=functions, constants=constants)
        try:
            code = translator.translate(node)
        except UnsupportedDraft as error:
            return None, error.reason
        if extra_defs:
            code = "\n\n".join(extra_defs + [code])
        return code, None
    if backend in CURATED_BACKENDS:
        if not CURATED_BACKENDS[backend].get("draft"):
            return None, f"{backend} draft parser not available"
        source_path = project / info["file"]
        try:
            source_text = source_path.read_text()
        except OSError:
            return None, "source function not found"
        matches = [fn for fn in curated_functions(source_text, backend) if fn["name"] == info["func"]]
        if not matches:
            return None, "source function not found"
        fn = matches[0]
        body = re.sub(r"\$([A-Za-z_]\w*)", r"\1", fn["body"]) if backend == "php" else fn["body"]
        param_map = {name: name for name in fn["params"]}
        try:
            stmts = JsParser(c_like_body_to_js(body, byte_length=False), param_map).program()
            template = ast.parse(f"def f({', '.join(fn['params'])}):\n    pass\n").body[0]
            template.body = stmts
            type_map = {name: btype for name, btype in zip(info["params"], info["arg_types"])}
            type_map["__fn_name__"] = info["blood_fn"]
            code = PyTranslator(type_map, info["return_type"]).translate(template)
        except UnsupportedDraft as error:
            return None, error.reason
        return code, None
    if backend == "js":
        try:
            source_params, body = find_js_function(project, info)
        except UnsupportedDraft as error:
            return None, error.reason
        if len(source_params) != len(info["params"]):
            return None, "parameter count mismatch"
        param_map = dict(zip(source_params, info["params"]))
        try:
            parser = JsParser(body, param_map)
            stmts = parser.program()
            template = ast.parse(f"def f({', '.join(info['params'])}):\n    pass\n").body[0]
            template.body = stmts
            type_map = {name: btype for name, btype in zip(info["params"], info["arg_types"])}
            type_map["__fn_name__"] = info["blood_fn"]
            code = PyTranslator(type_map, info["return_type"]).translate(template)
        except UnsupportedDraft as error:
            return None, error.reason
        return code, None
    if backend in ("adapter", "go") and str(info.get("file", "")).endswith(".go"):
        try:
            source_params, body = find_go_function(project, info)
        except UnsupportedDraft as error:
            return None, error.reason
        if len(source_params) != len(info["params"]):
            return None, "parameter count mismatch"
        param_map = dict(zip(source_params, info["params"]))
        try:
            parser = GoParser(body, param_map)
            stmts = parser.program()
            template = ast.parse(f"def f({', '.join(info['params'])}):\n    pass\n").body[0]
            template.body = stmts
            type_map = {name: btype for name, btype in zip(info["params"], info["arg_types"])}
            type_map["__fn_name__"] = info["blood_fn"]
            functions, constants = go_module_lookups(project, info)
            code = PyTranslator(type_map, info["return_type"], functions=functions, constants=constants).translate(template)
        except UnsupportedDraft as error:
            return None, error.reason
        return code, None
    if backend in ("adapter", "c", "cpp", "java") and str(info.get("file", "")).endswith((".c", ".cpp", ".cc", ".cxx", ".java")):
        try:
            source_params, body = find_c_function(project, info)
        except UnsupportedDraft as error:
            return None, error.reason
        if len(source_params) != len(info["params"]):
            return None, "parameter count mismatch"
        param_map = dict(zip(source_params, info["params"]))
        try:
            stmts = JsParser(c_like_body_to_js(body, byte_length=backend in ("c", "cpp")), param_map).program()
            template = ast.parse(f"def f({', '.join(info['params'])}):\n    pass\n").body[0]
            template.body = stmts
            type_map = {name: btype for name, btype in zip(info["params"], info["arg_types"])}
            type_map["__fn_name__"] = info["blood_fn"]
            code = PyTranslator(type_map, info["return_type"]).translate(template)
        except UnsupportedDraft as error:
            return None, error.reason
        return code, None
    if backend in ("adapter", "rust") and str(info.get("file", "")).endswith(".rs"):
        source_params, body = find_rust_function(project, info)
        if len(source_params) != len(info["params"]):
            return None, "parameter count mismatch"
        param_map = dict(zip(source_params, info["params"]))
        try:
            stmts = RustParser(body, param_map).program()
            template = ast.parse(f"def f({', '.join(info['params'])}):\n    pass\n").body[0]
            template.body = stmts
            type_map = {name: btype for name, btype in zip(info["params"], info["arg_types"])}
            type_map["__fn_name__"] = info["blood_fn"]
            code = PyTranslator(type_map, info["return_type"]).translate(template)
        except UnsupportedDraft as error:
            return None, error.reason
        return code, None
    if backend == "ruby" and str(info.get("file", "")).endswith(".rb"):
        source_params, body_lines = find_ruby_function(project, info)
        if len(source_params) != len(info["params"]):
            return None, "parameter count mismatch"
        param_map = dict(zip(source_params, info["params"]))
        try:
            js_body = ruby_body_to_js(body_lines, source_params)
            stmts = JsParser(js_body, param_map).program()
            template = ast.parse(f"def f({', '.join(info['params'])}):\n    pass\n").body[0]
            template.body = stmts
            type_map = {name: btype for name, btype in zip(info["params"], info["arg_types"])}
            type_map["__fn_name__"] = info["blood_fn"]
            code = PyTranslator(type_map, info["return_type"]).translate(template)
        except UnsupportedDraft as error:
            return None, error.reason
        return code, None
    if backend == "lua" and str(info.get("file", "")).endswith(".lua"):
        source_params, body_lines = find_lua_function(project, info)
        if len(source_params) != len(info["params"]):
            return None, "parameter count mismatch"
        param_map = dict(zip(source_params, info["params"]))
        try:
            js_body = lua_body_to_js(body_lines, source_params)
            stmts = JsParser(js_body, param_map).program()
            template = ast.parse(f"def f({', '.join(info['params'])}):\n    pass\n").body[0]
            template.body = stmts
            type_map = {name: btype for name, btype in zip(info["params"], info["arg_types"])}
            type_map["__fn_name__"] = info["blood_fn"]
            code = PyTranslator(type_map, info["return_type"]).translate(template)
        except UnsupportedDraft as error:
            return None, error.reason
        return code, None
    if backend == "perl" and str(info.get("file", "")).endswith((".pl", ".pm")):
        source_params, body = find_perl_function(project, info)
        if len(source_params) != len(info["params"]):
            return None, "parameter count mismatch"
        param_map = dict(zip(source_params, info["params"]))
        try:
            js_body = perl_body_to_js(body, param_map)
            stmts = JsParser(js_body, param_map).program()
            template = ast.parse(f"def f({', '.join(info['params'])}):\n    pass\n").body[0]
            template.body = stmts
            type_map = {name: btype for name, btype in zip(info["params"], info["arg_types"])}
            type_map["__fn_name__"] = info["blood_fn"]
            code = PyTranslator(type_map, info["return_type"]).translate(template)
        except UnsupportedDraft as error:
            return None, error.reason
        return code, None
    return None, "draft supports Python, JavaScript, TypeScript, Go, C, C++, Rust, Ruby, Java, Lua and Perl functions"


SNIPPET_FILES = {
    "python": "app.py",
    "javascript": "app.js",
    "typescript": "app.ts",
    "go": "app.go",
    "c": "app.c",
    "cpp": "app.cpp",
    "rust": "app.rs",
    "ruby": "app.rb",
    "java": "App.java",
    "bash": "app.sh",
    "lua": "app.lua",
    "perl": "app.pl",
    "awk": "app.awk",
}
SNIPPET_ALIASES = {
    "py": "python",
    "python3": "python",
    "js": "javascript",
    "node": "javascript",
    "nodejs": "javascript",
    "ts": "typescript",
    "rb": "ruby",
    "pl": "perl",
    "rs": "rust",
    "sh": "bash",
    "c++": "cpp",
    "cxx": "cpp",
    "golang": "go",
    "gawk": "awk",
    "mawk": "awk",
}
SNIPPET_LANGUAGES = sorted(set(SNIPPET_FILES) | set(SNIPPET_ALIASES))


def snippet_payload(language, source, timeout=60, gate=False, only=None):
    alias = {"c#": "csharp", "cs": "csharp", "pwsh": "powershell", "ps1": "powershell"}.get(language.lower(), language.lower())
    language = SNIPPET_ALIASES.get(alias, alias)
    if language in CURATED_BACKENDS:
        if not source.strip():
            raise SystemExit("snippet failed: stdin is empty")
        found = curated_functions(source, language)
        if not found:
            raise SystemExit(f"snippet failed: no {language} function found")
        fn_name = found[0]["name"]
        if not CURATED_BACKENDS[language].get("draft"):
            return {"language": language, "blood": f"// {language} draft parser not available for {fn_name}\n", "drafted": [f"{language}:{fn_name}"], "skipped": {}}
        try:
            code = curated_draft_source(language, source)
        except UnsupportedDraft as error:
            raise SystemExit(f"snippet failed: {error.reason}")
        return {"language": language, "blood": code, "drafted": [f"{language}:{fn_name}"], "skipped": {}}
    if language not in SNIPPET_FILES:
        raise SystemExit(f"snippet failed: unsupported language {language}")
    if not source.strip():
        raise SystemExit("snippet failed: stdin is empty")
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        write_text(project / SNIPPET_FILES[language], source)
        recorded = io.StringIO()
        try:
            with contextlib.redirect_stdout(recorded):
                cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=timeout, only=only))
        except SystemExit:
            detail = recorded.getvalue().strip()
            raise SystemExit(f"snippet failed: {detail or 'could not record snippet'}")
        state = load_state(project)
        if only and only not in state["units"]:
            raise SystemExit(f"snippet failed: unknown unit {only}")
        draft_out = io.StringIO()
        with contextlib.redirect_stdout(draft_out):
            cmd_draft(argparse.Namespace(project=str(project), json=True, dry_run=False, only=only, limit=None))
        try:
            drafted_payload = json.loads(draft_out.getvalue())
        except json.JSONDecodeError:
            raise SystemExit(f"snippet failed: draft output was not JSON: {draft_out.getvalue().strip()}")
        port_path = project / "blood/port.blood"
        port_text = port_path.read_text() if port_path.exists() else ""
        payload = {
            "language": language,
            "drafted": drafted_payload.get("drafted", []),
            "skipped": drafted_payload.get("skipped", {}),
            "blood": port_text,
            "tool_version": __version__,
        }
        if gate:
            gate_out = io.StringIO()
            with contextlib.redirect_stdout(gate_out):
                gate_rc = run_gate(project, load_state(project), timeout=timeout, held_out=4, seed=0)
            payload["gate"] = {"passed": gate_rc == 0, "output": gate_out.getvalue().strip()}
    return payload


def cmd_snippet(args):
    file_arg = getattr(args, "file", None)
    if file_arg and file_arg != "-":
        try:
            source = Path(file_arg).read_text()
        except OSError as exc:
            print(f"snippet failed: {exc}")
            return 1
    else:
        source = sys.stdin.read()
    payload = snippet_payload(args.language, source, timeout=getattr(args, "timeout", 60), gate=getattr(args, "gate", False), only=getattr(args, "only", None))
    out = getattr(args, "out", None)
    if out:
        out_path = Path(out).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(payload["blood"])
        payload["out"] = str(out_path)
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"drafted {len(payload['drafted'])} units: {', '.join(payload['drafted']) if payload['drafted'] else 'none'}")
        print(payload["blood"])
        for key, reason in payload["skipped"].items():
            print(f"skipped {key}: {reason}")
        if "out" in payload:
            print(f"wrote: {payload['out']}")
        if "gate" in payload:
            print(payload["gate"]["output"])
    if payload.get("gate") and not payload["gate"]["passed"]:
        return 1
    return 0


def cmd_draft(args):
    if getattr(args, "project", None) == "-":
        if not getattr(args, "language", None):
            raise SystemExit("draft failed: --language is required when project is -")
        return cmd_snippet(argparse.Namespace(language=args.language, json=getattr(args, "json", False), gate=getattr(args, "gate", False), timeout=getattr(args, "timeout", 60), only=getattr(args, "only", None), out=getattr(args, "out", None)))
    project = Path(args.project).resolve()
    state = load_state(project)
    if state.get("schema") != SCHEMA:
        print("draft failed: state schema is old; run transfuse --refresh")
        return 1
    port_path = project / "blood/port.blood"
    if not port_path.exists():
        print("draft failed: blood/port.blood missing")
        return 1
    port_text = port_path.read_text()
    selected = getattr(args, "only", None)
    if selected and selected not in state["units"]:
        print(f"draft failed: unknown unit {selected}")
        return 1
    language = getattr(args, "language", None)
    drafted = []
    skipped = []
    limit = getattr(args, "limit", None)
    considered = 0
    for key in sorted(state["units"]):
        if selected and key != selected:
            continue
        info = state["units"][key]
        if language and info.get("backend", "python") != language:
            continue
        block = extract_function(port_text, info["blood_fn"])
        if block is None:
            skipped.append((key, "function missing from port"))
            continue
        if normalize_block(block) != normalize_block(info["stub"]):
            skipped.append((key, "already implemented"))
            continue
        if limit is not None:
            if considered >= max(0, limit):
                break
            considered += 1
        code, reason = draft_unit(project, info)
        if code is None:
            skipped.append((key, reason))
            continue
        port_text = port_text.replace(block, code, 1)
        drafted.append(key)
    dry_run = bool(getattr(args, "dry_run", False))
    if not dry_run:
        port_path.write_text(port_text)
    if args.json:
        print(json.dumps({"drafted": drafted, "skipped": dict(skipped), "dry_run": dry_run, "tool_version": __version__}, indent=2, sort_keys=True))
    else:
        print(f"drafted {len(drafted)} units: {', '.join(drafted) if drafted else 'none'}{' (dry run)' if dry_run else ''}")
        for key, reason in skipped:
            print(f"skipped {key}: {reason}")
        if drafted and not dry_run:
            print(f"next: review blood/port.blood, then run blood-anything gate {project}")
    return 0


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
    baseline_tests = tests_text(state)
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


def bench_line(report):
    startup = report.get("original_startup_ms")
    detail = "process startup included" if startup is None else f"startup alone {startup} ms"
    return f"bench {report['unit']}: original {report['original_ms']} ms ({detail}), blood {report['blood_ms']} ms, speedup {report['speedup']}x including startup, build {report['build_ms']} ms"


def _run_with_peak_rss(command, cwd=None, input_text=None, timeout=120):
    import time
    proc = subprocess.Popen(command, cwd=cwd, stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True)
    if input_text is not None:
        proc.stdin.write(input_text)
        proc.stdin.close()
    start = time.perf_counter()
    peak_kb = 0
    try:
        while proc.poll() is None:
            try:
                status = Path(f"/proc/{proc.pid}/status").read_text()
                for line in status.splitlines():
                    if line.startswith("VmHWM:") or line.startswith("VmRSS:"):
                        value = int(line.split()[1])
                        if value > peak_kb:
                            peak_kb = value
            except (OSError, ValueError, IndexError):
                pass
            if time.perf_counter() - start > timeout:
                proc.kill()
                proc.wait()
                return None, None, "timeout"
            time.sleep(0.004)
        elapsed_ms = (time.perf_counter() - start) * 1000
        return elapsed_ms, peak_kb, proc.returncode
    finally:
        if proc.poll() is None:
            proc.kill()


def cmd_bench(args):
    import statistics
    import time
    project = Path(args.project).resolve()
    state = load_state(project)
    if state.get("schema") != SCHEMA:
        print("bench failed: state schema is old; run transfuse --refresh")
        return 1
    port_path = project / "blood/port.blood"
    if not port_path.exists():
        print("bench failed: blood/port.blood missing")
        return 1
    port_text = port_path.read_text()
    if getattr(args, "all", False) and not getattr(args, "single_unit", False):
        import contextlib
        import io
        keys = []
        for candidate in sorted(state["units"]):
            info = state["units"][candidate]
            block = extract_function(port_text, info["blood_fn"])
            if info.get("errors") or not info.get("records"):
                continue
            if block is None or normalize_block(block) == normalize_block(info["stub"]):
                continue
            keys.append(candidate)
        if not keys:
            print("bench failed: no benchable ported units found")
            return 1
        reports = []
        failed = False
        for candidate in keys:
            single = argparse.Namespace(project=args.project, unit=candidate, runs=args.runs, timeout=args.timeout, json=True, all=False, single_unit=True)
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                code = cmd_bench(single)
            output = buffer.getvalue().strip()
            if code == 0:
                reports.append(json.loads(output))
            else:
                failed = True
                reports.append({"unit": candidate, "error": output})
        if args.json:
            print(json.dumps(reports, indent=2, sort_keys=True))
        else:
            for report in reports:
                if "error" in report:
                    print(f"bench {report['unit']}: failed: {report['error']}")
                else:
                    print(bench_line(report))
        return 1 if failed else 0
    key = args.unit
    if not key:
        for candidate in sorted(state["units"]):
            if state["units"][candidate].get("records") and not state["units"][candidate].get("errors"):
                key = candidate
                break
    if not key or key not in state["units"]:
        print("bench failed: no benchable unit found; pass --unit module:func")
        return 1
    info = state["units"][key]
    if info.get("errors"):
        print("bench failed: unit has recorded exceptions; choose a success-only unit")
        return 1
    if not info.get("records"):
        print("bench failed: unit has no recorded cases")
        return 1
    block = extract_function(port_text, info["blood_fn"])
    if block is None or normalize_block(block) == normalize_block(info["stub"]):
        print("bench failed: unit is still a stub or missing")
        return 1
    case = info["records"][0]
    runs = max(1, args.runs)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pkg = root / "blood_bench"
        pkg.mkdir()
        (pkg / "package.blood").write_text('Package {\n    name: "blood_bench"\n    version: "0.1.0"\n    entry: "blood_bench.main"\n}\n')
        (pkg / "port.blood").write_text(port_text)
        setup_lines, args_text = map_setup(case["args"], info.get("arg_types") or [], "arg")
        main_lines = [
            "namespace blood_bench",
            "",
            "pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {",
            *setup_lines,
            f'    let value = blood_port.{info["blood_fn"]}({args_text})',
            '    std.sys.Stdio.write_out("done\\n")?',
            "}",
            "",
        ]
        (pkg / "main.blood").write_text("\n".join(main_lines))
        build_start = time.perf_counter()
        try:
            built = subprocess.run([blood_bin(), "build"], cwd=pkg, capture_output=True, text=True, timeout=args.timeout)
        except subprocess.TimeoutExpired:
            print("bench failed: blood build timed out")
            return 1
        build_ms = (time.perf_counter() - build_start) * 1000
        if built.returncode != 0:
            print((built.stdout + built.stderr).strip()[-1500:])
            print("bench failed: blood build did not compile")
            return 1
        binary = pkg / "blood_bench"
        if not binary.exists():
            print("bench failed: compiled binary not found")
            return 1
        startup_binary = None
        startup_pkg = root / "blood_bench_startup"
        startup_pkg.mkdir()
        (startup_pkg / "package.blood").write_text('Package {\n    name: "blood_bench_startup"\n    version: "0.1.0"\n    entry: "blood_bench_startup.main"\n}\n')
        (startup_pkg / "main.blood").write_text('namespace blood_bench_startup\n\npub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {\n    std.sys.Stdio.write_out("done\\n")?\n}\n')
        try:
            started = subprocess.run([blood_bin(), "build"], cwd=startup_pkg, capture_output=True, text=True, timeout=args.timeout)
            if started.returncode == 0 and (startup_pkg / "blood_bench_startup").exists():
                startup_binary = startup_pkg / "blood_bench_startup"
        except subprocess.TimeoutExpired:
            startup_binary = None
        blood_times = []
        for _ in range(runs):
            start = time.perf_counter()
            subprocess.run([str(binary)], cwd=pkg, capture_output=True, text=True, timeout=args.timeout)
            blood_times.append((time.perf_counter() - start) * 1000)
        original_times = []
        startup_times = []
        startup_cmd = None
        backend = info.get("backend", "python")
        if backend == "python":
            runner = root / "orig.py"
            load_source = (
                "import importlib.util, json, sys\n"
                f"spec = importlib.util.spec_from_file_location('benchmod', {str((project / info['file']).resolve())!r})\n"
                "mod = importlib.util.module_from_spec(spec)\n"
                "spec.loader.exec_module(mod)\n"
                + (
                    f"cls = getattr(mod, {info['class']!r})\n"
                    f"method = getattr(cls, {info['method']!r})\n"
                    + ("fn = lambda *a: getattr(cls(), %r)(*a)\n" % info['method'] if info.get('kind') == 'instance' else "fn = method\n")
                    if info.get("class") else f"fn = getattr(mod, {info['func']!r})\n"
                )
                + f"args = json.loads({json.dumps(case['args'])})\n"
            )
            runner.write_text(load_source + "fn(*args)\n")
            startup = root / "startup.py"
            startup.write_text(load_source)
            original_cmd = [sys.executable, str(runner)]
            startup_cmd = [sys.executable, str(startup)]
            original_cwd = project
        elif backend == "js":
            runner = root / "orig.mjs"
            func = info["func"]
            load_source = (
                f"import {{ pathToFileURL }} from 'node:url';\n"
                f"const mod = await import(pathToFileURL({json.dumps(str((project / info['file']).resolve()))}).href);\n"
            )
            runner.write_text(load_source + f"mod[{json.dumps(func)}](...{json.dumps(case['args'])});\n")
            startup = root / "startup.mjs"
            startup.write_text(load_source)
            original_cmd = [shutil.which("node") or "node", str(runner)]
            startup_cmd = [original_cmd[0], str(startup)]
            original_cwd = project
        else:
            command = state_adapter_command(project, state)
            if not command:
                print("bench failed: adapter command missing")
                return 1
            original_cmd = command + ["call"]
            original_cwd = project
        for _ in range(runs):
            start = time.perf_counter()
            if backend == "adapter":
                line = json.dumps({"id": 0, "key": key, "args": case["args"]}) + "\n"
                subprocess.run(original_cmd, cwd=original_cwd, input=line, capture_output=True, text=True, timeout=args.timeout)
            else:
                subprocess.run(original_cmd, cwd=original_cwd, capture_output=True, text=True, timeout=args.timeout)
            original_times.append((time.perf_counter() - start) * 1000)
            if startup_cmd:
                start = time.perf_counter()
                subprocess.run(startup_cmd, cwd=original_cwd, capture_output=True, text=True, timeout=args.timeout)
                startup_times.append((time.perf_counter() - start) * 1000)
        original_ms = statistics.median(original_times)
        blood_ms = statistics.median(blood_times)
        blood_startup_ms = None
        if startup_binary is not None:
            startup_measure = []
            for _ in range(max(1, min(3, runs))):
                elapsed, _peak, _code = _run_with_peak_rss([str(startup_binary)], cwd=startup_pkg, timeout=args.timeout)
                if elapsed is not None:
                    startup_measure.append(elapsed)
            if startup_measure:
                blood_startup_ms = statistics.median(startup_measure)
        original_peak_kb = None
        blood_peak_kb = None
        if backend == "adapter":
            line = json.dumps({"id": 0, "key": key, "args": case["args"]}) + "\n"
            _elapsed, original_peak_kb, _code = _run_with_peak_rss(original_cmd, cwd=original_cwd, input_text=line, timeout=args.timeout)
        else:
            _elapsed, original_peak_kb, _code = _run_with_peak_rss(original_cmd, cwd=original_cwd, timeout=args.timeout)
        _elapsed, blood_peak_kb, _code = _run_with_peak_rss([str(binary)], cwd=pkg, timeout=args.timeout)
        original_startup_ms = statistics.median(startup_times) if startup_times else None
        report = {
            "unit": key,
            "backend": backend,
            "runs": runs,
            "original_ms": round(original_ms, 3),
            "original_startup_ms": round(original_startup_ms, 3) if original_startup_ms is not None else None,
            "original_call_ms": round(max(0.0, original_ms - original_startup_ms), 3) if original_startup_ms is not None else None,
            "blood_ms": round(blood_ms, 3),
            "blood_startup_ms": round(blood_startup_ms, 3) if blood_startup_ms is not None else None,
            "blood_call_ms": round(max(0.0, blood_ms - blood_startup_ms), 3) if blood_startup_ms is not None else None,
            "original_peak_rss_kb": original_peak_kb,
            "blood_peak_rss_kb": blood_peak_kb,
            "build_ms": round(build_ms, 1),
            "speedup": round(original_ms / blood_ms, 2) if blood_ms else None,
            "workload": {"unit": key, "args": case["args"], "runs": runs},
            "note": "includes process startup; compare call_ms separately for small functions; memory is VmHWM from /proc",
            "tool_version": __version__,
        }
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"{bench_line(report)} ({runs} runs)")
    return 0


def audit_payload(project):
    analyze = analyze_payload(project)
    findings = []
    for row in analyze["units"]:
        status = row["status"]
        if status == "stale":
            findings.append({"code": "stale_source", "severity": "error", "unit": row["key"], "detail": "recorded source changed"})
        elif status in ("stub", "missing"):
            findings.append({"code": "unported", "severity": "error", "unit": row["key"], "detail": status})
        elif status == "unrecorded":
            findings.append({"code": "unrecorded", "severity": "warning", "unit": row["key"], "detail": "no recording yet"})
        elif status == "skipped":
            findings.append({"code": "skipped", "severity": "info", "unit": row["key"], "detail": row.get("reason") or "skipped"})
    try:
        history = history_payload(project, 1)["history"]
    except SystemExit:
        history = []
    if not history:
        findings.append({"code": "no_gate", "severity": "warning", "unit": None, "detail": "no passing gate recorded"})
    errors = sum(1 for item in findings if item["severity"] == "error")
    warnings = sum(1 for item in findings if item["severity"] == "warning")
    return {
        "project": str(project),
        "tool_version": __version__,
        "summary": {"findings": len(findings), "errors": errors, "warnings": warnings},
        "findings": findings,
    }


def cmd_audit(args):
    project = Path(args.project).resolve()
    payload = audit_payload(project)
    if getattr(args, "summary_only", False):
        code = 1 if payload["summary"]["errors"] or (getattr(args, "strict", False) and payload["summary"]["warnings"]) else 0
        if getattr(args, "json", False):
            print(json.dumps({key: payload[key] for key in ("project", "tool_version", "summary")}, indent=2, sort_keys=True))
        else:
            summary = payload["summary"]
            print(f"audit: {summary['errors']} errors, {summary['warnings']} warnings, {summary['findings']} findings")
        return code
    out = getattr(args, "out", None)
    if out:
        out_path = Path(out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        if not getattr(args, "json", False):
            print(f"wrote audit: {out_path}")
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        summary = payload["summary"]
        print(f"audit: {summary['errors']} errors, {summary['warnings']} warnings, {summary['findings']} findings")
        for item in payload["findings"]:
            unit = item["unit"] or "-"
            print(f"{item['severity']:7} {item['code']:14} {unit:24} {item['detail']}")
    if payload["summary"]["errors"] or (getattr(args, "strict", False) and payload["summary"]["warnings"]):
        return 1
    return 0


def obligations_payload(project):
    path = project / STATE_DIR / "contracts.json"
    rows = []
    if path.exists():
        try:
            data = json.loads(path.read_text())
        except json.JSONDecodeError as error:
            raise SystemExit(f"obligations failed: invalid JSON in {path}: {error}")
        if not isinstance(data, dict):
            raise SystemExit("obligations failed: contracts.json must map unit keys to contract objects")
        for key, spec in sorted(data.items()):
            if not isinstance(spec, dict):
                raise SystemExit(f"obligations failed: contract for {key} must be an object")
            requires = spec.get("requires") or []
            ensures = spec.get("ensures") or []
            if isinstance(requires, str):
                requires = [requires]
            if isinstance(ensures, str):
                ensures = [ensures]
            rows.append({"unit": key, "requires": requires, "ensures": ensures})
    return {"project": str(project), "tool_version": __version__, "obligations": rows}


def cmd_obligations(args):
    project = Path(args.project).resolve()
    payload = obligations_payload(project)
    text = getattr(args, "filter", None)
    if text:
        payload = dict(payload)
        payload["obligations"] = [row for row in payload["obligations"] if text in row["unit"]]
    check = getattr(args, "check", False)
    code = 0
    if check:
        state_path = project / STATE_DIR / STATE_FILE
        state = load_state(project) if state_path.exists() else {"units": {}}
        missing = [row["unit"] for row in payload["obligations"] if row["unit"] not in state.get("units", {})]
        empty = [row["unit"] for row in payload["obligations"] if not row["requires"] and not row["ensures"]]
        payload["check"] = {"ok": not missing and not empty, "missing_units": missing, "empty": empty}
        code = 0 if payload["check"]["ok"] else 1
    out = getattr(args, "out", None)
    if out:
        out_path = write_json_out(out, payload)
        if not getattr(args, "json", False):
            print(f"wrote obligations: {out_path}")
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return code
    if not payload["obligations"]:
        print("obligations: none recorded")
        return 0
    for row in payload["obligations"]:
        print(f"{row['unit']}: {len(row['requires'])} requires, {len(row['ensures'])} ensures")
        for clause in row["requires"]:
            print(f"  requires: {clause}")
        for clause in row["ensures"]:
            print(f"  ensures: {clause}")
    if check:
        result = payload["check"]
        print(f"check: {'ok' if result['ok'] else 'failed'}")
        if result["missing_units"]:
            print("missing units: " + ", ".join(result["missing_units"]))
        if result["empty"]:
            print("empty contracts: " + ", ".join(result["empty"]))
    return code


def log_payload(project, limit=20):
    history = history_payload(project, limit)
    entries = []
    for entry in history["history"]:
        entries.append({
            "event": "gate_passed",
            "seed": entry.get("seed"),
            "held_out": entry.get("held_out"),
            "tool_version": entry.get("tool_version"),
            "tests": entry.get("tests"),
        })
    return {"project": str(project), "tool_version": __version__, "entries": entries}


def cmd_log(args):
    project = Path(args.project).resolve()
    payload = log_payload(project, getattr(args, "limit", 20))
    event = getattr(args, "event", None)
    if event:
        payload = dict(payload)
        payload["entries"] = [entry for entry in payload["entries"] if entry.get("event") == event]
    out = getattr(args, "out", None)
    if out:
        out_path = Path(out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        if not getattr(args, "json", False):
            print(f"wrote log: {out_path}")
            return 0
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    if not payload["entries"]:
        print("log: no events recorded yet")
        return 0
    for entry in payload["entries"]:
        print(f"gate seed={entry['seed']} held_out={entry['held_out']} tool={entry['tool_version']} tests={entry['tests']}")
    return 0


def verifier_payload(project):
    state_path = project / STATE_DIR / STATE_FILE
    if not state_path.exists():
        raise SystemExit("verifier failed: missing .blood-anything/state.json; run transfuse first")
    state = load_state(project)
    findings = []
    if state.get("schema") != SCHEMA:
        findings.append({"severity": "error", "code": "schema", "unit": None, "detail": f"state schema {state.get('schema')} != {SCHEMA}"})
    seen = {}
    for key, info in sorted(state.get("units", {}).items()):
        fn = info.get("blood_fn")
        if not fn:
            findings.append({"severity": "error", "code": "blood_fn", "unit": key, "detail": "missing blood_fn"})
        elif fn in seen:
            findings.append({"severity": "error", "code": "duplicate_blood_fn", "unit": key, "detail": f"duplicates {seen[fn]}"})
        else:
            seen[fn] = key
        args = info.get("arg_types") or []
        params = info.get("params") or []
        if len(args) != len(params):
            findings.append({"severity": "error", "code": "arg_types", "unit": key, "detail": f"{len(args)} types for {len(params)} params"})
        if not info.get("records") and not info.get("errors"):
            findings.append({"severity": "warning", "code": "no_cases", "unit": key, "detail": "no recorded cases"})
    if state.get("units"):
        if not (project / "blood/port.blood").exists():
            findings.append({"severity": "error", "code": "port", "unit": None, "detail": "blood/port.blood missing"})
        if not (project / "blood/port_tests.blood").exists():
            findings.append({"severity": "warning", "code": "tests", "unit": None, "detail": "blood/port_tests.blood missing"})
    errors = sum(1 for item in findings if item["severity"] == "error")
    warnings = sum(1 for item in findings if item["severity"] == "warning")
    return {"project": str(project), "tool_version": __version__, "ok": errors == 0, "summary": {"errors": errors, "warnings": warnings}, "findings": findings}


def cmd_verifier(args):
    project = Path(args.project).resolve()
    payload = verifier_payload(project)
    out = getattr(args, "out", None)
    if out:
        out_path = write_json_out(out, payload)
        if not getattr(args, "json", False):
            print(f"wrote verifier: {out_path}")
        return 0 if payload["ok"] else 1
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        summary = payload["summary"]
        print(f"verifier: {'ok' if payload['ok'] else 'failed'} ({summary['errors']} errors, {summary['warnings']} warnings)")
        for item in payload["findings"]:
            unit = item["unit"] or "-"
            print(f"{item['severity']:7} {item['code']:16} {unit:28} {item['detail']}")
    return 0 if payload["ok"] else 1


def canary_payload(project, unit=None):
    state_path = project / STATE_DIR / STATE_FILE
    if not state_path.exists():
        raise SystemExit("canary failed: missing .blood-anything/state.json; run transfuse first")
    state = load_state(project)
    keys = sorted(state.get("units", {}))
    if unit is not None:
        if unit not in state.get("units", {}):
            raise SystemExit(f"canary failed: unknown unit {unit}")
        keys = [unit]
    rows = []
    errors = 0
    warnings = 0
    for key in keys:
        info = state["units"][key]
        records = info.get("records", [])
        errs = info.get("errors", [])
        distinct = len({json.dumps(record.get("result"), sort_keys=True) for record in records})
        if not records and not errs:
            status, severity, detail = "empty", "error", "no recorded cases"
            errors += 1
        elif errs and not records:
            status, severity, detail = "errors_only", "ok", f"{len(errs)} recorded errors"
        elif distinct < 2:
            status, severity, detail = "weak", "warning", f"{len(records)} cases share one result"
            warnings += 1
        else:
            status, severity, detail = "ok", "ok", f"{len(records)} cases with {distinct} distinct results"
        rows.append({"unit": key, "status": status, "severity": severity, "records": len(records), "errors": len(errs), "distinct_results": distinct, "detail": detail})
    return {"project": str(project), "tool_version": __version__, "ok": errors == 0, "summary": {"units": len(rows), "errors": errors, "warnings": warnings}, "units": rows}


def cmd_canary(args):
    project = Path(args.project).resolve()
    payload = canary_payload(project, getattr(args, "unit", None))
    out = getattr(args, "out", None)
    if out:
        out_path = write_json_out(out, payload)
        if not getattr(args, "json", False):
            print(f"wrote canary: {out_path}")
        warnings_fail = getattr(args, "strict", False) and payload["summary"]["warnings"]
        return 1 if payload["summary"]["errors"] or warnings_fail else 0
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        summary = payload["summary"]
        print(f"canary: {summary['units']} units, {summary['errors']} errors, {summary['warnings']} warnings")
        for row in payload["units"]:
            print(f"{row['status']:12} {row['unit']:28} {row['detail']}")
    warnings_fail = getattr(args, "strict", False) and payload["summary"]["warnings"]
    return 1 if payload["summary"]["errors"] or warnings_fail else 0


def bundle_payload(project, out):
    import tarfile
    state_path = project / STATE_DIR / STATE_FILE
    if not state_path.exists():
        raise SystemExit("bundle failed: missing .blood-anything/state.json; run transfuse first")
    state = load_state(project)
    relatives = [f"{STATE_DIR}/{STATE_FILE}", "blood/port.blood", "blood/port_tests.blood", f"{STATE_DIR}/rules.json", f"{STATE_DIR}/contracts.json"]
    for info in state.get("units", {}).values():
        if info.get("file"):
            relatives.append(info["file"])
    adapter = state.get("adapter")
    if adapter and adapter.get("path"):
        relatives.append(adapter["path"])
    files = []
    for rel in sorted(set(relatives)):
        path = project / rel
        if path.is_file():
            files.append(rel)
    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(out_path, "w:gz") as archive:
        for rel in files:
            archive.add(project / rel, arcname=rel)
    return {"project": str(project), "tool_version": __version__, "archive": str(out_path), "files": files, "size_bytes": out_path.stat().st_size}


def cmd_bundle(args):
    import tarfile
    listing = getattr(args, "list", None)
    if listing:
        path = Path(listing)
        try:
            with tarfile.open(path, "r:gz") as archive:
                files = sorted(archive.getnames())
        except (OSError, tarfile.TarError) as error:
            raise SystemExit(f"bundle failed: cannot read archive {path}: {error}")
        payload = {"tool_version": __version__, "archive": str(path), "files": files}
        if getattr(args, "json", False):
            print(json.dumps(payload, indent=2, sort_keys=True))
        else:
            for name in files:
                print(name)
        return 0
    if not getattr(args, "project", None):
        raise SystemExit("bundle failed: project path required")
    if not getattr(args, "out", None):
        raise SystemExit("bundle failed: --out PATH required")
    project = Path(args.project).resolve()
    payload = bundle_payload(project, args.out)
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"bundle: wrote {payload['archive']} ({len(payload['files'])} files, {payload['size_bytes']} bytes)")
    return 0


def write_json_out(path, payload):
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return out_path


def write_gate_artifacts(project, report, code, message, reason, junit, sarif):
    from xml.sax.saxutils import escape as xml_escape
    failures = (report.get("tests") or {}).get("failures") or []
    failure_count = len([line for line in failures if line.startswith(NAMESPACE + ".")]) or len(failures)
    if not code:
        failure_count = 0
    junit_path = Path(junit)
    if not junit_path.is_absolute():
        junit_path = Path(project) / junit_path
    junit_path.parent.mkdir(parents=True, exist_ok=True)
    cases = []
    if failures and code != 0:
        for index, failure in enumerate(failures, 1):
            name = failure.split()[0] if failure.split() else f"failure-{index}"
            cases.append(f'    <testcase classname="blood-anything" name="{xml_escape(name)}"><failure message="{xml_escape(failure[:500])}">{xml_escape(failure)}</failure></testcase>')
    else:
        label = "gate" if code == 0 else (reason or "gate_failed")
        if code != 0:
            detail = message or reason or "gate failed"
            cases.append(f'    <testcase classname="blood-anything" name="{xml_escape(label)}"><failure message="{xml_escape(detail[:500])}">{xml_escape(detail)}</failure></testcase>')
        else:
            cases.append(f'    <testcase classname="blood-anything" name="gate"/>')
    total = max(1, len(cases))
    junit_text = '<?xml version="1.0" encoding="UTF-8"?>\n' + f'<testsuite name="blood-anything" tests="{total}" failures="{failure_count or (0 if code == 0 else 1)}" errors="0">\n' + "\n".join(cases) + "\n</testsuite>\n"
    junit_path.write_text(junit_text)
    sarif_path = Path(sarif)
    if not sarif_path.is_absolute():
        sarif_path = Path(project) / sarif_path
    sarif_path.parent.mkdir(parents=True, exist_ok=True)
    rule_id = reason or ("passed" if code == 0 else "gate_failed")
    messages = [line for line in failures if line.strip()] if code != 0 else []
    if not messages and code != 0:
        messages = [message or reason or "gate failed"]
    results = []
    if code != 0:
        for text in messages or ["gate failed"]:
            results.append({"ruleId": f"blood-anything/{rule_id}", "level": "error", "message": {"text": text[:2000]}})
    payload = {
        "version": "2.1.0",
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "runs": [{
            "tool": {"driver": {"name": "blood-anything", "version": __version__, "rules": [{"id": f"blood-anything/{rule_id}", "name": rule_id}]}},
            "results": results,
            "properties": {"passed": code == 0, "reason": rule_id, "units": report.get("units"), "cases": report.get("cases")},
        }],
    }
    sarif_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")


def cmd_result(args):
    project = Path(args.project).resolve()
    state = load_state(project)
    rows = []
    wanted = getattr(args, "unit", None)
    for key in sorted(state.get("units", {})):
        if wanted and key != wanted:
            continue
        info = state["units"][key]
        for record in info.get("records", []):
            rows.append({"unit": key, "kind": "record", "args": record.get("args"), "result": record.get("result")})
        for error in info.get("errors", []):
            rows.append({"unit": key, "kind": "error", "args": error.get("args"), "error": error.get("error")})
    offset = max(0, getattr(args, "offset", 0) or 0)
    limit = getattr(args, "limit", 100) or 100
    page = rows[offset:offset + limit]
    payload = {"total": len(rows), "offset": offset, "limit": limit, "next_offset": offset + len(page) if offset + len(page) < len(rows) else None, "rows": page}
    out = getattr(args, "out", None)
    if out:
        write_text(Path(out), json.dumps(payload, indent=2, sort_keys=True) + "\n")
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        for row in page:
            value = row.get("result") if row["kind"] == "record" else row.get("error")
            print(f"{row['unit']} {row['kind']} args={json.dumps(row.get('args'))} value={json.dumps(value)}")
        print(f"result: {len(page)} of {len(rows)} (offset {offset})" + (f", next_offset={payload['next_offset']}" if payload["next_offset"] is not None else ""))
    return 0


def cmd_pr_card(args):
    project = Path(args.project).resolve()
    payload = report_payload(project)
    summary = payload.get("summary", {})
    gate = payload.get("last_gate")
    gate_state = "passed" if gate else "not run"
    if payload.get("confidence") == "unverified":
        gate_state = "not gated"
    coverage = payload.get("coverage", {})
    lines = [
        f"## Blood Anything review card — {Path(project).name}",
        "",
        f"- **Gate:** {gate_state}" + (f" — {gate.get('tests')}" if gate and gate.get("tests") else ""),
        f"- **Units:** {summary.get('total', 0)} total, {summary.get('ported', 0)} ported, {summary.get('stubs', 0)} stubs/missing, {summary.get('stale', 0)} stale",
        f"- **Coverage:** {coverage.get('percent', 0)}% ({coverage.get('recorded', 0)}/{coverage.get('discovered', 0)})",
        f"- **Confidence:** {payload.get('confidence', 'unknown')}",
        "",
        "| Status | Count |",
        "| --- | ---: |",
    ]
    for key in ("ported", "stubs", "stale", "unrecorded", "skipped"):
        lines.append(f"| {key} | {summary.get(key, 0)} |")
    lines += ["", "### Reproduce locally", "", "```sh", f"blood-anything gate {project}", "```", ""]
    text = "\n".join(lines)
    out = getattr(args, "out", None)
    if out:
        write_text(Path(out), text)
        if not getattr(args, "json", False):
            print(f"wrote review card: {Path(out).resolve()}")
    if getattr(args, "json", False):
        print(json.dumps({"markdown": text, "summary": summary, "last_gate": gate, "coverage": coverage, "confidence": payload.get("confidence")}, indent=2, sort_keys=True))
    elif not out:
        sys.stdout.write(text)
    return 0


def cmd_equiv(args):
    project = Path(args.project).resolve()
    state = load_state(project)
    write_tests(project, state)

    def resolve_port(spec):
        candidate = Path(spec)
        if not candidate.is_absolute():
            candidate = (Path.cwd() / candidate) if (Path.cwd() / candidate).is_file() else (project / candidate)
        if candidate.is_file():
            return candidate.read_text(), str(candidate)
        if ":" in spec:
            ref, rel = spec.split(":", 1)
            blob = subprocess.run(["git", "-C", str(project), "show", f"{ref}:{rel}"], capture_output=True, text=True)
            if blob.returncode == 0:
                return blob.stdout, spec
        raise ValueError(f"port source not found: {spec}")

    try:
        left_text, left_label = resolve_port(args.left)
        right_text, right_label = resolve_port(args.right)
    except ValueError as error:
        print(f"equiv failed: {error}")
        return 1
    results = {}
    for side, text in (("left", left_text), ("right", right_text)):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "blood"
            shutil.copytree(project / "blood", work)
            (work / "port.blood").write_text(text)
            try:
                completed = subprocess.run([blood_bin(), "test"], cwd=work, capture_output=True, text=True, timeout=args.timeout)
                output = (completed.stdout + completed.stderr).strip()
                results[side] = {"exit_code": completed.returncode, "passed": completed.returncode == 0, "summary": output.splitlines()[-1] if output else "", "failures": extract_failures(output)}
            except subprocess.TimeoutExpired:
                results[side] = {"exit_code": None, "passed": False, "summary": "timed out", "failures": []}
    equivalent = results["left"]["passed"] and results["right"]["passed"]
    payload = {
        "equivalent": equivalent,
        "left": {"source": left_label, **results["left"]},
        "right": {"source": right_label, **results["right"]},
        "scope": "recorded and exception tests in blood/port_tests.blood",
        "tool_version": __version__,
    }
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"equiv: {'equivalent on recorded tests' if equivalent else 'NOT equivalent'} (left {'pass' if results['left']['passed'] else 'fail'}, right {'pass' if results['right']['passed'] else 'fail'})")
    return 0 if equivalent else 1


def cmd_bench_sweep(args):
    import importlib.util
    import statistics
    import time
    project = Path(args.project).resolve()
    state = load_state(project)
    key = getattr(args, "unit", None)
    if not key:
        for candidate in sorted(state.get("units", {})):
            info = state["units"][candidate]
            if info.get("records") and not info.get("errors") and not (set(info.get("arg_types") or []) & {"map<str, i64>", "map<str, f64>", "map<str, bool>", "map<str, str>"}):
                key = candidate
                break
    if not key or key not in state.get("units", {}):
        print("bench-sweep failed: no unit found; pass --unit module:func")
        return 1
    info = state["units"][key]
    if info.get("backend", "python") != "python":
        print("bench-sweep currently measures Python originals through the ctypes bridge")
        return 1
    if not info.get("records"):
        print("bench-sweep failed: unit has no recorded cases")
        return 1
    bridge_args = argparse.Namespace(project=str(project), unit=key, language=None, timeout=getattr(args, "timeout", 120), json=True)
    bridge_output, bridge_failed = capture_call(cmd_bridge, bridge_args)
    if bridge_failed:
        print("bench-sweep failed: bridge build failed")
        print(bridge_output.strip()[-1200:])
        return 1
    wrapper_path = project / STATE_DIR / "bridge.py"
    if not wrapper_path.exists():
        print("bench-sweep failed: bridge.py missing")
        return 1
    sys.path.insert(0, str(project / STATE_DIR))
    spec = importlib.util.spec_from_file_location("blood_bridge_sweep", wrapper_path)
    bridge_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge_module)
    if not hasattr(bridge_module, info["blood_fn"]):
        print(f"bench-sweep failed: bridge wrapper has no {info['blood_fn']}")
        return 1
    bridge_fn = getattr(bridge_module, info["blood_fn"])
    source_path = (project / info["file"]).resolve()
    mod_spec = importlib.util.spec_from_file_location("blood_bench_sweep_orig", source_path)
    module = importlib.util.module_from_spec(mod_spec)
    mod_spec.loader.exec_module(module)
    if info.get("class"):
        cls = getattr(module, info["class"])
        if info.get("kind") == "instance":
            original_fn = lambda *a: getattr(cls(), info["method"])(*a)
        else:
            original_fn = getattr(cls, info["method"])
    else:
        original_fn = getattr(module, info["func"])
    case = info["records"][0]
    base_args = list(case.get("args") or [])
    arg_types = info.get("arg_types") or []
    list_positions = [i for i, t in enumerate(arg_types) if str(t).startswith("list<")]
    sizes = []
    for piece in str(getattr(args, "sizes", "1,10,100")).split(","):
        piece = piece.strip()
        if not piece:
            continue
        if not piece.isdigit() or int(piece) < 1:
            print("bench-sweep failed: --sizes must be comma-separated positive integers")
            return 1
        sizes.append(int(piece))
    if not sizes:
        print("bench-sweep failed: no sizes supplied")
        return 1
    rows = []
    for size in sizes:
        args_for_size = list(base_args)
        if list_positions:
            position = list_positions[0]
            original_list = list(args_for_size[position])
            if original_list:
                args_for_size[position] = [original_list[i % len(original_list)] for i in range(size)]
            else:
                args_for_size[position] = [0 for _ in range(size)]
            calls = 3
            kind = "list_arg"
        else:
            calls = size
            kind = "calls"
        original_samples = []
        blood_samples = []
        for _ in range(max(1, getattr(args, "repeats", 3))):
            start = time.perf_counter()
            for _call in range(calls):
                original_fn(*args_for_size)
            original_samples.append((time.perf_counter() - start) * 1000 / calls)
            start = time.perf_counter()
            for _call in range(calls):
                bridge_fn(*args_for_size)
            blood_samples.append((time.perf_counter() - start) * 1000 / calls)
        original_ms = statistics.median(original_samples)
        blood_ms = statistics.median(blood_samples)
        rows.append({
            "size": size,
            "kind": kind,
            "calls_per_sample": calls,
            "original_ms_per_call": round(original_ms, 4),
            "blood_ms_per_call": round(blood_ms, 4),
            "bridge_gap_us": round((blood_ms - original_ms) * 1000, 2),
            "speedup": round(original_ms / blood_ms, 2) if blood_ms else None,
        })
    payload = {"unit": key, "sizes": sizes, "rows": rows, "list_positions": list_positions, "note": "per-call includes bridge/FFI overhead; bridge_gap_us = Blood bridge minus Python original", "tool_version": __version__}
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        for row in rows:
            print(f"{row['kind']} size={row['size']}: original {row['original_ms_per_call']} ms, bridge {row['blood_ms_per_call']} ms ({row['speedup']}x)")
    return 0


def capability_matrix():
    payload = languages_payload()
    structured = {"python": True, "javascript": "map/str + null", "typescript": "interfaces/maps", "go": "structs/pointers", "rust": "structs/enums/Option/Result", "java": "classes/records", "csharp": "classes/records", "kotlin": "classes/records", "swift": "structs/classes", "php": "arrays/objects", "powershell": "hashtables"}
    async_support = {"python": "record only", "javascript": "record only", "typescript": "record only", "csharp": "record only", "java": "record only"}
    rows = []
    for item in payload.get("builtin", []):
        name = item["name"]
        rows.append({
            "language": name,
            "extensions": item.get("extensions", []),
            "recording": item.get("recording"),
            "draft": bool(item.get("draft")),
            "structured_types": structured.get(name, False),
            "async": async_support.get(name, False),
        })
    return {"schema": 1, "rows": rows, "count": len(rows), "tool_version": __version__}


def cmd_matrix(args):
    payload = capability_matrix()
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    lines = ["| Language | Recording | Draft | Structured types | Async |", "| --- | --- | --- | --- | --- |"]
    for row in payload["rows"]:
        structured = row["structured_types"] if isinstance(row["structured_types"], str) else ("yes" if row["structured_types"] else "no")
        lines.append(f"| {row['language']} | {'yes' if row['recording'] else 'no'} | {'yes' if row['draft'] else 'no'} | {structured} | {row['async'] if isinstance(row['async'], str) else ('yes' if row['async'] else 'no')} |")
    text = "\n".join(lines) + "\n"
    out = getattr(args, "out", None)
    if out:
        write_text(Path(out), text)
        print(f"wrote capability matrix: {Path(out).resolve()}")
    else:
        sys.stdout.write(text)
    return 0


def cmd_prove(args):
    import ast
    import itertools
    claim = args.claim
    variables = [name.strip() for name in (args.vars or "a,b").split(",") if name.strip()]
    if not variables or any(not name.isidentifier() for name in variables):
        print("prove failed: --vars must be comma-separated identifiers")
        return 1
    bounds = str(args.range)
    if ".." in bounds:
        try:
            low_text, high_text = bounds.split("..", 1)
            low, high = int(low_text), int(high_text)
        except ValueError:
            print("prove failed: --range must be N or LOW..HIGH")
            return 1
    else:
        try:
            span = abs(int(bounds))
        except ValueError:
            print("prove failed: --range must be N or LOW..HIGH")
            return 1
        low, high = -span, span
    if low > high:
        print("prove failed: empty range")
        return 1
    try:
        tree = ast.parse(claim, mode="eval")
    except SyntaxError as error:
        print(f"prove failed: invalid claim: {error}")
        return 1
    allowed = (ast.Expression, ast.BoolOp, ast.Compare, ast.BinOp, ast.UnaryOp, ast.Name, ast.Load, ast.Constant,
               ast.Add, ast.Sub, ast.Mult, ast.FloorDiv, ast.Mod, ast.USub, ast.UAdd, ast.Not,
               ast.And, ast.Or, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE)
    for node in ast.walk(tree):
        if not isinstance(node, allowed):
            print(f"prove failed: unsupported expression node {type(node).__name__}")
            return 1
    values = list(range(low, high + 1))
    total = len(values) ** len(variables)
    if total > args.limit:
        print(f"prove failed: {total} assignments exceed --limit {args.limit}")
        return 1
    code = compile(tree, "<claim>", "eval")
    checked = 0
    counterexample = None
    for assignment in itertools.product(values, repeat=len(variables)):
        env = dict(zip(variables, assignment))
        try:
            result = eval(code, {"__builtins__": {}}, env)
        except (ArithmeticError, ValueError) as error:
            counterexample = {"args": env, "error": str(error)}
            break
        checked += 1
        if not bool(result):
            counterexample = {"args": env, "result": bool(result)}
            break
    passed = counterexample is None
    payload = {"passed": passed, "claim": claim, "vars": variables, "range": [low, high], "checked": checked, "total": total, "counterexample": counterexample}
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
    elif passed:
        print(f"proved bounded arithmetic: {claim} for all {checked} assignments ({low}..{high})")
    else:
        print(f"prove failed: counterexample {counterexample} for {claim}")
    return 0 if passed else 1


def _spec_type(value):
    aliases = {"int": "i64", "i64": "i64", "float": "f64", "f64": "f64", "bool": "bool", "str": "str",
               "string": "str", "bytes": "bytes", "list<str>": "list<str>", "list<i64>": "list<i64>",
               "list<f64>": "list<f64>", "list<bool>": "list<bool>"}
    text = str(value).strip()
    if text in aliases:
        return aliases[text]
    if text.startswith("list<") and text.endswith(">") and text[5:-1] in aliases:
        return "list<" + aliases[text[5:-1]] + ">"
    raise ValueError(f"unsupported spec type: {value}")


def _spec_params(text):
    params = []
    types = []
    for item in (text or "").split(","):
        item = item.strip()
        if not item:
            continue
        if ":" not in item:
            raise ValueError(f"parameter must be name:type, got {item}")
        name, btype = item.split(":", 1)
        name = name.strip()
        if not name.isidentifier():
            raise ValueError(f"invalid parameter name: {name}")
        params.append(name)
        types.append(_spec_type(btype))
    return params, types


def cmd_new(args):
    project = Path(args.project).resolve()
    if (project / STATE_DIR / "spec.json").exists():
        print(f"new failed: {project} already has a spec")
        return 1
    spec = {}
    if getattr(args, "spec", None):
        spec_path = Path(args.spec)
        if not spec_path.is_absolute():
            spec_path = (Path.cwd() / spec_path).resolve()
        if not spec_path.is_file():
            print(f"new failed: spec file missing: {spec_path}")
            return 1
        spec = json.loads(spec_path.read_text())
    fn = spec.get("fn") or getattr(args, "fn", None) or "main"
    if not str(fn).isidentifier():
        print("new failed: --fn must be an identifier")
        return 1
    name = spec.get("name") or getattr(args, "name", None) or project.name
    params_text = spec.get("params", getattr(args, "params", ""))
    if isinstance(params_text, list):
        params = [item.split(":", 1)[0].strip() for item in params_text]
        types = [_spec_type(item.split(":", 1)[1]) for item in params_text]
    else:
        params, types = _spec_params(params_text)
    returns = _spec_type(spec.get("returns", getattr(args, "returns", "i64")))
    examples = spec.get("examples") or []
    if getattr(args, "examples", None):
        examples_path = Path(args.examples)
        if not examples_path.is_absolute():
            examples_path = (Path.cwd() / examples_path).resolve()
        if not examples_path.is_file():
            print(f"new failed: examples file missing: {examples_path}")
            return 1
        loaded = json.loads(examples_path.read_text())
        examples = loaded.get("examples", loaded) if isinstance(loaded, dict) else loaded
    if not isinstance(examples, list):
        print("new failed: examples must be a list")
        return 1
    records = []
    for index, example in enumerate(examples):
        if isinstance(example, dict) and "args" in example and "result" in example:
            args_value, result = example["args"], example["result"]
        elif isinstance(example, list) and len(example) == 2:
            args_value, result = example[0], example[1]
        else:
            print(f"new failed: example {index} must be object with args/result or [args, result]")
            return 1
        if not isinstance(args_value, list) or len(args_value) != len(params):
            print(f"new failed: example {index} needs {len(params)} arguments")
            return 1
        records.append({"args": args_value, "result": result})
    rules = list(spec.get("rules") or [])
    for rule in (getattr(args, "rule", None) or []):
        rules.append(rule)
    if not rules:
        print("new failed: at least one --rule is required (write rules before code)")
        return 1
    spec = {"name": name, "fn": fn, "params": params, "arg_types": types, "return_type": returns, "examples": records, "rules": rules, "approved": False}
    (project / STATE_DIR).mkdir(parents=True, exist_ok=True)
    spec_path = project / STATE_DIR / "spec.json"
    write_text(spec_path, json.dumps(spec, indent=2, sort_keys=True) + "\n")
    write_package(project)
    state = new_state("spec")
    ensure_state(state)
    info = {
        "blood_fn": fn, "params": params, "arg_types": types, "return_type": returns,
        "param_defaults": {}, "state_transitions": [], "file_effects": [], "records": records, "errors": [],
        "skipped": 0, "stub": None, "backend": "spec", "source_sha256": file_sha(project, f"{STATE_DIR}/spec.json"),
    }
    info["stub"] = stub_for(info)
    port_path = project / "blood/port.blood"
    write_text(port_path, f"namespace {NAMESPACE}\n\n{info['stub']}\n")
    key = f"spec:{fn}"
    state["units"][key] = {
        "key": key, "blood_fn": fn, "module": "spec", "func": fn, "file": f"{STATE_DIR}/spec.json", "line": 0,
        "params": params, "arg_types": types, "return_type": returns, "param_defaults": {}, "state_transitions": [],
        "file_effects": [], "records": records, "errors": [], "cases": len(records), "errors_count": 0, "skipped": 0,
        "stub": info["stub"], "source_sha256": info["source_sha256"], "backend": "spec", "class": None, "method": None, "kind": "function",
    }
    save_state(project, state)
    write_tests(project, state)
    payload = {"project": str(project), "spec": str(spec_path), "unit": key, "blood_fn": fn, "examples": len(records), "rules": len(rules), "approved": False, "port": str(port_path), "tool_version": __version__}
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"created spec-first project {project}: {key} with {len(records)} examples and {len(rules)} rules")
        print(f"next: write examples/rules, run blood-anything spec check {project}, then spec approve {project}")
    return 0


def cmd_spec(args):
    action = getattr(args, "spec_command", None)
    project = Path(args.project).resolve()
    spec_path = project / STATE_DIR / "spec.json"
    port_path = project / "blood/port.blood"
    if not spec_path.exists() or not port_path.exists():
        print("spec failed: not a spec-first project; run blood-anything new first")
        return 1
    spec = json.loads(spec_path.read_text())
    if action == "approve":
        state = load_state(project)
        unit = next(iter(state.get("units", {}).values()), None)
        if unit is None:
            print("spec failed: state has no spec unit")
            return 1
        block = extract_function(port_path.read_text(), unit["blood_fn"])
        if block is None or normalize_block(block) != normalize_block(unit.get("stub", "")):
            print("spec approve failed: write implementation only after approving the spec; restore the empty stub first")
            return 1
        if not spec.get("examples") or not spec.get("rules"):
            print("spec approve failed: at least one example and one rule are required")
            return 1
        try:
            completed = subprocess.run([blood_bin(), "test"], cwd=project / "blood", capture_output=True, text=True, timeout=getattr(args, "timeout", 120))
        except subprocess.TimeoutExpired:
            print("spec approve failed: blood test timed out")
            return 1
        if completed.returncode == 0:
            print("spec approve failed: examples pass against the empty implementation; add examples that fail before code")
            return 1
        spec["approved"] = True
        spec["example_digest"] = hashlib.sha256(json.dumps({"examples": spec["examples"], "rules": spec["rules"]}, sort_keys=True).encode()).hexdigest()
        write_text(spec_path, json.dumps(spec, indent=2, sort_keys=True) + "\n")
        state = load_state(project)
        for info in state.get("units", {}).values():
            info["source_sha256"] = file_sha(project, f"{STATE_DIR}/spec.json")
        save_state(project, state)
        if getattr(args, "json", False):
            print(json.dumps({"approved": True, "digest": spec["example_digest"], "examples": len(spec["examples"]), "rules": len(spec["rules"])}, indent=2, sort_keys=True))
        else:
            print(f"spec approved: {len(spec['examples'])} examples failed against the empty stub; implement blood/port.blood then run gate")
        return 0
    try:
        completed = subprocess.run([blood_bin(), "test"], cwd=project / "blood", capture_output=True, text=True, timeout=getattr(args, "timeout", 120))
        output = (completed.stdout + completed.stderr).strip()
        passed = completed.returncode == 0
        payload = {"passed": passed, "red": not passed, "approved": bool(spec.get("approved")), "summary": output.splitlines()[-1] if output else "", "project": str(project), "tool_version": __version__}
    except subprocess.TimeoutExpired:
        payload = {"passed": False, "red": True, "approved": bool(spec.get("approved")), "summary": "blood test timed out", "tool_version": __version__}
        passed = False
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
    elif payload["passed"]:
        print(f"spec check passed: {payload['summary']}")
    else:
        print(f"spec check red (expected before implementation): {payload['summary']}")
    return 0 if payload["passed"] else 1


APP_SKIP = {".git", ".blood-anything", "blood", "export", "node_modules", "__pycache__", ".pytest_cache", ".venv", "venv", "build", "dist"}
APP_MAX_FILE = 2_000_000

_APP_PIN_PY = """import datetime as _dt, os, random, time
if os.environ.get("BLOOD_PIN_CLOCK"):
    _fixed = float(os.environ.get("BLOOD_CLOCK", "1704067200"))
    time.time = lambda: _fixed
    time.time_ns = lambda: int(_fixed * 1000000000)
    class _FixedDateTime(_dt.datetime):
        @classmethod
        def now(cls, tz=None):
            base = cls.fromtimestamp(_fixed)
            return base if tz is None else base.astimezone(tz)
        @classmethod
        def utcnow(cls):
            return cls.fromtimestamp(_fixed, _dt.timezone.utc).replace(tzinfo=None)
        @classmethod
        def today(cls):
            return cls.fromtimestamp(_fixed)
    _dt.datetime = _FixedDateTime
if os.environ.get("BLOOD_SEED"):
    random.seed(int(os.environ["BLOOD_SEED"]))
"""

_APP_PIN_NODE = """if (process.env.BLOOD_PIN_CLOCK) {
  const clockMs = 1704067200000;
  Date.now = () => clockMs;
  const OriginalDate = Date;
  global.Date = class extends OriginalDate {
    constructor(...args) { if (args.length === 0) super(clockMs); else super(...args); }
    static now() { return clockMs; }
  };
}
if (process.env.BLOOD_SEED) {
  let state = (Number(process.env.BLOOD_SEED) >>> 0) || 1;
  Math.random = () => { state = (1664525 * state + 1013904223) >>> 0; return state / 4294967296; };
}
"""


def _app_options(args):
    env_pairs = _parse_env_pairs(getattr(args, "env", None) or [])
    secrets = [item for item in (getattr(args, "redact", None) or []) if item]
    sensitive = ("SECRET", "TOKEN", "PASSWORD", "PASSWD", "API_KEY", "PRIVATE_KEY", "CREDENTIAL")
    for key, value in os.environ.items():
        if len(value) >= 4 and any(marker in key.upper() for marker in sensitive):
            secrets.append(value)
    return {
        "pin_clock": bool(getattr(args, "pin_clock", False)),
        "seed": getattr(args, "seed", None),
        "env": env_pairs,
        "secrets": list(dict.fromkeys(secrets)),
        "sandbox": getattr(args, "sandbox", "none") or "none",
        "image": getattr(args, "image", "python:3.12-slim"),
        "memory": getattr(args, "memory", "512m"),
        "cpus": str(getattr(args, "cpus", "1")),
    }


def _redact_text(value, secrets):
    if not isinstance(value, str) or not secrets:
        return value
    for secret in sorted(secrets, key=len, reverse=True):
        if secret:
            value = value.replace(secret, "[REDACTED]")
    return value


def _redact_b64(value, secrets):
    if not secrets or not isinstance(value, str) or not value:
        return value
    try:
        text = _app_unb64(value).decode("utf-8")
    except Exception:
        return value
    return _app_b64(_redact_text(text, secrets).encode())


def _redact_outcome(mode, outcome, secrets):
    if not secrets:
        return outcome
    result = dict(outcome)
    if mode == "cli":
        result["stdout_b64"] = _redact_b64(result.get("stdout_b64"), secrets)
        result["stderr_b64"] = _redact_b64(result.get("stderr_b64"), secrets)
        result["files_after_b64"] = {key: _redact_b64(value, secrets) for key, value in (result.get("files_after_b64") or {}).items()}
    else:
        result["body_b64"] = _redact_b64(result.get("body_b64"), secrets)
        result["headers"] = {key: _redact_text(value, secrets) for key, value in (result.get("headers") or {}).items()}
    return result


def _app_b64(data):
    return base64.b64encode(data).decode("ascii")


def _app_unb64(text):
    return base64.b64decode(text or "")


def _app_snapshot(root):
    root = Path(root)
    files = {}
    if not root.exists():
        return files
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if any(part in APP_SKIP for part in rel.parts):
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if len(data) <= APP_MAX_FILE:
            files[rel.as_posix()] = _app_b64(data)
    return files


def _app_prepare(project, case):
    tmp = Path(tempfile.mkdtemp(prefix="ba-app-"))
    work = tmp / "work"
    shutil.copytree(project, work, ignore=shutil.ignore_patterns(*APP_SKIP), dirs_exist_ok=False)
    for rel, value in (case.get("files") or {}).items():
        target = work / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(value, dict) and "b64" in value:
            target.write_bytes(_app_unb64(value["b64"]))
        elif isinstance(value, str):
            target.write_text(value)
        else:
            target.write_bytes(_app_unb64(str(value)))
    return tmp, work


def _app_stdin(case):
    if "stdin_b64" in case:
        return _app_unb64(case.get("stdin_b64"))
    stdin = case.get("stdin", "")
    return stdin.encode() if isinstance(stdin, str) else bytes(stdin or b"")


def _run_cli_outcome(project, command, case, timeout, options=None):
    options = options or {}
    tmp, work = _app_prepare(project, case)
    try:
        hooks = tmp / "hooks"
        hooks.mkdir(parents=True, exist_ok=True)
        (hooks / "sitecustomize.py").write_text(_APP_PIN_PY)
        (hooks / "pin.cjs").write_text(_APP_PIN_NODE)
        before = _app_snapshot(work)
        env = os.environ.copy()
        if options.get("pin_clock"):
            env["BLOOD_PIN_CLOCK"] = "1"
        if options.get("seed") is not None:
            env["BLOOD_SEED"] = str(options["seed"])
        env.update(options.get("env") or {})
        for key, value in (case.get("env") or {}).items():
            env[str(key)] = str(value)
        python_path = env.get("PYTHONPATH")
        env["PYTHONPATH"] = str(hooks) + (os.pathsep + python_path if python_path else "")
        node_opts = env.get("NODE_OPTIONS", "")
        env["NODE_OPTIONS"] = (node_opts + " " if node_opts else "") + "--require " + json.dumps(str(hooks / "pin.cjs"))
        case_extra_args = [str(item) for item in (case.get("args") or [])]
        run_command = list(command) + case_extra_args
        run_cwd = work
        if options.get("sandbox") == "docker":
            if shutil.which("docker") is None:
                raise RuntimeError("docker sandbox requested but docker is not installed")
            docker_cmd = ["docker", "run", "--rm", "--network", "none", "--memory", str(options.get("memory") or "512m"), "--cpus", str(options.get("cpus") or "1"), "-v", f"{work}:/work", "-w", "/work", "-i"]
            for key in sorted(options.get("env") or {}):
                docker_cmd.extend(["-e", f"{key}={options['env'][key]}"])
            for key in sorted((case.get("env") or {}), key=str):
                docker_cmd.extend(["-e", f"{key}={case['env'][key]}"])
            docker_cmd.append(str(options.get("image") or "python:3.12-slim"))
            run_command = docker_cmd + list(command) + case_extra_args
            run_cwd = None
        try:
            proc = subprocess.run(run_command, cwd=run_cwd, input=_app_stdin(case), capture_output=True, timeout=timeout, env=env)
            rc, out, err = proc.returncode, proc.stdout, proc.stderr
        except subprocess.TimeoutExpired as error:
            rc, out, err = 124, error.stdout or b"", error.stderr or b"app command timed out"
        after = _app_snapshot(work)
        changed = {rel: data for rel, data in after.items() if before.get(rel) != data}
        return _redact_outcome("cli", {
            "exit_code": rc,
            "stdout_b64": _app_b64(out if isinstance(out, bytes) else str(out).encode()),
            "stderr_b64": _app_b64(err if isinstance(err, bytes) else str(err).encode()),
            "files_after_b64": changed,
        }, options.get("secrets") or [])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _http_headers(response):
    headers = {}
    for key, value in response.headers.items():
        lowered = key.lower()
        if lowered in ("date", "server"):
            continue
        headers[lowered] = value
    return headers


def _run_http_outcome(base_url, case, timeout, options=None):
    import urllib.error
    import urllib.request
    url = str(base_url).rstrip("/") + "/" + str(case.get("path", "/")).lstrip("/")
    body = case.get("body")
    if isinstance(body, str):
        body = body.encode()
    elif body is not None and not isinstance(body, bytes):
        body = json.dumps(body).encode()
    headers = {str(k): str(v) for k, v in (case.get("headers") or {}).items()}
    request = urllib.request.Request(url, data=body, headers=headers, method=str(case.get("method", "GET")).upper())
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = response.read()
            outcome = {"status": response.status, "headers": _http_headers(response), "body_b64": _app_b64(data)}
    except urllib.error.HTTPError as error:
        data = error.read()
        outcome = {"status": error.code, "headers": _http_headers(error), "body_b64": _app_b64(data)}
    return _redact_outcome("http", outcome, (options or {}).get("secrets") or [])


def _app_compare(mode, expected, actual):
    if mode == "cli":
        keys = ("exit_code", "stdout_b64", "stderr_b64", "files_after_b64")
    else:
        keys = ("status", "body_b64")
        if "headers" in expected:
            keys = keys + ("headers",)
    mismatches = []
    for key in keys:
        if expected.get(key) != actual.get(key):
            mismatches.append(key)
            if len(mismatches) >= 6:
                break
    return mismatches


def cmd_app(args):
    action = getattr(args, "app_command", None)
    project = Path(args.project).resolve()
    app_path = project / STATE_DIR / "app.json"
    if action == "record":
        app_path.parent.mkdir(parents=True, exist_ok=True)
        raw_cases = []
        if getattr(args, "cases", None):
            cases_path = Path(args.cases)
            if not cases_path.is_absolute():
                cases_path = (Path.cwd() / cases_path).resolve()
            if not cases_path.is_file():
                print(f"app record failed: cases file missing: {cases_path}")
                return 1
            loaded = json.loads(cases_path.read_text())
            raw_cases = loaded.get("cases", loaded) if isinstance(loaded, dict) else loaded
            if not isinstance(raw_cases, list):
                print("app record failed: cases must be a JSON list")
                return 1
        if not raw_cases:
            raw_cases = [{"id": "default"}]
        timeout = float(getattr(args, "timeout", 60))
        options = _app_options(args)
        if getattr(args, "http", None):
            mode = "http"
            url = str(args.http)
            saved = []
            for index, case in enumerate(raw_cases):
                if not isinstance(case, dict):
                    print(f"app record failed: case {index} must be an object")
                    return 1
                case = dict(case)
                case.setdefault("id", f"case-{index + 1}")
                try:
                    case.update(_run_http_outcome(url, case, timeout, options))
                except Exception as error:
                    print(f"app record failed: {error}")
                    return 1
                saved.append(case)
            payload_doc = {"schema": 1, "mode": "http", "url": url, "cases": saved, "tool_version": __version__}
        else:
            mode = "cli"
            workload = getattr(args, "workload", None) or []
            command = list(workload) if workload else shlex.split(getattr(args, "cli_command", None) or getattr(args, "command", "") or "")
            if not command:
                print("app record failed: pass a command after -- or with --command")
                return 1
            saved = []
            for index, case in enumerate(raw_cases):
                if not isinstance(case, dict):
                    print(f"app record failed: case {index} must be an object")
                    return 1
                case = dict(case)
                case.setdefault("id", f"case-{index + 1}")
                try:
                    case.update(_run_cli_outcome(project, command, case, timeout, options))
                except RuntimeError as error:
                    print(f"app record failed: {error}")
                    return 1
                saved.append(case)
            payload_doc = {"schema": 1, "mode": "cli", "command": command, "cases": saved, "tool_version": __version__}
        write_text(app_path, json.dumps(payload_doc, indent=2, sort_keys=True) + "\n")
        summary = {"path": str(app_path), "mode": mode, "cases": len(saved), "tool_version": __version__}
        if getattr(args, "json", False):
            print(json.dumps(summary, indent=2, sort_keys=True))
        else:
            print(f"app recorded {len(saved)} {mode} cases: {app_path}")
        return 0
    if not app_path.exists():
        print(f"app {action} failed: no {app_path}; run app record first")
        return 1
    doc = json.loads(app_path.read_text())
    cases = doc.get("cases") or []
    timeout = float(getattr(args, "timeout", 60))
    options = _app_options(args)
    if action == "replay":
        mode = doc.get("mode")
        results = []
        fallbacks = 0
        if mode == "cli":
            workload = getattr(args, "workload", None) or []
            front = list(workload) if workload else shlex.split(getattr(args, "candidate", None) or getattr(args, "front_door", None) or "")
            if not front:
                print("app replay failed: pass a candidate command after -- or with --candidate/--front-door")
                return 1
            fallback_text = getattr(args, "fallback", None)
            fallback = shlex.split(fallback_text) if fallback_text else None
            fallback_exit = int(getattr(args, "fallback_exit", 86))
            for case in cases:
                try:
                    actual = _run_cli_outcome(project, front, case, timeout, options)
                    if fallback and actual.get("exit_code") == fallback_exit:
                        fallbacks += 1
                        actual = _run_cli_outcome(project, fallback, case, timeout, options)
                except RuntimeError as error:
                    print(f"app replay failed: {error}")
                    return 1
                mismatches = _app_compare("cli", case, actual)
                results.append({"id": case.get("id"), "ok": not mismatches, "mismatches": mismatches})
        elif mode == "http":
            base = getattr(args, "http_base", None)
            if not base:
                print("app replay failed: --http-base is required for recorded HTTP apps")
                return 1
            fallback_base = getattr(args, "fallback_base", None)
            fallback_status = int(getattr(args, "fallback_exit", 599))
            for case in cases:
                actual = _run_http_outcome(base, case, timeout, options)
                if fallback_base and actual.get("status") == fallback_status:
                    fallbacks += 1
                    actual = _run_http_outcome(fallback_base, case, timeout, options)
                mismatches = _app_compare("http", case, actual)
                results.append({"id": case.get("id"), "ok": not mismatches, "mismatches": mismatches})
        else:
            print(f"app replay failed: unsupported app mode {mode}")
            return 1
        passed = sum(1 for row in results if row["ok"])
        total = len(results)
        payload = {
            "passed": passed == total,
            "cases": total,
            "passed_cases": passed,
            "failed_cases": total - passed,
            "fallbacks": fallbacks,
            "fallback_rate": round(fallbacks / total, 4) if total else 0.0,
            "results": results,
            "mode": mode,
            "tool_version": __version__,
        }
        out = getattr(args, "out", None)
        if out:
            write_text(Path(out), json.dumps(payload, indent=2, sort_keys=True) + "\n")
        if getattr(args, "json", False):
            print(json.dumps(payload, indent=2, sort_keys=True))
        else:
            print(f"app replay: {passed}/{total} cases match, fallbacks {fallbacks} ({payload['fallback_rate'] * 100:.1f}%)")
            for row in results:
                if not row["ok"]:
                    print(f"  mismatch {row['id']}: {', '.join(row['mismatches'])}")
        return 0 if passed == total else 1
    if action == "lift":
        blood_dir = project / "blood"
        manifest_path = blood_dir / "package.blood"
        app_blood = blood_dir / "app.blood"
        if not app_blood.exists():
            print("app lift failed: blood/app.blood is required as the Blood app entry point")
            return 1
        manifest = manifest_path.read_text() if manifest_path.exists() else 'Package {\n    name: "blood_port"\n    version: "0.1.0"\n}\n'
        if "entry" not in manifest:
            manifest = re.sub(r"\}\s*$", '    entry: "app.main"\n}\n', manifest, count=1)
            write_text(manifest_path, manifest)
        out_arg = getattr(args, "out", None)
        target = Path(out_arg) if out_arg else project / "blood_app"
        if not target.is_absolute():
            target = (Path.cwd() / target).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            built = subprocess.run([blood_bin(), "build", ".", "-o", str(target)], cwd=blood_dir, capture_output=True, text=True, timeout=float(getattr(args, "timeout", 120)))
        except subprocess.TimeoutExpired:
            print("app lift failed: blood build timed out")
            return 1
        if built.returncode != 0 or not target.exists():
            print((built.stdout + built.stderr).strip()[-1500:])
            print("app lift failed: blood build did not produce the app binary")
            return 1
        replay_payload = None
        if not getattr(args, "skip_verify", False):
            results = []
            fallback_exit = int(getattr(args, "fallback_exit", 86))
            for case in cases:
                actual = _run_cli_outcome(project, [str(target)], case, timeout, options)
                mismatches = _app_compare("cli", case, actual)
                results.append({"id": case.get("id"), "ok": not mismatches, "mismatches": mismatches})
            replay_payload = {"cases": len(results), "passed_cases": sum(1 for row in results if row["ok"]), "passed": all(row["ok"] for row in results), "results": results}
            if results and not replay_payload["passed"]:
                print("app lift failed: lifted binary does not match recorded cases")
                if getattr(args, "json", False):
                    print(json.dumps({"lifted": str(target), "verification": replay_payload}, indent=2, sort_keys=True))
                return 1
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        manifest_out = {"app": str(target), "sha256": digest, "verified": bool(replay_payload and replay_payload["passed"]), "verification": replay_payload, "tool_version": __version__}
        write_text(project / STATE_DIR / "app-lift.json", json.dumps(manifest_out, indent=2, sort_keys=True) + "\n")
        if getattr(args, "json", False):
            print(json.dumps(manifest_out, indent=2, sort_keys=True))
        else:
            print(f"lifted Blood app: {target} (sha256 {digest[:12]})")
        return 0
    print(f"unknown app command: {action}")
    return 1


def cmd_rollout(args):
    project = Path(args.project).resolve()
    path = project / STATE_DIR / "rollout.json"
    config = {"schema": 1, "units": {}, "routes": {}}
    if path.exists():
        try:
            config = json.loads(path.read_text())
        except json.JSONDecodeError as error:
            print(f"rollout failed: invalid rollout.json: {error}")
            return 1
    config.setdefault("units", {})
    config.setdefault("routes", {})
    unit = getattr(args, "unit", None)
    route = getattr(args, "route", None)
    if unit or route:
        table = config["units"] if unit else config["routes"]
        key = unit or route
        entry = dict(table.get(key) or {"enabled": True, "share": 1.0})
        if getattr(args, "enable", False):
            entry["enabled"] = True
        if getattr(args, "disable", False):
            entry["enabled"] = False
        if getattr(args, "share", None) is not None:
            if not 0.0 <= args.share <= 1.0:
                print("rollout failed: --share must be between 0 and 1")
                return 1
            entry["share"] = float(args.share)
        table[key] = entry
        write_text(path, json.dumps(config, indent=2, sort_keys=True) + "\n")
    stats = None
    stats_path = project / STATE_DIR / "shadow-stats.json"
    if stats_path.exists():
        try:
            stats = json.loads(stats_path.read_text())
        except json.JSONDecodeError:
            stats = None
    if getattr(args, "check", False):
        state = load_state(project) if (project / STATE_DIR / STATE_FILE).exists() else {"units": {}}
        issues = []
        for key, entry in sorted(config.get("units", {}).items()):
            if not entry.get("enabled", True):
                continue
            info = state.get("units", {}).get(key)
            if info is None:
                issues.append(f"{key}: unknown unit")
                continue
            if info.get("errors"):
                issues.append(f"{key}: recorded errors need manual handling")
            block = extract_function((project / "blood/port.blood").read_text(), info.get("blood_fn", "")) if (project / "blood/port.blood").exists() else None
            if block is None or normalize_block(block) == normalize_block(info.get("stub", "")):
                issues.append(f"{key}: unported")
        fallback_rate = None
        if stats:
            fallback_rate = stats.get("fallback_rate")
            max_rate = getattr(args, "max_fallback_rate", 0.01)
            if fallback_rate is not None and fallback_rate > max_rate:
                issues.append(f"fallback rate {fallback_rate} exceeds {max_rate}")
        last_gate = state.get("last_gate") if isinstance(state, dict) else None
        if not last_gate:
            issues.append("no passing gate history")
        payload = {"ready": not issues, "issues": issues, "units": config.get("units", {}), "routes": config.get("routes", {}), "fallback_rate": fallback_rate, "last_gate": last_gate, "tool_version": __version__}
        if getattr(args, "json", False):
            print(json.dumps(payload, indent=2, sort_keys=True))
        else:
            print(f"rollout check: {'ready' if payload['ready'] else 'blocked'}")
            for issue in issues:
                print("  " + issue)
        return 0 if payload["ready"] else 1
    payload = {"config": config, "path": str(path), "shadow_stats": stats, "tool_version": __version__}
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"rollout units: {len(config.get('units', {}))}, routes: {len(config.get('routes', {}))}")
        for key, entry in sorted(config.get("units", {}).items()):
            print(f"  unit {key}: {'enabled' if entry.get('enabled', True) else 'disabled'} share={entry.get('share', 1.0)}")
        for key, entry in sorted(config.get("routes", {}).items()):
            print(f"  route {key}: {'enabled' if entry.get('enabled', True) else 'disabled'} share={entry.get('share', 1.0)}")
    return 0


def cmd_shadow_proxy(args):
    import http.server
    import random
    import socketserver
    import threading
    import urllib.error
    import urllib.request
    project = Path(args.project).resolve()
    rollout_path = project / STATE_DIR / "rollout.json"
    rollout = {"routes": {}}
    if rollout_path.exists():
        try:
            rollout = json.loads(rollout_path.read_text())
        except json.JSONDecodeError:
            rollout = {"routes": {}}
    stats_path = project / STATE_DIR / "shadow-stats.json"
    divergence_path = Path(args.divergences) if getattr(args, "divergences", None) else project / STATE_DIR / "divergences.jsonl"
    if not divergence_path.is_absolute():
        divergence_path = project / divergence_path
    divergence_path.parent.mkdir(parents=True, exist_ok=True)
    stats = {"requests": 0, "candidate_checks": 0, "divergences": 0, "fallbacks": 0, "excluded": 0, "fallback_rate": 0.0}
    lock = threading.Lock()

    def fetch(base, method, path, body, headers, timeout):
        url = str(base).rstrip("/") + "/" + str(path).lstrip("/")
        request = urllib.request.Request(url, data=body if body else None, headers={k: v for k, v in headers.items() if k.lower() not in ("host", "content-length")}, method=method)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return {"status": response.status, "body": response.read(), "headers": {k.lower(): v for k, v in response.headers.items() if k.lower() not in ("date", "server", "transfer-encoding", "connection")}}
        except urllib.error.HTTPError as error:
            return {"status": error.code, "body": error.read(), "headers": {k.lower(): v for k, v in error.headers.items() if k.lower() not in ("date", "server", "transfer-encoding", "connection")}}

    def save_stats():
        stats["fallback_rate"] = round(stats["fallbacks"] / stats["requests"], 4) if stats["requests"] else 0.0
        tmp_path = stats_path.with_suffix(".tmp")
        write_text(tmp_path, json.dumps(stats, indent=2, sort_keys=True) + "\n")
        tmp_path.replace(stats_path)

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *values):
            return

        def _handle(self, method):
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            incoming = {k: v for k, v in self.headers.items()}
            path = self.path
            route_entry = rollout.get("routes", {}).get(path) or rollout.get("routes", {}).get("*") or {}
            route_enabled = route_entry.get("enabled", True)
            share = float(route_entry.get("share", getattr(args, "share", 1.0)))
            original = None
            try:
                original = fetch(args.original, method, path, body, incoming, args.timeout)
            except Exception as error:
                original = {"status": 502, "body": str(error).encode(), "headers": {"content-type": "text/plain"}}
            chosen = original
            with lock:
                stats["requests"] += 1
                if not route_enabled or random.random() > share:
                    stats["excluded"] += 1
                else:
                    stats["candidate_checks"] += 1
                    try:
                        candidate = fetch(args.candidate, method, path, body, incoming, args.timeout)
                    except Exception as error:
                        candidate = {"status": 0, "body": str(error).encode(), "headers": {}}
                    same = candidate.get("status") == original.get("status") and candidate.get("body") == original.get("body")
                    if not same:
                        stats["divergences"] += 1
                        with divergence_path.open("a") as handle:
                            handle.write(json.dumps({"method": method, "path": path, "original_status": original.get("status"), "candidate_status": candidate.get("status"), "original_body_b64": base64.b64encode(original.get("body", b"")).decode(), "candidate_body_b64": base64.b64encode(candidate.get("body", b"")).decode()}, sort_keys=True) + "\n")
                    if getattr(args, "mode", "shadow") == "live" and same:
                        chosen = candidate
                    elif not same:
                        stats["fallbacks"] += 1
                save_stats()
            payload = chosen.get("body", b"")
            self.send_response(chosen.get("status", 502))
            for key, value in (chosen.get("headers") or {}).items():
                if key.lower() not in ("content-length",):
                    self.send_header(key, value)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

        def do_PUT(self):
            self._handle("PUT")

        def do_DELETE(self):
            self._handle("DELETE")

    server = socketserver.ThreadingTCPServer((args.host, args.port), Handler)
    server.allow_reuse_address = True
    host, port = server.server_address
    port_file = getattr(args, "port_file", None)
    if port_file:
        pf = Path(port_file)
        if not pf.is_absolute():
            pf = project / pf
        write_text(pf, str(port))
    sys.stderr.write(f"shadow proxy listening on http://{host}:{port} (mode {args.mode}, share {args.share})\n")
    sys.stderr.flush()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def cmd_standin(args):
    import http.server
    import socketserver
    import threading
    project = Path(args.project).resolve()
    effects_path = project / STATE_DIR / "effects.jsonl"
    effects_path.parent.mkdir(parents=True, exist_ok=True)
    options = _app_options(args)
    secrets = options.get("secrets") or []
    lock = threading.Lock()

    def record(entry):
        with lock:
            with effects_path.open("a") as handle:
                handle.write(json.dumps(entry, sort_keys=True) + "\n")

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *values):
            return

        def _handle(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            headers = {k.lower(): _redact_text(v, secrets) for k, v in self.headers.items()}
            record({"kind": "http", "method": self.command, "path": self.path, "headers": headers, "body_b64": _redact_b64(_app_b64(body), secrets), "response_status": int(args.http_status)})
            payload = b'{"ok": true}'
            self.send_response(int(args.http_status))
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = _handle

    class SMTPHandler(socketserver.StreamRequestHandler):
        def reply(self, line):
            self.wfile.write((line + "\r\n").encode())
            self.wfile.flush()

        def handle(self):
            self.reply("220 blood-anything standin ESMTP")
            mail_from = ""
            recipients = []
            while True:
                raw = self.rfile.readline()
                if not raw:
                    break
                line = raw.decode(errors="replace").rstrip("\r\n")
                upper = line.upper()
                if upper.startswith(("EHLO", "HELO")):
                    self.reply("250 blood-anything")
                elif upper.startswith("MAIL FROM:"):
                    mail_from = line.split(":", 1)[1].strip()
                    self.reply("250 OK")
                elif upper.startswith("RCPT TO:"):
                    recipients.append(line.split(":", 1)[1].strip())
                    self.reply("250 OK")
                elif upper == "DATA":
                    self.reply("354 End data with <CR><LF>.<CR><LF>")
                    data_lines = []
                    while True:
                        data_raw = self.rfile.readline()
                        if not data_raw:
                            break
                        data_line = data_raw.decode(errors="replace").rstrip("\r\n")
                        if data_line == ".":
                            break
                        data_lines.append(data_line)
                    record({"kind": "smtp", "from": mail_from, "to": recipients, "data": _redact_text("\n".join(data_lines), secrets)})
                    mail_from = ""
                    recipients = []
                    self.reply("250 OK queued")
                elif upper == "RSET":
                    mail_from = ""
                    recipients = []
                    self.reply("250 OK")
                elif upper == "NOOP":
                    self.reply("250 OK")
                elif upper == "QUIT":
                    self.reply("221 Bye")
                    break
                else:
                    self.reply("250 OK")

    http_server = http.server.ThreadingHTTPServer((args.host, args.http_port), Handler)
    smtp_server = socketserver.ThreadingTCPServer((args.host, args.smtp_port), SMTPHandler)
    smtp_server.allow_reuse_address = True
    ports = {"http": http_server.server_address[1], "smtp": smtp_server.server_address[1], "effects": str(effects_path)}
    if getattr(args, "port_file", None):
        pf = Path(args.port_file)
        if not pf.is_absolute():
            pf = project / pf
        write_text(pf, json.dumps(ports, sort_keys=True) + "\n")
    sys.stderr.write(f"standin http={ports['http']} smtp={ports['smtp']} effects={effects_path}\n")
    sys.stderr.flush()
    threads = [threading.Thread(target=http_server.serve_forever, daemon=True), threading.Thread(target=smtp_server.serve_forever, daemon=True)]
    for thread in threads:
        thread.start()
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        http_server.shutdown()
        smtp_server.shutdown()
        http_server.server_close()
        smtp_server.server_close()
    return 0


def cmd_sync(args):
    project = Path(args.project).resolve()
    state_path = project / STATE_DIR / STATE_FILE
    if not state_path.exists():
        print("sync failed: no .blood-anything/state.json; run transfuse first")
        return 1
    state = load_state(project)
    port_path = project / "blood/port.blood"
    before_port = port_path.read_text() if port_path.exists() else ""
    before_blocks = {key: extract_function(before_port, info.get("blood_fn", "")) for key, info in state.get("units", {}).items()}
    before_implemented = {key for key, info in state.get("units", {}).items() if before_blocks.get(key) and normalize_block(before_blocks[key]) != normalize_block(info.get("stub", ""))}
    record_common = argparse.Namespace(project=str(project), inputs=getattr(args, "inputs", None), adapter=getattr(args, "adapter", None), refresh=True, timeout=getattr(args, "timeout", 120), only=getattr(args, "only", None), json=True)
    record_output, record_failed = capture_call(cmd_transfuse, record_common)
    if record_failed:
        print("sync failed during record: " + record_output.strip())
        return 1
    draft_common = argparse.Namespace(project=str(project), only=getattr(args, "only", None), language=None, limit=None, dry_run=False, json=True)
    draft_output, draft_failed = capture_call(cmd_draft, draft_common)
    if draft_failed:
        print("sync failed during draft: " + draft_output.strip())
        return 1
    state = load_state(project)
    after_port = port_path.read_text() if port_path.exists() else ""
    preserved = []
    drafted = []
    missing = []
    for key, info in state.get("units", {}).items():
        block = extract_function(after_port, info.get("blood_fn", ""))
        if block is None:
            missing.append(key)
            continue
        if key in before_implemented and before_blocks.get(key) and normalize_block(block) == normalize_block(before_blocks[key]):
            preserved.append(key)
        if normalize_block(block) != normalize_block(info.get("stub", "")):
            if key not in before_implemented:
                drafted.append(key)
    payload = {
        "prepared": len(state.get("units", {})),
        "preserved": sorted(preserved),
        "drafted": sorted(drafted),
        "missing": sorted(missing),
        "port": str(port_path),
        "tool_version": __version__,
    }
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"synced {payload['prepared']} units; preserved {len(preserved)} hand-edited blocks; drafted {len(drafted)}")
        if missing:
            print("missing: " + ", ".join(missing))
    return 0 if not missing else 1


def cmd_export(args):
    project = Path(args.project).resolve()
    state_path = project / STATE_DIR / STATE_FILE
    if not state_path.exists():
        print("export failed: run transfuse first")
        return 1
    state = load_state(project)
    port_path = project / "blood/port.blood"
    if not port_path.exists():
        print("export failed: blood/port.blood missing")
        return 1
    verify = not getattr(args, "skip_gate", False)
    if verify:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            gate_code = run_gate(project, state, timeout=getattr(args, "timeout", 120), held_out=0, as_json=True)
        if gate_code != 0:
            print("export failed: gate must pass before export")
            print(buffer.getvalue().strip()[-1200:])
            return 1
    out_arg = getattr(args, "out", None)
    out_dir = project / "export"
    if out_arg:
        target = Path(out_arg)
        if not target.is_absolute():
            target = (Path.cwd() / target).resolve()
        if target.suffix in (".so", ".dylib", ".dll", ".a"):
            lib_path = target
            out_dir = target.parent
        else:
            out_dir = target
            lib_path = out_dir / ("libblood_port.dylib" if sys.platform == "darwin" else "libblood_port.so")
    else:
        lib_path = out_dir / ("libblood_port.dylib" if sys.platform == "darwin" else "libblood_port.so")
    out_dir.mkdir(parents=True, exist_ok=True)
    timeout = getattr(args, "timeout", 120)
    header_path = out_dir / "blood_port.h"
    if getattr(args, "binary", False):
        manifest = (project / "blood" / "package.blood").read_text() if (project / "blood" / "package.blood").exists() else ""
        if "entry" not in manifest:
            print("export failed: --binary requires an entry in blood/package.blood")
            return 1
        binary_path = out_dir / "blood_port_app"
        try:
            built = subprocess.run([blood_bin(), "build", ".", "-o", str(binary_path)], cwd=project / "blood", capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            print("export failed: blood build timed out")
            return 1
        if built.returncode != 0:
            print((built.stdout + built.stderr).strip()[-1500:])
            print("export failed: blood build did not compile")
            return 1
        artifact = binary_path
    else:
        bridge_args = argparse.Namespace(project=str(project), unit=None, language=None, timeout=timeout, json=True)
        bridge_output, bridge_failed = capture_call(cmd_bridge, bridge_args)
        if bridge_failed:
            print("export failed: no bridgeable units or bridge build failed")
            print(bridge_output.strip()[-1500:])
            return 1
        source_lib = project / STATE_DIR / ("libbridge.dylib" if sys.platform == "darwin" else "libbridge.so")
        source_header = project / STATE_DIR / "bridge.h"
        source_wrapper = project / STATE_DIR / "bridge.py"
        if not source_lib.exists():
            print("export failed: bridge build produced no library")
            return 1
        lib_path = out_dir / source_lib.name
        shutil.copy2(source_lib, lib_path)
        if source_header.exists():
            shutil.copy2(source_header, header_path)
        if source_wrapper.exists():
            shutil.copy2(source_wrapper, out_dir / "bridge.py")
        artifact = lib_path
    if not artifact.exists():
        print("export failed: build produced no artifact")
        return 1
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    manifest_payload = {
        "project": str(project),
        "unit_count": len(state.get("units", {})),
        "gate": state.get("last_gate"),
        "artifacts": [str(artifact)] + ([str(header_path)] if header_path.exists() else []),
        "sha256": {artifact.name: digest},
        "tool_version": __version__,
    }
    write_text(out_dir / "export-manifest.json", json.dumps(manifest_payload, indent=2, sort_keys=True) + "\n")
    payload = {"out": str(out_dir), "artifact": str(artifact), "header": str(header_path) if header_path.exists() else None, "sha256": digest, "verified_gate": verify, "tool_version": __version__}
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"exported {artifact} (sha256 {digest[:12]})")
        if header_path.exists():
            print(f"header: {header_path}")
    return 0


def cmd_jsonl_compare(args):
    import shlex
    left = shlex.split(args.left)
    right = shlex.split(args.right)
    if not left or not right:
        print("jsonl-compare failed: --left and --right commands are required")
        return 1
    cases_path = Path(args.cases)
    if not cases_path.is_file():
        print(f"jsonl-compare failed: cases file missing: {cases_path}")
        return 1
    cwd = Path(args.cwd).resolve() if getattr(args, "cwd", None) else None
    timeout = getattr(args, "timeout", 30)
    results = []
    mismatches = 0

    def run_one(command, extra, stdin_text):
        proc = subprocess.run(command + extra, input=stdin_text, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return {"exit_code": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}

    for line_number, line in enumerate(cases_path.read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            case = json.loads(line)
        except json.JSONDecodeError as error:
            print(f"jsonl-compare failed: line {line_number}: {error}")
            return 1
        extra = [str(item) for item in (case.get("args") or [])]
        stdin_text = case.get("stdin")
        if stdin_text is not None and not isinstance(stdin_text, str):
            stdin_text = json.dumps(stdin_text)
        try:
            left_result = run_one(left, extra, stdin_text)
            right_result = run_one(right, extra, stdin_text)
        except subprocess.TimeoutExpired:
            results.append({"id": case.get("id", line_number), "ok": False, "error": "timeout"})
            mismatches += 1
            continue
        ok = left_result == right_result
        if not ok:
            mismatches += 1
        results.append({"id": case.get("id", line_number), "ok": ok, "left": left_result if not ok else None, "right": right_result if not ok else None})
    payload = {"cases": len(results), "mismatches": mismatches, "passed": mismatches == 0, "results": results}
    out = getattr(args, "out", None)
    if out:
        write_text(Path(out), "\n".join(json.dumps(row, sort_keys=True) for row in results) + ("\n" if results else ""))
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"jsonl-compare: {len(results)} cases, {mismatches} mismatches")
        for row in results:
            if not row.get("ok"):
                print(f"  mismatch {row.get('id')}")
    return 0 if mismatches == 0 else 1


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    argv = list(argv)
    workload = None
    if "--" in argv:
        split = argv.index("--")
        workload = argv[split + 1:]
        argv = argv[:split]
    if argv and argv[0] == "__record__" and len(argv) >= 2:
        python_worker_main(argv[1])
        return 0
    parser = argparse.ArgumentParser(prog="blood-anything", description="Move code into Blood, verified against the original.")
    parser.add_argument("--version", action="version", version=f"blood-anything {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    doctor = sub.add_parser("doctor", help="check blood, python, node and C compiler")
    doctor.add_argument("--json", action="store_true")
    doctor.add_argument("--out", help="write the JSON doctor report to this path")
    ir = sub.add_parser("ir", help="print the language-independent migration IR as JSON")
    ir.add_argument("project")
    upgrade = sub.add_parser("upgrade", help="check an existing migration against the current Blood compiler and report compatibility")
    upgrade.add_argument("project")
    upgrade.add_argument("--repair", action="store_true", help="apply safe syntax repairs and keep them only after behavioral tests pass")
    upgrade.add_argument("--json", action="store_true")
    upgrade.add_argument("--timeout", type=int, default=120)
    upgrade.add_argument("--held-out", type=int, default=4)
    upgrade.add_argument("--seed", type=int, default=0)
    upgrade.add_argument("--wasm", action="store_true", help="check wasm32-unknown and wasm32-wasi builds")
    bleed = sub.add_parser("bleed", help="port the hottest function to Blood")
    bleed.add_argument("project")
    bleed.add_argument("--unit")
    bleed.add_argument("--inputs")
    bleed.add_argument("--adapter", help="adapter command for other languages")
    bleed.add_argument("--refresh", action="store_true")
    bleed.add_argument("--timeout", type=float, default=60)
    bleed.add_argument("--json", action="store_true")
    bleed.add_argument("workload", nargs="*")
    convert = sub.add_parser("convert", help="record, draft and gate a project in one command")
    convert.add_argument("project")
    convert.add_argument("--timeout", type=float, default=120)
    convert.add_argument("--held-out", type=int, default=8)
    convert.add_argument("--seed", type=int, default=0)
    convert.add_argument("--inputs")
    convert.add_argument("--adapter")
    convert.add_argument("--only")
    convert.add_argument("--refresh", action="store_true", help="re-record existing units before drafting")
    convert.add_argument("--json", action="store_true")
    transfuse = sub.add_parser("transfuse", aliases=["record"], help="port every function to Blood")
    transfuse.add_argument("project")
    transfuse.add_argument("--inputs")
    transfuse.add_argument("--adapter", help="adapter command for other languages")
    transfuse.add_argument("--refresh", action="store_true")
    transfuse.add_argument("--only", help="record only this unit key (module:func)")
    transfuse.add_argument("--timeout", type=float, default=60)
    transfuse.add_argument("--json", action="store_true")
    transfuse.add_argument("--from-tests", action="store_true", help="capture calls made by a test command after -- (pytest/Node/Jest)")
    transfuse.add_argument("--pin-clock", action="store_true", help="pin time/date/random to deterministic values while recording")
    transfuse.add_argument("--seed", type=int, default=None, help="random seed for recording and from-tests")
    transfuse.add_argument("--env", action="append", default=[], metavar="KEY=VALUE", help="environment override for recording/tests (repeatable)")
    transfuse.set_defaults(workload=None)
    gate = sub.add_parser("gate", aliases=["verify"], help="verify the Blood port against recorded and held-out behavior")
    gate.add_argument("project")
    gate.add_argument("--timeout", type=float, default=120)
    gate.add_argument("--held-out", type=int, default=8)
    gate.add_argument("--seed", type=int, default=0)
    gate.add_argument("--json", action="store_true")
    gate.add_argument("--history", action="store_true", help="print passing gate history instead of running gate")
    gate.add_argument("--limit", type=int, default=10, help="number of history entries with --history")
    gate.add_argument("--wasm", action="store_true", help="check wasm32-unknown and wasm32-wasi builds")
    gate.add_argument("--accept-known-failures", type=int, default=None, help="review and accept up to N current failures (reported as known failures, never a clean pass)")
    gate.add_argument("--base", help="git ref or state JSON baseline whose unit/case/contract counts must not shrink")
    gate.add_argument("--junit", help="write JUnit XML test results to this path")
    gate.add_argument("--sarif", help="write SARIF 2.1.0 diagnostics to this path")
    status = sub.add_parser("status", help="list units and whether each is still a stub")
    status.add_argument("project")
    status.add_argument("--strict", action="store_true", help="exit 1 when any unit is not ported")
    status.add_argument("--language", help="keep only units from this backend")
    status.add_argument("--unit", help="show only this unit key")
    status.add_argument("--sort", choices=["key", "status", "cases", "errors"], help="row sort order")
    status.add_argument("--stale-only", action="store_true", help="only show stale units")
    status.add_argument("--summary-only", action="store_true", help="omit per-unit rows")
    status.add_argument("--out", help="write status JSON to this path")
    status.add_argument("--agent", action="store_true", help="print compact JSON with summary, paths, unported units and next command")
    status.add_argument("--json", action="store_true")
    context = sub.add_parser("context", help="print state as JSON for coding agents")
    context.add_argument("project")
    context.add_argument("--unit", help="limit units in the JSON payload to one unit key")
    context.add_argument("--summary", action="store_true", help="omit per-unit details from context")
    context.add_argument("--out", help="write context JSON to this path")
    coverage = sub.add_parser("coverage", help="report recorded, skipped and missing functions")
    coverage.add_argument("project")
    coverage.add_argument("--fail-under", type=float, default=None)
    coverage.add_argument("--min-recorded", type=int, default=None, help="exit 1 when fewer than this many discovered units are recorded")
    coverage.add_argument("--max-skipped", type=int, default=None, help="exit 1 when more than this many units are skipped")
    coverage.add_argument("--stale", action="store_true", help="only show stale units")
    coverage.add_argument("--missing", action="store_true", help="only show unrecorded units")
    coverage.add_argument("--skipped", action="store_true", help="only show skipped units and reasons")
    coverage.add_argument("--files", action="store_true", help="show recorded/discovered counts per file")
    coverage.add_argument("--recorded", action="store_true", help="only show recorded units")
    coverage.add_argument("--language", help="keep only units in this language")
    coverage.add_argument("--out", help="write coverage JSON to this path")
    coverage.add_argument("--json", action="store_true")
    fuzz = sub.add_parser("fuzz", help="verify with seeded fresh inputs from the live original")
    fuzz.add_argument("project")
    fuzz.add_argument("--cases", type=int, default=64)
    fuzz.add_argument("--seed", type=int, default=0)
    fuzz.add_argument("--timeout", type=float, default=120)
    fuzz.add_argument("--journal", help="append a JSON line describing this run to the journal file")
    fuzz.add_argument("--json", action="store_true")
    snippet = sub.add_parser("snippet", help="record and draft a function pasted on stdin")
    snippet.add_argument("--language", required=True, choices=SNIPPET_LANGUAGES, help="source language")
    snippet.add_argument("--file", help="read source from this file instead of stdin")
    snippet.add_argument("--timeout", type=float, default=60)
    snippet.add_argument("--only", help="draft only this unit key (module:func)")
    snippet.add_argument("--out", help="write drafted Blood to this path")
    snippet.add_argument("--gate", action="store_true", help="run the verification gate on the temporary project")
    snippet.add_argument("--json", action="store_true")
    draft = sub.add_parser("draft", aliases=["translate"], help="auto-fill stubs with translated Blood for supported built-in language functions")
    draft.add_argument("project")
    draft.add_argument("--language", choices=SNIPPET_LANGUAGES, help="source language when project is - (read source from stdin)")
    draft.add_argument("--gate", action="store_true", help="verify a pasted stdin snippet with the gate")
    draft.add_argument("--out", help="write drafted Blood to this path when project is -")
    draft.add_argument("--dry-run", action="store_true")
    draft.add_argument("--only", help="draft only this unit key (module:func)")
    draft.add_argument("--limit", type=int, help="draft at most this many eligible units")
    draft.add_argument("--json", action="store_true")
    mutate = sub.add_parser("mutate", help="run mutation testing on the Blood port")
    mutate.add_argument("project")
    mutate.add_argument("--limit", type=int, default=20)
    mutate.add_argument("--timeout", type=float, default=120)
    mutate.add_argument("--json", action="store_true")
    bench = sub.add_parser("bench", help="compare process time of the original and the Blood port")
    bench.add_argument("project")
    bench.add_argument("--unit")
    bench.add_argument("--runs", type=int, default=5)
    bench.add_argument("--timeout", type=float, default=120)
    bench.add_argument("--all", action="store_true")
    bench.add_argument("--json", action="store_true")
    mcp = sub.add_parser("mcp", help="run the MCP stdio server")
    mcp.add_argument("--http", metavar="HOST:PORT", help="serve MCP JSON-RPC over HTTP plus an SSE endpoint instead of stdio")
    mcp.set_defaults(command="mcp")
    bridge = sub.add_parser("bridge", help="build a C ABI shared library and Python wrapper for ported functions")
    bridge.add_argument("project")
    bridge.add_argument("--unit")
    bridge.add_argument("--language", help="only bridge units from this backend")
    bridge.add_argument("--timeout", type=float, default=120)
    bridge.add_argument("--json", action="store_true")
    sweep = sub.add_parser("bench-sweep", help="sweep batch/list sizes through the generated ctypes bridge and report per-call overhead")
    sweep.add_argument("project")
    sweep.add_argument("--unit")
    sweep.add_argument("--sizes", default="1,10,100")
    sweep.add_argument("--repeats", type=int, default=3)
    sweep.add_argument("--timeout", type=float, default=120)
    sweep.add_argument("--json", action="store_true")
    new_cmd = sub.add_parser("new", help="start a spec-first Blood project with examples and rules before code")
    new_cmd.add_argument("project")
    new_cmd.add_argument("--name")
    new_cmd.add_argument("--fn", default="main")
    new_cmd.add_argument("--params", default="")
    new_cmd.add_argument("--returns", default="i64")
    new_cmd.add_argument("--spec", help="JSON spec with fn/params/returns/examples/rules")
    new_cmd.add_argument("--examples", help="JSON list of examples ({args, result} or [args, result])")
    new_cmd.add_argument("--rule", action="append", help="hand-written rule (repeatable)")
    new_cmd.add_argument("--json", action="store_true")
    spec_cmd = sub.add_parser("spec", help="check or approve a spec-first Blood project")
    spec_sub = spec_cmd.add_subparsers(dest="spec_command", required=True)
    spec_check = spec_sub.add_parser("check")
    spec_check.add_argument("project")
    spec_check.add_argument("--timeout", type=float, default=120)
    spec_check.add_argument("--json", action="store_true")
    spec_approve = spec_sub.add_parser("approve")
    spec_approve.add_argument("project")
    spec_approve.add_argument("--timeout", type=float, default=120)
    spec_approve.add_argument("--json", action="store_true")
    result_cmd = sub.add_parser("result", help="page through recorded cases and errors")
    result_cmd.add_argument("project")
    result_cmd.add_argument("--unit")
    result_cmd.add_argument("--offset", type=int, default=0)
    result_cmd.add_argument("--limit", type=int, default=100)
    result_cmd.add_argument("--out")
    result_cmd.add_argument("--json", action="store_true")
    pr_card = sub.add_parser("pr-card", help="render a concise Markdown review card for a PR")
    pr_card.add_argument("project")
    pr_card.add_argument("--out")
    pr_card.add_argument("--json", action="store_true")
    equiv = sub.add_parser("equiv", help="compare two ports or git commits on the recorded test suite")
    equiv.add_argument("project")
    equiv.add_argument("--left", required=True, help="left port.blood path or git ref:blood/port.blood")
    equiv.add_argument("--right", required=True, help="right port.blood path or git ref:blood/port.blood")
    equiv.add_argument("--timeout", type=float, default=120)
    equiv.add_argument("--json", action="store_true")
    rollout = sub.add_parser("rollout", help="configure per-unit/route rollout state, traffic share and cutover rollback checks")
    rollout.add_argument("project")
    rollout.add_argument("--unit")
    rollout.add_argument("--route")
    rollout.add_argument("--enable", action="store_true")
    rollout.add_argument("--disable", action="store_true")
    rollout.add_argument("--share", type=float, default=None)
    rollout.add_argument("--status", action="store_true")
    rollout.add_argument("--check", action="store_true")
    rollout.add_argument("--max-fallback-rate", type=float, default=0.01)
    rollout.add_argument("--json", action="store_true")
    shadow_proxy = sub.add_parser("shadow-proxy", help="run an HTTP shadow/live proxy comparing original and candidate with divergence and fallback tracking")
    shadow_proxy.add_argument("project")
    shadow_proxy.add_argument("--original", required=True, help="original HTTP base URL")
    shadow_proxy.add_argument("--candidate", required=True, help="candidate HTTP base URL")
    shadow_proxy.add_argument("--host", default="127.0.0.1")
    shadow_proxy.add_argument("--port", type=int, default=0)
    shadow_proxy.add_argument("--port-file", help="write the bound port to this file")
    shadow_proxy.add_argument("--share", type=float, default=1.0)
    shadow_proxy.add_argument("--mode", choices=["shadow", "live"], default="shadow")
    shadow_proxy.add_argument("--timeout", type=float, default=10)
    shadow_proxy.add_argument("--divergences", help="JSONL divergence report path")
    standin = sub.add_parser("standin", help="run local HTTP and SMTP stand-in servers that record side effects for app cases")
    standin.add_argument("project")
    standin.add_argument("--host", default="127.0.0.1")
    standin.add_argument("--http-port", type=int, default=0)
    standin.add_argument("--smtp-port", type=int, default=0)
    standin.add_argument("--port-file", help="write JSON with bound http/smtp ports and effects path")
    standin.add_argument("--http-status", type=int, default=200)
    app_cmd = sub.add_parser("app", help="record, replay and lift whole CLI or HTTP apps")
    app_sub = app_cmd.add_subparsers(dest="app_command", required=True)
    app_record = app_sub.add_parser("record", help="record CLI exit/stdout/stderr/files or HTTP request/response cases")
    app_record.add_argument("project")
    app_record.add_argument("--command", dest="cli_command", help="CLI command line to record")
    app_record.add_argument("--http", help="HTTP base URL to record")
    app_record.add_argument("--cases", help="JSON case list with id/args/stdin/files/env or method/path/body/headers")
    app_record.add_argument("--timeout", type=float, default=60)
    app_record.add_argument("--json", action="store_true")
    app_record.add_argument("--pin-clock", action="store_true", help="pin time/date/random during app execution")
    app_record.add_argument("--seed", type=int, default=None)
    app_record.add_argument("--env", action="append", default=[], metavar="KEY=VALUE")
    app_record.add_argument("--redact", action="append", default=[], help="replace this value with [REDACTED] in recorded/compared output")
    app_record.add_argument("--sandbox", choices=["none", "docker"], default="none", help="optional container worker (CLI recording/replay)")
    app_record.add_argument("--image", default="python:3.12-slim")
    app_record.add_argument("--memory", default="512m")
    app_record.add_argument("--cpus", default="1")
    app_record.set_defaults(workload=None)
    app_replay = app_sub.add_parser("replay", help="replay recorded cases against a candidate/front door with optional fallback")
    app_replay.add_argument("project")
    app_replay.add_argument("--candidate", help="candidate CLI command line")
    app_replay.add_argument("--front-door", help="front-door CLI command line")
    app_replay.add_argument("--fallback", help="fallback CLI command line (used on fallback exit code)")
    app_replay.add_argument("--fallback-exit", type=int, default=86, help="CLI fallback exit code or HTTP status (default 86 for CLI, 599 for HTTP)")
    app_replay.add_argument("--http-base", help="candidate HTTP base URL")
    app_replay.add_argument("--fallback-base", help="fallback HTTP base URL")
    app_replay.add_argument("--timeout", type=float, default=60)
    app_replay.add_argument("--out", help="write full replay JSON")
    app_replay.add_argument("--json", action="store_true")
    app_replay.add_argument("--pin-clock", action="store_true", help="pin time/date/random during app execution")
    app_replay.add_argument("--seed", type=int, default=None)
    app_replay.add_argument("--env", action="append", default=[], metavar="KEY=VALUE")
    app_replay.add_argument("--redact", action="append", default=[], help="replace this value with [REDACTED] in recorded/compared output")
    app_replay.add_argument("--sandbox", choices=["none", "docker"], default="none", help="optional container worker (CLI recording/replay)")
    app_replay.add_argument("--image", default="python:3.12-slim")
    app_replay.add_argument("--memory", default="512m")
    app_replay.add_argument("--cpus", default="1")
    app_replay.set_defaults(workload=None)
    app_lift = app_sub.add_parser("lift", help="build a standalone Blood app binary from blood/app.blood and verify recorded cases")
    app_lift.add_argument("project")
    app_lift.add_argument("--out", help="output binary path (default: <project>/blood_app)")
    app_lift.add_argument("--timeout", type=float, default=120)
    app_lift.add_argument("--skip-verify", action="store_true")
    app_lift.add_argument("--json", action="store_true")
    app_lift.add_argument("--redact", action="append", default=[], help="replace this value with [REDACTED] in recorded/compared output")
    app_lift.add_argument("--sandbox", choices=["none", "docker"], default="none", help="optional container worker (CLI recording/replay)")
    app_lift.add_argument("--image", default="python:3.12-slim")
    app_lift.add_argument("--memory", default="512m")
    app_lift.add_argument("--cpus", default="1")
    sync = sub.add_parser("sync", help="refresh recordings and draft new stubs while preserving hand-edited port functions")
    sync.add_argument("project")
    sync.add_argument("--inputs", help="extra case JSON for recording")
    sync.add_argument("--adapter")
    sync.add_argument("--only")
    sync.add_argument("--timeout", type=float, default=120)
    sync.add_argument("--json", action="store_true")
    export = sub.add_parser("export", help="verify the gate and build a Blood library or binary artifact")
    export.add_argument("project")
    export.add_argument("--out", help="output directory or library path")
    export.add_argument("--binary", action="store_true", help="build the package entry binary instead of a cdylib")
    export.add_argument("--skip-gate", action="store_true", help="skip verification (not recommended)")
    export.add_argument("--timeout", type=float, default=120)
    export.add_argument("--json", action="store_true")
    jcompare = sub.add_parser("jsonl-compare", help="compare two executables over a JSONL case protocol")
    jcompare.add_argument("cases")
    jcompare.add_argument("--left", required=True, help="left command line")
    jcompare.add_argument("--right", required=True, help="right command line")
    jcompare.add_argument("--cwd")
    jcompare.add_argument("--timeout", type=float, default=30)
    jcompare.add_argument("--out", help="write mismatch/result records as JSONL")
    jcompare.add_argument("--json", action="store_true")
    matrix = sub.add_parser("matrix", help="print the per-backend capability matrix")
    matrix.add_argument("--json", action="store_true")
    matrix.add_argument("--out", help="write Markdown matrix to this path")
    prove = sub.add_parser("prove", help="exhaustively check a bounded arithmetic claim over small integer assignments")
    prove.add_argument("--claim", required=True, help="python-style arithmetic/boolean expression, e.g. \"a + b == b + a\"")
    prove.add_argument("--vars", default="a,b", help="comma-separated variable names")
    prove.add_argument("--range", default="3", help="integer range N ((-N)..N) or LOW..HIGH")
    prove.add_argument("--limit", type=int, default=200000, help="maximum assignments to check")
    prove.add_argument("--json", action="store_true")
    contracts = sub.add_parser("contracts", help="apply Blood requires/ensures clauses from .blood-anything/contracts.json")
    contracts.add_argument("project")
    contracts.add_argument("--json", action="store_true")
    contracts.add_argument("--infer", action="store_true", help="propose clauses from recorded cases without applying them")
    contracts.add_argument("--accept", nargs="?", const="", metavar="PROPOSALS", help="accept proposals into contracts.json and apply them")
    contracts.add_argument("--out", help="proposal output path with --infer")
    setup = sub.add_parser("setup", aliases=["setup-agent", "init"], help="install the agent skill and print MCP config (init writes .mcp.json)")
    setup.add_argument("project")
    setup.add_argument("--write", action="store_true")
    setup.add_argument("--check", action="store_true", help="exit 1 when the skill or MCP config is missing or stale")
    analyze = sub.add_parser("analyze", aliases=["plan"], help="rank candidate functions into a migration plan")
    analyze.add_argument("project")
    analyze.add_argument("--adapter", help="adapter command for other languages")
    analyze.add_argument("--include", help="keep only units whose key or file contains this text")
    analyze.add_argument("--exclude", help="drop units whose key or file contains this text")
    analyze.add_argument("--limit", type=int, help="keep at most this many ranked units")
    analyze.add_argument("--ready", action="store_true", help="keep only units ready to port")
    analyze.add_argument("--status", help="keep only units with this status")
    analyze.add_argument("--language", help="keep only units in this language")
    analyze.add_argument("--blocked", action="store_true", help="keep only units blocked from porting")
    analyze.add_argument("--sort", choices=["key", "status", "readiness", "cases", "errors"], help="unit sort order")
    analyze.add_argument("--summary-only", action="store_true", help="omit unit rows")
    analyze.add_argument("--out", help="write analyze JSON to this path")
    analyze.add_argument("--json", action="store_true")
    profile = sub.add_parser("profile", help="profile a workload and rank hot project functions")
    profile.add_argument("project")
    profile.add_argument("--timeout", type=float, default=60)
    profile.add_argument("--limit", type=int, default=10)
    profile.add_argument("--json", action="store_true")
    profile.add_argument("workload", nargs="*")
    ci = sub.add_parser("ci", help="print or write a GitHub Actions workflow that runs gate")
    ci.add_argument("project")
    ci.add_argument("--write", action="store_true")
    ci.add_argument("--force", action="store_true")
    ci.add_argument("--check", action="store_true", help="exit 1 when the workflow file is missing or differs")
    bundle = sub.add_parser("bundle", help="export or inspect a portable migration archive")
    bundle.add_argument("project", nargs="?")
    bundle.add_argument("--out", help="create a tar.gz archive at this path")
    bundle.add_argument("--list", help="list files inside an existing archive")
    bundle.add_argument("--json", action="store_true")
    canary = sub.add_parser("canary", help="check recorded cases are varied enough to catch wrong ports")
    canary.add_argument("project")
    canary.add_argument("--unit", help="check only this unit key")
    canary.add_argument("--strict", action="store_true", help="exit 1 on weak but non-empty units")
    canary.add_argument("--out", help="write canary JSON to this path")
    canary.add_argument("--json", action="store_true")
    verifier = sub.add_parser("verifier", help="verify state, port and test integrity")
    verifier.add_argument("project")
    verifier.add_argument("--json", action="store_true")
    verifier.add_argument("--out", help="write verifier JSON to this path")
    audit = sub.add_parser("audit", help="report findings for stale, unported, unrecorded or skipped units")
    audit.add_argument("project")
    audit.add_argument("--strict", action="store_true", help="exit 1 when warnings are present too")
    audit.add_argument("--summary-only", action="store_true", help="omit individual findings")
    audit.add_argument("--out", help="write findings JSON to this path")
    audit.add_argument("--json", action="store_true")
    obligations = sub.add_parser("obligations", help="list contracts from .blood-anything/contracts.json")
    obligations.add_argument("project")
    obligations.add_argument("--check", action="store_true", help="fail when a contract names a unit not in state or has no clauses")
    obligations.add_argument("--filter", help="keep only units whose key contains this text")
    obligations.add_argument("--out", help="write obligations JSON to this path")
    obligations.add_argument("--json", action="store_true")
    log = sub.add_parser("log", help="print recent migration events from state")
    log.add_argument("project")
    log.add_argument("--limit", type=int, default=20)
    log.add_argument("--event", help="keep only events with this type")
    log.add_argument("--out", help="write events JSON to this path")
    log.add_argument("--json", action="store_true")
    report = sub.add_parser("report", help="print a Markdown or JSON migration report")
    report.add_argument("project")
    report.add_argument("--json", action="store_true")
    report.add_argument("--no-units", action="store_true", help="omit the per-unit table and units key")
    report.add_argument("--language", help="keep only units from this backend in the report")
    report.add_argument("--status", help="keep only units with this status")
    report.add_argument("--title", help="custom report title")
    report.add_argument("--no-history", action="store_true", help="omit gate_history from JSON output")
    report.add_argument("--out", help="write the report to this path")
    projects = sub.add_parser("projects", help="list projects in a folder with unit counts")
    projects.add_argument("folder")
    projects.add_argument("--filter", help="keep only project names or paths containing this text")
    projects.add_argument("--sort", choices=["name", "units", "recorded", "confidence"], help="sort order")
    projects.add_argument("--limit", type=int, help="show at most this many projects")
    projects.add_argument("--language", help="keep projects containing this language")
    projects.add_argument("--min-units", type=int, help="keep projects with at least this many units")
    projects.add_argument("--summary", action="store_true", help="show aggregate totals only")
    projects.add_argument("--out", help="write projects JSON to this path")
    projects.add_argument("--json", action="store_true")
    worth_it = sub.add_parser("worth-it", help="estimate the speedup ceiling before porting")
    worth_it.add_argument("project")
    worth_it.add_argument("--timeout", type=float, default=60)
    worth_it.add_argument("--target", type=float, default=1.5)
    worth_it.add_argument("--limit", type=int, default=5)
    worth_it.add_argument("--json", action="store_true")
    worth_it.add_argument("workload", nargs="*")
    languages = sub.add_parser("languages", help="list built-in backends and adapter support")
    languages.add_argument("--language", help="show only this language")
    languages.add_argument("--ext", help="show languages with this file extension")
    languages.add_argument("--check", action="store_true", help="report toolchain availability for built-in backends")
    languages.add_argument("--json", action="store_true")
    history = sub.add_parser("history", help="list passing gate history from state")
    history.add_argument("project")
    history.add_argument("--limit", type=int, default=10)
    history.add_argument("--reverse", action="store_true", help="newest entry first")
    history.add_argument("--out", help="write history JSON to this path")
    history.add_argument("--count", action="store_true", help="print only the number of entries")
    history.add_argument("--latest", action="store_true", help="print only the most recent entry")
    history.add_argument("--json", action="store_true")
    drift = sub.add_parser("drift", aliases=["shadow"], help="re-ask the original every recorded input and report behavior changes")
    drift.add_argument("project")
    drift.add_argument("--timeout", type=float, default=60)
    drift.add_argument("--json", action="store_true")
    cases = sub.add_parser("cases", help="list recorded cases and errors from state")
    cases.add_argument("project")
    cases.add_argument("--unit")
    cases.add_argument("--errors", action="store_true", help="only show units with recorded errors")
    cases.add_argument("--limit", type=int, help="show at most this many records/errors per unit")
    cases.add_argument("--search", help="keep units whose key or cases contain this text")
    cases.add_argument("--sort", choices=["key", "records", "errors"], help="unit sort order")
    cases.add_argument("--result-type", help="keep units and records with this result type")
    cases.add_argument("--summary-only", action="store_true", help="omit per-unit rows")
    cases.add_argument("--out", help="write cases JSON to this path")
    cases.add_argument("--show", action="store_true")
    cases.add_argument("--json", action="store_true")
    contract = sub.add_parser("contract", help="print SHA-256 manifest and digest for state, port, tests and sources")
    contract.add_argument("project")
    contract.add_argument("--out", help="write the JSON manifest to this path")
    contract.add_argument("--check", help="compare the current digest against a saved manifest")
    contract.add_argument("--diff", help="list files whose hashes differ from this manifest")
    contract.add_argument("--json", action="store_true")
    explain = sub.add_parser("explain", help="show an offline guide for a migration topic or error")
    explain.add_argument("topic", nargs="?")
    explain.add_argument("--search", help="filter the topic list by title, text or name")
    explain.add_argument("--count", action="store_true", help="print the number of matching topics")
    explain.add_argument("--json", action="store_true")
    next_cmd = sub.add_parser("next", help="print the next command to run for a project")
    next_cmd.add_argument("project")
    next_cmd.add_argument("--all", action="store_true", help="include all ranked units")
    next_cmd.add_argument("--limit", type=int, help="include at most this many ranked units")
    next_cmd.add_argument("--quiet", action="store_true", help="print only the next step line")
    next_cmd.add_argument("--language", help="keep only units in this language")
    next_cmd.add_argument("--status", help="keep only units with this status")
    next_cmd.add_argument("--out", help="write next JSON to this path")
    next_cmd.add_argument("--json", action="store_true")
    map_cmd = sub.add_parser("map", help="list units with status, Blood function names and case counts")
    map_cmd.add_argument("project")
    map_cmd.add_argument("--status", help="only show units with this status")
    map_cmd.add_argument("--language", help="only show units from this backend")
    map_cmd.add_argument("--ready", action="store_true", help="only show units ready to port")
    map_cmd.add_argument("--sort", choices=["key", "status", "readiness", "backend", "cases", "errors"], help="row sort order")
    map_cmd.add_argument("--errors", action="store_true", help="only show units with recorded errors")
    map_cmd.add_argument("--cases-min", type=int, help="only show units with at least this many cases")
    map_cmd.add_argument("--limit", type=int, help="show at most this many rows")
    map_cmd.add_argument("--open", action="store_true", help="only show units that are not ported")
    map_cmd.add_argument("--search", help="keep rows whose key or file contains this text")
    map_cmd.add_argument("--summary", action="store_true", help="print counts by status instead of rows")
    map_cmd.add_argument("--out", help="write map JSON to this path")
    map_cmd.add_argument("--json", action="store_true")
    diff = sub.add_parser("diff", aliases=["compare"], help="replay recorded cases against the port and show differences")
    diff.add_argument("project")
    diff.add_argument("--timeout", type=float, default=120)
    diff.add_argument("--failures-out", help="write failures and diagnostics JSON to this path")
    diff.add_argument("--unit", help="only show failures and diagnostics containing this unit key")
    diff.add_argument("--summary", action="store_true", help="print only failure and diagnostic counts")
    diff.add_argument("--category", help="only show diagnostics in this category")
    diff.add_argument("--write-known-failures", help="write current failures list as JSON to this path")
    diff.add_argument("--known-failures", help="ignore failures present in this JSON list")
    diff.add_argument("--prune-known-failures", help="rewrite this known-failures file to only current failures")
    diff.add_argument("--json", action="store_true")
    rules = sub.add_parser("rules", help="list or add project behavior rules in .blood-anything/rules.json")
    rules.add_argument("project")
    rules.add_argument("--add", help="append a rule")
    rules.add_argument("--remove", help="remove a matching rule")
    rules.add_argument("--clear", action="store_true", help="remove all stored rules")
    rules.add_argument("--export", help="write the rules list to this JSON path")
    rules.add_argument("--import", dest="import_path", help="merge rules from this JSON list file")
    rules.add_argument("--has", help="exit 0 when this exact rule exists, 1 otherwise")
    rules.add_argument("--count", action="store_true", help="print only the number of rules")
    rules.add_argument("--json", action="store_true")
    confidence = sub.add_parser("confidence", help="summarize evidence and gate confidence for a project")
    confidence.add_argument("project")
    confidence.add_argument("--min", choices=["unverified", "partial", "gated"], help="exit 1 when confidence is below this level")
    confidence.add_argument("--units", action="store_true", help="include per-unit rows")
    confidence.add_argument("--json", action="store_true")
    scan = sub.add_parser("scan", help="list candidate functions without executing code")
    scan.add_argument("project")
    scan.add_argument("--adapter")
    scan.add_argument("--include", help="keep only units whose key or file contains this text")
    scan.add_argument("--exclude", help="drop units whose key or file contains this text")
    scan.add_argument("--summary", action="store_true", help="print counts by language instead of each unit")
    scan.add_argument("--limit", type=int, help="show at most this many units")
    scan.add_argument("--language", help="keep only units in this language")
    scan.add_argument("--sort", choices=["key", "file", "language"], help="sort matching units before limiting")
    scan.add_argument("--async-only", action="store_true", help="keep only async functions")
    scan.add_argument("--files", action="store_true", help="show candidate counts per file")
    scan.add_argument("--out", help="write full scan JSON to this path")
    scan.add_argument("--json", action="store_true")
    sub.add_parser("selftest", help="run the built-in end-to-end check")
    args = parser.parse_args(argv)
    if workload is not None:
        if not hasattr(args, "workload"):
            parser.error(f"unrecognized arguments: -- {' '.join(workload)}")
        args.workload = workload
    if getattr(args, "workload", None) and args.workload and args.workload[0] == "--":
        args.workload = args.workload[1:]
    if args.command == "doctor":
        return cmd_doctor(args)
    if args.command == "ir":
        return cmd_ir(args)
    if args.command == "upgrade":
        return cmd_upgrade(args)
    if args.command == "bleed":
        return cmd_bleed(args)
    if args.command == "convert":
        return cmd_convert(args)
    if args.command in ("transfuse", "record"):
        return cmd_transfuse(args)
    if args.command in ("gate", "verify"):
        return cmd_gate(args)
    if args.command == "status":
        return cmd_status(args)
    if args.command == "context":
        return cmd_context(args)
    if args.command == "coverage":
        return cmd_coverage(args)
    if args.command == "fuzz":
        return cmd_fuzz(args)
    if args.command == "snippet":
        return cmd_snippet(args)
    if args.command in ("draft", "translate"):
        return cmd_draft(args)
    if args.command == "mutate":
        return cmd_mutate(args)
    if args.command == "bench":
        return cmd_bench(args)
    if args.command == "mcp":
        return cmd_mcp(args)
    if args.command == "bridge":
        return cmd_bridge(args)
    if args.command == "bench-sweep":
        return cmd_bench_sweep(args)
    if args.command == "standin":
        return cmd_standin(args)
    if args.command == "rollout":
        return cmd_rollout(args)
    if args.command == "shadow-proxy":
        return cmd_shadow_proxy(args)
    if args.command == "matrix":
        return cmd_matrix(args)
    if args.command == "app":
        return cmd_app(args)
    if args.command == "prove":
        return cmd_prove(args)
    if args.command == "new":
        return cmd_new(args)
    if args.command == "spec":
        return cmd_spec(args)
    if args.command == "result":
        return cmd_result(args)
    if args.command == "pr-card":
        return cmd_pr_card(args)
    if args.command == "equiv":
        return cmd_equiv(args)
    if args.command == "sync":
        return cmd_sync(args)
    if args.command == "export":
        return cmd_export(args)
    if args.command == "jsonl-compare":
        return cmd_jsonl_compare(args)
    if args.command == "contracts":
        return cmd_contracts(args)
    if args.command in ("setup", "setup-agent", "init"):
        if args.command == "init":
            args.write = True
        return cmd_setup(args)
    if args.command in ("analyze", "plan"):
        return cmd_analyze(args)
    if args.command == "profile":
        return cmd_profile(args)
    if args.command == "ci":
        return cmd_ci(args)
    if args.command == "bundle":
        return cmd_bundle(args)
    if args.command == "canary":
        return cmd_canary(args)
    if args.command == "verifier":
        return cmd_verifier(args)
    if args.command == "audit":
        return cmd_audit(args)
    if args.command == "obligations":
        return cmd_obligations(args)
    if args.command == "log":
        return cmd_log(args)
    if args.command == "report":
        return cmd_report(args)
    if args.command == "projects":
        return cmd_projects(args)
    if args.command == "worth-it":
        return cmd_worth_it(args)
    if args.command == "languages":
        return cmd_languages(args)
    if args.command == "history":
        return cmd_history(args)
    if args.command in ("drift", "shadow"):
        return cmd_drift(args)
    if args.command == "cases":
        return cmd_cases(args)
    if args.command == "contract":
        return cmd_contract(args)
    if args.command == "explain":
        return cmd_explain(args)
    if args.command == "next":
        return cmd_next(args)
    if args.command == "map":
        return cmd_map(args)
    if args.command in ("diff", "compare"):
        return cmd_diff(args)
    if args.command == "rules":
        return cmd_rules(args)
    if args.command == "confidence":
        return cmd_confidence(args)
    if args.command == "scan":
        return cmd_scan(args)
    return cmd_selftest(args)


if __name__ == "__main__":
    sys.exit(main())
