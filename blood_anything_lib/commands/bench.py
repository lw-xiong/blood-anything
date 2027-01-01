"""Generated module: commands.bench (split from blood_anything.py)."""
from pathlib import Path
import argparse
import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
from blood_anything_lib.code_utils import (extract_function)
from blood_anything_lib.compiler import (blood_bin)
from blood_anything_lib.config import (SCHEMA, __version__)
from blood_anything_lib.gate.tests import (map_setup, normalize_block)
from blood_anything_lib.recorders.adapter import (state_adapter_command)
from blood_anything_lib.state import (load_state)


def bench_line(report):
    startup = report.get("original_startup_ms")
    detail = "process startup included" if startup is None else f"startup alone {startup} ms"
    return f"bench {report['unit']}: original {report['original_ms']} ms ({detail}), blood {report['blood_ms']} ms, speedup {report['speedup']}x including startup, build {report['build_ms']} ms"


def _run_with_peak_rss(command, cwd=None, input_text=None, timeout=120):
    import time
    proc = subprocess.Popen(command, cwd=cwd, stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True)
    if input_text is not None:
        proc.stdin.write(input_text)
        proc.stdin.close()
    start = time.perf_counter()
    peak_kb = 0
    try:
        while proc.poll() is None:
            try:
                status = Path(f"/proc/{proc.pid}/status").read_text()
                for line in status.splitlines():
                    if line.startswith("VmHWM:") or line.startswith("VmRSS:"):
                        value = int(line.split()[1])
                        if value > peak_kb:
                            peak_kb = value
            except (OSError, ValueError, IndexError):
                pass
            if time.perf_counter() - start > timeout:
                proc.kill()
                proc.wait()
                return None, None, "timeout"
            time.sleep(0.004)
        elapsed_ms = (time.perf_counter() - start) * 1000
        return elapsed_ms, peak_kb, proc.returncode
    finally:
        if proc.poll() is None:
            proc.kill()


