"""Generated module: commands.app (split from blood_anything.py)."""
from pathlib import Path
import base64
import hashlib
import json
import os
import random
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from blood_anything_lib.code_utils import (extract_function)
from blood_anything_lib.compiler import (blood_bin)
from blood_anything_lib.config import (STATE_DIR, STATE_FILE, __version__)
from blood_anything_lib.gate.tests import (normalize_block)
from blood_anything_lib.recorders.adapter import (run_command)
from blood_anything_lib.state import (load_state, write_text)
from blood_anything_lib.utils import (_parse_env_pairs)


APP_SKIP = {".git", ".blood-anything", "blood", "export", "node_modules", "__pycache__", ".pytest_cache", ".venv", "venv", "build", "dist"}


APP_MAX_FILE = 2_000_000


_APP_PIN_PY = """import datetime as _dt, os, random, time
if os.environ.get("BLOOD_PIN_CLOCK"):
    _fixed = float(os.environ.get("BLOOD_CLOCK", "1704067200"))
    time.time = lambda: _fixed
    time.time_ns = lambda: int(_fixed * 1000000000)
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
if os.environ.get("BLOOD_SEED"):
    random.seed(int(os.environ["BLOOD_SEED"]))
"""


_APP_PIN_NODE = """if (process.env.BLOOD_PIN_CLOCK) {
  const clockMs = 1704067200000;
  Date.now = () => clockMs;
  const OriginalDate = Date;
  global.Date = class extends OriginalDate {
    constructor(...args) { if (args.length === 0) super(clockMs); else super(...args); }
    static now() { return clockMs; }
  };
}
if (process.env.BLOOD_SEED) {
  let state = (Number(process.env.BLOOD_SEED) >>> 0) || 1;
  Math.random = () => { state = (1664525 * state + 1013904223) >>> 0; return state / 4294967296; };
}
"""


def _app_options(args):
    env_pairs = _parse_env_pairs(getattr(args, "env", None) or [])
    secrets = [item for item in (getattr(args, "redact", None) or []) if item]
    sensitive = ("SECRET", "TOKEN", "PASSWORD", "PASSWD", "API_KEY", "PRIVATE_KEY", "CREDENTIAL")
    for key, value in os.environ.items():
        if len(value) >= 4 and any(marker in key.upper() for marker in sensitive):
            secrets.append(value)
    return {
        "pin_clock": bool(getattr(args, "pin_clock", False)),
        "seed": getattr(args, "seed", None),
        "env": env_pairs,
        "secrets": list(dict.fromkeys(secrets)),
        "sandbox": getattr(args, "sandbox", "none") or "none",
        "image": getattr(args, "image", "python:3.12-slim"),
        "memory": getattr(args, "memory", "512m"),
        "cpus": str(getattr(args, "cpus", "1")),
    }


def _redact_text(value, secrets):
    if not isinstance(value, str) or not secrets:
        return value
    for secret in sorted(secrets, key=len, reverse=True):
        if secret:
            value = value.replace(secret, "[REDACTED]")
    return value


def _redact_b64(value, secrets):
    if not secrets or not isinstance(value, str) or not value:
        return value
    try:
        text = _app_unb64(value).decode("utf-8")
    except Exception:
        return value
    return _app_b64(_redact_text(text, secrets).encode())


def _redact_outcome(mode, outcome, secrets):
    if not secrets:
        return outcome
    result = dict(outcome)
    if mode == "cli":
        result["stdout_b64"] = _redact_b64(result.get("stdout_b64"), secrets)
        result["stderr_b64"] = _redact_b64(result.get("stderr_b64"), secrets)
        result["files_after_b64"] = {key: _redact_b64(value, secrets) for key, value in (result.get("files_after_b64") or {}).items()}
    else:
        result["body_b64"] = _redact_b64(result.get("body_b64"), secrets)
        result["headers"] = {key: _redact_text(value, secrets) for key, value in (result.get("headers") or {}).items()}
    return result


def _app_b64(data):
    return base64.b64encode(data).decode("ascii")


def _app_unb64(text):
    return base64.b64decode(text or "")


def _app_snapshot(root):
    root = Path(root)
    files = {}
    if not root.exists():
        return files
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if any(part in APP_SKIP for part in rel.parts):
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if len(data) <= APP_MAX_FILE:
            files[rel.as_posix()] = _app_b64(data)
    return files


