"""Generated module: commands.draft (split from blood_anything.py)."""
from pathlib import Path
import argparse
import contextlib
import io
import json
import sys
import tempfile
from blood_anything_lib.code_utils import (extract_function)
from blood_anything_lib.commands.record import (cmd_gate, cmd_transfuse)
from blood_anything_lib.config import (SCHEMA, __version__)
from blood_anything_lib.drafting import (draft_unit)
from blood_anything_lib.gate.runner import (run_gate)
from blood_anything_lib.gate.tests import (add_env_needs, ensure_port_error, normalize_block)
from blood_anything_lib.languages.python import (UnsupportedDraft)
from blood_anything_lib.recorders.curated import (CURATED_BACKENDS, curated_draft_source, curated_functions)
from blood_anything_lib.state import (load_state, write_text)


def cmd_convert(args):
    project = args.project
    common = argparse.Namespace(project=project, inputs=getattr(args, "inputs", None), adapter=getattr(args, "adapter", None), refresh=bool(getattr(args, "refresh", False)), timeout=getattr(args, "timeout", 120), only=getattr(args, "only", None))
    if getattr(args, "json", False):
        record_buf = io.StringIO()
        with contextlib.redirect_stdout(record_buf):
            cmd_transfuse(argparse.Namespace(**{**vars(common), "json": True}))
        draft_buf = io.StringIO()
        with contextlib.redirect_stdout(draft_buf):
            cmd_draft(argparse.Namespace(project=project, json=True, dry_run=False, only=None, limit=None))
        gate_buf = io.StringIO()
        with contextlib.redirect_stdout(gate_buf):
            gate_rc = cmd_gate(argparse.Namespace(project=project, timeout=getattr(args, "timeout", 120), held_out=getattr(args, "held_out", 8), seed=getattr(args, "seed", 0), json=True, history=False, limit=10))
        def parse_or_text(buf):
            text = buf.getvalue().strip()
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return {"output": text}
        payload = {
            "transfuse": parse_or_text(record_buf),
            "draft": parse_or_text(draft_buf),
            "gate": parse_or_text(gate_buf),
            "ok": gate_rc == 0,
            "tool_version": __version__,
        }
        print(json.dumps(payload, indent=2, sort_keys=True))
        return gate_rc
    cmd_transfuse(common)
    cmd_draft(argparse.Namespace(project=project, json=False, dry_run=False, only=None, limit=None))
    return cmd_gate(argparse.Namespace(project=project, timeout=getattr(args, "timeout", 120), held_out=getattr(args, "held_out", 8), seed=getattr(args, "seed", 0), json=False, history=False, limit=10))


SNIPPET_FILES = {
    "python": "app.py",
    "javascript": "app.js",
    "typescript": "app.ts",
    "go": "app.go",
    "c": "app.c",
    "cpp": "app.cpp",
    "rust": "app.rs",
    "ruby": "app.rb",
    "java": "App.java",
    "bash": "app.sh",
    "lua": "app.lua",
    "perl": "app.pl",
    "awk": "app.awk",
}


SNIPPET_ALIASES = {
    "py": "python",
    "python3": "python",
    "js": "javascript",
    "node": "javascript",
    "nodejs": "javascript",
    "ts": "typescript",
    "rb": "ruby",
    "pl": "perl",
    "rs": "rust",
    "sh": "bash",
    "c++": "cpp",
    "cxx": "cpp",
    "golang": "go",
    "gawk": "awk",
    "mawk": "awk",
}


SNIPPET_LANGUAGES = sorted(set(SNIPPET_FILES) | set(SNIPPET_ALIASES))


def snippet_payload(language, source, timeout=60, gate=False, only=None):
    alias = {"c#": "csharp", "cs": "csharp", "pwsh": "powershell", "ps1": "powershell"}.get(language.lower(), language.lower())
    language = SNIPPET_ALIASES.get(alias, alias)
    if language in CURATED_BACKENDS:
        if not source.strip():
            raise SystemExit("snippet failed: stdin is empty")
        found = curated_functions(source, language)
        if not found:
            raise SystemExit(f"snippet failed: no {language} function found")
        fn_name = found[0]["name"]
        if not CURATED_BACKENDS[language].get("draft"):
            return {"language": language, "blood": f"// {language} draft parser not available for {fn_name}\n", "drafted": [f"{language}:{fn_name}"], "skipped": {}}
        try:
            code = curated_draft_source(language, source)
        except UnsupportedDraft as error:
            raise SystemExit(f"snippet failed: {error.reason}")
        return {"language": language, "blood": code, "drafted": [f"{language}:{fn_name}"], "skipped": {}}
    if language not in SNIPPET_FILES:
        raise SystemExit(f"snippet failed: unsupported language {language}")
    if not source.strip():
        raise SystemExit("snippet failed: stdin is empty")
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        write_text(project / SNIPPET_FILES[language], source)
        recorded = io.StringIO()
        try:
            with contextlib.redirect_stdout(recorded):
                cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=timeout, only=only))
        except SystemExit:
            detail = recorded.getvalue().strip()
            raise SystemExit(f"snippet failed: {detail or 'could not record snippet'}")
        state = load_state(project)
        if only and only not in state["units"]:
            raise SystemExit(f"snippet failed: unknown unit {only}")
        draft_out = io.StringIO()
        with contextlib.redirect_stdout(draft_out):
            cmd_draft(argparse.Namespace(project=str(project), json=True, dry_run=False, only=only, limit=None))
        try:
            drafted_payload = json.loads(draft_out.getvalue())
        except json.JSONDecodeError:
            raise SystemExit(f"snippet failed: draft output was not JSON: {draft_out.getvalue().strip()}")
        port_path = project / "blood/port.blood"
        port_text = port_path.read_text() if port_path.exists() else ""
        payload = {
            "language": language,
            "drafted": drafted_payload.get("drafted", []),
            "skipped": drafted_payload.get("skipped", {}),
            "blood": port_text,
            "tool_version": __version__,
        }
        if gate:
            gate_out = io.StringIO()
            with contextlib.redirect_stdout(gate_out):
                gate_rc = run_gate(project, load_state(project), timeout=timeout, held_out=4, seed=0)
            payload["gate"] = {"passed": gate_rc == 0, "output": gate_out.getvalue().strip()}
    return payload


