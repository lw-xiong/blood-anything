"""Generated module: recorders.rust (split from blood_anything.py)."""
from pathlib import Path
import itertools
import json
import re
import shutil
import subprocess
import tempfile
from blood_anything_lib.config import (SKIP_DIRS)
from blood_anything_lib.recorders.adapter import (generic_type_supported)
from blood_anything_lib.recorders.common import (samples_for)
from blood_anything_lib.recorders.go import (go_value_matches, normalize_go_result)
from blood_anything_lib.state import (write_text)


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
