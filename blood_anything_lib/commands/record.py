"""Generated module: commands.record (split from blood_anything.py)."""
from pathlib import Path
import argparse
import contextlib
import copy
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from blood_anything_lib.commands.analysis import (cmd_history, confidence_payload, coverage_payload, filter_coverage_by_language, load_rules)
from blood_anything_lib.compiler import (blood_bin, build_ir, check_compiler, compiler_metadata, diagnostics_by_category, parse_diagnostics, stdlib_changes, stdlib_profile)
from blood_anything_lib.config import (BLOOD_BACKEND_VERSION, KNOWN_LIMITATIONS, NAMESPACE, SCHEMA, STATE_DIR, STATE_FILE, __version__)
from blood_anything_lib.gate.runner import (run_gate, wasm_target_checks)
from blood_anything_lib.gate.tests import (prepare, stale_units, unported_units, write_tests)
from blood_anything_lib.profiling import (profile_hot)
from blood_anything_lib.recorders.adapter import (adapter_command, generic_units, record_adapter_meta, record_generic)
from blood_anything_lib.recorders.bash import (discover_bash_units, record_bash_units)
from blood_anything_lib.recorders.c import (discover_c_units, discover_cpp_units, record_c_units, record_cpp_units)
from blood_anything_lib.recorders.curated import (CURATED_BACKENDS, _curated_tool, discover_curated_units, record_curated_units)
from blood_anything_lib.recorders.go import (discover_go_units, record_go_units)
from blood_anything_lib.recorders.java import (discover_java_units, record_java_units)
from blood_anything_lib.recorders.js import (discover_js_units, record_js_units, scan_js_units)
from blood_anything_lib.recorders.lua import (discover_lua_units, record_lua_units)
from blood_anything_lib.recorders.perl_awk import (discover_awk_units, discover_perl_units, record_awk_units, record_perl_units)
from blood_anything_lib.recorders.python import (record_python_units)
from blood_anything_lib.recorders.ruby import (discover_ruby_units, record_ruby_units)
from blood_anything_lib.recorders.rust import (discover_rust_units, record_rust_units)
from blood_anything_lib.scan import (discover_units)
from blood_anything_lib.state import (ensure_state, load_extra, load_state, new_state, save_state, write_text)
from blood_anything_lib.utils import (_parse_env_pairs, write_json_out)


def cmd_ir(args):
    project = Path(args.project).resolve()
    state = load_state(project)
    print(json.dumps(build_ir(state), indent=2, sort_keys=True))
    return 0