def cmd_snippet(args):
    file_arg = getattr(args, "file", None)
    if file_arg and file_arg != "-":
        try:
            source = Path(file_arg).read_text()
        except OSError as exc:
            print(f"snippet failed: {exc}")
            return 1
    else:
        source = sys.stdin.read()
    payload = snippet_payload(args.language, source, timeout=getattr(args, "timeout", 60), gate=getattr(args, "gate", False), only=getattr(args, "only", None))
    out = getattr(args, "out", None)
    if out:
        out_path = Path(out).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(payload["blood"])
        payload["out"] = str(out_path)
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"drafted {len(payload['drafted'])} units: {', '.join(payload['drafted']) if payload['drafted'] else 'none'}")
        print(payload["blood"])
        for key, reason in payload["skipped"].items():
            print(f"skipped {key}: {reason}")
        if "out" in payload:
            print(f"wrote: {payload['out']}")
        if "gate" in payload:
            print(payload["gate"]["output"])
    if payload.get("gate") and not payload["gate"]["passed"]:
        return 1
    return 0


def cmd_draft(args):
    if getattr(args, "project", None) == "-":
        if not getattr(args, "language", None):
            raise SystemExit("draft failed: --language is required when project is -")
        return cmd_snippet(argparse.Namespace(language=args.language, json=getattr(args, "json", False), gate=getattr(args, "gate", False), timeout=getattr(args, "timeout", 60), only=getattr(args, "only", None), out=getattr(args, "out", None)))
    project = Path(args.project).resolve()
    state = load_state(project)
    if state.get("schema") != SCHEMA:
        print("draft failed: state schema is old; run transfuse --refresh")
        return 1
    port_path = project / "blood/port.blood"
    if not port_path.exists():
        print("draft failed: blood/port.blood missing")
        return 1
    port_text = port_path.read_text()
    selected = getattr(args, "only", None)
    if selected and selected not in state["units"]:
        print(f"draft failed: unknown unit {selected}")
        return 1
    language = getattr(args, "language", None)
    drafted = []
    skipped = []
    limit = getattr(args, "limit", None)
    considered = 0
    for key in sorted(state["units"]):
        if selected and key != selected:
            continue
        info = state["units"][key]
        if language and info.get("backend", "python") != language:
            continue
        block = extract_function(port_text, info["blood_fn"])
        if block is None:
            skipped.append((key, "function missing from port"))
            continue
        if normalize_block(block) != normalize_block(info["stub"]):
            skipped.append((key, "already implemented"))
            continue
        if limit is not None:
            if considered >= max(0, limit):
                break
            considered += 1
        code, reason = draft_unit(project, info)
        if code is None:
            skipped.append((key, reason))
            continue
        port_text = port_text.replace(block, code, 1)
        drafted.append(key)
    if not getattr(args, "dry_run", False) and drafted:
        port_text = add_env_needs(port_text)
        if "PortError" in port_text:
            port_text = ensure_port_error(port_text)
    dry_run = bool(getattr(args, "dry_run", False))
    if not dry_run:
        port_path.write_text(port_text)
    if args.json:
        print(json.dumps({"drafted": drafted, "skipped": dict(skipped), "dry_run": dry_run, "tool_version": __version__}, indent=2, sort_keys=True))
    else:
        print(f"drafted {len(drafted)} units: {', '.join(drafted) if drafted else 'none'}{' (dry run)' if dry_run else ''}")
        for key, reason in skipped:
            print(f"skipped {key}: {reason}")
        if drafted and not dry_run:
            print(f"next: review blood/port.blood, then run blood-anything gate {project}")
    return 0
