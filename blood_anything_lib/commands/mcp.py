"""Generated module: commands.mcp (split from blood_anything.py)."""
from blood_anything_lib.config import REPO_ROOT
from pathlib import Path
import argparse
import contextlib
import io
import json
import sys
from blood_anything_lib.commands.analysis import (cmd_analyze, cmd_cases, cmd_ci, cmd_confidence, cmd_contract, cmd_diff, cmd_drift, cmd_explain, cmd_history, cmd_languages, cmd_map, cmd_next, cmd_projects, cmd_report, cmd_rules, cmd_worth_it)
from blood_anything_lib.commands.bench import (cmd_bench)
from blood_anything_lib.commands.bridge import (cmd_bridge)
from blood_anything_lib.commands.contracts import (cmd_contracts)
from blood_anything_lib.commands.draft import (cmd_convert, cmd_draft, snippet_payload)
from blood_anything_lib.commands.mutate import (cmd_mutate)
from blood_anything_lib.commands.record import (cmd_bleed, cmd_coverage, cmd_doctor, cmd_fuzz, cmd_gate, cmd_selftest, cmd_setup, cmd_status, cmd_transfuse, cmd_upgrade, context_payload)
from blood_anything_lib.commands.review import (cmd_audit, cmd_bench_sweep, cmd_bundle, cmd_canary, cmd_equiv, cmd_log, cmd_new, cmd_obligations, cmd_pr_card, cmd_prove, cmd_result, cmd_spec, cmd_verifier)
from blood_anything_lib.commands.workflow import (cmd_export, cmd_jsonl_compare, cmd_sync)
from blood_anything_lib.compiler import (build_ir)
from blood_anything_lib.config import (__version__)
from blood_anything_lib.gate.runner import (run_gate)
from blood_anything_lib.profiling import (cmd_profile)
from blood_anything_lib.recorders.adapter import (adapter_command)
from blood_anything_lib.scan import (scan_units)
from blood_anything_lib.state import (load_state)
from blood_anything_lib.utils import (capture_call)


