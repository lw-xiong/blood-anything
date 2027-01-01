"""Generated module: recorders.c (split from blood_anything.py)."""
from pathlib import Path
import itertools
import json
import re
import shutil
import subprocess
import tempfile
from blood_anything_lib.config import (SKIP_DIRS)
from blood_anything_lib.recorders.common import (samples_for)
from blood_anything_lib.recorders.go import (go_value_matches, normalize_go_result)
from blood_anything_lib.state import (write_text)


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


def record_cpp_units(project, extra, timeout=60, only=None, samples=True):
    return record_c_units(project, extra, timeout, only=only, samples=samples, language="cpp")