def _app_prepare(project, case):
    tmp = Path(tempfile.mkdtemp(prefix="ba-app-"))
    work = tmp / "work"
    shutil.copytree(project, work, ignore=shutil.ignore_patterns(*APP_SKIP), dirs_exist_ok=False)
    for rel, value in (case.get("files") or {}).items():
        target = work / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(value, dict) and "b64" in value:
            target.write_bytes(_app_unb64(value["b64"]))
        elif isinstance(value, str):
            target.write_text(value)
        else:
            target.write_bytes(_app_unb64(str(value)))
    return tmp, work


def _app_stdin(case):
    if "stdin_b64" in case:
        return _app_unb64(case.get("stdin_b64"))
    stdin = case.get("stdin", "")
    return stdin.encode() if isinstance(stdin, str) else bytes(stdin or b"")


def _run_cli_outcome(project, command, case, timeout, options=None):
    options = options or {}
    tmp, work = _app_prepare(project, case)
    try:
        hooks = tmp / "hooks"
        hooks.mkdir(parents=True, exist_ok=True)
        (hooks / "sitecustomize.py").write_text(_APP_PIN_PY)
        (hooks / "pin.cjs").write_text(_APP_PIN_NODE)
        before = _app_snapshot(work)
        env = os.environ.copy()
        if options.get("pin_clock"):
            env["BLOOD_PIN_CLOCK"] = "1"
        if options.get("seed") is not None:
            env["BLOOD_SEED"] = str(options["seed"])
        env.update(options.get("env") or {})
        for key, value in (case.get("env") or {}).items():
            env[str(key)] = str(value)
        python_path = env.get("PYTHONPATH")
        env["PYTHONPATH"] = str(hooks) + (os.pathsep + python_path if python_path else "")
        node_opts = env.get("NODE_OPTIONS", "")
        env["NODE_OPTIONS"] = (node_opts + " " if node_opts else "") + "--require " + json.dumps(str(hooks / "pin.cjs"))
        case_extra_args = [str(item) for item in (case.get("args") or [])]
        run_command = list(command) + case_extra_args
        run_cwd = work
        if options.get("sandbox") == "docker":
            if shutil.which("docker") is None:
                raise RuntimeError("docker sandbox requested but docker is not installed")
            docker_cmd = ["docker", "run", "--rm", "--network", "none", "--memory", str(options.get("memory") or "512m"), "--cpus", str(options.get("cpus") or "1"), "-v", f"{work}:/work", "-w", "/work", "-i"]
            for key in sorted(options.get("env") or {}):
                docker_cmd.extend(["-e", f"{key}={options['env'][key]}"])
            for key in sorted((case.get("env") or {}), key=str):
                docker_cmd.extend(["-e", f"{key}={case['env'][key]}"])
            docker_cmd.append(str(options.get("image") or "python:3.12-slim"))
            run_command = docker_cmd + list(command) + case_extra_args
            run_cwd = None
        try:
            proc = subprocess.run(run_command, cwd=run_cwd, input=_app_stdin(case), capture_output=True, timeout=timeout, env=env)
            rc, out, err = proc.returncode, proc.stdout, proc.stderr
        except subprocess.TimeoutExpired as error:
            rc, out, err = 124, error.stdout or b"", error.stderr or b"app command timed out"
        after = _app_snapshot(work)
        changed = {rel: data for rel, data in after.items() if before.get(rel) != data}
        return _redact_outcome("cli", {
            "exit_code": rc,
            "stdout_b64": _app_b64(out if isinstance(out, bytes) else str(out).encode()),
            "stderr_b64": _app_b64(err if isinstance(err, bytes) else str(err).encode()),
            "files_after_b64": changed,
        }, options.get("secrets") or [])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _http_headers(response):
    headers = {}
    for key, value in response.headers.items():
        lowered = key.lower()
        if lowered in ("date", "server"):
            continue
        headers[lowered] = value
    return headers


