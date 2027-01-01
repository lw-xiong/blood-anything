"""Generated module: commands.contracts (split from blood_anything.py)."""
from pathlib import Path
import json
from blood_anything_lib.code_utils import (extract_function, function_body_index)
from blood_anything_lib.config import (SCHEMA, STATE_DIR, __version__)
from blood_anything_lib.gate.contracts import (contract_clause_list, infer_contract_proposals)
from blood_anything_lib.languages.python import (UnsupportedDraft)
from blood_anything_lib.recorders.common import (blood_type)
from blood_anything_lib.state import (load_state, write_text)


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
