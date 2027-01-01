"""Generated module: recorders.go (split from blood_anything.py)."""
from pathlib import Path
import itertools
import json
import math
import os
import re
import shutil
import signal
import subprocess
import tempfile
from blood_anything_lib.config import (SKIP_DIRS)
from blood_anything_lib.languages.go_types import (go_blood_type, go_named_types, go_return_blood_type, go_snake, parse_go_params)
from blood_anything_lib.recorders.adapter import (generic_type_supported)
from blood_anything_lib.recorders.common import (samples_for, tuple_parts)
from blood_anything_lib.state import (write_text)


GO_FUNC_RE = re.compile(r"(?m)^func\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*([^{\n]*)\{")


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
        named = go_named_types(project, str(rel))
        for match in GO_FUNC_RE.finditer(source):
            raw_name = match.group(1)
            if raw_name.startswith("_") or raw_name in ("init", "main"):
                continue
            try:
                params = parse_go_params(match.group(2))
            except ValueError:
                continue
            returns = match.group(3).strip()
            ret_type = go_return_blood_type(returns, named)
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
                "arg_types": [go_blood_type(gotype, named) for _, gotype in params],
                "go_types": [gotype for _, gotype in params],
                "return_type": ret_type,
            })
    return units


def scan_go_units(project):
    return [{k: unit[k] for k in ("key", "module", "func", "file", "line", "language")} for unit in discover_go_units(project)]


def go_sample_fits(gotype, value):
    gotype = str(gotype).strip()
    if not isinstance(value, int) or isinstance(value, bool):
        return True
    bounds = {"byte": (0, 255), "uint8": (0, 255), "uint16": (0, 65535), "uint32": (0, 4294967295),
              "uint": (0, 2 ** 64 - 1), "uint64": (0, 2 ** 64 - 1), "uintptr": (0, 2 ** 64 - 1),
              "int8": (-128, 127), "int16": (-32768, 32767), "int32": (-2 ** 31, 2 ** 31 - 1),
              "rune": (-2 ** 31, 2 ** 31 - 1)}
    if gotype in bounds:
        low, high = bounds[gotype]
        return low <= value <= high
    return True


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
    if isinstance(btype, str) and btype.startswith("list<") and btype.endswith(">"):
        if value is None:
            return []
        if isinstance(value, list):
            inner = btype[5:-1]
            out = [normalize_go_result(inner, item) for item in value]
            return out if all(item is not None for item in out) else None
        return None
    if isinstance(btype, str) and btype.startswith("map<str, ") and btype.endswith(">"):
        if value is None:
            return {}
        if isinstance(value, dict):
            inner = btype[9:-1]
            out = {key: normalize_go_result(inner, item) for key, item in value.items()}
            return out if all(isinstance(key, str) and item is not None for key, item in out.items()) else None
        return None
    parts = tuple_parts(btype)
    if parts is not None and isinstance(value, list) and len(value) == len(parts):
        out = [normalize_go_result(part, item) for part, item in zip(parts, value)]
        return out if all(item is not None for item in out) else None
    return None


def go_toolchain_version(go):
    try:
        out = subprocess.run([go, "env", "GOVERSION"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "1.20"
    match = re.match(r"go(\d+\.\d+)", out)
    return match.group(1) if match else "1.20"


def _satisfy_go_embeds(workspace):
    for go_file in workspace.rglob("*.go"):
        try:
            text = go_file.read_text(errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            match = re.match(r"\s*//go:embed\s+(.+?)\s*$", line)
            if not match:
                continue
            for token in re.findall(r'"[^"]+"|\S+', match.group(1)):
                pat = token.strip('"')
                if pat.startswith("all:"):
                    pat = pat[4:]
                if not pat or pat.startswith("/"):
                    continue
                target_dir = go_file.parent
                if any(ch in pat for ch in "*?["):
                    probe = pat.replace("**", "placeholder").replace("*", "placeholder").replace("?", "x")
                    for ch in "[]":
                        probe = probe.replace(ch, "_")
                    rel = probe
                    probe_path = target_dir / rel
                    if probe_path.exists():
                        continue
                    probe_path.parent.mkdir(parents=True, exist_ok=True)
                    probe_path.write_text("")
                else:
                    probe_path = target_dir / pat
                    if probe_path.exists():
                        continue
                    probe_path.parent.mkdir(parents=True, exist_ok=True)
                    probe_path.write_text("")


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
        go_types = [str(item).strip() for item in (unit.get("go_types") or [])]
        if samples:
            lists = []
            for btype, gotype in zip(unit["arg_types"], go_types):
                values = [value for value in samples_for(btype) if go_sample_fits(gotype, value)]
                lists.append(values or samples_for(btype))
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
            if not all(go_sample_fits(gotype, arg) for gotype, arg in zip(unit.get("go_types") or [], args)):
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
        _satisfy_go_embeds(workspace)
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
            test_lines = ["package " + package, "", "import (", '\t"encoding/json"', '\t"fmt"', '\t"os"', '\t"testing"', '\t"time"', ")", "",
                          'type bloodRec struct {', '\tKey string `json:"key"`', '\tArgs []interface{} `json:"args"`', '\tResult interface{} `json:"result,omitempty"`', '\tError string `json:"error,omitempty"`', '\tOK bool `json:"ok"`', '}', 'var bloodRecs []bloodRec',
                          'func bloodCall(key string, args []interface{}, fn func() interface{}) {',
                          '\tdone := make(chan bloodRec, 1)',
                          '\tgo func() {',
                          '\t\tdefer func() { if r := recover(); r != nil { done <- bloodRec{Key: key, Args: args, Error: fmt.Sprint(r)} } }()',
                          '\t\tres := fn()',
                          '\t\tdone <- bloodRec{Key: key, Args: args, Result: res, OK: true}',
                          '\t}()',
                          '\tselect {',
                          '\tcase rec := <-done:',
                          '\t\tbloodRecs = append(bloodRecs, rec)',
                          '\tcase <-time.After(2 * time.Second):',
                          '\t}',
                          '}',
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
                    ret_type = unit.get("return_type") or ""
                    tuple_count = len(tuple_parts(ret_type) or [])
                    if tuple_count >= 2:
                        names = ", ".join(f"r{i}" for i in range(tuple_count))
                        results = ", ".join(f"interface{{}}(r{i})" for i in range(tuple_count))
                        call_expr = f"func() interface{{}} {{ {names} := {unit['go_name']}({', '.join(lits)}); return []interface{{}}{{{results}}} }}"
                    else:
                        call_expr = f"func() interface{{}} {{ return {unit['go_name']}({', '.join(lits)}) }}"
                    test_lines.append(f'\tbloodCall({json.dumps(unit["key"])}, []interface{{}}{{{", ".join(arg_lits)}}}, {call_expr})')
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