def cmd_upgrade(args):
    project = Path(args.project).resolve()
    state_path = project / STATE_DIR / STATE_FILE
    port_path = project / "blood/port.blood"
    tests_path = project / "blood/port_tests.blood"
    report = {
        "project": str(project),
        "tool_version": __version__,
        "backend_version": BLOOD_BACKEND_VERSION,
        "compiler": {"current": None, "recorded": None, "supported": False},
        "compile": {"ok": False, "diagnostics": [], "categories": diagnostics_by_category([]), "repaired": False},
        "behavior": {"run": False, "passed": False},
        "stale": [],
        "unported": [],
        "unsupported_constructs": {},
        "stdlib": {"recorded_profile": None, "current_profile": None, "changes": []},
        "wasm": {},
        "ir_version": 1,
        "known_limitations": list(KNOWN_LIMITATIONS),
        "preserved_previous": False,
        "passed": False,
    }

    def finish():
        report_dir = project / STATE_DIR
        if report_dir.exists():
            (report_dir / "compatibility-report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        if getattr(args, "json", False):
            print(json.dumps(report, indent=2, sort_keys=True))
        else:
            print(f"compiler: current {report['compiler']['current'] or 'unknown'}, recorded {report['compiler']['recorded'] or 'unknown'}")
            print(f"compile: {'ok' if report['compile']['ok'] else 'failed'}" + (" (repaired)" if report["compile"]["repaired"] else ""))
            for item in report["compile"]["diagnostics"]:
                print(f"  {item['category']}: {item['file']}:{item['line']}:{item['column']} {item['message']}")
            if report["behavior"].get("run"):
                print(f"behavioral tests: {'passed' if report['behavior']['passed'] else 'failed'}")
            elif report["behavior"].get("reason"):
                print(f"behavioral tests: skipped ({report['behavior']['reason']})")
            if report["preserved_previous"]:
                print("previous migration preserved")
        return 0 if report["passed"] else 1

    try:
        state = load_state(project)
    except SystemExit as error:
        print(f"upgrade failed: {error}")
        return 1
    if state.get("schema") != SCHEMA:
        print(f"upgrade failed: state schema {state.get('schema')} is old; run transfuse --refresh")
        return 1
    report["compiler"]["recorded"] = (state.get("compiler") or {}).get("version")
    report["stale"] = stale_units(project, state)
    report["unsupported_constructs"] = state.get("skipped", {})
    if not port_path.exists():
        print("upgrade failed: blood/port.blood missing")
        report["compile"]["diagnostics"] = []
        return finish()
    try:
        compiler = check_compiler()
    except BaseException as error:
        report["compile"]["diagnostics"] = []
        report["behavior"] = {"run": False, "passed": False, "reason": "unsupported_compiler"}
        report["error"] = str(error)
        return finish()
    report["compiler"]["current"] = compiler
    report["compiler"]["supported"] = True
    recorded_version = report["compiler"]["recorded"]
    report["stdlib"] = {
        "recorded_profile": (state.get("compiler") or {}).get("stdlib_profile"),
        "current_profile": compiler_metadata()["stdlib_profile"],
        "changes": stdlib_changes(recorded_version, compiler),
    }
    originals = {}
    for path in (port_path, tests_path, state_path):
        originals[path] = path.read_text() if path.exists() else None

    def restore():
        changed = False
        for path, content in originals.items():
            current = path.read_text() if path.exists() else None
            if content is None:
                if path.exists():
                    path.unlink()
                    changed = True
            elif current != content:
                path.write_text(content)
                changed = True
        return changed

    port_text = port_path.read_text()
    state_before = copy.deepcopy(state)

    def run_check():
        try:
            completed = subprocess.run([blood_bin(), "check"], cwd=project / "blood", capture_output=True, text=True, timeout=args.timeout)
        except subprocess.TimeoutExpired:
            return 1, "blood check timed out"
        return completed.returncode, (completed.stdout + completed.stderr).strip()

    code, output = run_check()
    diagnostics = parse_diagnostics(output, port_text, state) if code != 0 else []
    compile_ok = code == 0
    repaired = False
    if not compile_ok and getattr(args, "repair", False):
        for _ in range(3):
            fixed = re.sub(r"\blet\s+mut\s+", "let ", port_text)
            if fixed == port_text:
                break
            port_path.write_text(fixed)
            port_text = fixed
            repaired = True
            code, output = run_check()
            diagnostics = parse_diagnostics(output, port_text, state) if code != 0 else []
            compile_ok = code == 0
            if compile_ok:
                break
    report["compile"] = {
        "ok": compile_ok,
        "diagnostics": diagnostics,
        "categories": diagnostics_by_category(diagnostics),
        "repaired": repaired,
    }
    unported = unported_units(port_text, state)
    report["unported"] = [key for key, _reason in unported]
    if compile_ok and unported:
        report["behavior"] = {"run": False, "passed": False, "reason": "unported_units"}
    elif compile_ok:
        import contextlib
        import io
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            gate_code = run_gate(project, state, timeout=args.timeout, held_out=args.held_out, seed=args.seed, as_json=True, wasm=bool(getattr(args, "wasm", False)))
        try:
            gate_report = json.loads(buffer.getvalue())
        except json.JSONDecodeError:
            gate_report = {"passed": False, "reason": "invalid_gate_output"}
        behavior = {
            "run": True,
            "passed": gate_code == 0 and bool(gate_report.get("passed")),
            "seed": args.seed,
            "held_out": args.held_out,
            "tests": gate_report.get("tests"),
            "reason": gate_report.get("reason"),
        }
        report["behavior"] = behavior
        if getattr(args, "wasm", False):
            report["wasm"] = wasm_target_checks(project, args.timeout)
            if not all(item.get("ok") for item in report["wasm"].values()):
                behavior["passed"] = False
                behavior["reason"] = "wasm_target_failed"
        if not behavior["passed"]:
            restore()
            report["preserved_previous"] = True
    else:
        restore()
        report["preserved_previous"] = True
        report["compile"]["repaired"] = False
    if compile_ok and report["behavior"]["passed"]:
        # run_gate saved state/last-good; keep repaired port/tests, save updated compiler provenance
        current_state = load_state(project)
        ensure_state(current_state)
        current_state["compiler"] = compiler_metadata()
        save_state(project, current_state)
        report["passed"] = True
    elif repaired and not report["passed"] and not report["preserved_previous"]:
        restore()
        report["preserved_previous"] = True
    return finish()


def cmd_doctor(args):
    blood = blood_bin()
    version = subprocess.run([blood, "--version"], capture_output=True, text=True).stdout.strip()
    node = shutil.which("node")
    node_version = None
    typescript = None
    if node:
        node_version = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip()
        parts = node_version.lstrip("v").split(".")
        try:
            ts_supported = (int(parts[0]), int(parts[1])) >= (22, 18)
        except (IndexError, ValueError):
            ts_supported = False
        typescript = "native type stripping available" if ts_supported else "needs Node 22.18+"
    cc = shutil.which("cc") or shutil.which("gcc")
    cpp = shutil.which("g++") or shutil.which("clang++")
    go = shutil.which("go")
    rustc = shutil.which("rustc")
    ruby = shutil.which("ruby")
    bash = shutil.which("bash")
    javac = shutil.which("javac")
    java = shutil.which("java")
    lua = shutil.which("lua") or shutil.which("lua5.4") or shutil.which("lua5.3")
    perl = shutil.which("perl")

    def probe_version(command, args=None):
        if not command:
            return None
        try:
            completed = subprocess.run([command] + list(args or ["--version"]), capture_output=True, text=True, timeout=10)
            text = (completed.stdout or completed.stderr).strip().splitlines()
            return text[0].strip() if text else None
        except (OSError, subprocess.SubprocessError):
            return None

    toolchains = {
        "python": {"path": sys.executable, "version": sys.version.split()[0]},
        "javascript": {"path": node, "version": node_version},
        "typescript": {"path": node, "version": node_version, "available": bool(typescript and "available" in typescript)},
        "go": {"path": go, "version": probe_version(go, ["version"])},
        "c": {"path": cc, "version": probe_version(cc)},
        "cpp": {"path": cpp, "version": probe_version(cpp)},
        "rust": {"path": rustc, "version": probe_version(rustc)},
        "ruby": {"path": ruby, "version": probe_version(ruby, ["--version"])},
        "java": {"path": javac, "runtime": java, "version": probe_version(javac, ["-version"])},
        "bash": {"path": bash, "version": probe_version(bash, ["--version"])},
        "lua": {"path": lua, "version": probe_version(lua, ["-v"])},
        "perl": {"path": perl, "version": probe_version(perl, ["-v"])},
    }
    for name in ("php", "csharp", "kotlin", "swift", "powershell"):
        tool_names = _curated_tool(name)
        path = next((shutil.which(tool) for tool in tool_names if shutil.which(tool)), None)
        toolchains[name] = {"path": path, "version": probe_version(path, ["--version"] if name != "powershell" else ["-Version"]), "available": bool(path)}
    toolchain_available = sorted(name for name, info in toolchains.items() if info.get("path") and info.get("available", True))
    toolchain_missing = sorted(name for name in toolchains if name not in toolchain_available)
    git = shutil.which("git")
    git_version = None
    if git:
        git_version = subprocess.run([git, "--version"], capture_output=True, text=True).stdout.strip()
    compiler = {"supported": False}
    code = 1
    try:
        supported = check_compiler()
        compiler = {"supported": True, "version": supported, "backend": BLOOD_BACKEND_VERSION, "stdlib_profile": stdlib_profile(supported)["text_push_i64"]}
        code = 0
    except BaseException as error:
        compiler = {"supported": False, "error": str(error)}
    report = {
        "tool_version": __version__,
        "blood": blood,
        "version": version,
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "node": {"path": node, "version": node_version, "typescript": typescript} if node else None,
        "git": {"path": git, "version": git_version} if git else None,
        "cc": cc,
        "compiler": compiler,
        "toolchains": toolchains,
        "toolchain_summary": {"available": toolchain_available, "missing": toolchain_missing},
    }
    out = getattr(args, "out", None)
    if out:
        out_path = Path(out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        if not getattr(args, "json", False):
            print(f"wrote doctor: {out_path}")
    if getattr(args, "json", False):
        print(json.dumps(report, indent=2, sort_keys=True))
        return code
    print(f"blood: {blood}")
    print(version)
    print(f"blood-anything: {__version__}")
    print(f"python: {sys.version.split()[0]}")
    print(f"platform: {sys.platform}")
    if node:
        print(f"node: {node_version} ({node})")
        print(f"typescript: {typescript}")
    else:
        print("node: not found (needed for JavaScript projects)")
    print(f"git: {git_version} ({git})" if git else "git: not found (optional)")
    print(f"cc: {cc}" if cc else "cc: not found (needed for C host bridge builds)")
    for name, info in toolchains.items():
        if name in ("python", "javascript", "typescript"):
            continue
        if info["path"]:
            print(f"{name}: {info['path']} ({info.get('version') or 'version unknown'})")
        else:
            print(f"{name}: not found (built-in {name} backend unavailable)")
    missing_text = f", missing: {', '.join(toolchain_missing)}" if toolchain_missing else ""
    print(f"toolchains: {len(toolchain_available)}/{len(toolchains)} available{missing_text}")
    if compiler["supported"]:
        print(f"compiler check: supported ({compiler['version']}, backend {compiler['backend']}, stdlib profile {compiler['stdlib_profile']})")
    else:
        print(f"compiler check: unsupported ({compiler['error']})")
    return code


def record_one(project, unit, extra, adapter=None, timeout=60):
    if str(unit["file"]).endswith((".js", ".mjs", ".ts", ".mts")):
        infos, reasons = record_js_units(project, extra, timeout, only={unit["key"]})
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    if str(unit["file"]).endswith(".go") and not (adapter and "arg_types" in unit):
        infos, reasons = record_go_units(project, extra, timeout, only={unit["key"]})
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    if str(unit["file"]).endswith(".c") and not (adapter and "arg_types" in unit):
        infos, reasons = record_c_units(project, extra, timeout, only={unit["key"]})
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    if str(unit["file"]).endswith(".rs") and not (adapter and "arg_types" in unit):
        infos, reasons = record_rust_units(project, extra, timeout, only={unit["key"]})
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    if str(unit["file"]).endswith(".rb"):
        infos, reasons = record_ruby_units(project, extra, timeout, only={unit["key"]})
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    if str(unit["file"]).endswith((".cpp", ".cc", ".cxx")):
        infos, reasons = record_cpp_units(project, extra, timeout, only={unit["key"]})
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    if str(unit["file"]).endswith(".java"):
        infos, reasons = record_java_units(project, extra, timeout, only={unit["key"]})
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    if str(unit["file"]).endswith((".sh", ".bash")):
        infos, reasons = record_bash_units(project, extra, timeout, only={unit["key"]})
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    if str(unit["file"]).endswith(".lua"):
        infos, reasons = record_lua_units(project, extra, timeout, only={unit["key"]})
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    if str(unit["file"]).endswith((".pl", ".pm")):
        infos, reasons = record_perl_units(project, extra, timeout, only={unit["key"]})
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    if adapter and "arg_types" in unit:
        infos, reasons = record_generic(project, adapter, extra, only=unit["key"], timeout=timeout)
        if unit["key"] in infos:
            return infos[unit["key"]], None
        return None, reasons.get(unit["key"], "not found")
    infos, reasons = record_python_units(project, [unit], extra, timeout)
    if unit["key"] in infos:
        return infos[unit["key"]], None
    return None, reasons.get(unit["key"], "not found")


def cmd_bleed(args):
    project = Path(args.project).resolve()
    state_path = project / STATE_DIR / STATE_FILE
    if state_path.exists():
        state = json.loads(state_path.read_text())
        if state.get("schema") != SCHEMA:
            if not args.refresh:
                raise SystemExit(f"state schema {state.get('schema')} is old; run `blood-anything transfuse {project} --refresh`")
            state = {"schema": SCHEMA, "tool_version": __version__, "mode": "bleed", "adapter": None, "units": state.get("units", {}), "skipped": {}}
    else:
        state = new_state("bleed")
    extra = load_extra(project, args.inputs)
    timeout = args.timeout
    adapter = adapter_command(project, getattr(args, "adapter", None))
    if args.unit:
        module, _, func = args.unit.partition(":")
        matches = [u for u in discover_units(project) if u["module"] == module and u["func"] == func]
        for file_unit in discover_js_units(project):
            if file_unit["module"] == module:
                matches.append({**file_unit, "key": f"{module}:{func}", "func": func})
        for go_unit in discover_go_units(project):
            if go_unit["key"] == args.unit:
                matches.append(go_unit)
        for c_unit in discover_c_units(project):
            if c_unit["key"] == args.unit:
                matches.append(c_unit)
        for rust_unit in discover_rust_units(project):
            if rust_unit["key"] == args.unit:
                matches.append(rust_unit)
        for ruby_unit in discover_ruby_units(project):
            if ruby_unit["key"] == args.unit:
                matches.append(ruby_unit)
        for cpp_unit in discover_cpp_units(project):
            if cpp_unit["key"] == args.unit:
                matches.append(cpp_unit)
        for java_unit in discover_java_units(project):
            if java_unit["key"] == args.unit:
                matches.append(java_unit)
        for bash_unit in discover_bash_units(project):
            if bash_unit["key"] == args.unit:
                matches.append(bash_unit)
        for lua_unit in discover_lua_units(project):
            if lua_unit["key"] == args.unit:
                matches.append(lua_unit)
        for perl_unit in discover_perl_units(project):
            if perl_unit["key"] == args.unit:
                matches.append(perl_unit)
        if not matches and adapter:
            matches = [u for u in generic_units(project, adapter, timeout) if u["key"] == args.unit]
        if not matches:
            raise SystemExit(f"unit not found: {args.unit}")
        unit = matches[0]
    else:
        unit = profile_hot(project, args.workload, timeout)
    if unit["key"] in state["units"] and not args.refresh and not args.inputs:
        if getattr(args, "json", False):
            print(json.dumps({"key": unit["key"], "already_prepared": True, "tool_version": __version__}, indent=2, sort_keys=True))
        else:
            print(f"{unit['key']} already prepared")
        return 0
    info, reason = record_one(project, unit, extra, adapter, timeout)
    if info is None:
        raise SystemExit(f"cannot record {unit['key']}: {reason}")
    if adapter:
        record_adapter_meta(project, state, adapter)
    prepare(project, state, unit, info)
    save_state(project, state)
    entry = state["units"][unit["key"]]
    fn = entry["blood_fn"]
    if getattr(args, "json", False):
        print(json.dumps({
            "key": unit["key"],
            "blood_fn": fn,
            "cases": len(info["records"]),
            "errors": len(info.get("errors", [])),
            "skipped": info.get("skipped", 0),
            "port": str(project / "blood/port.blood"),
            "tool_version": __version__,
            "tests": str(project / "blood/port_tests.blood"),
        }, indent=2, sort_keys=True))
        return 0
    print(f"bled {unit['key']} ({len(info['records'])} cases, {len(info.get('errors', []))} errors, {info['skipped']} skipped)")
    print(f"port:  {project / 'blood/port.blood'}")
    print(f"tests: {project / 'blood/port_tests.blood'}")
    print(f"next: fill {fn} in blood/port.blood, then run blood-anything gate {project}")
    return 0


_TEST_CAPTURE_SITECUSTOMIZE = r"""import atexit, json, os, random, sys, time
_cfg_path = os.environ.get("BA_TEST_CAPTURE_CONFIG")
if _cfg_path:
    try:
        with open(_cfg_path, encoding="utf-8") as _f:
            _cfg = json.load(_f)
    except Exception:
        _cfg = {}
    if _cfg.get("pin_clock"):
        _fixed = float(_cfg.get("clock", 1704067200.0))
        time.time = lambda: _fixed
        time.time_ns = lambda: int(_fixed * 1000000000)
        import datetime as _dt
        class _FixedDateTime(_dt.datetime):
            @classmethod
            def now(cls, tz=None):
                base = cls.fromtimestamp(_fixed)
                return base if tz is None else base.astimezone(tz)
            @classmethod
            def utcnow(cls):
                return cls.fromtimestamp(_fixed, _dt.timezone.utc).replace(tzinfo=None)
            @classmethod
            def today(cls):
                return cls.fromtimestamp(_fixed)
        _dt.datetime = _FixedDateTime
    if _cfg.get("seed") is not None:
        random.seed(_cfg.get("seed"))
    for _key, _value in (_cfg.get("env") or {}).items():
        os.environ[str(_key)] = str(_value)
    _log = open(_cfg["python_log"], "a", encoding="utf-8")
    _targets = {(os.path.realpath(t["file"]), t["qualname"]): t["key"] for t in _cfg.get("python_targets", [])}
    _active = {}
    _cache = {}
    def _safe(value, depth=0):
        if depth > 8:
            raise ValueError("too deep")
        if value is None or isinstance(value, (bool, int, float, str)):
            return value
        if isinstance(value, (list, tuple)):
            return [_safe(item, depth + 1) for item in value]
        if isinstance(value, dict):
            out = {}
            for key, item in value.items():
                if not isinstance(key, str):
                    raise ValueError("non-string key")
                out[key] = _safe(item, depth + 1)
            return out
        raise ValueError("unsupported")
    def _profile(frame, event, arg):
        code = frame.f_code
        if event == "call":
            marker = (code.co_filename, code.co_name)
            if marker in _cache:
                key = _cache[marker]
            elif code.co_flags & 0x04 or code.co_flags & 0x08:
                _cache[marker] = None
                key = None
            else:
                key = _targets.get((os.path.realpath(code.co_filename), getattr(code, "co_qualname", code.co_name)))
                _cache[marker] = key
            if key:
                try:
                    names = list(code.co_varnames[:code.co_argcount + code.co_kwonlyargcount])
                    values = [frame.f_locals.get(name) for name in names]
                    if names and names[0] in ("self", "cls"):
                        values = values[1:]
                    _active[id(frame)] = (key, _safe(values))
                except Exception:
                    pass
        elif event == "return":
            item = _active.pop(id(frame), None)
            if item:
                try:
                    _log.write(json.dumps({"unit": item[0], "args": item[1], "result": _safe(arg)}) + "\n")
                    _log.flush()
                except Exception:
                    pass
        elif event == "exception":
            _active.pop(id(frame), None)
    sys.setprofile(_profile)
    atexit.register(lambda: (sys.setprofile(None), _log.close()))
"""


_TEST_CAPTURE_NODE = r"""const fs = require("fs"), path = require("path"), Module = require("module");
let fileURLToPath = null;
try { fileURLToPath = require("node:url").fileURLToPath; } catch (e) {}
let cfg = {};
try { cfg = JSON.parse(fs.readFileSync(process.env.BA_TEST_CAPTURE_CONFIG, "utf8")); } catch (e) {}
if (cfg.pin_clock) {
  const clockMs = Math.floor(cfg.clock * 1000);
  Date.now = () => clockMs;
  const OriginalDate = Date;
  global.Date = class extends OriginalDate {
    constructor(...args) { if (args.length === 0) super(clockMs); else super(...args); }
    static now() { return clockMs; }
  };
}
if (cfg.seed !== null && cfg.seed !== undefined) {
  let state = (Number(cfg.seed) >>> 0) || 1;
  Math.random = () => { state = (1664525 * state + 1013904223) >>> 0; return state / 4294967296; };
}
for (const [k, v] of Object.entries(cfg.env || {})) process.env[k] = String(v);
const log = cfg.node_log ? fs.createWriteStream(cfg.node_log, { flags: "a" }) : null;
function safe(value) {
  if (value === undefined) return null;
  return JSON.parse(JSON.stringify(value));
}
function logEntry(unitKey, args, result) {
  try { if (log) log.write(JSON.stringify({ unit: unitKey, args: safe(args), result: safe(result) }) + "\n"); } catch (e) {}
}
globalThis.__baLog = logEntry;
function wrap(obj, name, key) {
  if (!obj || typeof obj[name] !== "function" || obj[name].__ba_capture) return;
  const original = obj[name];
  const wrapped = function (...args) {
    const result = original.apply(this, args);
    logEntry(key, args, result);
    return result;
  };
  try { wrapped.__ba_capture = true; obj[name] = wrapped; } catch (e) {}
}
const targets = cfg.node_targets || [];
const byFile = {};
for (const target of targets) {
  const file = path.resolve(target.file);
  if (!byFile[file]) byFile[file] = [];
  byFile[file].push(target);
}
const originalLoad = Module._load;
Module._load = function (request, parent, isMain) {
  const mod = originalLoad.apply(this, arguments);
  let resolved = "";
  try { resolved = path.resolve(Module._resolveFilename(request, parent, isMain)); } catch (e) {}
  for (const target of (byFile[resolved] || [])) {
    wrap(mod.exports, target.func, target.key);
    wrap(mod.exports && mod.exports.default, target.func, target.key);
  }
  return mod;
};
if (typeof Module.registerHooks === "function" && fileURLToPath) {
  Module.registerHooks({
    load(url, context, nextLoad) {
      const out = nextLoad(url, context);
      let filename = "";
      try { if (url.startsWith("file:")) filename = path.resolve(fileURLToPath(url)); } catch (e) {}
      const fileTargets = byFile[filename] || [];
      if (!fileTargets.length || !out || !out.source) return out;
      let source = String(out.source);
      const names = fileTargets.map(t => t.func);
      const byName = Object.fromEntries(fileTargets.map(t => [t.func, t]));
      const escaped = names.map(n => n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|");
      const pattern = new RegExp("export\\s+(async\\s+)?function\\s+(" + escaped + ")\\s*\\(", "g");
      const wrappers = [];
      if (pattern.test(source)) {
        source = source.replace(pattern, (match, asyncFlag, name) => {
          wrappers.push({ name, asyncFlag: Boolean(asyncFlag), key: byName[name].key });
          return "function __ba_orig_" + name + "(";
        });
        for (const wrapper of wrappers) {
          source += "\nexport " + (wrapper.asyncFlag ? "async " : "") + "function " + wrapper.name + "(...__ba_args) { const __ba_r = " + (wrapper.asyncFlag ? "await " : "") + "__ba_orig_" + wrapper.name + "(...__ba_args); globalThis.__baLog(" + JSON.stringify(wrapper.key) + ", __ba_args, __ba_r); return __ba_r; }\n";
        }
        return Object.assign({}, out, { source });
      }
      return out;
    }
  });
}
"""


def capture_cases_from_tests(project, python_units, js_units, args, base_extra=None):
    workload = getattr(args, "workload", None) or []
    command = list(workload) if workload else shlex.split(getattr(args, "test_command", None) or "")
    if not command:
        raise SystemExit("from-tests requires a test command after --")
    timeout = float(getattr(args, "timeout", 60))
    pin_clock = bool(getattr(args, "pin_clock", False))
    seed = getattr(args, "seed", None)
    extra_env = _parse_env_pairs(getattr(args, "env", None) or [])
    py_targets = []
    for unit in python_units:
        if unit.get("class") or not str(unit.get("file", "")).endswith(".py"):
            continue
        py_targets.append({"file": str((project / unit["file"]).resolve()), "qualname": unit["func"], "key": unit["key"]})
    node_targets = []
    try:
        js_scan = scan_js_units(project)
    except Exception:
        js_scan = []
    for unit in js_scan:
        if "." in str(unit.get("func", "")):
            continue
        node_targets.append({"file": str((project / unit["file"]).resolve()), "func": unit["func"], "key": unit["key"]})
    (project / STATE_DIR).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=project / STATE_DIR) as tmp:
        hook_dir = Path(tmp)
        (hook_dir / "sitecustomize.py").write_text(_TEST_CAPTURE_SITECUSTOMIZE)
        (hook_dir / "capture.cjs").write_text(_TEST_CAPTURE_NODE)
        runs = []
        exit_codes = []
        for run_index in (1, 2):
            py_log = hook_dir / f"python-{run_index}.jsonl"
            node_log = hook_dir / f"node-{run_index}.jsonl"
            cfg = {
                "python_log": str(py_log), "node_log": str(node_log),
                "python_targets": py_targets, "node_targets": node_targets,
                "pin_clock": pin_clock, "seed": seed, "env": extra_env, "clock": 1704067200.0,
            }
            cfg_path = hook_dir / f"config-{run_index}.json"
            cfg_path.write_text(json.dumps(cfg))
            env = os.environ.copy()
            env.update(extra_env)
            env["BA_TEST_CAPTURE_CONFIG"] = str(cfg_path)
            python_path = env.get("PYTHONPATH")
            env["PYTHONPATH"] = str(hook_dir) + (os.pathsep + python_path if python_path else "")
            current_node = env.get("NODE_OPTIONS", "")
            env["NODE_OPTIONS"] = (current_node + " " if current_node else "") + "--require " + json.dumps(str(hook_dir / "capture.cjs"))
            if pin_clock:
                env["BLOOD_PIN_CLOCK"] = "1"
            if seed is not None:
                env["BLOOD_SEED"] = str(seed)
            try:
                completed = subprocess.run(command, cwd=project, env=env, capture_output=True, text=True, timeout=timeout)
                exit_codes.append(completed.returncode)
            except subprocess.TimeoutExpired:
                exit_codes.append(124)
            entries = []
            for log_path in (py_log, node_log):
                if log_path.exists():
                    for line in log_path.read_text().splitlines():
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            entries.append(json.loads(line))
                        except json.JSONDecodeError:
                            pass
            runs.append(entries)
        by_key = []
        for entries in runs:
            mapping = {}
            for entry in entries:
                unit = entry.get("unit")
                if not isinstance(unit, str):
                    continue
                args_key = json.dumps(entry.get("args"), sort_keys=True)
                mapping.setdefault(unit, {})[args_key] = {"args": entry.get("args"), "result": json.dumps(entry.get("result"), sort_keys=True)}
            by_key.append(mapping)
        stable = {}
        unstable = []
        all_units = set(by_key[0]) | set(by_key[1])
        for unit in sorted(all_units):
            first = by_key[0].get(unit, {})
            second = by_key[1].get(unit, {})
            for args_key in sorted(set(first) | set(second)):
                one = first.get(args_key)
                two = second.get(args_key)
                args_value = (one or two)["args"]
                if one and two and one["result"] == two["result"]:
                    stable.setdefault(unit, []).append(args_value)
                else:
                    unstable.append({"unit": unit, "args": args_value, "run_results": [one["result"] if one else None, two["result"] if two else None]})
        merged = copy.deepcopy(base_extra or {})
        for unit, cases in stable.items():
            existing = merged.setdefault(unit, [])
            seen = {json.dumps(item.get("args") if isinstance(item, dict) else item, sort_keys=True) for item in existing}
            for case_args in cases:
                marker = json.dumps(case_args, sort_keys=True)
                if marker not in seen:
                    existing.append({"args": case_args})
                    seen.add(marker)
        summary = {
            "command": command,
            "runs": 2,
            "test_exit_codes": exit_codes,
            "captured": sum(len(first) for first in by_key),
            "stable": sum(len(value) for value in stable.values()),
            "quarantined": len(unstable),
            "pin_clock": pin_clock,
            "seed": seed,
            "units": sorted(stable),
        }
        quarantine_path = project / STATE_DIR / "quarantine.json"
        write_text(quarantine_path, json.dumps({"schema": 1, "summary": summary, "unstable": unstable}, indent=2, sort_keys=True) + "\n")
        if summary["captured"] == 0:
            raise SystemExit("from-tests captured no test calls; check the test command and project functions")
        return merged, summary


def cmd_transfuse(args):
    project = Path(args.project).resolve()
    state_path = project / STATE_DIR / STATE_FILE
    if state_path.exists():
        state = json.loads(state_path.read_text())
        if state.get("schema") != SCHEMA:
            if not args.refresh:
                raise SystemExit(f"state schema {state.get('schema')} is old; run `blood-anything transfuse {project} --refresh`")
            state = {"schema": SCHEMA, "tool_version": __version__, "mode": "transfuse", "adapter": state.get("adapter"), "units": state.get("units", {}), "skipped": {}}
        state["mode"] = "transfuse"
    else:
        state = new_state("transfuse")
    ensure_state(state)
    extra = load_extra(project, args.inputs)
    timeout = args.timeout
    update_existing = args.refresh or bool(args.inputs) or bool(getattr(args, "from_tests", False))
    units = discover_units(project)
    js_units = discover_js_units(project)
    pin_env = _parse_env_pairs(getattr(args, "env", None) or [])
    test_capture = None
    if getattr(args, "from_tests", False):
        extra, test_capture = capture_cases_from_tests(project, units, js_units, args, extra)
        state["test_capture"] = test_capture
    go_units = discover_go_units(project)
    c_units = discover_c_units(project)
    rust_units = discover_rust_units(project)
    ruby_units = discover_ruby_units(project)
    cpp_units = discover_cpp_units(project)
    java_units = discover_java_units(project)
    bash_units = discover_bash_units(project)
    lua_units = discover_lua_units(project)
    perl_units = discover_perl_units(project)
    awk_units = discover_awk_units(project)
    curated_units = {lang: discover_curated_units(project, lang) for lang in CURATED_BACKENDS}
    adapter = adapter_command(project, getattr(args, "adapter", None))
    if not units and not js_units and not go_units and not c_units and not rust_units and not ruby_units and not cpp_units and not java_units and not bash_units and not lua_units and not perl_units and not awk_units and not any(curated_units.values()) and not adapter:
        raise SystemExit("no Python, JavaScript, Go, C, Rust, Ruby, C++, Java, Bash, Lua, Perl or AWK functions found and no .blood-anything/adapter present")
    prepared = 0
    skipped = {}
    only = getattr(args, "only", None)
    python_targets = units if update_existing else [u for u in units if u["key"] not in state["units"]]
    if only:
        python_targets = [u for u in python_targets if u["key"] == only]
    if python_targets:
        infos, reasons = record_python_units(project, python_targets, extra, timeout, pin_clock=bool(getattr(args, "pin_clock", False)), seed=getattr(args, "seed", None), env=pin_env)
        for unit in python_targets:
            if unit["key"] in infos:
                prepare(project, state, unit, infos[unit["key"]], write_tests_now=False)
                prepared += 1
            else:
                skipped[unit["key"]] = reasons.get(unit["key"], "skipped")
    js_infos, js_reasons = record_js_units(project, extra, timeout, only={only} if only else None)
    for key, info in js_infos.items():
        if not update_existing and key in state["units"]:
            continue
        prepare(project, state, info, info, write_tests_now=False)
        prepared += 1
    skipped.update(js_reasons)
    go_infos = {}
    if go_units:
        go_infos, go_reasons = record_go_units(project, extra, timeout, only={only} if only else None)
        for key, info in go_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, info, info, write_tests_now=False)
            prepared += 1
        skipped.update(go_reasons)
    c_infos = {}
    if c_units:
        c_infos, c_reasons = record_c_units(project, extra, timeout, only={only} if only else None)
        for key, info in c_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, info, info, write_tests_now=False)
            prepared += 1
        skipped.update(c_reasons)
    rust_infos = {}
    if rust_units:
        rust_infos, rust_reasons = record_rust_units(project, extra, timeout, only={only} if only else None)
        for key, info in rust_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, info, info, write_tests_now=False)
            prepared += 1
        skipped.update(rust_reasons)
    ruby_infos = {}
    if ruby_units:
        ruby_infos, ruby_reasons = record_ruby_units(project, extra, timeout, only={only} if only else None)
        for key, info in ruby_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, info, info, write_tests_now=False)
            prepared += 1
        skipped.update(ruby_reasons)
    cpp_infos = {}
    if cpp_units:
        cpp_infos, cpp_reasons = record_cpp_units(project, extra, timeout, only={only} if only else None)
        for key, info in cpp_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, info, info, write_tests_now=False)
            prepared += 1
        skipped.update(cpp_reasons)
    java_infos = {}
    if java_units:
        java_infos, java_reasons = record_java_units(project, extra, timeout, only={only} if only else None)
        for key, info in java_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, info, info, write_tests_now=False)
            prepared += 1
        skipped.update(java_reasons)
    bash_infos = {}
    if bash_units:
        bash_infos, bash_reasons = record_bash_units(project, extra, timeout, only={only} if only else None)
        for key, info in bash_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, info, info, write_tests_now=False)
            prepared += 1
        skipped.update(bash_reasons)
    lua_infos = {}
    if lua_units:
        lua_infos, lua_reasons = record_lua_units(project, extra, timeout, only={only} if only else None)
        for key, info in lua_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, info, info, write_tests_now=False)
            prepared += 1
        skipped.update(lua_reasons)
    perl_infos = {}
    if perl_units:
        perl_infos, perl_reasons = record_perl_units(project, extra, timeout, only={only} if only else None)
        for key, info in perl_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, info, info, write_tests_now=False)
            prepared += 1
        skipped.update(perl_reasons)
    awk_infos = {}
    if awk_units:
        awk_infos, awk_reasons = record_awk_units(project, extra, timeout, only={only} if only else None)
        for key, info in awk_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, info, info, write_tests_now=False)
            prepared += 1
        skipped.update(awk_reasons)
    curated_infos = {}
    for lang in CURATED_BACKENDS:
        if not curated_units.get(lang):
            continue
        lang_infos, lang_reasons = record_curated_units(project, lang, extra, timeout, only=only)
        for key, info in lang_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, {**next((u for u in curated_units[lang] if u["key"] == key), {}), **info}, info, write_tests_now=False)
            prepared += 1
        skipped.update(lang_reasons)
    g_infos = {}
    if adapter:
        g_infos, g_reasons = record_generic(project, adapter, extra, timeout=timeout, only=only)
        for key, info in g_infos.items():
            if not update_existing and key in state["units"]:
                continue
            prepare(project, state, info, info, write_tests_now=False)
            prepared += 1
        skipped.update(g_reasons)
        record_adapter_meta(project, state, adapter)
    if update_existing:
        discovered = {u["key"] for u in units} | set(js_infos) | set(go_infos) | set(c_infos) | set(rust_infos) | set(ruby_infos) | set(cpp_infos) | set(java_infos) | set(bash_infos) | set(lua_infos) | set(perl_infos) | set(g_infos) | {u["key"] for items in curated_units.values() for u in items}
        if only:
            state["skipped"].update(skipped)
        else:
            state["units"] = {k: v for k, v in state["units"].items() if k in discovered}
            state["skipped"] = skipped
    else:
        state["skipped"].update(skipped)
    if only and prepared == 0 and only not in state["units"]:
        raise SystemExit(f"no recordable unit matched --only {only}")
    save_state(project, state)
    write_tests(project, state)
    if getattr(args, "json", False):
        payload = {
            "prepared": prepared,
            "recorded": len(state["units"]),
            "skipped": skipped,
            "port": str(project / "blood/port.blood"),
            "tool_version": __version__,
        }
        if test_capture is not None:
            payload["test_capture"] = test_capture
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    print(f"prepared {prepared} units, {len(state['units'])} total recorded")
    if test_capture is not None:
        print(f"from-tests: {test_capture['stable']} stable captured cases, {test_capture['quarantined']} quarantined")
    for key, reason in sorted(skipped.items()):
        print(f"skipped {key}: {reason}")
    print(f"port:  {project / 'blood/port.blood'}")
    print(f"next: fill each function in blood/port.blood, then run blood-anything gate {project}")
    return 0


