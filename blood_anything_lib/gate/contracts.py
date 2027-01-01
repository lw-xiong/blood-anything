"""Generated module: gate.contracts (split from blood_anything.py)."""
from pathlib import Path
import json
import subprocess
from blood_anything_lib.code_utils import (extract_function)
from blood_anything_lib.config import (STATE_DIR, STATE_FILE)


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