def _run_http_outcome(base_url, case, timeout, options=None):
    import urllib.error
    import urllib.request
    url = str(base_url).rstrip("/") + "/" + str(case.get("path", "/")).lstrip("/")
    body = case.get("body")
    if isinstance(body, str):
        body = body.encode()
    elif body is not None and not isinstance(body, bytes):
        body = json.dumps(body).encode()
    headers = {str(k): str(v) for k, v in (case.get("headers") or {}).items()}
    request = urllib.request.Request(url, data=body, headers=headers, method=str(case.get("method", "GET")).upper())
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = response.read()
            outcome = {"status": response.status, "headers": _http_headers(response), "body_b64": _app_b64(data)}
    except urllib.error.HTTPError as error:
        data = error.read()
        outcome = {"status": error.code, "headers": _http_headers(error), "body_b64": _app_b64(data)}
    return _redact_outcome("http", outcome, (options or {}).get("secrets") or [])


def _app_compare(mode, expected, actual):
    if mode == "cli":
        keys = ("exit_code", "stdout_b64", "stderr_b64", "files_after_b64")
    else:
        keys = ("status", "body_b64")
        if "headers" in expected:
            keys = keys + ("headers",)
    mismatches = []
    for key in keys:
        if expected.get(key) != actual.get(key):
            mismatches.append(key)
            if len(mismatches) >= 6:
                break
    return mismatches