def cmd_context(args):
    project = Path(args.project).resolve()
    payload = context_payload(project)
    unit = getattr(args, "unit", None)
    if unit:
        if unit not in payload["units"]:
            raise SystemExit(f"context failed: unknown unit {unit}")
        payload = dict(payload)
        payload["units"] = {unit: payload["units"][unit]}
    if getattr(args, "summary", False):
        payload = dict(payload)
        payload.pop("units", None)
        payload.pop("skipped", None)
    out = getattr(args, "out", None)
    if out:
        out_path = write_json_out(out, payload)
        print(f"wrote context: {out_path}")
        return 0
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


def cmd_gate(args):
    if getattr(args, "history", False):
        return cmd_history(argparse.Namespace(project=args.project, limit=getattr(args, "limit", 10), json=getattr(args, "json", False)))
    project = Path(args.project).resolve()
    return run_gate(project, load_state(project), timeout=args.timeout, held_out=args.held_out, seed=args.seed, as_json=args.json, wasm=bool(getattr(args, "wasm", False)), accept_known_failures=getattr(args, "accept_known_failures", None), base=getattr(args, "base", None), junit=getattr(args, "junit", None), sarif=getattr(args, "sarif", None))


def cmd_status(args):
    project = Path(args.project).resolve()
    state = load_state(project)
    port_path = project / "blood/port.blood"
    port_text = port_path.read_text() if port_path.exists() else ""
    unported = dict(unported_units(port_text, state))
    stale = set(stale_units(project, state))
    if state.get("schema") != SCHEMA and not getattr(args, "json", False) and not getattr(args, "agent", False):
        print("warning: state schema is old; run transfuse --refresh")
    only = getattr(args, "unit", None)
    if only and only not in state["units"]:
        raise SystemExit(f"status failed: unknown unit {only}")
    language = getattr(args, "language", None)
    rows = []
    for key, info in sorted(state["units"].items()):
        if only and key != only:
            continue
        if language and info.get("backend") != language:
            continue
        if key in stale:
            mark = "stale"
        elif key in unported:
            mark = "stub" if unported[key] == "stub" else "missing"
        else:
            mark = "ported"
        rows.append({
            "key": key,
            "status": mark,
            "backend": info.get("backend"),
            "file": info.get("file"),
            "stale": key in stale,
            "cases": len(info.get("records", [])),
            "errors": len(info.get("errors", [])),
            "return_type": info.get("return_type"),
        })
    if getattr(args, "stale_only", False):
        rows = [row for row in rows if row["status"] == "stale"]
    order = getattr(args, "sort", None)
    if order:
        if order == "key":
            rows.sort(key=lambda row: row["key"])
        elif order == "status":
            rows.sort(key=lambda row: (row["status"], row["key"]))
        else:
            rows.sort(key=lambda row: (-row[order], row["key"]))
    if not getattr(args, "json", False) and not getattr(args, "agent", False):
        for row in rows:
            print(f"{row['status']:7} {row['key']} ({row['cases']} cases, {row['errors']} errors, {row['return_type']})")
    by_language = {}
    for row in rows:
        backend = row.get("backend") or "unknown"
        by_language[backend] = by_language.get(backend, 0) + 1
    summary = {
        "total": len(rows),
        "ported": sum(1 for row in rows if row["status"] == "ported"),
        "stub": sum(1 for row in rows if row["status"] == "stub"),
        "missing": sum(1 for row in rows if row["status"] == "missing"),
        "stale": sum(1 for row in rows if row["status"] == "stale"),
        "by_language": dict(sorted(by_language.items())),
    }
    if getattr(args, "summary_only", False):
        if getattr(args, "json", False):
            print(json.dumps({"project": str(project), "tool_version": __version__, "summary": summary}, indent=2, sort_keys=True))
        else:
            print(f"status: {summary['total']} total, {summary['ported']} ported, {summary['stub']} stub, {summary['missing']} missing, {summary['stale']} stale")
        if getattr(args, "strict", False) and any(row["status"] != "ported" for row in rows):
            return 1
        return 0
    if getattr(args, "agent", False):
        if summary["stale"]:
            next_step = f"blood-anything transfuse {project} --refresh"
        elif summary["missing"] or summary["stub"]:
            next_step = f"blood-anything draft {project}"
        elif summary["total"] == 0:
            next_step = f"blood-anything transfuse {project}"
        else:
            next_step = f"blood-anything gate {project}"
        compact = {
            "project": str(project),
            "tool_version": __version__,
            "summary": summary,
            "next": next_step,
            "paths": {
                "port": str(port_path),
                "tests": str(project / "blood/port_tests.blood"),
                "state": str(project / STATE_DIR / STATE_FILE),
            },
            "unported": [row["key"] for row in rows if row["status"] != "ported"],
            "skipped": dict(sorted((state.get("skipped") or {}).items())),
        }
        out = getattr(args, "out", None)
        if out:
            write_json_out(out, compact)
        print(json.dumps(compact, separators=(",", ":"), sort_keys=True))
        if getattr(args, "strict", False) and any(row["status"] != "ported" for row in rows):
            return 1
        return 0
    report = {
        "project": str(project),
        "tool_version": __version__,
        "backend_version": BLOOD_BACKEND_VERSION,
        "schema": state.get("schema"),
        "compiler": state.get("compiler"),
        "summary": summary,
        "stale": sorted(stale),
        "skipped": dict(sorted((state.get("skipped") or {}).items())),
        "units": rows,
    }
    out = getattr(args, "out", None)
    if out:
        out_path = write_json_out(out, report)
        if not getattr(args, "json", False):
            print(f"wrote status: {out_path}")
    if getattr(args, "json", False):
        print(json.dumps(report, indent=2, sort_keys=True))
    if getattr(args, "strict", False) and any(row["status"] != "ported" for row in rows):
        return 1
    return 0


