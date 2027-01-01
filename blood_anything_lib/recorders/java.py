"""Generated module: recorders.java (split from blood_anything.py)."""
from pathlib import Path
import itertools
import json
import re
import shutil
import subprocess
import tempfile
from blood_anything_lib.config import (SKIP_DIRS)
from blood_anything_lib.recorders.c import (c_string_literal)
from blood_anything_lib.recorders.common import (samples_for)
from blood_anything_lib.recorders.go import (go_value_matches, normalize_go_result)
from blood_anything_lib.state import (write_text)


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