def cmd_bench(args):
    import statistics
    import time
    project = Path(args.project).resolve()
    state = load_state(project)
    if state.get("schema") != SCHEMA:
        print("bench failed: state schema is old; run transfuse --refresh")
        return 1
    port_path = project / "blood/port.blood"
    if not port_path.exists():
        print("bench failed: blood/port.blood missing")
        return 1
    port_text = port_path.read_text()
    if getattr(args, "all", False) and not getattr(args, "single_unit", False):
        import contextlib
        import io
        keys = []
        for candidate in sorted(state["units"]):
            info = state["units"][candidate]
            block = extract_function(port_text, info["blood_fn"])
            if info.get("errors") or not info.get("records"):
                continue
            if block is None or normalize_block(block) == normalize_block(info["stub"]):
                continue
            keys.append(candidate)
        if not keys:
            print("bench failed: no benchable ported units found")
            return 1
        reports = []
        failed = False
        for candidate in keys:
            single = argparse.Namespace(project=args.project, unit=candidate, runs=args.runs, timeout=args.timeout, json=True, all=False, single_unit=True)
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                code = cmd_bench(single)
            output = buffer.getvalue().strip()
            if code == 0:
                reports.append(json.loads(output))
            else:
                failed = True
                reports.append({"unit": candidate, "error": output})
        if args.json:
            print(json.dumps(reports, indent=2, sort_keys=True))
        else:
            for report in reports:
                if "error" in report:
                    print(f"bench {report['unit']}: failed: {report['error']}")
                else:
                    print(bench_line(report))
        return 1 if failed else 0
    key = args.unit
    if not key:
        for candidate in sorted(state["units"]):
            if state["units"][candidate].get("records") and not state["units"][candidate].get("errors"):
                key = candidate
                break
    if not key or key not in state["units"]:
        print("bench failed: no benchable unit found; pass --unit module:func")
        return 1
    info = state["units"][key]
    if info.get("errors"):
        print("bench failed: unit has recorded exceptions; choose a success-only unit")
        return 1
    if not info.get("records"):
        print("bench failed: unit has no recorded cases")
        return 1
    block = extract_function(port_text, info["blood_fn"])
    if block is None or normalize_block(block) == normalize_block(info["stub"]):
        print("bench failed: unit is still a stub or missing")
        return 1
    case = info["records"][0]
    runs = max(1, args.runs)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pkg = root / "blood_bench"
        pkg.mkdir()
        (pkg / "package.blood").write_text('Package {\n    name: "blood_bench"\n    version: "0.1.0"\n    entry: "blood_bench.main"\n}\n')
        (pkg / "port.blood").write_text(port_text)
        setup_lines, args_text = map_setup(case["args"], info.get("arg_types") or [], "arg")
        main_lines = [
            "namespace blood_bench",
            "",
            "pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {",
            *setup_lines,
            f'    let value = blood_port.{info["blood_fn"]}({args_text})',
            '    std.sys.Stdio.write_out("done\\n")?',
            "}",
            "",
        ]
        (pkg / "main.blood").write_text("\n".join(main_lines))
        build_start = time.perf_counter()
        try:
            built = subprocess.run([blood_bin(), "build"], cwd=pkg, capture_output=True, text=True, timeout=args.timeout)
        except subprocess.TimeoutExpired:
            print("bench failed: blood build timed out")
            return 1
        build_ms = (time.perf_counter() - build_start) * 1000
        if built.returncode != 0:
            print((built.stdout + built.stderr).strip()[-1500:])
            print("bench failed: blood build did not compile")
            return 1
        binary = pkg / "blood_bench"
        if not binary.exists():
            print("bench failed: compiled binary not found")
            return 1
        startup_binary = None
        startup_pkg = root / "blood_bench_startup"
        startup_pkg.mkdir()
        (startup_pkg / "package.blood").write_text('Package {\n    name: "blood_bench_startup"\n    version: "0.1.0"\n    entry: "blood_bench_startup.main"\n}\n')
        (startup_pkg / "main.blood").write_text('namespace blood_bench_startup\n\npub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {\n    std.sys.Stdio.write_out("done\\n")?\n}\n')
        try:
            started = subprocess.run([blood_bin(), "build"], cwd=startup_pkg, capture_output=True, text=True, timeout=args.timeout)
            if started.returncode == 0 and (startup_pkg / "blood_bench_startup").exists():
                startup_binary = startup_pkg / "blood_bench_startup"
        except subprocess.TimeoutExpired:
            startup_binary = None
        blood_times = []
        for _ in range(runs):
            start = time.perf_counter()
            subprocess.run([str(binary)], cwd=pkg, capture_output=True, text=True, timeout=args.timeout)
            blood_times.append((time.perf_counter() - start) * 1000)
        original_times = []
        startup_times = []
        startup_cmd = None
        backend = info.get("backend", "python")
        if backend == "python":
            runner = root / "orig.py"
            load_source = (
                "import importlib.util, json, sys\n"
                f"spec = importlib.util.spec_from_file_location('benchmod', {str((project / info['file']).resolve())!r})\n"
                "mod = importlib.util.module_from_spec(spec)\n"
                "spec.loader.exec_module(mod)\n"
                + (
                    f"cls = getattr(mod, {info['class']!r})\n"
                    f"method = getattr(cls, {info['method']!r})\n"
                    + ("fn = lambda *a: getattr(cls(), %r)(*a)\n" % info['method'] if info.get('kind') == 'instance' else "fn = method\n")
                    if info.get("class") else f"fn = getattr(mod, {info['func']!r})\n"
                )
                + f"args = json.loads({json.dumps(case['args'])})\n"
            )
            runner.write_text(load_source + "fn(*args)\n")
            startup = root / "startup.py"
            startup.write_text(load_source)
            original_cmd = [sys.executable, str(runner)]
            startup_cmd = [sys.executable, str(startup)]
            original_cwd = project
        elif backend == "js":
            runner = root / "orig.mjs"
            func = info["func"]
            load_source = (
                f"import {{ pathToFileURL }} from 'node:url';\n"
                f"const mod = await import(pathToFileURL({json.dumps(str((project / info['file']).resolve()))}).href);\n"
            )
            runner.write_text(load_source + f"mod[{json.dumps(func)}](...{json.dumps(case['args'])});\n")
            startup = root / "startup.mjs"
            startup.write_text(load_source)
            original_cmd = [shutil.which("node") or "node", str(runner)]
            startup_cmd = [original_cmd[0], str(startup)]
            original_cwd = project
        else:
            command = state_adapter_command(project, state)
            if not command:
                print("bench failed: adapter command missing")
                return 1
            original_cmd = command + ["call"]
            original_cwd = project
        for _ in range(runs):
            start = time.perf_counter()
            if backend == "adapter":
                line = json.dumps({"id": 0, "key": key, "args": case["args"]}) + "\n"
                subprocess.run(original_cmd, cwd=original_cwd, input=line, capture_output=True, text=True, timeout=args.timeout)
            else:
                subprocess.run(original_cmd, cwd=original_cwd, capture_output=True, text=True, timeout=args.timeout)
            original_times.append((time.perf_counter() - start) * 1000)
            if startup_cmd:
                start = time.perf_counter()
                subprocess.run(startup_cmd, cwd=original_cwd, capture_output=True, text=True, timeout=args.timeout)
                startup_times.append((time.perf_counter() - start) * 1000)
        original_ms = statistics.median(original_times)
        blood_ms = statistics.median(blood_times)
        blood_startup_ms = None
        if startup_binary is not None:
            startup_measure = []
            for _ in range(max(1, min(3, runs))):
                elapsed, _peak, _code = _run_with_peak_rss([str(startup_binary)], cwd=startup_pkg, timeout=args.timeout)
                if elapsed is not None:
                    startup_measure.append(elapsed)
            if startup_measure:
                blood_startup_ms = statistics.median(startup_measure)
        original_peak_kb = None
        blood_peak_kb = None
        if backend == "adapter":
            line = json.dumps({"id": 0, "key": key, "args": case["args"]}) + "\n"
            _elapsed, original_peak_kb, _code = _run_with_peak_rss(original_cmd, cwd=original_cwd, input_text=line, timeout=args.timeout)
        else:
            _elapsed, original_peak_kb, _code = _run_with_peak_rss(original_cmd, cwd=original_cwd, timeout=args.timeout)
        _elapsed, blood_peak_kb, _code = _run_with_peak_rss([str(binary)], cwd=pkg, timeout=args.timeout)
        original_startup_ms = statistics.median(startup_times) if startup_times else None
        report = {
            "unit": key,
            "backend": backend,
            "runs": runs,
            "original_ms": round(original_ms, 3),
            "original_startup_ms": round(original_startup_ms, 3) if original_startup_ms is not None else None,
            "original_call_ms": round(max(0.0, original_ms - original_startup_ms), 3) if original_startup_ms is not None else None,
            "blood_ms": round(blood_ms, 3),
            "blood_startup_ms": round(blood_startup_ms, 3) if blood_startup_ms is not None else None,
            "blood_call_ms": round(max(0.0, blood_ms - blood_startup_ms), 3) if blood_startup_ms is not None else None,
            "original_peak_rss_kb": original_peak_kb,
            "blood_peak_rss_kb": blood_peak_kb,
            "build_ms": round(build_ms, 1),
            "speedup": round(original_ms / blood_ms, 2) if blood_ms else None,
            "workload": {"unit": key, "args": case["args"], "runs": runs},
            "note": "includes process startup; compare call_ms separately for small functions; memory is VmHWM from /proc",
            "tool_version": __version__,
        }
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"{bench_line(report)} ({runs} runs)")
    return 0