def cmd_selftest(_args):
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        write_text(project / "calc.py", "def add(a: int, b: int) -> int:\n    return a + b\n\ndef slow_double(x: int) -> int:\n    total = 0\n    for _ in range(50000):\n        total += x\n    return x * 2\n")
        write_text(project / "run.py", "import calc\nprint(calc.slow_double(21))\n")
        state = new_state("bleed")
        unit = profile_hot(project, ["python3", "run.py"], 30)
        assert unit["key"] == "calc:slow_double", unit
        infos, reasons = record_python_units(project, [unit], {}, 30)
        assert unit["key"] in infos, reasons
        prepare(project, state, unit, infos[unit["key"]])
        save_state(project, state)
        assert run_gate(project, state, timeout=60, held_out=4, seed=1) == 1
        port = project / "blood/port.blood"
        port.write_text(f"namespace {NAMESPACE}\n\npub fn calc_slow_double(x: i64) -> i64 {{\n    x * 2\n}}\n")
        assert run_gate(project, state, timeout=60, held_out=4, seed=1) == 0
        state2 = new_state("transfuse")
        units = discover_units(project)
        infos2, _ = record_python_units(project, units, {}, 30)
        for discovered in units:
            if discovered["key"] in infos2:
                prepare(project, state2, discovered, infos2[discovered["key"]])
        assert "calc:add" in state2["units"]
        print("selftest ok")
        return 0