def cmd_app(args):
    action = getattr(args, "app_command", None)
    project = Path(args.project).resolve()
    app_path = project / STATE_DIR / "app.json"
    if action == "record":
        app_path.parent.mkdir(parents=True, exist_ok=True)
        raw_cases = []
        if getattr(args, "cases", None):
            cases_path = Path(args.cases)
            if not cases_path.is_absolute():
                cases_path = (Path.cwd() / cases_path).resolve()
            if not cases_path.is_file():
                print(f"app record failed: cases file missing: {cases_path}")
                return 1
            loaded = json.loads(cases_path.read_text())
            raw_cases = loaded.get("cases", loaded) if isinstance(loaded, dict) else loaded
            if not isinstance(raw_cases, list):
                print("app record failed: cases must be a JSON list")
                return 1
        if not raw_cases:
            raw_cases = [{"id": "default"}]
        timeout = float(getattr(args, "timeout", 60))
        options = _app_options(args)
        if getattr(args, "http", None):
            mode = "http"
            url = str(args.http)
            saved = []
            for index, case in enumerate(raw_cases):
                if not isinstance(case, dict):
                    print(f"app record failed: case {index} must be an object")
                    return 1
                case = dict(case)
                case.setdefault("id", f"case-{index + 1}")
                try:
                    case.update(_run_http_outcome(url, case, timeout, options))
                except Exception as error:
                    print(f"app record failed: {error}")
                    return 1
                saved.append(case)
            payload_doc = {"schema": 1, "mode": "http", "url": url, "cases": saved, "tool_version": __version__}
        else:
            mode = "cli"
            workload = getattr(args, "workload", None) or []
            command = list(workload) if workload else shlex.split(getattr(args, "cli_command", None) or getattr(args, "command", "") or "")
            if not command:
                print("app record failed: pass a command after -- or with --command")
                return 1
            saved = []
            for index, case in enumerate(raw_cases):
                if not isinstance(case, dict):
                    print(f"app record failed: case {index} must be an object")
                    return 1
                case = dict(case)
                case.setdefault("id", f"case-{index + 1}")
                try:
                    case.update(_run_cli_outcome(project, command, case, timeout, options))
                except RuntimeError as error:
                    print(f"app record failed: {error}")
                    return 1
                saved.append(case)
            payload_doc = {"schema": 1, "mode": "cli", "command": command, "cases": saved, "tool_version": __version__}
        write_text(app_path, json.dumps(payload_doc, indent=2, sort_keys=True) + "\n")
        summary = {"path": str(app_path), "mode": mode, "cases": len(saved), "tool_version": __version__}
        if getattr(args, "json", False):
            print(json.dumps(summary, indent=2, sort_keys=True))
        else:
            print(f"app recorded {len(saved)} {mode} cases: {app_path}")
        return 0
    if not app_path.exists():
        print(f"app {action} failed: no {app_path}; run app record first")
        return 1
    doc = json.loads(app_path.read_text())
    cases = doc.get("cases") or []
    timeout = float(getattr(args, "timeout", 60))
    options = _app_options(args)
    if action == "replay":
        mode = doc.get("mode")
        results = []
        fallbacks = 0
        if mode == "cli":
            workload = getattr(args, "workload", None) or []
            front = list(workload) if workload else shlex.split(getattr(args, "candidate", None) or getattr(args, "front_door", None) or "")
            if not front:
                print("app replay failed: pass a candidate command after -- or with --candidate/--front-door")
                return 1
            fallback_text = getattr(args, "fallback", None)
            fallback = shlex.split(fallback_text) if fallback_text else None
            fallback_exit = int(getattr(args, "fallback_exit", 86))
            for case in cases:
                try:
                    actual = _run_cli_outcome(project, front, case, timeout, options)
                    if fallback and actual.get("exit_code") == fallback_exit:
                        fallbacks += 1
                        actual = _run_cli_outcome(project, fallback, case, timeout, options)
                except RuntimeError as error:
                    print(f"app replay failed: {error}")
                    return 1
                mismatches = _app_compare("cli", case, actual)
                results.append({"id": case.get("id"), "ok": not mismatches, "mismatches": mismatches})
        elif mode == "http":
            base = getattr(args, "http_base", None)
            if not base:
                print("app replay failed: --http-base is required for recorded HTTP apps")
                return 1
            fallback_base = getattr(args, "fallback_base", None)
            fallback_status = int(getattr(args, "fallback_exit", 599))
            for case in cases:
                actual = _run_http_outcome(base, case, timeout, options)
                if fallback_base and actual.get("status") == fallback_status:
                    fallbacks += 1
                    actual = _run_http_outcome(fallback_base, case, timeout, options)
                mismatches = _app_compare("http", case, actual)
                results.append({"id": case.get("id"), "ok": not mismatches, "mismatches": mismatches})
        else:
            print(f"app replay failed: unsupported app mode {mode}")
            return 1
        passed = sum(1 for row in results if row["ok"])
        total = len(results)
        payload = {
            "passed": passed == total,
            "cases": total,
            "passed_cases": passed,
            "failed_cases": total - passed,
            "fallbacks": fallbacks,
            "fallback_rate": round(fallbacks / total, 4) if total else 0.0,
            "results": results,
            "mode": mode,
            "tool_version": __version__,
        }
        out = getattr(args, "out", None)
        if out:
            write_text(Path(out), json.dumps(payload, indent=2, sort_keys=True) + "\n")
        if getattr(args, "json", False):
            print(json.dumps(payload, indent=2, sort_keys=True))
        else:
            print(f"app replay: {passed}/{total} cases match, fallbacks {fallbacks} ({payload['fallback_rate'] * 100:.1f}%)")
            for row in results:
                if not row["ok"]:
                    print(f"  mismatch {row['id']}: {', '.join(row['mismatches'])}")
        return 0 if passed == total else 1
    if action == "lift":
        blood_dir = project / "blood"
        manifest_path = blood_dir / "package.blood"
        app_blood = blood_dir / "app.blood"
        if not app_blood.exists():
            print("app lift failed: blood/app.blood is required as the Blood app entry point")
            return 1
        manifest = manifest_path.read_text() if manifest_path.exists() else 'Package {\n    name: "blood_port"\n    version: "0.1.0"\n}\n'
        if "entry" not in manifest:
            manifest = re.sub(r"\}\s*$", '    entry: "app.main"\n}\n', manifest, count=1)
            write_text(manifest_path, manifest)
        out_arg = getattr(args, "out", None)
        target = Path(out_arg) if out_arg else project / "blood_app"
        if not target.is_absolute():
            target = (Path.cwd() / target).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            built = subprocess.run([blood_bin(), "build", ".", "-o", str(target)], cwd=blood_dir, capture_output=True, text=True, timeout=float(getattr(args, "timeout", 120)))
        except subprocess.TimeoutExpired:
            print("app lift failed: blood build timed out")
            return 1
        if built.returncode != 0 or not target.exists():
            print((built.stdout + built.stderr).strip()[-1500:])
            print("app lift failed: blood build did not produce the app binary")
            return 1
        replay_payload = None
        if not getattr(args, "skip_verify", False):
            results = []
            fallback_exit = int(getattr(args, "fallback_exit", 86))
            for case in cases:
                actual = _run_cli_outcome(project, [str(target)], case, timeout, options)
                mismatches = _app_compare("cli", case, actual)
                results.append({"id": case.get("id"), "ok": not mismatches, "mismatches": mismatches})
            replay_payload = {"cases": len(results), "passed_cases": sum(1 for row in results if row["ok"]), "passed": all(row["ok"] for row in results), "results": results}
            if results and not replay_payload["passed"]:
                print("app lift failed: lifted binary does not match recorded cases")
                if getattr(args, "json", False):
                    print(json.dumps({"lifted": str(target), "verification": replay_payload}, indent=2, sort_keys=True))
                return 1
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        manifest_out = {"app": str(target), "sha256": digest, "verified": bool(replay_payload and replay_payload["passed"]), "verification": replay_payload, "tool_version": __version__}
        write_text(project / STATE_DIR / "app-lift.json", json.dumps(manifest_out, indent=2, sort_keys=True) + "\n")
        if getattr(args, "json", False):
            print(json.dumps(manifest_out, indent=2, sort_keys=True))
        else:
            print(f"lifted Blood app: {target} (sha256 {digest[:12]})")
        return 0
    print(f"unknown app command: {action}")
    return 1


