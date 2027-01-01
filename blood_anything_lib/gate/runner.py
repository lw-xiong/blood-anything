"""Generated module: gate.runner (split from blood_anything.py)."""
from pathlib import Path
import copy
import hashlib
import json
import random
import re
import shutil
import subprocess
import tempfile
import types
from blood_anything_lib.compiler import (blood_bin, check_compiler, compiler_metadata, diagnostics_by_category, parse_diagnostics)
from blood_anything_lib.config import (BLOOD_BACKEND_VERSION, NAMESPACE, SAFE_CHARS, SCHEMA, STATE_DIR, STATE_FILE, __version__)
from blood_anything_lib.gate.contracts import (contracts_gate_errors, gate_baseline_metrics, load_gate_baseline)
from blood_anything_lib.gate.tests import (stale_units, unported_units, write_tests)
from blood_anything_lib.recorders.adapter import (record_generic, state_adapter_command)
from blood_anything_lib.recorders.common import (map_parts, option_inner, tuple_parts)
from blood_anything_lib.recorders.js import (record_js_units)
from blood_anything_lib.recorders.perl_awk import (record_awk_units)
from blood_anything_lib.recorders.python import (record_python_units)
from blood_anything_lib.state import (save_state)
from blood_anything_lib.utils import (write_gate_artifacts)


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
