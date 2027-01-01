"""Generated module: recorders.bash (split from blood_anything.py)."""
import itertools
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
from blood_anything_lib.config import (SKIP_DIRS)
from blood_anything_lib.recorders.common import (safe_args, safe_str, samples_for)


BASH_FUNC_RE = re.compile(r"(?m)^\s*(?:function\s+)?([A-Za-z_]\w*)\s*(?:\(\s*\))?\s*\{")


BASH_ARG_RE = re.compile(r"\$(?:\{(\d+)\}|(\d+))")


def bash_arity(body):
    highest = 0
    for match in BASH_ARG_RE.finditer(body):
        number = match.group(1) or match.group(2)
        try:
            highest = max(highest, int(number))
        except ValueError:
            pass
    return highest


def discover_bash_units(project):
    units = []
    for pattern in ("*.sh", "*.bash"):
        for path in sorted(project.rglob(pattern)):
            rel = path.relative_to(project)
            if any(part in SKIP_DIRS for part in rel.parts):
                continue
            try:
                source = path.read_text(errors="replace")
            except OSError:
                continue
            module = ".".join(rel.with_suffix("").parts)
            for match in BASH_FUNC_RE.finditer(source):
                name = match.group(1)
                if name in ("if", "for", "while", "case", "until", "do"):
                    continue
                brace = source.find("{", match.start())
                depth = 0
                quote = None
                i = brace
                body = ""
                while i < len(source):
                    ch = source[i]
                    if quote:
                        if ch == "\\" and quote == '"':
                            i += 2
                            continue
                        if ch == quote:
                            quote = None
                    elif ch in ("'", '"'):
                        quote = ch
                    elif ch == "#" and (i == brace or source[i - 1] in "\n \t"):
                        newline = source.find("\n", i)
                        i = len(source) if newline < 0 else newline
                        continue
                    elif ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                        if depth == 0:
                            body = source[brace + 1:i]
                            break
                    i += 1
                if not body:
                    continue
                units.append({
                    "key": f"{module}:{name}",
                    "module": module,
                    "func": name,
                    "file": str(rel),
                    "line": source[: match.start()].count("\n") + 1,
                    "language": "bash",
                    "arity": bash_arity(body),
                })
    return units


def scan_bash_units(project):
    return [{k: unit[k] for k in ("key", "module", "func", "file", "line", "language")} for unit in discover_bash_units(project)]


def bash_function_definition(source, name):
    for match in BASH_FUNC_RE.finditer(source):
        if match.group(1) != name:
            continue
        brace = source.find("{", match.start())
        depth = 0
        quote = None
        i = brace
        while i < len(source):
            ch = source[i]
            if quote:
                if ch == "\\" and quote == '"':
                    i += 2
                    continue
                if ch == quote:
                    quote = None
            elif ch in ("'", '"'):
                quote = ch
            elif ch == "#" and (i == brace or source[i - 1] in "\n \t"):
                newline = source.find("\n", i)
                i = len(source) if newline < 0 else newline
                continue
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return source[match.start():i + 1]
            i += 1
        return None
    return None


def record_bash_units(project, extra, timeout=60, only=None, samples=True):
    bash = shutil.which("bash")
    if not bash:
        raise SystemExit("bash not found; install Bash to record shell projects")
    units = discover_bash_units(project)
    if only is not None:
        only_set = {only} if isinstance(only, str) else set(only)
        units = [unit for unit in units if unit["key"] in only_set]
    reasons, infos = {}, {}
    for unit in units:
        key = unit["key"]
        arity = unit["arity"]
        if not samples:
            combos = []
        else:
            lists = [samples_for("str") for _ in range(arity)]
            combos = list(itertools.product(*lists)) if lists else [()]
        extra_cases = extra.get(key) or extra.get(unit["func"]) or []
        cases = [tuple(case) for case in extra_cases if isinstance(case, list)] + combos
        try:
            definition = bash_function_definition((project / unit["file"]).read_text(errors="replace"), unit["func"])
        except OSError:
            definition = None
        if not definition:
            reasons[key] = "function definition not found"
            continue
        seen = set()
        records, errors, skipped = [], [], 0
        for args in cases:
            if len(args) != arity or not all(isinstance(arg, str) for arg in args) or not safe_args(list(args)):
                skipped += 1
                continue
            marker = json.dumps(list(args), sort_keys=True)
            if marker in seen:
                continue
            seen.add(marker)
            script = definition + "\n" + shlex.quote(unit["func"]) + "".join(" " + shlex.quote(arg) for arg in args) + "\n"
            proc = subprocess.Popen([bash, "-c", script], cwd=project, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace", start_new_session=True)
            try:
                stdout, stderr = proc.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.communicate()
                skipped += 1
                continue
            if proc.returncode != 0:
                detail = stderr.strip().splitlines()
                message = "exit " + str(proc.returncode) + (": " + detail[-1][:160] if detail else "")
                errors.append({"args": list(args), "error": message})
                continue
            result = stdout.rstrip("\n")
            if not safe_str(result):
                skipped += 1
                continue
            records.append({"args": list(args), "result": result, "result_type": "str"})
        if not records:
            reasons[key] = "no string results"
            continue
        infos[key] = {
            "key": key,
            "module": unit["module"],
            "func": unit["func"],
            "file": unit["file"],
            "line": unit["line"],
            "params": [f"a{i}" for i in range(arity)],
            "arg_types": ["str"] * arity,
            "return_type": "str",
            "records": records,
            "errors": errors,
            "skipped": skipped,
            "backend": "bash",
        }
    return infos, reasons