def context_payload(project):
    state = load_state(project)
    port_path = project / "blood/port.blood"
    port_text = port_path.read_text() if port_path.exists() else ""
    unported = dict(unported_units(port_text, state)) if port_path.exists() else {key: "missing port" for key in state["units"]}
    stale = stale_units(project, state) if state.get("schema") == SCHEMA else []
    units = {}
    for key, info in sorted(state["units"].items()):
        args_text = ", ".join(f"{name}: {btype}" for name, btype in zip(info.get("params", []), info.get("arg_types", [])))
        fails = " fails { PortError }" if info.get("errors") else ""
        units[key] = {
            "blood_fn": info.get("blood_fn"),
            "file": info.get("file"),
            "backend": info.get("backend", "python"),
            "signature": f"{info.get('blood_fn')}({args_text}) -> {info.get('return_type')}{fails}",
            "cases": len(info.get("records", [])),
            "errors": len(info.get("errors", [])),
            "skipped": info.get("skipped", 0),
            "ported": key not in unported,
            "stale": key in stale,
        }
    by_language = {}
    for info in state["units"].values():
        backend = info.get("backend", "python")
        by_language[backend] = by_language.get(backend, 0) + 1
    return {
        "project": str(project),
        "schema": state.get("schema"),
        "tool_version": state.get("tool_version"),
        "mode": state.get("mode"),
        "adapter": state.get("adapter"),
        "compiler": state.get("compiler"),
        "last_gate": state.get("last_gate"),
        "stubs_remaining": len(unported),
        "stale": stale,
        "coverage": {
            "recorded_units": len(state["units"]),
            "skipped_units": len(state.get("skipped") or {}),
            "ported_units": sum(1 for u in units.values() if u["ported"]),
        },
        "skipped": state.get("skipped") or {},
        "confidence": confidence_payload(project)["level"],
        "rules": load_rules(project),
        "by_language": dict(sorted(by_language.items())),
        "units": units,
    }