MCP_TOOLS = [
    {"name": "snippet", "description": "Record a pasted function from source text and return drafted Blood as JSON.", "inputSchema": {"type": "object", "properties": {"source": {"type": "string"}, "file": {"type": "string"}, "language": {"type": "string"}, "only": {"type": "string"}, "gate": {"type": "boolean"}, "timeout": {"type": "number"}, "out": {"type": "string"}}, "required": ["language"]}},
    {"name": "analyze", "description": "Return a ranked migration plan as JSON: unit status, readiness, case/error counts, skipped reasons and summary counts.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "adapter": {"type": "string"}, "language": {"type": "string"}, "status": {"type": "string"}, "ready": {"type": "boolean"}, "limit": {"type": "integer"}, "include": {"type": "string"}, "exclude": {"type": "string"}, "blocked": {"type": "boolean"}, "sort": {"type": "string"}, "summary_only": {"type": "boolean"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "profile", "description": "Profile a Python workload with cProfile and rank hot project functions as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "workload": {"type": "array", "items": {"type": "string"}}, "limit": {"type": "integer"}, "timeout": {"type": "number"}}, "required": ["project", "workload"]}},
    {"name": "worth_it", "description": "Estimate the speedup ceiling if the hottest project function became free, compared with a target.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "workload": {"type": "array", "items": {"type": "string"}}, "target": {"type": "number"}, "limit": {"type": "integer"}, "timeout": {"type": "number"}}, "required": ["project", "workload"]}},
    {"name": "report", "description": "Return a migration report as JSON: summary counts, coverage, last gate, skipped reasons and ranked unit rows.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "language": {"type": "string"}, "status": {"type": "string"}, "no_units": {"type": "boolean"}, "no_history": {"type": "boolean"}, "title": {"type": "string"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "projects", "description": "List child projects in a folder with unit counts, languages, recorded/skipped counts and mode as JSON.", "inputSchema": {"type": "object", "properties": {"folder": {"type": "string"}, "filter": {"type": "string"}, "sort": {"type": "string"}, "limit": {"type": "integer"}, "language": {"type": "string"}, "min_units": {"type": "integer"}, "summary": {"type": "boolean"}, "out": {"type": "string"}}, "required": ["folder"]}},
    {"name": "ci", "description": "Return the GitHub Actions workflow that runs blood-anything gate, or write it into the project.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "write": {"type": "boolean"}, "force": {"type": "boolean"}}, "required": ["project"]}},
    {"name": "languages", "description": "List built-in backends and adapter support as JSON.", "inputSchema": {"type": "object", "properties": {"check": {"type": "boolean"}}}},
    {"name": "bundle", "description": "Create a tar.gz archive of a project or list files inside an existing archive.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "out": {"type": "string"}, "list": {"type": "string"}}}},
    {"name": "selftest", "description": "Run the built-in selftest against the Blood compiler.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "bleed", "description": "Profile a workload and record only the hot functions it executes.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "unit": {"type": "string"}, "workload": {"type": "array", "items": {"type": "string"}}, "inputs": {"type": "string"}, "adapter": {"type": "string"}, "refresh": {"type": "boolean"}, "timeout": {"type": "number"}}, "required": ["project"]}},
    {"name": "setup", "description": "Install the agent skill and optionally merge .mcp.json into a project.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "write": {"type": "boolean"}, "check": {"type": "boolean"}}, "required": ["project"]}},
    {"name": "history", "description": "Return passing gate history from state as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "limit": {"type": "integer"}, "reverse": {"type": "boolean"}, "latest": {"type": "boolean"}, "count": {"type": "boolean"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "drift", "description": "Re-ask the original for every recorded input and report behavior changes as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "timeout": {"type": "number"}}, "required": ["project"]}},
    {"name": "cases", "description": "List recorded cases and errors from state as JSON, optionally filtered by unit.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "unit": {"type": "string"}, "errors": {"type": "boolean"}, "limit": {"type": "integer"}, "search": {"type": "string"}, "sort": {"type": "string"}, "result_type": {"type": "string"}, "summary_only": {"type": "boolean"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "contract", "description": "Return the SHA-256 manifest digest and file hashes for state, port, tests, sources and adapter.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "out": {"type": "string"}, "check": {"type": "string"}, "diff": {"type": "string"}}, "required": ["project"]}},
    {"name": "explain", "description": "Return offline guidance for a migration topic, or the topic list when omitted.", "inputSchema": {"type": "object", "properties": {"topic": {"type": "string"}, "search": {"type": "string"}, "count": {"type": "boolean"}}}},
    {"name": "next", "description": "Return the recommended next command and top-ranked unit from the analyze plan as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "language": {"type": "string"}, "status": {"type": "string"}, "all": {"type": "boolean"}, "limit": {"type": "integer"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "map", "description": "Return every unit with status, readiness, Blood function name, location, counts and skipped reason as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "language": {"type": "string"}, "status": {"type": "string"}, "ready": {"type": "boolean"}, "open": {"type": "boolean"}, "search": {"type": "string"}, "limit": {"type": "integer"}, "sort": {"type": "string"}, "errors": {"type": "boolean"}, "cases_min": {"type": "integer"}, "summary": {"type": "boolean"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "diff", "description": "Replay recorded cases against the port and return pass status, failures and diagnostics as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "timeout": {"type": "number"}, "unit": {"type": "string"}, "category": {"type": "string"}, "summary": {"type": "boolean"}, "failures_out": {"type": "string"}, "write_known_failures": {"type": "string"}, "known_failures": {"type": "string"}, "prune_known_failures": {"type": "string"}}, "required": ["project"]}},
    {"name": "rules", "description": "List, add, remove, clear, export, import or query project behavior rules stored in .blood-anything/rules.json.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "add": {"type": "string"}, "remove": {"type": "string"}, "clear": {"type": "boolean"}, "export": {"type": "string"}, "import": {"type": "string"}, "has": {"type": "string"}, "count": {"type": "boolean"}}, "required": ["project"]}},
    {"name": "confidence", "description": "Return the evidence/confidence summary as JSON: level and counts of units, records, errors, coverage and passing gates.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "min": {"type": "string"}, "units": {"type": "boolean"}}, "required": ["project"]}},
    {"name": "audit", "description": "Return migration health findings for stale, unported, unrecorded and skipped units.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "strict": {"type": "boolean"}, "summary_only": {"type": "boolean"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "obligations", "description": "List requires and ensures clauses from contracts.json as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "check": {"type": "boolean"}, "filter": {"type": "string"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "log", "description": "Return recent migration events from state as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "limit": {"type": "integer"}, "event": {"type": "string"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "verifier", "description": "Verify state schema, blood function names, parameter/type lengths and port files.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "canary", "description": "Check recorded cases are varied enough to catch wrong ports.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "unit": {"type": "string"}, "strict": {"type": "boolean"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "convert", "description": "Run transfuse, draft and gate on a project in one call and return combined JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "timeout": {"type": "number"}, "held_out": {"type": "integer"}, "seed": {"type": "integer"}, "inputs": {"type": "string"}, "only": {"type": "string"}, "adapter": {"type": "string"}, "refresh": {"type": "boolean"}}, "required": ["project"]}},
    {"name": "transfuse", "description": "Record every discoverable unit in a project and write state/port stubs as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "timeout": {"type": "number"}, "only": {"type": "string"}, "refresh": {"type": "boolean"}}, "required": ["project"]}},
    {"name": "scan", "description": "List discoverable functions across built-in languages without executing code.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "language": {"type": "string"}, "limit": {"type": "integer"}, "async_only": {"type": "boolean"}, "include": {"type": "string"}, "exclude": {"type": "string"}, "sort": {"type": "string"}, "summary": {"type": "boolean"}, "files": {"type": "boolean"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "context", "description": "Return project state as JSON: units, signatures, cases, errors, coverage, stale list, stubs remaining.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "unit": {"type": "string"}, "summary": {"type": "boolean"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "gate", "description": "Verify the Blood port against recorded, exception and held-out cases. Returns JSON report.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "held_out": {"type": "integer"}, "seed": {"type": "integer"}, "timeout": {"type": "number"}, "history": {"type": "boolean"}, "limit": {"type": "integer"}, "wasm": {"type": "boolean"}, "accept_known_failures": {"type": "integer"}, "base": {"type": "string"}, "junit": {"type": "string"}, "sarif": {"type": "string"}}, "required": ["project"]}},
    {"name": "ir", "description": "Return the migration IR as JSON: units with source metadata, signatures, cases, errors, skipped reasons and backend profile.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "bench", "description": "Compare process time of the original backend and the compiled Blood port as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "unit": {"type": "string"}, "runs": {"type": "integer"}, "timeout": {"type": "number"}, "all": {"type": "boolean"}}, "required": ["project"]}},
    {"name": "upgrade", "description": "Check an existing migration against the installed Blood compiler, report compatibility and diagnostics as JSON, and optionally apply safe repairs.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "repair": {"type": "boolean"}, "timeout": {"type": "number"}, "held_out": {"type": "integer"}, "seed": {"type": "integer"}, "wasm": {"type": "boolean"}}, "required": ["project"]}},
    {"name": "status", "description": "List each port unit as ported, stale, stub or missing.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "agent": {"type": "boolean"}, "language": {"type": "string"}, "strict": {"type": "boolean"}, "unit": {"type": "string"}, "sort": {"type": "string"}, "stale_only": {"type": "boolean"}, "summary_only": {"type": "boolean"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "coverage", "description": "Report which discovered functions are recorded, skipped or missing; optional fail_under (0-100) makes a lower percentage an error.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "fail_under": {"type": "number"}, "min_recorded": {"type": "integer"}, "max_skipped": {"type": "integer"}, "language": {"type": "string"}, "stale": {"type": "boolean"}, "missing": {"type": "boolean"}, "skipped": {"type": "boolean"}, "recorded": {"type": "boolean"}, "files": {"type": "boolean"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "draft", "description": "Auto-fill stubs with best-effort translated Blood drafts for supported Python functions.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "only": {"type": "string"}, "language": {"type": "string"}, "limit": {"type": "integer"}, "dry_run": {"type": "boolean"}}, "required": ["project"]}},
    {"name": "mutate", "description": "Run mutation testing on the Blood port and report surviving mutants.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "limit": {"type": "integer"}, "timeout": {"type": "number"}}, "required": ["project"]}},
    {"name": "doctor", "description": "Report Blood, Python, Node and C compiler availability as JSON.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "bridge", "description": "Build a shared library and Python ctypes wrapper calling the ported Blood functions.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "unit": {"type": "string"}, "language": {"type": "string"}, "timeout": {"type": "number"}}, "required": ["project"]}},
    {"name": "contracts", "description": "Infer, accept, or apply Blood requires/ensures clauses from contracts.json.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "infer": {"type": "boolean"}, "accept": {"type": "string"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "prove", "description": "Exhaustively check a bounded arithmetic claim over small integer assignments and return counterexample evidence as JSON.", "inputSchema": {"type": "object", "properties": {"claim": {"type": "string"}, "vars": {"type": "string"}, "range": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["claim"]}},
    {"name": "sync", "description": "Refresh recordings and draft new stubs while preserving hand-edited Blood functions as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "inputs": {"type": "string"}, "adapter": {"type": "string"}, "only": {"type": "string"}, "timeout": {"type": "number"}}, "required": ["project"]}},
    {"name": "export", "description": "Verify the gate and export a Blood bridge library/header (or entry binary) with SHA-256 manifest.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "out": {"type": "string"}, "binary": {"type": "boolean"}, "skip_gate": {"type": "boolean"}, "timeout": {"type": "number"}}, "required": ["project"]}},
    {"name": "jsonl_compare", "description": "Compare two arbitrary executables over a JSONL case protocol (args/stdin/exit/stdout/stderr).", "inputSchema": {"type": "object", "properties": {"cases": {"type": "string"}, "left": {"type": "string"}, "right": {"type": "string"}, "cwd": {"type": "string"}, "timeout": {"type": "number"}, "out": {"type": "string"}}, "required": ["cases", "left", "right"]}},
    {"name": "result", "description": "Page through recorded cases and errors with offset/limit pagination.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "unit": {"type": "string"}, "offset": {"type": "integer"}, "limit": {"type": "integer"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "pr_card", "description": "Render a concise Markdown PR review card with gate, coverage and confidence evidence.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "out": {"type": "string"}}, "required": ["project"]}},
    {"name": "equiv", "description": "Compare two Blood ports or git refs on the recorded test suite and return equivalence evidence as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "left": {"type": "string"}, "right": {"type": "string"}, "timeout": {"type": "number"}}, "required": ["project", "left", "right"]}},
    {"name": "new", "description": "Start a spec-first Blood project with examples and rules before implementation.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "name": {"type": "string"}, "fn": {"type": "string"}, "params": {"type": "string"}, "returns": {"type": "string"}, "spec": {"type": "string"}, "examples": {"type": "string"}, "rules": {"type": "array", "items": {"type": "string"}}}, "required": ["project"]}},
    {"name": "spec", "description": "Check or approve a spec-first Blood project (approve requires failing tests against the empty stub).", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "action": {"type": "string", "enum": ["check", "approve"]}, "timeout": {"type": "number"}}, "required": ["project", "action"]}},
    {"name": "bench_sweep", "description": "Sweep batch/list sizes through the generated ctypes bridge and report per-call overhead as JSON.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "unit": {"type": "string"}, "sizes": {"type": "string"}, "repeats": {"type": "integer"}, "timeout": {"type": "number"}}, "required": ["project"]}},
    {"name": "fuzz", "description": "Run the gate with fresh seeded held-out inputs from the live original.", "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "cases": {"type": "integer"}, "seed": {"type": "integer"}, "timeout": {"type": "number"}, "journal": {"type": "string"}}, "required": ["project"]}},
]


def mcp_tool_call(name, arguments, cwd):
    if name == "doctor":
        return capture_call(cmd_doctor, argparse.Namespace(json=True))
    if name == "languages":
        return capture_call(cmd_languages, argparse.Namespace(json=True, check=bool(arguments.get("check", False))))
    if name == "explain":
        return capture_call(cmd_explain, argparse.Namespace(topic=arguments.get("topic"), search=arguments.get("search"), count=bool(arguments.get("count", False)), json=True))
    if name == "projects":
        folder_arg = arguments.get("folder")
        if not isinstance(folder_arg, str) or not folder_arg:
            return "missing folder argument", True
        folder = Path(folder_arg)
        if not folder.is_absolute():
            folder = cwd / folder
        return capture_call(cmd_projects, argparse.Namespace(folder=str(folder.resolve()), json=True, filter=arguments.get("filter"), sort=arguments.get("sort"), limit=arguments.get("limit"), language=arguments.get("language"), min_units=arguments.get("min_units"), summary=bool(arguments.get("summary", False)), out=arguments.get("out")))
    if name == "snippet":
        source = arguments.get("source")
        file_arg = arguments.get("file")
        if (not isinstance(source, str) or not source.strip()) and isinstance(file_arg, str) and file_arg:
            file_path = Path(file_arg)
            if not file_path.is_absolute():
                file_path = cwd / file_path
            try:
                source = file_path.read_text()
            except OSError as error:
                return f"cannot read snippet file: {error}", True
        language = arguments.get("language")
        if not isinstance(source, str) or not source.strip() or not isinstance(language, str) or not language:
            return "missing source or language argument", True
        try:
            payload = snippet_payload(language, source, timeout=float(arguments.get("timeout", 60)), gate=bool(arguments.get("gate", False)), only=arguments.get("only"))
        except SystemExit as error:
            return str(error), True
        out = arguments.get("out")
        if isinstance(out, str) and out:
            target = Path(out).resolve()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(payload["blood"])
            payload["out"] = str(target)
        return json.dumps(payload, indent=2, sort_keys=True), False
    project_arg = arguments.get("project")
    if not isinstance(project_arg, str) or not project_arg:
        return "missing project argument", True
    project = Path(project_arg)
    if not project.is_absolute():
        project = cwd / project
    project = project.resolve()
    if name == "analyze":
        return capture_call(cmd_analyze, argparse.Namespace(project=str(project), adapter=arguments.get("adapter"), language=arguments.get("language"), status=arguments.get("status"), ready=bool(arguments.get("ready", False)), limit=arguments.get("limit"), include=arguments.get("include"), exclude=arguments.get("exclude"), blocked=bool(arguments.get("blocked", False)), sort=arguments.get("sort"), summary_only=bool(arguments.get("summary_only", False)), out=arguments.get("out"), json=True))
    if name == "profile":
        workload = list(arguments.get("workload") or [])
        if workload and workload[0] == "--":
            workload = workload[1:]
        return capture_call(cmd_profile, argparse.Namespace(project=str(project), workload=workload, limit=int(arguments.get("limit", 10)), timeout=float(arguments.get("timeout", 60)), json=True))
    if name == "worth_it":
        workload = list(arguments.get("workload") or [])
        if workload and workload[0] == "--":
            workload = workload[1:]
        return capture_call(cmd_worth_it, argparse.Namespace(project=str(project), workload=workload, target=float(arguments.get("target", 1.5)), limit=int(arguments.get("limit", 5)), timeout=float(arguments.get("timeout", 60)), json=True))
    if name == "report":
        return capture_call(cmd_report, argparse.Namespace(project=str(project), json=True, out=arguments.get("out"), language=arguments.get("language"), status=arguments.get("status"), no_units=bool(arguments.get("no_units", False)), no_history=bool(arguments.get("no_history", False)), title=arguments.get("title")))
    if name == "ci":
        return capture_call(cmd_ci, argparse.Namespace(project=str(project), write=bool(arguments.get("write", False)), force=bool(arguments.get("force", False))))
    if name == "bleed":
        workload = arguments.get("workload") or []
        if not isinstance(workload, list):
            return "workload must be a list of strings", True
        return capture_call(cmd_bleed, argparse.Namespace(project=str(project), unit=arguments.get("unit"), workload=[str(item) for item in workload], inputs=arguments.get("inputs"), adapter=arguments.get("adapter"), refresh=bool(arguments.get("refresh", False)), timeout=float(arguments.get("timeout", 120)), json=True))
    if name == "setup":
        return capture_call(cmd_setup, argparse.Namespace(project=str(project), write=bool(arguments.get("write", False)), check=bool(arguments.get("check", False))))
    if name == "bundle":
        return capture_call(cmd_bundle, argparse.Namespace(project=str(project), out=arguments.get("out"), list=arguments.get("list"), json=True))
    if name == "selftest":
        return capture_call(cmd_selftest, argparse.Namespace())
    if name == "history":
        return capture_call(cmd_history, argparse.Namespace(project=str(project), limit=int(arguments.get("limit", 10)), reverse=bool(arguments.get("reverse", False)), latest=bool(arguments.get("latest", False)), count=bool(arguments.get("count", False)), out=arguments.get("out"), json=True))
    if name == "drift":
        return capture_call(cmd_drift, argparse.Namespace(project=str(project), timeout=float(arguments.get("timeout", 60)), json=True))
    if name == "cases":
        return capture_call(cmd_cases, argparse.Namespace(project=str(project), unit=arguments.get("unit"), show=False, json=True, errors=bool(arguments.get("errors", False)), limit=arguments.get("limit"), search=arguments.get("search"), sort=arguments.get("sort"), result_type=arguments.get("result_type"), summary_only=bool(arguments.get("summary_only", False)), out=arguments.get("out")))
    if name == "contract":
        return capture_call(cmd_contract, argparse.Namespace(project=str(project), json=True, out=arguments.get("out"), check=arguments.get("check"), diff=arguments.get("diff")))
    if name == "next":
        return capture_call(cmd_next, argparse.Namespace(project=str(project), json=True, language=arguments.get("language"), status=arguments.get("status"), all=bool(arguments.get("all", False)), limit=arguments.get("limit"), out=arguments.get("out")))
    if name == "map":
        return capture_call(cmd_map, argparse.Namespace(project=str(project), json=True, language=arguments.get("language"), status=arguments.get("status"), ready=bool(arguments.get("ready", False)), open=bool(arguments.get("open", False)), search=arguments.get("search"), limit=arguments.get("limit"), sort=arguments.get("sort"), errors=bool(arguments.get("errors", False)), cases_min=arguments.get("cases_min"), summary=bool(arguments.get("summary", False)), out=arguments.get("out")))
    if name == "diff":
        return capture_call(cmd_diff, argparse.Namespace(project=str(project), timeout=float(arguments.get("timeout", 120)), unit=arguments.get("unit"), category=arguments.get("category"), summary=bool(arguments.get("summary", False)), failures_out=arguments.get("failures_out"), write_known_failures=arguments.get("write_known_failures"), known_failures=arguments.get("known_failures"), prune_known_failures=arguments.get("prune_known_failures"), json=True))
    if name == "rules":
        return capture_call(cmd_rules, argparse.Namespace(project=str(project), add=arguments.get("add"), remove=arguments.get("remove"), clear=bool(arguments.get("clear", False)), export=arguments.get("export"), import_path=arguments.get("import"), has=arguments.get("has"), count=bool(arguments.get("count", False)), json=True))
    if name == "confidence":
        return capture_call(cmd_confidence, argparse.Namespace(project=str(project), json=True, min=arguments.get("min"), units=bool(arguments.get("units", False))))
    if name == "audit":
        return capture_call(cmd_audit, argparse.Namespace(project=str(project), json=True, strict=bool(arguments.get("strict", False)), summary_only=bool(arguments.get("summary_only", False)), out=arguments.get("out")))
    if name == "obligations":
        return capture_call(cmd_obligations, argparse.Namespace(project=str(project), json=True, check=bool(arguments.get("check", False)), filter=arguments.get("filter"), out=arguments.get("out")))
    if name == "log":
        return capture_call(cmd_log, argparse.Namespace(project=str(project), limit=int(arguments.get("limit", 20)), event=arguments.get("event"), out=arguments.get("out"), json=True))
    if name == "verifier":
        return capture_call(cmd_verifier, argparse.Namespace(project=str(project), json=True, out=arguments.get("out")))
    if name == "canary":
        return capture_call(cmd_canary, argparse.Namespace(project=str(project), unit=arguments.get("unit"), strict=bool(arguments.get("strict", False)), out=arguments.get("out"), json=True))
    if name == "convert":
        return capture_call(cmd_convert, argparse.Namespace(project=str(project), inputs=arguments.get("inputs"), adapter=arguments.get("adapter"), refresh=bool(arguments.get("refresh", False)), timeout=float(arguments.get("timeout", 120)), only=arguments.get("only"), held_out=int(arguments.get("held_out", 8)), seed=int(arguments.get("seed", 0)), json=True))
    if name == "transfuse":
        return capture_call(cmd_transfuse, argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=bool(arguments.get("refresh", False)), only=arguments.get("only"), timeout=float(arguments.get("timeout", 60)), json=True))
    if name == "scan":
        units = scan_units(project)
        language = arguments.get("language")
        if isinstance(language, str) and language:
            units = [unit for unit in units if unit.get("language") == language]
        if arguments.get("async_only"):
            units = [unit for unit in units if unit.get("async")]
        include = arguments.get("include")
        exclude = arguments.get("exclude")
        if include or exclude:
            units = [unit for unit in units if (not include or include in f"{unit['key']} {unit.get('file') or ''}") and not (exclude and exclude in f"{unit['key']} {unit.get('file') or ''}")]
        sort_by = arguments.get("sort")
        if sort_by in ("key", "file", "language"):
            units = sorted(units, key=lambda unit: (str(unit.get(sort_by) or ""), unit.get("key") or ""))
        limit = arguments.get("limit")
        if isinstance(limit, int) and limit >= 0:
            units = units[:limit]
        adapter = adapter_command(project)
        payload = {"project": str(project), "adapter": bool(adapter), "summary": {"total": len(units), "async": sum(1 for u in units if u.get("async"))}, "tool_version": __version__}
        if arguments.get("files"):
            file_counts = {}
            for unit in units:
                path = unit.get("file") or "unknown"
                file_counts[path] = file_counts.get(path, 0) + 1
            payload["files"] = dict(sorted(file_counts.items()))
        if not arguments.get("summary"):
            payload["units"] = units
        out = arguments.get("out")
        if isinstance(out, str) and out:
            target = Path(out).resolve()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
            payload["out"] = str(target)
        return json.dumps(payload, indent=2), False
    if name == "ir":
        payload = build_ir(load_state(project))
        out = arguments.get("out")
        if isinstance(out, str) and out:
            target = Path(out).resolve()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
            payload["out"] = str(target)
        return json.dumps(payload, indent=2, sort_keys=True), False
    if name == "bench":
        return capture_call(cmd_bench, argparse.Namespace(
            project=str(project),
            unit=arguments.get("unit"),
            runs=int(arguments.get("runs", 3)),
            timeout=float(arguments.get("timeout", 120)),
            json=True,
            all=bool(arguments.get("all", False)),
        ))
    if name == "upgrade":
        return capture_call(cmd_upgrade, argparse.Namespace(
            project=str(project),
            repair=bool(arguments.get("repair", False)),
            json=True,
            timeout=float(arguments.get("timeout", 120)),
            held_out=int(arguments.get("held_out", 4)),
            seed=int(arguments.get("seed", 0)),
            wasm=bool(arguments.get("wasm", False)),
        ))
    if name == "context":
        payload = context_payload(project)
        unit = arguments.get("unit")
        if unit:
            if unit not in payload.get("units", {}):
                return f"context failed: unknown unit {unit}", True
            payload = dict(payload)
            payload["units"] = {unit: payload["units"][unit]}
        if arguments.get("summary"):
            payload = dict(payload)
            payload.pop("units", None)
            payload.pop("skipped", None)
        out = arguments.get("out")
        if isinstance(out, str) and out:
            target = Path(out).resolve()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
            payload["out"] = str(target)
        return json.dumps(payload, indent=2, sort_keys=True), False
    if name == "status":
        return capture_call(cmd_status, argparse.Namespace(project=str(project), json=True, agent=bool(arguments.get("agent", False)), language=arguments.get("language"), strict=bool(arguments.get("strict", False)), unit=arguments.get("unit"), sort=arguments.get("sort"), stale_only=bool(arguments.get("stale_only", False)), summary_only=bool(arguments.get("summary_only", False)), out=arguments.get("out")))
    if name == "coverage":
        return capture_call(cmd_coverage, argparse.Namespace(project=str(project), json=True, fail_under=arguments.get("fail_under"), min_recorded=arguments.get("min_recorded"), max_skipped=arguments.get("max_skipped"), language=arguments.get("language"), stale=bool(arguments.get("stale", False)), missing=bool(arguments.get("missing", False)), skipped=bool(arguments.get("skipped", False)), recorded=bool(arguments.get("recorded", False)), files=bool(arguments.get("files", False)), out=arguments.get("out")))
    if name == "draft":
        return capture_call(cmd_draft, argparse.Namespace(project=str(project), json=False, only=arguments.get("only"), language=arguments.get("language"), limit=arguments.get("limit"), dry_run=bool(arguments.get("dry_run", False))))
    if name == "mutate":
        return capture_call(cmd_mutate, argparse.Namespace(project=str(project), limit=int(arguments.get("limit", 30)), timeout=float(arguments.get("timeout", 120)), json=True))
    if name == "bridge":
        return capture_call(cmd_bridge, argparse.Namespace(project=str(project), json=True, timeout=float(arguments.get("timeout", 120)), unit=arguments.get("unit"), language=arguments.get("language")))
    if name == "contracts":
        return capture_call(cmd_contracts, argparse.Namespace(project=str(project), json=True, infer=bool(arguments.get("infer", False)), accept=arguments.get("accept"), out=arguments.get("out")))
    if name == "prove":
        return capture_call(cmd_prove, argparse.Namespace(claim=str(arguments.get("claim", "")), vars=str(arguments.get("vars", "a,b")), range=str(arguments.get("range", "3")), limit=int(arguments.get("limit", 200000)), json=True))
    if name == "sync":
        return capture_call(cmd_sync, argparse.Namespace(project=str(project), inputs=arguments.get("inputs"), adapter=arguments.get("adapter"), only=arguments.get("only"), timeout=float(arguments.get("timeout", 120)), json=True))
    if name == "export":
        out_arg = arguments.get("out")
        if isinstance(out_arg, str) and out_arg and not Path(out_arg).is_absolute():
            out_arg = str((cwd / out_arg).resolve())
        return capture_call(cmd_export, argparse.Namespace(project=str(project), out=out_arg, binary=bool(arguments.get("binary", False)), skip_gate=bool(arguments.get("skip_gate", False)), timeout=float(arguments.get("timeout", 120)), json=True))
    if name == "jsonl_compare":
        cases = arguments.get("cases")
        if not isinstance(cases, str) or not cases:
            return "missing cases argument", True
        cases_path = Path(cases)
        if not cases_path.is_absolute():
            cases_path = cwd / cases_path
        cwd_arg = arguments.get("cwd")
        return capture_call(cmd_jsonl_compare, argparse.Namespace(cases=str(cases_path), left=str(arguments.get("left", "")), right=str(arguments.get("right", "")), cwd=str((cwd / cwd_arg).resolve()) if isinstance(cwd_arg, str) and cwd_arg and not Path(cwd_arg).is_absolute() else cwd_arg, timeout=float(arguments.get("timeout", 30)), out=arguments.get("out"), json=True))
    if name == "result":
        return capture_call(cmd_result, argparse.Namespace(project=str(project), unit=arguments.get("unit"), offset=int(arguments.get("offset", 0)), limit=int(arguments.get("limit", 100)), out=arguments.get("out"), json=True))
    if name == "pr_card":
        return capture_call(cmd_pr_card, argparse.Namespace(project=str(project), out=arguments.get("out"), json=True))
    if name == "equiv":
        return capture_call(cmd_equiv, argparse.Namespace(project=str(project), left=str(arguments.get("left", "")), right=str(arguments.get("right", "")), timeout=float(arguments.get("timeout", 120)), json=True))
    if name == "new":
        spec_arg = arguments.get("spec")
        examples_arg = arguments.get("examples")
        if isinstance(spec_arg, str) and spec_arg and not Path(spec_arg).is_absolute():
            spec_arg = str((cwd / spec_arg).resolve())
        if isinstance(examples_arg, str) and examples_arg and not Path(examples_arg).is_absolute():
            examples_arg = str((cwd / examples_arg).resolve())
        rules = arguments.get("rules") or []
        if not isinstance(rules, list):
            rules = [str(rules)]
        return capture_call(cmd_new, argparse.Namespace(project=str(project), name=arguments.get("name"), fn=arguments.get("fn", "main"), params=arguments.get("params", ""), returns=arguments.get("returns", "i64"), spec=spec_arg, examples=examples_arg, rule=rules, json=True))
    if name == "spec":
        return capture_call(cmd_spec, argparse.Namespace(project=str(project), spec_command=str(arguments.get("action", "check")), timeout=float(arguments.get("timeout", 120)), json=True))
    if name == "bench_sweep":
        return capture_call(cmd_bench_sweep, argparse.Namespace(project=str(project), unit=arguments.get("unit"), sizes=str(arguments.get("sizes", "1,10,100")), repeats=int(arguments.get("repeats", 3)), timeout=float(arguments.get("timeout", 120)), json=True))
    if name == "fuzz":
        return capture_call(cmd_fuzz, argparse.Namespace(project=str(project), cases=int(arguments.get("cases", 64)), seed=int(arguments.get("seed", 0)), timeout=float(arguments.get("timeout", 120)), journal=arguments.get("journal"), json=True))
    if name == "gate":
        if arguments.get("history"):
            return capture_call(cmd_gate, argparse.Namespace(project=str(project), timeout=float(arguments.get("timeout", 120)), held_out=int(arguments.get("held_out", 8)), seed=int(arguments.get("seed", 0)), history=True, limit=int(arguments.get("limit", 10)), json=True, wasm=False))
        state = load_state(project)
        buffer = io.StringIO()
        import contextlib
        with contextlib.redirect_stdout(buffer):
            code = run_gate(project, state, timeout=float(arguments.get("timeout", 120)), held_out=int(arguments.get("held_out", 8)), seed=int(arguments.get("seed", 0)), as_json=True, wasm=bool(arguments.get("wasm", False)), accept_known_failures=int(arguments["accept_known_failures"]) if arguments.get("accept_known_failures") is not None else None, base=arguments.get("base"), junit=arguments.get("junit"), sarif=arguments.get("sarif"))
        return buffer.getvalue(), code != 0
    return f"unknown tool: {name}", True


def mcp_handle(request, cwd):
    method = request.get("method")
    req_id = request.get("id")
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}, "resources": {}, "prompts": {}}, "serverInfo": {"name": "blood-anything", "version": __version__}}}
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}
    if method == "resources/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"resources": [
            {"uri": f"blood-anything://docs/{name}", "name": name, "mimeType": "text/markdown", "description": f"Blood Anything documentation: {name}"}
            for name in ("reference.md", "how-it-works.md", "roadmap-research.md", "integrations.md")
        ]}}
    if method == "resources/read":
        params = request.get("params") or {}
        uri = str(params.get("uri", ""))
        name = uri.rsplit("/", 1)[-1]
        if not uri.startswith("blood-anything://docs/") or name not in ("reference.md", "how-it-works.md", "roadmap-research.md", "integrations.md"):
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": f"unknown resource: {uri}"}}
        doc_path = REPO_ROOT / "docs" / name
        text = doc_path.read_text() if doc_path.is_file() else f"Documentation file {name} is not installed in this environment."
        return {"jsonrpc": "2.0", "id": req_id, "result": {"contents": [{"uri": uri, "mimeType": "text/markdown", "text": text}]}}
    if method == "prompts/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"prompts": [
            {"name": "migrate_project", "description": "Plan and verify a Blood migration for a project directory.", "arguments": [{"name": "project", "required": True}]},
            {"name": "review_pr", "description": "Summarize migration status and gate evidence as a PR review card.", "arguments": [{"name": "project", "required": True}]},
        ]}}
    if method == "prompts/get":
        params = request.get("params") or {}
        name = params.get("name")
        arguments = params.get("arguments") or {}
        project = arguments.get("project", ".")
        if name == "migrate_project":
            text = f"Use blood-anything status/analyze on {project}, then draft, gate (with --junit/--sarif when needed), and report the evidence. Never claim a verified port without a passing gate output."
        elif name == "review_pr":
            text = f"Run blood-anything pr-card {project} and blood-anything gate {project}; summarize changed units, test counts, stale/unported risks, and the exact gate summary."
        else:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": f"unknown prompt: {name}"}}
        return {"jsonrpc": "2.0", "id": req_id, "result": {"description": name, "messages": [{"role": "user", "content": {"type": "text", "text": text}}]}}
    if method == "tools/call":
        params = request.get("params") or {}
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            arguments = {}
        try:
            text, is_error = mcp_tool_call(name, arguments, cwd)
        except SystemExit as error:
            text, is_error = str(error), True
        except Exception as error:
            text, is_error = f"{type(error).__name__}: {error}", True
        return {"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": text}], "isError": bool(is_error)}}
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"method not found: {method}"}}


