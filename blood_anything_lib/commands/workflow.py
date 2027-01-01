"""Generated module: commands.workflow (split from blood_anything.py)."""
from pathlib import Path
import argparse
import contextlib
import hashlib
import io
import json
import shlex
import shutil
import subprocess
import sys
from blood_anything_lib.code_utils import (extract_function)
from blood_anything_lib.commands.bridge import (cmd_bridge)
from blood_anything_lib.commands.draft import (cmd_draft)
from blood_anything_lib.commands.record import (cmd_transfuse)
from blood_anything_lib.compiler import (blood_bin)
from blood_anything_lib.config import (STATE_DIR, STATE_FILE, __version__)
from blood_anything_lib.gate.runner import (run_gate)
from blood_anything_lib.gate.tests import (normalize_block)
from blood_anything_lib.state import (load_state, write_text)
from blood_anything_lib.utils import (capture_call)


def cmd_sync(args):
    project = Path(args.project).resolve()
    state_path = project / STATE_DIR / STATE_FILE
    if not state_path.exists():
        print("sync failed: no .blood-anything/state.json; run transfuse first")
        return 1
    state = load_state(project)
    port_path = project / "blood/port.blood"
    before_port = port_path.read_text() if port_path.exists() else ""
    before_blocks = {key: extract_function(before_port, info.get("blood_fn", "")) for key, info in state.get("units", {}).items()}
    before_implemented = {key for key, info in state.get("units", {}).items() if before_blocks.get(key) and normalize_block(before_blocks[key]) != normalize_block(info.get("stub", ""))}
    record_common = argparse.Namespace(project=str(project), inputs=getattr(args, "inputs", None), adapter=getattr(args, "adapter", None), refresh=True, timeout=getattr(args, "timeout", 120), only=getattr(args, "only", None), json=True)
    record_output, record_failed = capture_call(cmd_transfuse, record_common)
    if record_failed:
        print("sync failed during record: " + record_output.strip())
        return 1
    draft_common = argparse.Namespace(project=str(project), only=getattr(args, "only", None), language=None, limit=None, dry_run=False, json=True)
    draft_output, draft_failed = capture_call(cmd_draft, draft_common)
    if draft_failed:
        print("sync failed during draft: " + draft_output.strip())
        return 1
    state = load_state(project)
    after_port = port_path.read_text() if port_path.exists() else ""
    preserved = []
    drafted = []
    missing = []
    for key, info in state.get("units", {}).items():
        block = extract_function(after_port, info.get("blood_fn", ""))
        if block is None:
            missing.append(key)
            continue
        if key in before_implemented and before_blocks.get(key) and normalize_block(block) == normalize_block(before_blocks[key]):
            preserved.append(key)
        if normalize_block(block) != normalize_block(info.get("stub", "")):
            if key not in before_implemented:
                drafted.append(key)
    payload = {
        "prepared": len(state.get("units", {})),
        "preserved": sorted(preserved),
        "drafted": sorted(drafted),
        "missing": sorted(missing),
        "port": str(port_path),
        "tool_version": __version__,
    }
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"synced {payload['prepared']} units; preserved {len(preserved)} hand-edited blocks; drafted {len(drafted)}")
        if missing:
            print("missing: " + ", ".join(missing))
    return 0 if not missing else 1