def cmd_rollout(args):
    project = Path(args.project).resolve()
    path = project / STATE_DIR / "rollout.json"
    config = {"schema": 1, "units": {}, "routes": {}}
    if path.exists():
        try:
            config = json.loads(path.read_text())
        except json.JSONDecodeError as error:
            print(f"rollout failed: invalid rollout.json: {error}")
            return 1
    config.setdefault("units", {})
    config.setdefault("routes", {})
    unit = getattr(args, "unit", None)
    route = getattr(args, "route", None)
    if unit or route:
        table = config["units"] if unit else config["routes"]
        key = unit or route
        entry = dict(table.get(key) or {"enabled": True, "share": 1.0})
        if getattr(args, "enable", False):
            entry["enabled"] = True
        if getattr(args, "disable", False):
            entry["enabled"] = False
        if getattr(args, "share", None) is not None:
            if not 0.0 <= args.share <= 1.0:
                print("rollout failed: --share must be between 0 and 1")
                return 1
            entry["share"] = float(args.share)
        table[key] = entry
        write_text(path, json.dumps(config, indent=2, sort_keys=True) + "\n")
    stats = None
    stats_path = project / STATE_DIR / "shadow-stats.json"
    if stats_path.exists():
        try:
            stats = json.loads(stats_path.read_text())
        except json.JSONDecodeError:
            stats = None
    if getattr(args, "check", False):
        state = load_state(project) if (project / STATE_DIR / STATE_FILE).exists() else {"units": {}}
        issues = []
        for key, entry in sorted(config.get("units", {}).items()):
            if not entry.get("enabled", True):
                continue
            info = state.get("units", {}).get(key)
            if info is None:
                issues.append(f"{key}: unknown unit")
                continue
            if info.get("errors"):
                issues.append(f"{key}: recorded errors need manual handling")
            block = extract_function((project / "blood/port.blood").read_text(), info.get("blood_fn", "")) if (project / "blood/port.blood").exists() else None
            if block is None or normalize_block(block) == normalize_block(info.get("stub", "")):
                issues.append(f"{key}: unported")
        fallback_rate = None
        if stats:
            fallback_rate = stats.get("fallback_rate")
            max_rate = getattr(args, "max_fallback_rate", 0.01)
            if fallback_rate is not None and fallback_rate > max_rate:
                issues.append(f"fallback rate {fallback_rate} exceeds {max_rate}")
        last_gate = state.get("last_gate") if isinstance(state, dict) else None
        if not last_gate:
            issues.append("no passing gate history")
        payload = {"ready": not issues, "issues": issues, "units": config.get("units", {}), "routes": config.get("routes", {}), "fallback_rate": fallback_rate, "last_gate": last_gate, "tool_version": __version__}
        if getattr(args, "json", False):
            print(json.dumps(payload, indent=2, sort_keys=True))
        else:
            print(f"rollout check: {'ready' if payload['ready'] else 'blocked'}")
            for issue in issues:
                print("  " + issue)
        return 0 if payload["ready"] else 1
    payload = {"config": config, "path": str(path), "shadow_stats": stats, "tool_version": __version__}
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"rollout units: {len(config.get('units', {}))}, routes: {len(config.get('routes', {}))}")
        for key, entry in sorted(config.get("units", {}).items()):
            print(f"  unit {key}: {'enabled' if entry.get('enabled', True) else 'disabled'} share={entry.get('share', 1.0)}")
        for key, entry in sorted(config.get("routes", {}).items()):
            print(f"  route {key}: {'enabled' if entry.get('enabled', True) else 'disabled'} share={entry.get('share', 1.0)}")
    return 0