def cmd_mcp(args):
    cwd = Path.cwd()
    http_bind = getattr(args, "http", None)
    if http_bind:
        import http.server
        import socketserver
        bind = str(http_bind)
        if ":" in bind:
            host, port_text = bind.rsplit(":", 1)
            port = int(port_text)
        else:
            host, port = "127.0.0.1", int(bind)

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format, *values):
                return

            def _send_json(self, payload, status=200):
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path in ("/", "/health"):
                    return self._send_json({"name": "blood-anything", "version": __version__, "transport": "http+sse", "endpoints": {"mcp": "/mcp", "messages": "/messages", "sse": "/sse"}})
                if self.path == "/sse":
                    body = "event: endpoint\ndata: /mcp\n\nevent: message\ndata: " + json.dumps({"jsonrpc": "2.0", "method": "notifications/ready"}) + "\n\n"
                    raw = body.encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                self._send_json({"error": "not found"}, 404)

            def do_POST(self):
                if self.path not in ("/mcp", "/messages"):
                    return self._send_json({"error": "not found"}, 404)
                length = int(self.headers.get("Content-Length") or 0)
                try:
                    request = json.loads(self.rfile.read(length) or b"{}")
                    response = mcp_handle(request, cwd)
                except Exception as error:
                    return self._send_json({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(error)}}, 400)
                if response is None:
                    self.send_response(202)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                return self._send_json(response)

        server = socketserver.ThreadingTCPServer((host, port), Handler)
        server.allow_reuse_address = True
        actual_host, actual_port = server.server_address
        sys.stderr.write(f"blood-anything MCP HTTP listening on http://{actual_host}:{actual_port} (POST /mcp, GET /sse)\n")
        sys.stderr.flush()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
        return 0
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError as error:
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(error)}}
        else:
            response = mcp_handle(request, cwd)
        if response is not None:
            try:
                sys.stdout.write(json.dumps(response) + "\n")
                sys.stdout.flush()
            except BrokenPipeError:
                return 0
    return 0
