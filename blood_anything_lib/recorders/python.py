"""Generated module: recorders.python (split from blood_anything.py)."""
from blood_anything_lib.config import REPO_ROOT
from pathlib import Path
import base64
import inspect
import itertools
import json
import os
import signal
import sys
import tempfile
from blood_anything_lib.config import (STATE_DIR)
from blood_anything_lib.recorders.adapter import (run_command)
from blood_anything_lib.recorders.common import (diff_file_effects, load_module, normalize_structured, option_inner, safe_str, safe_value, samples_for, scalar_args, snapshot_instance, snapshot_project_files, tuple_parts, type_from_annotation, type_name)


def record_unit(project, unit, extra, samples=True):
    try:
        module = load_module(project, unit)
    except BaseException as error:
        if isinstance(error, _RecorderTimeout):
            raise
        if isinstance(error, (KeyboardInterrupt, SystemExit)) and isinstance(error, KeyboardInterrupt):
            raise
        return None, f"import failed: {type(error).__name__}"
    params = []
    snapshots = []
    return_annotation = inspect.Parameter.empty

    def parse_params(sig, drop_first=False):
        entries = list(sig.parameters.values())
        if drop_first and entries and entries[0].name in ("self", "cls"):
            entries = entries[1:]
        return entries

    def split_values(param_list, values):
        positional = []
        keywords = {}
        for index, param in enumerate(param_list):
            if index < len(values):
                value = values[index]
            elif param.default is not inspect.Parameter.empty:
                value = param.default
            else:
                raise TypeError("missing argument")
            if param.kind is param.VAR_POSITIONAL:
                positional.extend(value)
            elif param.kind is param.VAR_KEYWORD:
                keywords.update(value)
            elif param.kind is param.KEYWORD_ONLY:
                keywords[param.name] = value
            else:
                positional.append(value)
        return positional, keywords

    owner = None
    method_name = None
    kind = None
    if unit.get("class"):
        owner = getattr(module, unit["class"], None)
        method_name = unit.get("method")
        method_attr = getattr(owner, method_name, None) if owner is not None and method_name else None
        if method_attr is None or not callable(method_attr):
            return None, "not callable"
        kind = unit.get("kind", "instance")
        if kind == "instance":
            try:
                ctor_params = list(inspect.signature(owner).parameters.values())
            except (TypeError, ValueError):
                ctor_params = []
            try:
                method_sig = inspect.signature(method_attr)
            except (TypeError, ValueError):
                return None, "no signature"
            method_params = parse_params(method_sig, drop_first=True)
            return_annotation = method_sig.return_annotation
            params = ctor_params + method_params

            def invoke(values):
                ctor_values = values[:len(ctor_params)]
                method_values = values[len(ctor_params):]
                ctor_pos, ctor_kw = split_values(ctor_params, ctor_values)
                method_pos, method_kw = split_values(method_params, method_values)
                instance = owner(*ctor_pos, **ctor_kw)
                before = snapshot_instance(instance)
                result = getattr(instance, method_name)(*method_pos, **method_kw)
                after = snapshot_instance(instance)
                snapshots.append((before, after))
                return result
        else:
            try:
                sig = inspect.signature(method_attr)
            except (TypeError, ValueError):
                return None, "no signature"
            params = parse_params(sig, drop_first=False)
            return_annotation = sig.return_annotation

            def invoke(values):
                positional, keywords = split_values(params, values)
                return method_attr(*positional, **keywords)
    else:
        fn = getattr(module, unit["func"], None)
        if fn is None or not callable(fn):
            return None, "not callable"
        try:
            sig = inspect.signature(fn)
        except (TypeError, ValueError):
            return None, "no signature"
        params = parse_params(sig, drop_first=False)
        return_annotation = sig.return_annotation

        def invoke(values):
            positional, keywords = split_values(params, values)
            return fn(*positional, **keywords)
    param_types = []
    for param in params:
        inner = type_from_annotation(param.annotation)
        if param.kind is param.VAR_POSITIONAL:
            param_types.append(f"list<{inner}>" if inner else None)
        elif param.kind is param.VAR_KEYWORD:
            param_types.append(f"map<str, {inner}>" if inner else None)
        else:
            param_types.append(inner)
    raw_extra = extra.get(unit["key"]) or extra.get(unit["func"]) or []
    extra_cases = []
    extra_fixtures = {}
    for case in raw_extra:
        if isinstance(case, list):
            extra_cases.append(list(case))
        elif isinstance(case, dict) and isinstance(case.get("args"), list):
            args_value = list(case["args"])
            extra_cases.append(args_value)
            files_value = case.get("files")
            if isinstance(files_value, dict) and files_value:
                extra_fixtures[json.dumps(args_value, sort_keys=True)] = files_value
    if not samples:
        if not extra_cases:
            return None, "no cases"
        first = extra_cases[0]
        if len(first) != len(params):
            return None, "unsupported values"
        fallback_types = unit.get("arg_types") or []
        inferred = []
        for index, arg in enumerate(first):
            t = type_name(arg)
            if index < len(fallback_types) and isinstance(fallback_types[index], str):
                fb = fallback_types[index]
                if t in ("list<unknown>", "map<unknown>", "option<unknown>") and fb.startswith(t.split("<")[0] + "<"):
                    t = fb
                elif tuple_parts(fb) is not None and isinstance(arg, list):
                    t = fb
            inferred.append(t)
        if any(t is None or t in ("list<unknown>", "map<unknown>", "option<unknown>") for t in inferred):
            return None, "mixed argument types"
        if not all(safe_value(tuple(arg) if tuple_parts(t) is not None and isinstance(arg, list) else arg) for arg, t in zip(first, inferred)):
            return None, "unsupported values"
        choices = [inferred]
        param_types = inferred
    elif any(t is None for t in param_types):
        fallback_types = ("i64", "str", "bool", "f64", "list<i64>", "list<str>", "list<bool>", "list<f64>", "map<str, i64>", "map<str, str>", "map<str, bool>", "map<str, f64>")
        if len(params) == 2:
            choices = [[first, second] for first in fallback_types for second in fallback_types]
        else:
            choices = [[t] * len(params) for t in fallback_types]
    else:
        choices = [param_types]
    best = None
    for choice in choices:
        if samples:
            sample_lists = [samples_for(t) for t in choice]
            if sample_lists:
                combos = list(itertools.product(*sample_lists))
                if len(combos) > 24:
                    step = max(1, len(combos) // 24)
                    combos = combos[::step][:24]
                defaults = []
                for index, param in enumerate(params):
                    default = param.default
                    if default is inspect.Parameter.empty or not safe_value(default):
                        continue
                    if index < len(choice):
                        btype = choice[index]
                        if type_name(default) == btype:
                            defaults.append((index, default))
                        elif btype.startswith("option<") and (default is None or type_name(default) == option_inner(btype)):
                            defaults.append((index, default))
                if defaults and combos:
                    extra_combos = []
                    for base in combos[:4]:
                        for index, default in defaults:
                            extra_combos.append(base[:index] + (default,) + base[index + 1:])
                    trailing_defaults = 0
                    default_indices = {index for index, _default in defaults}
                    for index in range(len(params) - 1, -1, -1):
                        if index in default_indices and params[index].kind not in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
                            trailing_defaults += 1
                        else:
                            break
                    if trailing_defaults:
                        for base in combos[:4]:
                            if len(base) == len(params):
                                for cut in range(1, trailing_defaults + 1):
                                    extra_combos.append(base[:len(params) - cut])
                    combos.extend(extra_combos)
            else:
                combos = [()]
        else:
            combos = []
        for case in extra_cases:
            combos.insert(0, tuple(case))
        def invoke_with_fixtures(values, fixtures):
            if not fixtures:
                return invoke(values)
            old_cwd = os.getcwd()
            with tempfile.TemporaryDirectory() as fixture_dir:
                for rel, content in fixtures.items():
                    target = Path(fixture_dir) / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if isinstance(content, dict) and "b64" in content:
                        target.write_bytes(base64.b64decode(content["b64"]))
                    elif isinstance(content, str):
                        target.write_text(content)
                    else:
                        target.write_text(str(content))
                os.chdir(fixture_dir)
                try:
                    return invoke(values)
                finally:
                    os.chdir(old_cwd)

        seen = set()
        records = []
        errors = []
        transitions = []
        file_effects = []
        skipped = 0
        for args in combos:
            if not isinstance(args, tuple):
                args = tuple(args)
            args = tuple(tuple(arg) if tuple_parts(t) is not None and isinstance(arg, list) else arg for arg, t in zip(args, choice))
            if len(args) > len(params):
                skipped += 1
                continue
            if len(args) < len(params):
                missing = params[len(args):]
                if any(entry.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD) or entry.default is inspect.Parameter.empty for entry in missing):
                    skipped += 1
                    continue
            if not scalar_args(args):
                skipped += 1
                continue
            key = json.dumps(args, sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            before_files = snapshot_project_files(project)
            try:
                raw_result = invoke_with_fixtures(args, extra_fixtures.get(key))
                if inspect.iscoroutine(raw_result):
                    import asyncio
                    raw_result = asyncio.run(raw_result)
                if inspect.isgenerator(raw_result) or inspect.isasyncgen(raw_result):
                    collected = []
                    for item in raw_result:
                        collected.append(item)
                        if len(collected) >= 1000:
                            break
                    raw_result = collected
                result = normalize_structured(raw_result)
                if snapshots:
                    before_state, after_state = snapshots.pop()
                    if before_state is not None and after_state is not None and before_state != after_state:
                        transitions.append({"args": list(args), "before": before_state, "after": after_state})
                effects = diff_file_effects(before_files, snapshot_project_files(project))
                if effects:
                    file_effects.append({"args": list(args), "effects": effects})
            except Exception as exc:
                effects = diff_file_effects(before_files, snapshot_project_files(project))
                if effects:
                    file_effects.append({"args": list(args), "effects": effects})
                kind = type(exc).__name__
                if safe_str(kind):
                    errors.append({"args": list(args), "error": kind})
                else:
                    skipped += 1
                continue
            result_type = type_name(result)
            if result_type is None or not safe_value(result):
                skipped += 1
                continue
            records.append({"args": list(args), "result": result, "result_type": result_type})
        score = len(records)
        if (records or errors) and (best is None or score > best[0]):
            best = (score, choice, records, errors, skipped)
        if score >= 2:
            break
    if best is None:
        return None, "no JSON-serializable calls"
    _score, arg_types, records, errors, skipped = best
    if not records:
        return None, "no scalar results"
    param_defaults = {}
    for index, entry in enumerate(params):
        default = entry.default
        if default is inspect.Parameter.empty or not safe_value(default):
            continue
        btype = arg_types[index]
        if btype.startswith("option<"):
            inner = option_inner(btype)
            if default is None or type_name(default) == inner:
                param_defaults[entry.name] = default
            continue
        if btype not in ("i64", "f64", "str", "bool"):
            continue
        if type_name(default) == btype:
            value = default
        elif btype == "f64" and isinstance(default, int) and not isinstance(default, bool):
            value = float(default)
        else:
            continue
        param_defaults[entry.name] = value
    for index, _param in enumerate(params):
        for record in records + errors:
            if index >= len(record["args"]):
                continue
            actual = type_name(record["args"][index])
            if actual != arg_types[index]:
                if str(arg_types[index]).startswith("option<") and actual in ("option<unknown>", option_inner(str(arg_types[index]))):
                    continue
                if arg_types[index] == "f64" and actual == "i64":
                    record["args"][index] = float(record["args"][index])
                elif str(arg_types[index]).startswith("list<") and actual == "list<unknown>":
                    continue
                elif str(arg_types[index]).startswith("map<") and actual == "map<unknown>":
                    continue
                else:
                    return None, "mixed argument types"
    unknown_results = ("list<unknown>", "map<unknown>", "option<unknown>")
    annotated_return = type_from_annotation(return_annotation)
    explicit_types = {record["result_type"] for record in records if record["result_type"] not in unknown_results}
    if annotated_return and annotated_return.startswith("option<"):
        return_type = annotated_return
    else:
        if explicit_types <= {"i64", "f64"} and "f64" in explicit_types:
            for record in records:
                if record["result_type"] == "i64":
                    record["result"] = float(record["result"])
                    record["result_type"] = "f64"
            explicit_types = {"f64"}
        if len(explicit_types) > 1:
            return None, "mixed return types"
        if explicit_types:
            return_type = explicit_types.pop()
            if any(record["result_type"] in unknown_results for record in records) and not return_type.startswith(("list<", "map<")):
                return None, "mixed return types"
        elif annotated_return and (annotated_return.startswith(("list<", "map<")) or tuple_parts(annotated_return) is not None):
            return_type = annotated_return
        else:
            return None, "no typed results"
    for record in records:
        record["result_type"] = return_type
    return {
        "params": [param.name for param in params],
        "arg_types": arg_types,
        "return_type": return_type,
        "param_defaults": param_defaults,
        "state_transitions": transitions,
        "file_effects": file_effects,
        "records": records,
        "errors": errors,
        "skipped": skipped,
        "backend": "python",
        "class": unit.get("class"),
        "method": unit.get("method"),
        "kind": unit.get("kind"),
    }, None


def _apply_determinism(pin_clock=False, seed=None, env=None, clock=1704067200.0):
    import datetime as _datetime
    import random as _random
    import time as _time
    if pin_clock:
        _time.time = lambda: clock
        _time.time_ns = lambda: int(clock * 1_000_000_000)
        class _FixedDateTime(_datetime.datetime):
            @classmethod
            def now(cls, tz=None):
                base = cls.fromtimestamp(clock)
                return base if tz is None else base.astimezone(tz)
            @classmethod
            def utcnow(cls):
                return cls.fromtimestamp(clock, _datetime.timezone.utc).replace(tzinfo=None)
            @classmethod
            def today(cls):
                return cls.fromtimestamp(clock)
        _datetime.datetime = _FixedDateTime
    if seed is not None:
        _random.seed(seed)
    for key, value in (env or {}).items():
        os.environ[str(key)] = str(value)


class _RecorderTimeout(BaseException):
    pass


def _descendant_pids(root):
    children = {}
    if Path("/proc").is_dir():
        try:
            entries = os.listdir("/proc")
        except OSError:
            entries = []
        for entry in entries:
            if not entry.isdigit():
                continue
            try:
                stat = Path(f"/proc/{entry}/stat").read_text()
            except OSError:
                continue
            parts = stat.rsplit(")", 1)[-1].split()
            if len(parts) > 1:
                children.setdefault(int(parts[1]), []).append(int(entry))
    else:
        try:
            import subprocess
            listing = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            listing = ""
        for line in listing.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
                children.setdefault(int(parts[1]), []).append(int(parts[0]))
    pids = []
    stack = list(children.get(root, []))
    while stack:
        pid = stack.pop()
        pids.append(pid)
        stack.extend(children.get(pid, []))
    return pids


def _recorder_timeout_handler(signum, frame):
    for pid in _descendant_pids(os.getpid()):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    raise _RecorderTimeout()


def python_worker_main(config_path):
    config = json.loads(Path(config_path).read_text())
    _apply_determinism(bool(config.get("pin_clock")), config.get("seed"), config.get("env"))
    project = Path(config["project"])
    unit_timeout = config.get("unit_timeout")
    timed = bool(unit_timeout) and hasattr(signal, "SIGALRM")
    if timed:
        signal.signal(signal.SIGALRM, _recorder_timeout_handler)
    out = {"infos": {}, "reasons": {}}
    for unit in config.get("units", []):
        try:
            if timed:
                signal.alarm(max(1, int(round(unit_timeout))))
            info, reason = record_unit(project, unit, config.get("extra") or {}, samples=config.get("samples", True))
        except _RecorderTimeout:
            info, reason = None, f"recorder timed out after {unit_timeout}s"
        except BaseException as error:
            info, reason = None, f"recorder error: {type(error).__name__}"
        finally:
            if timed:
                signal.alarm(0)
        if info is None:
            out["reasons"][unit["key"]] = reason or "unknown"
        else:
            out["infos"][unit["key"]] = info
    Path(config["result"]).write_text(json.dumps(out))


def record_python_units(project, units, extra, timeout=60, samples=True, pin_clock=False, seed=None, env=None):
    if not units:
        return {}, {}
    state_dir = project / STATE_DIR
    state_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=state_dir) as tmp:
        tmp_path = Path(tmp)
        config_path = tmp_path / "config.json"
        result_path = tmp_path / "result.json"
        config_path.write_text(json.dumps({
            "project": str(project),
            "units": units,
            "extra": extra,
            "samples": samples,
            "pin_clock": bool(pin_clock),
            "seed": seed,
            "env": env or {},
            "unit_timeout": timeout,
            "result": str(result_path),
        }))
        file_dir = str(REPO_ROOT)
        script = (
            "import sys; sys.path.insert(0, "
            + repr(file_dir)
            + "); import blood_anything as ba; ba.python_worker_main(sys.argv[1])"
        )
        completed = run_command([sys.executable, "-c", script, str(config_path)], project, timeout * (len(units) + 1) + 10)
        if completed.returncode != 0 or not result_path.exists():
            detail = (completed.stdout + completed.stderr).strip()[-2000:]
            raise SystemExit(f"python recorder failed: {detail or completed.returncode}")
        data = json.loads(result_path.read_text())
    return data.get("infos", {}), data.get("reasons", {})