def cmd_export(args):
    project = Path(args.project).resolve()
    state_path = project / STATE_DIR / STATE_FILE
    if not state_path.exists():
        print("export failed: run transfuse first")
        return 1
    state = load_state(project)
    port_path = project / "blood/port.blood"
    if not port_path.exists():
        print("export failed: blood/port.blood missing")
        return 1
    verify = not getattr(args, "skip_gate", False)
    if verify:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            gate_code = run_gate(project, state, timeout=getattr(args, "timeout", 120), held_out=0, as_json=True)
        if gate_code != 0:
            print("export failed: gate must pass before export")
            print(buffer.getvalue().strip()[-1200:])
            return 1
    out_arg = getattr(args, "out", None)
    out_dir = project / "export"
    if out_arg:
        target = Path(out_arg)
        if not target.is_absolute():
            target = (Path.cwd() / target).resolve()
        if target.suffix in (".so", ".dylib", ".dll", ".a"):
            lib_path = target
            out_dir = target.parent
        else:
            out_dir = target
            lib_path = out_dir / ("libblood_port.dylib" if sys.platform == "darwin" else "libblood_port.so")
    else:
        lib_path = out_dir / ("libblood_port.dylib" if sys.platform == "darwin" else "libblood_port.so")
    out_dir.mkdir(parents=True, exist_ok=True)
    timeout = getattr(args, "timeout", 120)
    header_path = out_dir / "blood_port.h"
    if getattr(args, "binary", False):
        manifest = (project / "blood" / "package.blood").read_text() if (project / "blood" / "package.blood").exists() else ""
        if "entry" not in manifest:
            print("export failed: --binary requires an entry in blood/package.blood")
            return 1
        binary_path = out_dir / "blood_port_app"
        try:
            built = subprocess.run([blood_bin(), "build", ".", "-o", str(binary_path)], cwd=project / "blood", capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            print("export failed: blood build timed out")
            return 1
        if built.returncode != 0:
            print((built.stdout + built.stderr).strip()[-1500:])
            print("export failed: blood build did not compile")
            return 1
        artifact = binary_path
    else:
        bridge_args = argparse.Namespace(project=str(project), unit=None, language=None, timeout=timeout, json=True)
        bridge_output, bridge_failed = capture_call(cmd_bridge, bridge_args)
        if bridge_failed:
            print("export failed: no bridgeable units or bridge build failed")
            print(bridge_output.strip()[-1500:])
            return 1
        source_lib = project / STATE_DIR / ("libbridge.dylib" if sys.platform == "darwin" else "libbridge.so")
        source_header = project / STATE_DIR / "bridge.h"
        source_wrapper = project / STATE_DIR / "bridge.py"
        if not source_lib.exists():
            print("export failed: bridge build produced no library")
            return 1
        lib_path = out_dir / source_lib.name
        shutil.copy2(source_lib, lib_path)
        if source_header.exists():
            shutil.copy2(source_header, header_path)
        if source_wrapper.exists():
            shutil.copy2(source_wrapper, out_dir / "bridge.py")
        artifact = lib_path
    if not artifact.exists():
        print("export failed: build produced no artifact")
        return 1
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    manifest_payload = {
        "project": str(project),
        "unit_count": len(state.get("units", {})),
        "gate": state.get("last_gate"),
        "artifacts": [str(artifact)] + ([str(header_path)] if header_path.exists() else []),
        "sha256": {artifact.name: digest},
        "tool_version": __version__,
    }
    write_text(out_dir / "export-manifest.json", json.dumps(manifest_payload, indent=2, sort_keys=True) + "\n")
    payload = {"out": str(out_dir), "artifact": str(artifact), "header": str(header_path) if header_path.exists() else None, "sha256": digest, "verified_gate": verify, "tool_version": __version__}
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"exported {artifact} (sha256 {digest[:12]})")
        if header_path.exists():
            print(f"header: {header_path}")
    return 0


def cmd_jsonl_compare(args):
    import shlex
    left = shlex.split(args.left)
    right = shlex.split(args.right)
    if not left or not right:
        print("jsonl-compare failed: --left and --right commands are required")
        return 1
    cases_path = Path(args.cases)
    if not cases_path.is_file():
        print(f"jsonl-compare failed: cases file missing: {cases_path}")
        return 1
    cwd = Path(args.cwd).resolve() if getattr(args, "cwd", None) else None
    timeout = getattr(args, "timeout", 30)
    results = []
    mismatches = 0

    def run_one(command, extra, stdin_text):
        proc = subprocess.run(command + extra, input=stdin_text, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return {"exit_code": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}

    for line_number, line in enumerate(cases_path.read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            case = json.loads(line)
        except json.JSONDecodeError as error:
            print(f"jsonl-compare failed: line {line_number}: {error}")
            return 1
        extra = [str(item) for item in (case.get("args") or [])]
        stdin_text = case.get("stdin")
        if stdin_text is not None and not isinstance(stdin_text, str):
            stdin_text = json.dumps(stdin_text)
        try:
            left_result = run_one(left, extra, stdin_text)
            right_result = run_one(right, extra, stdin_text)
        except subprocess.TimeoutExpired:
            results.append({"id": case.get("id", line_number), "ok": False, "error": "timeout"})
            mismatches += 1
            continue
        ok = left_result == right_result
        if not ok:
            mismatches += 1
        results.append({"id": case.get("id", line_number), "ok": ok, "left": left_result if not ok else None, "right": right_result if not ok else None})
    payload = {"cases": len(results), "mismatches": mismatches, "passed": mismatches == 0, "results": results}
    out = getattr(args, "out", None)
    if out:
        write_text(Path(out), "\n".join(json.dumps(row, sort_keys=True) for row in results) + ("\n" if results else ""))
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"jsonl-compare: {len(results)} cases, {mismatches} mismatches")
        for row in results:
            if not row.get("ok"):
                print(f"  mismatch {row.get('id')}")
    return 0 if mismatches == 0 else 1