def cmd_coverage(args):
    project = Path(args.project).resolve()
    payload = coverage_payload(project)
    language = getattr(args, "language", None)
    if language:
        payload = filter_coverage_by_language(payload, language)
    if payload.get("schema") != SCHEMA:
        print(f"warning: state schema {payload.get('schema')} is old; run `blood-anything transfuse {project} --refresh`", file=sys.stderr)
    out = getattr(args, "out", None)
    if out:
        out_path = write_json_out(out, payload)
        if not getattr(args, "json", False) and not any(getattr(args, flag, False) for flag in ("stale", "skipped", "missing", "files", "recorded")):
            print(f"wrote coverage: {out_path}")
    if getattr(args, "stale", False):
        stale = payload.get("stale", [])
        if getattr(args, "json", False):
            print(json.dumps({"project": str(project), "tool_version": __version__, "stale": stale}, indent=2, sort_keys=True))
        else:
            print("stale: " + (", ".join(stale) if stale else "none"))
        return 0
    if getattr(args, "skipped", False):
        skipped = payload.get("skipped", {})
        if getattr(args, "json", False):
            print(json.dumps({"project": str(project), "tool_version": __version__, "skipped": skipped}, indent=2, sort_keys=True))
        else:
            for key, reason in sorted(skipped.items()):
                print(f"skipped: {key} ({reason})")
            if not skipped:
                print("skipped: none")
        return 0
    if getattr(args, "missing", False):
        missing = [row["key"] for row in payload["units"] if row["status"] == "not_recorded"]
        if getattr(args, "json", False):
            print(json.dumps({"project": str(project), "tool_version": __version__, "missing": missing}, indent=2, sort_keys=True))
        else:
            print("missing: " + (", ".join(missing) if missing else "none"))
        return 0
    if getattr(args, "recorded", False):
        recorded = sorted(row["key"] for row in payload["units"] if row["status"] == "recorded")
        if getattr(args, "json", False):
            print(json.dumps({"project": str(project), "tool_version": __version__, "recorded": recorded}, indent=2, sort_keys=True))
        else:
            for key in recorded:
                print(f"recorded: {key}")
            if not recorded:
                print("recorded: none")
        return 0
    if getattr(args, "files", False):
        files = payload.get("files", {})
        if getattr(args, "json", False):
            print(json.dumps({"project": str(project), "tool_version": __version__, "files": files}, indent=2, sort_keys=True))
        else:
            for path, bucket in sorted(files.items()):
                print(f"{bucket['recorded']:4}/{bucket['discovered']:<4} {path}")
        return 0
    threshold = getattr(args, "fail_under", None)
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        for row in payload["units"]:
            location = f"{row['file']}:{row['line']}" if row["file"] else "adapter"
            print(f"{row['language']:10} {location:24} {row['key']}  [{row['status']}]")
        print(f"coverage: {payload['recorded_in_scan']}/{payload['discovered']} discovered units recorded ({payload['percent']}%), {payload['recorded']} total recorded, {len(payload['skipped'])} skipped")
    if threshold is not None and payload["percent"] < threshold:
        print(f"coverage failed: {payload['percent']}% is below required {threshold}%", file=sys.stderr)
        return 1
    minimum = getattr(args, "min_recorded", None)
    if minimum is not None and payload["recorded_in_scan"] < minimum:
        print(f"coverage failed: {payload['recorded_in_scan']} recorded units is below required {minimum}", file=sys.stderr)
        return 1
    max_skipped = getattr(args, "max_skipped", None)
    if max_skipped is not None and len(payload["skipped"]) > max_skipped:
        print(f"coverage failed: {len(payload['skipped'])} skipped units exceeds allowed {max_skipped}", file=sys.stderr)
        return 1
    return 0


