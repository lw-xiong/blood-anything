"""Generated module: compiler (split from blood_anything.py)."""
from pathlib import Path
import json
import os
import re
import shutil
import subprocess
from blood_anything_lib.code_utils import (extract_function)
from blood_anything_lib.config import (BLOOD_BACKEND_VERSION, MIN_BLOOD_VERSION, STATE_DIR, STDLIB_PROFILES, SUPPORTED_BLOOD_SERIES, __version__)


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
            f"unsupported Blood compiler {version}; supported Blood series 0.0.x with version >= 0.0.24 (tested 0.0.24 through 0.0.30)"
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
