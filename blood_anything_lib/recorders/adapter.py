"""Generated module: recorders.adapter (split from blood_anything.py)."""
import itertools
import json
import os
import shlex
import subprocess
import sys
from blood_anything_lib.config import (STATE_DIR)
from blood_anything_lib.recorders.common import (safe_str, safe_value, samples_for, tuple_parts, type_name)
from blood_anything_lib.state import (file_sha)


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