def cmd_fuzz(args):
    import contextlib
    import io
    project = Path(args.project).resolve()
    journal = getattr(args, "journal", None)
    if not journal:
        return run_gate(project, load_state(project), timeout=args.timeout, held_out=args.cases, seed=args.seed, as_json=args.json)
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = run_gate(project, load_state(project), timeout=args.timeout, held_out=args.cases, seed=args.seed, as_json=True)
    try:
        report = json.loads(buffer.getvalue())
    except json.JSONDecodeError:
        report = {"raw": buffer.getvalue()}
    entry = {"project": str(project), "tool_version": __version__, "cases": args.cases, "seed": args.seed, "passed": code == 0, "report": report}
    journal_path = Path(journal)
    journal_path.parent.mkdir(parents=True, exist_ok=True)
    with journal_path.open("a") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")
    if getattr(args, "json", False):
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"fuzz: {'passed' if code == 0 else 'failed'} (journal {journal_path})")
    return code


SETUP_SKILL = """---
name: blood-anything
description: Move code from any language into Blood with verified recordings and replay tests.
---

# Blood Anything

1. Run `blood-anything scan <project> --json` or `blood-anything analyze <project> --json` to list and rank candidates without executing code. `projects <folder> --json` surveys child projects, and `languages --json` shows backends. Built-in backends: Python, JavaScript, TypeScript, Go, C, C++, Rust, Ruby, Java, Bash, Lua and Perl; run `languages --check` for toolchain availability, or use `.blood-anything/adapter` for other languages.
2. Run `blood-anything transfuse <project>` or `blood-anything bleed <project> -- <workload>`. Use `profile <project> -- <workload> --json` for hot functions and `worth-it <project> -- <workload> --json` to estimate the speedup ceiling before porting.
3. Run `blood-anything context <project>` for JSON state, or `blood-anything status <project> --agent` for one-line JSON with summary counts, paths, unported keys, skipped reasons and the suggested next command. Run `blood-anything draft <project> --dry-run --json`, then `blood-anything draft <project>`, or fill stubs in `blood/port.blood` yourself.
4. Run `blood-anything gate <project> --json` until it passes. For `stale_recordings`, run `blood-anything transfuse <project> --refresh`. `history <project> --json` shows passing gate history.
5. Never edit `blood/port_tests.blood`; gate regenerates it from state.
6. Verification extras: `coverage --fail-under N`, `fuzz --cases N --seed S`, `mutate --limit N`, `bench --all --json`, `bridge`, `contracts`, `status --json`, `report <project> --json`, `mcp`, `verifier`, `canary --strict`, `audit --strict`.
7. Inspect evidence with `map`, `cases`, `confidence`, `drift`, `diff --summary`, `contract --check`, `rules`, and `obligations --check`.
8. Inspect migrations with `ir`, check compiler drift with `upgrade --json` (add `--repair` to apply safe syntax fixes), record one unit with `transfuse --only module:func`, and check the toolchain with `doctor`.
9. Set up agents with `init <project>` (or `setup --write`) and add CI with `ci <project> --write`.
"""