def cmd_shadow_proxy(args):
    import http.server
    import random
    import socketserver
    import threading
    import urllib.error
    import urllib.request
    project = Path(args.project).resolve()
    rollout_path = project / STATE_DIR / "rollout.json"
    rollout = {"routes": {}}
    if rollout_path.exists():
        try:
            rollout = json.loads(rollout_path.read_text())
        except json.JSONDecodeError:
            rollout = {"routes": {}}
    stats_path = project / STATE_DIR / "shadow-stats.json"
    divergence_path = Path(args.divergences) if getattr(args, "divergences", None) else project / STATE_DIR / "divergences.jsonl"
    if not divergence_path.is_absolute():
        divergence_path = project / divergence_path
    divergence_path.parent.mkdir(parents=True, exist_ok=True)
    stats = {"requests": 0, "candidate_checks": 0, "divergences": 0, "fallbacks": 0, "excluded": 0, "fallback_rate": 0.0}
    lock = threading.Lock()

    def fetch(base, method, path, body, headers, timeout):
        url = str(base).rstrip("/") + "/" + str(path).lstrip("/")
        request = urllib.request.Request(url, data=body if body else None, headers={k: v for k, v in headers.items() if k.lower() not in ("host", "content-length")}, method=method)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return {"status": response.status, "body": response.read(), "headers": {k.lower(): v for k, v in response.headers.items() if k.lower() not in ("date", "server", "transfer-encoding", "connection")}}
        except urllib.error.HTTPError as error:
            return {"status": error.code, "body": error.read(), "headers": {k.lower(): v for k, v in error.headers.items() if k.lower() not in ("date", "server", "transfer-encoding", "connection")}}

    def save_stats():
        stats["fallback_rate"] = round(stats["fallbacks"] / stats["requests"], 4) if stats["requests"] else 0.0
        tmp_path = stats_path.with_suffix(".tmp")
        write_text(tmp_path, json.dumps(stats, indent=2, sort_keys=True) + "\n")
        tmp_path.replace(stats_path)

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *values):
            return

        def _handle(self, method):
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            incoming = {k: v for k, v in self.headers.items()}
            path = self.path
            route_entry = rollout.get("routes", {}).get(path) or rollout.get("routes", {}).get("*") or {}
            route_enabled = route_entry.get("enabled", True)
            share = float(route_entry.get("share", getattr(args, "share", 1.0)))
            original = None
            try:
                original = fetch(args.original, method, path, body, incoming, args.timeout)
            except Exception as error:
                original = {"status": 502, "body": str(error).encode(), "headers": {"content-type": "text/plain"}}
            chosen = original
            with lock:
                stats["requests"] += 1
                if not route_enabled or random.random() > share:
                    stats["excluded"] += 1
                else:
                    stats["candidate_checks"] += 1
                    try:
                        candidate = fetch(args.candidate, method, path, body, incoming, args.timeout)
                    except Exception as error:
                        candidate = {"status": 0, "body": str(error).encode(), "headers": {}}
                    same = candidate.get("status") == original.get("status") and candidate.get("body") == original.get("body")
                    if not same:
                        stats["divergences"] += 1
                        with divergence_path.open("a") as handle:
                            handle.write(json.dumps({"method": method, "path": path, "original_status": original.get("status"), "candidate_status": candidate.get("status"), "original_body_b64": base64.b64encode(original.get("body", b"")).decode(), "candidate_body_b64": base64.b64encode(candidate.get("body", b"")).decode()}, sort_keys=True) + "\n")
                    if getattr(args, "mode", "shadow") == "live" and same:
                        chosen = candidate
                    elif not same:
                        stats["fallbacks"] += 1
                save_stats()
            payload = chosen.get("body", b"")
            self.send_response(chosen.get("status", 502))
            for key, value in (chosen.get("headers") or {}).items():
                if key.lower() not in ("content-length",):
                    self.send_header(key, value)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

        def do_PUT(self):
            self._handle("PUT")

        def do_DELETE(self):
            self._handle("DELETE")

    server = socketserver.ThreadingTCPServer((args.host, args.port), Handler)
    server.allow_reuse_address = True
    host, port = server.server_address
    port_file = getattr(args, "port_file", None)
    if port_file:
        pf = Path(port_file)
        if not pf.is_absolute():
            pf = project / pf
        write_text(pf, str(port))
    sys.stderr.write(f"shadow proxy listening on http://{host}:{port} (mode {args.mode}, share {args.share})\n")
    sys.stderr.flush()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def cmd_standin(args):
    import http.server
    import socketserver
    import threading
    project = Path(args.project).resolve()
    effects_path = project / STATE_DIR / "effects.jsonl"
    effects_path.parent.mkdir(parents=True, exist_ok=True)
    options = _app_options(args)
    secrets = options.get("secrets") or []
    lock = threading.Lock()

    def record(entry):
        with lock:
            with effects_path.open("a") as handle:
                handle.write(json.dumps(entry, sort_keys=True) + "\n")

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *values):
            return

        def _handle(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            headers = {k.lower(): _redact_text(v, secrets) for k, v in self.headers.items()}
            record({"kind": "http", "method": self.command, "path": self.path, "headers": headers, "body_b64": _redact_b64(_app_b64(body), secrets), "response_status": int(args.http_status)})
            payload = b'{"ok": true}'
            self.send_response(int(args.http_status))
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = _handle

    class SMTPHandler(socketserver.StreamRequestHandler):
        def reply(self, line):
            self.wfile.write((line + "\r\n").encode())
            self.wfile.flush()

        def handle(self):
            self.reply("220 blood-anything standin ESMTP")
            mail_from = ""
            recipients = []
            while True:
                raw = self.rfile.readline()
                if not raw:
                    break
                line = raw.decode(errors="replace").rstrip("\r\n")
                upper = line.upper()
                if upper.startswith(("EHLO", "HELO")):
                    self.reply("250 blood-anything")
                elif upper.startswith("MAIL FROM:"):
                    mail_from = line.split(":", 1)[1].strip()
                    self.reply("250 OK")
                elif upper.startswith("RCPT TO:"):
                    recipients.append(line.split(":", 1)[1].strip())
                    self.reply("250 OK")
                elif upper == "DATA":
                    self.reply("354 End data with <CR><LF>.<CR><LF>")
                    data_lines = []
                    while True:
                        data_raw = self.rfile.readline()
                        if not data_raw:
                            break
                        data_line = data_raw.decode(errors="replace").rstrip("\r\n")
                        if data_line == ".":
                            break
                        data_lines.append(data_line)
                    record({"kind": "smtp", "from": mail_from, "to": recipients, "data": _redact_text("\n".join(data_lines), secrets)})
                    mail_from = ""
                    recipients = []
                    self.reply("250 OK queued")
                elif upper == "RSET":
                    mail_from = ""
                    recipients = []
                    self.reply("250 OK")
                elif upper == "NOOP":
                    self.reply("250 OK")
                elif upper == "QUIT":
                    self.reply("221 Bye")
                    break
                else:
                    self.reply("250 OK")

    http_server = http.server.ThreadingHTTPServer((args.host, args.http_port), Handler)
    smtp_server = socketserver.ThreadingTCPServer((args.host, args.smtp_port), SMTPHandler)
    smtp_server.allow_reuse_address = True
    ports = {"http": http_server.server_address[1], "smtp": smtp_server.server_address[1], "effects": str(effects_path)}
    if getattr(args, "port_file", None):
        pf = Path(args.port_file)
        if not pf.is_absolute():
            pf = project / pf
        write_text(pf, json.dumps(ports, sort_keys=True) + "\n")
    sys.stderr.write(f"standin http={ports['http']} smtp={ports['smtp']} effects={effects_path}\n")
    sys.stderr.flush()
    threads = [threading.Thread(target=http_server.serve_forever, daemon=True), threading.Thread(target=smtp_server.serve_forever, daemon=True)]
    for thread in threads:
        thread.start()
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        http_server.shutdown()
        smtp_server.shutdown()
        http_server.server_close()
        smtp_server.server_close()
    return 0
