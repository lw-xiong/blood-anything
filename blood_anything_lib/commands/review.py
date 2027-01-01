"""Generated module: commands.review (split from blood_anything.py)."""
from pathlib import Path
import argparse
import ast
import hashlib
import importlib.util
import itertools
import json
import shutil
import subprocess
import sys
import tempfile
import types
from blood_anything_lib.code_utils import (extract_function)
from blood_anything_lib.commands.analysis import (analyze_payload, history_payload, languages_payload, report_payload)
from blood_anything_lib.commands.bridge import (cmd_bridge)
from blood_anything_lib.compiler import (blood_bin)
from blood_anything_lib.config import (NAMESPACE, SCHEMA, STATE_DIR, STATE_FILE, __version__)
from blood_anything_lib.gate.runner import (extract_failures)
from blood_anything_lib.gate.tests import (normalize_block, stub_for, write_package, write_tests)
from blood_anything_lib.state import (ensure_state, file_sha, load_state, new_state, save_state, write_text)
from blood_anything_lib.utils import (capture_call, write_json_out)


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