def cmd_setup(args):
    project = Path(args.project).resolve()
    skill_path = project / ".agents/skills/blood-anything/SKILL.md"
    if getattr(args, "check", False):
        issues = []
        if not skill_path.exists():
            issues.append(f"skill missing: {skill_path}")
        elif skill_path.read_text() != SETUP_SKILL:
            issues.append(f"skill differs from current template: {skill_path}")
        mcp_path = project / ".mcp.json"
        expected = {"command": "blood-anything", "args": ["mcp"]}
        if not mcp_path.exists():
            issues.append(f"mcp config missing: {mcp_path}")
        else:
            try:
                data = json.loads(mcp_path.read_text())
            except json.JSONDecodeError:
                issues.append(f"mcp config is not valid JSON: {mcp_path}")
            else:
                if (data.get("mcpServers") or {}).get("blood-anything") != expected:
                    issues.append(f"mcp config differs: {mcp_path}")
        for issue in issues:
            print(f"setup check: {issue}")
        if not issues:
            print("setup check: ok")
        return 1 if issues else 0
    if not skill_path.exists():
        write_text(skill_path, SETUP_SKILL)
        print(f"wrote {skill_path}")
    else:
        print(f"kept existing {skill_path}")
    config = {"mcpServers": {"blood-anything": {"command": "blood-anything", "args": ["mcp"]}}}
    if args.write:
        mcp_path = project / ".mcp.json"
        existing = {}
        if mcp_path.exists():
            try:
                existing = json.loads(mcp_path.read_text())
            except json.JSONDecodeError:
                existing = {}
        servers = existing.setdefault("mcpServers", {})
        servers["blood-anything"] = config["mcpServers"]["blood-anything"]
        write_text(mcp_path, json.dumps(existing, indent=2) + "\n")
        print(f"wrote {mcp_path}")
    print(json.dumps(config, indent=2))
    return 0
