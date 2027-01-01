"""Generated module: commands.analysis (split from blood_anything.py)."""
from pathlib import Path
import contextlib
import hashlib
import io
import json
import shutil
import subprocess
import sys
import types
from blood_anything_lib.config import (SCHEMA, STATE_DIR, STATE_FILE, __version__)
from blood_anything_lib.gate.runner import (collect_heldout, run_gate)
from blood_anything_lib.gate.tests import (stale_units, unported_units)
from blood_anything_lib.profiling import (profile_workload)
from blood_anything_lib.recorders.adapter import (adapter_command)
from blood_anything_lib.scan import (scan_units)
from blood_anything_lib.state import (load_state, write_text)
from blood_anything_lib.utils import (write_json_out)


def analyze_payload(project, adapter=None):
    discovered = scan_units(project)
    state = None
    state_path = project / STATE_DIR / STATE_FILE
    if state_path.exists():
        state = load_state(project)
    recorded = (state or {}).get("units", {})
    skipped = (state or {}).get("skipped") or {}
    port_path = project / "blood/port.blood"
    port_text = port_path.read_text() if port_path.exists() else ""
    unported = dict(unported_units(port_text, state)) if state is not None and port_path.exists() else {}
    stale = set(stale_units(project, state)) if state is not None and state.get("schema") == SCHEMA else set()
    rows = []
    for unit in discovered:
        key = unit["key"]
        info = recorded.get(key)
        reason = None
        if key in skipped and info is None:
            status = "skipped"
            readiness = "blocked"
            reason = skipped[key]
        elif info is None:
            status = "unrecorded"
            readiness = "ready"
        elif key in stale:
            status = "stale"
            readiness = "ready"
        elif key in unported:
            status = "stub" if unported[key] == "stub" else "missing"
            readiness = "ready"
        else:
            status = "ported"
            readiness = "done"
        rows.append({
            "key": key,
            "file": unit.get("file"),
            "line": unit.get("line"),
            "language": unit.get("language"),
            "async": bool(unit.get("async")),
            "status": status,
            "readiness": readiness,
            "cases": len(info.get("records", [])) if info else 0,
            "errors": len(info.get("errors", [])) if info else 0,
            "reason": reason,
        })
    order = {"unrecorded": 0, "stale": 1, "stub": 2, "missing": 3, "skipped": 4, "ported": 5}
    rows.sort(key=lambda row: (order.get(row["status"], 9), row["key"]))
    by_language = {}
    for row in rows:
        language = row.get("language") or "unknown"
        by_language[language] = by_language.get(language, 0) + 1
    summary = {
        "total": len(rows),
        "ported": sum(1 for row in rows if row["status"] == "ported"),
        "stubs": sum(1 for row in rows if row["status"] in ("stub", "missing")),
        "stale": sum(1 for row in rows if row["status"] == "stale"),
        "skipped": sum(1 for row in rows if row["status"] == "skipped"),
        "unrecorded": sum(1 for row in rows if row["status"] == "unrecorded"),
        "by_language": dict(sorted(by_language.items())),
    }
    if summary["stale"]:
        next_step = f"blood-anything transfuse {project} --refresh"
    elif summary["unrecorded"]:
        next_step = f"blood-anything transfuse {project}"
    elif summary["stubs"]:
        next_step = f"blood-anything draft {project} && blood-anything gate {project}"
    elif summary["total"] == 0:
        next_step = f"blood-anything scan {project}"
    else:
        next_step = f"blood-anything gate {project}"
    return {
        "project": str(project),
        "tool_version": __version__,
        "schema": (state or {}).get("schema"),
        "mode": (state or {}).get("mode"),
        "adapter": bool(adapter or (state or {}).get("adapter")),
        "summary": summary,
        "next_step": next_step,
        "units": rows,
    }


def cmd_analyze(args):
    project = Path(args.project).resolve()
    payload = analyze_payload(project, adapter_command(project, getattr(args, "adapter", None)))
    include = getattr(args, "include", None)
    exclude = getattr(args, "exclude", None)
    ready_only = getattr(args, "ready", False)
    status_filter = getattr(args, "status", None)
    language_filter = getattr(args, "language", None)
    blocked_only = getattr(args, "blocked", False)
    if include or exclude or ready_only or status_filter or language_filter or blocked_only:
        rows = []
        for row in payload["units"]:
            hay = f"{row['key']} {row.get('file') or ''}"
            if include and include not in hay:
                continue
            if exclude and exclude in hay:
                continue
            if ready_only and row["readiness"] != "ready":
                continue
            if status_filter and row["status"] != status_filter:
                continue
            if language_filter and row.get("language") != language_filter:
                continue
            if blocked_only and row["readiness"] != "blocked":
                continue
            rows.append(row)
        payload = dict(payload)
        payload["units"] = rows
        payload["filtered"] = len(rows)
    limit = getattr(args, "limit", None)
    if limit is not None:
        payload = dict(payload)
        payload["units"] = payload["units"][:max(0, limit)]
    order = getattr(args, "sort", None)
    if order:
        rows = list(payload["units"])
        if order == "key":
            rows.sort(key=lambda row: row["key"])
        elif order in ("status", "readiness", "backend"):
            rows.sort(key=lambda row: (str(row.get(order) or ""), row["key"]))
        else:
            rows.sort(key=lambda row: (-row[order], row["key"]))
        payload = dict(payload)
        payload["units"] = rows
        payload["sort"] = order
    if getattr(args, "summary_only", False):
        payload = dict(payload)
        payload.pop("units", None)
    out = getattr(args, "out", None)
    if out:
        out_path = write_json_out(out, payload)
        if not getattr(args, "json", False):
            print(f"wrote analyze: {out_path}")
            return 0
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    summary = payload["summary"]
    print(f"analyze {payload['project']}: {summary['total']} units, {summary['ported']} ported, {summary['stubs']} stubs, {summary['stale']} stale, {summary['unrecorded']} unrecorded, {summary['skipped']} skipped")
    for row in payload.get("units") or []:
        note = f" ({row['reason']})" if row.get("reason") else ""
        print(f"{row['status']:10} {row['readiness']:7} {row['key']}  {row['file']}:{row['line']}  {row['cases']} cases, {row['errors']} errors{note}")
    return 0


def ci_workflow_text():
    return (
        "name: Blood Anything\n"
        "on:\n"
        "  push:\n"
        "    branches: [main]\n"
        "  pull_request:\n"
        "jobs:\n"
        "  gate:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - uses: actions/checkout@v4\n"
        "      - uses: actions/setup-python@v5\n"
        "        with:\n"
        "          python-version: \"3.14\"\n"
        "      - uses: actions/setup-node@v4\n"
        "        with:\n"
        "          node-version: \"22\"\n"
        "      - name: Install Blood\n"
        "        run: |\n"
        "          curl -fsSL https://blood-lang.org/install.sh | sh\n"
        "          echo \"$HOME/.blood/bin\" >> \"$GITHUB_PATH\"\n"
        "      - name: Install blood-anything\n"
        f"        run: pip install \"git+https://github.com/lw-xiong/blood-anything@v{__version__}\"\n"
        "      - name: Gate\n"
        "        run: blood-anything gate .\n"
    )


def cmd_ci(args):
    project = Path(args.project).resolve()
    text = ci_workflow_text()
    target = project / ".github/workflows/blood-anything.yml"
    if getattr(args, "check", False):
        if not target.exists():
            print(f"ci check failed: {target} missing")
            return 1
        if target.read_text() != text:
            print(f"ci check failed: {target} differs from current template")
            return 1
        print(f"ci check: {target} is current")
        return 0
    if not getattr(args, "write", False):
        sys.stdout.write(text)
        return 0
    if target.exists() and not getattr(args, "force", False):
        print(f"kept existing {target} (pass --force to overwrite)")
        return 0
    write_text(target, text)
    print(f"wrote {target}")
    return 0


def report_payload(project):
    state_path = project / STATE_DIR / STATE_FILE
    if not state_path.exists():
        raise SystemExit("report failed: missing .blood-anything/state.json; run transfuse first")
    state = load_state(project)
    analyze = analyze_payload(project)
    coverage = coverage_payload(project)
    return {
        "project": str(project),
        "tool_version": __version__,
        "mode": state.get("mode"),
        "schema": state.get("schema"),
        "summary": analyze["summary"],
        "coverage": {
            "percent": coverage["percent"],
            "discovered": coverage["discovered"],
            "recorded": coverage["recorded"],
            "recorded_in_scan": coverage["recorded_in_scan"],
        },
        "last_gate": state.get("last_gate"),
        "gate_history": list(state.get("gate_history") or []),
        "confidence": confidence_payload(project)["level"],
        "rules": load_rules(project),
        "skipped": coverage["skipped"],
        "units": analyze["units"],
    }


def filter_report_by_language(payload, language):
    rows = [row for row in payload.get("units", []) if row.get("language") == language]
    summary = dict(payload["summary"])
    summary["total"] = len(rows)
    summary["ported"] = sum(1 for row in rows if row.get("status") == "ported")
    summary["stubs"] = sum(1 for row in rows if row.get("status") in ("stub", "missing"))
    summary["stale"] = sum(1 for row in rows if row.get("status") == "stale")
    summary["unrecorded"] = sum(1 for row in rows if row.get("status") == "unrecorded")
    summary["skipped"] = sum(1 for row in rows if row.get("status") == "skipped")
    summary["by_language"] = {language: len(rows)} if rows else {}
    filtered = dict(payload)
    filtered["units"] = rows
    filtered["summary"] = summary
    return filtered


def filter_report_by_status(payload, status):
    rows = [row for row in payload.get("units", []) if row.get("status") == status]
    summary = dict(payload["summary"])
    summary["total"] = len(rows)
    summary["ported"] = sum(1 for row in rows if row.get("status") == "ported")
    summary["stubs"] = sum(1 for row in rows if row.get("status") in ("stub", "missing"))
    summary["stale"] = sum(1 for row in rows if row.get("status") == "stale")
    summary["unrecorded"] = sum(1 for row in rows if row.get("status") == "unrecorded")
    summary["skipped"] = sum(1 for row in rows if row.get("status") == "skipped")
    by_language = {}
    for row in rows:
        language = row.get("language") or "unknown"
        by_language[language] = by_language.get(language, 0) + 1
    summary["by_language"] = dict(sorted(by_language.items()))
    filtered = dict(payload)
    filtered["units"] = rows
    filtered["summary"] = summary
    return filtered


def report_markdown(payload):
    summary = payload["summary"]
    coverage = payload["coverage"]
    heading = payload.get("title") or f"Blood Anything report: {payload['project']}"
    lines = [
        f"# {heading}",
        "",
        f"- Tool: blood-anything {payload['tool_version']} (schema {payload['schema']})",
        f"- Mode: {payload['mode'] or 'unknown'}",
        f"- Units: {summary['total']} total, {summary['ported']} ported, {summary['stubs']} stubs, {summary['stale']} stale, {summary['unrecorded']} unrecorded, {summary['skipped']} skipped",
        f"- Coverage: {coverage['percent']}% ({coverage['recorded_in_scan']}/{coverage['discovered']} discovered units recorded; {coverage['recorded']} total recorded)",
        f"- Confidence: {payload.get('confidence')}",
    ]
    by_language = summary.get("by_language") or {}
    if by_language:
        lines.append("- Languages: " + ", ".join(f"{name}: {count}" for name, count in sorted(by_language.items())))
    gate = payload.get("last_gate")
    if gate:
        lines.append(f"- Last gate: {gate.get('tests') or 'passed'} (seed {gate.get('seed')}, held-out {gate.get('held_out')})")
    else:
        lines.append("- Last gate: not run")
    lines += ["", "| Status | Readiness | Unit | Location | Cases | Errors | Reason |", "| --- | --- | --- | --- | ---: | ---: | --- |"]
    for row in payload.get("units") or []:
        location = f"{row['file']}:{row['line']}" if row.get("file") else ""
        lines.append(f"| {row['status']} | {row['readiness']} | `{row['key']}` | {location} | {row['cases']} | {row['errors']} | {row.get('reason') or ''} |")
    lines.append("")
    return "\n".join(lines)


def cmd_report(args):
    project = Path(args.project).resolve()
    payload = report_payload(project)
    language = getattr(args, "language", None)
    if language:
        payload = filter_report_by_language(payload, language)
    status = getattr(args, "status", None)
    if status:
        payload = filter_report_by_status(payload, status)
    if getattr(args, "no_history", False):
        payload = dict(payload)
        payload.pop("gate_history", None)
    if getattr(args, "title", None):
        payload = dict(payload)
        payload["title"] = args.title
    if getattr(args, "no_units", False):
        payload = dict(payload)
        payload.pop("units", None)
    if getattr(args, "json", False):
        text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    else:
        text = report_markdown(payload)
    out = getattr(args, "out", None)
    if out:
        target = Path(out).resolve()
        write_text(target, text)
        print(f"wrote {target}")
        return 0
    sys.stdout.write(text)
    return 0


def projects_payload(folder):
    folder = Path(folder).resolve()
    rows = []
    for child in sorted(folder.iterdir()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        units = scan_units(child)
        state_path = child / STATE_DIR / STATE_FILE
        state = None
        if state_path.exists():
            try:
                state = load_state(child)
            except SystemExit:
                state = None
        if not units and state is None:
            continue
        languages = sorted({unit.get("language", "unknown") for unit in units})
        rows.append({
            "name": child.name,
            "path": str(child),
            "units": len(units),
            "languages": languages,
            "recorded": len((state or {}).get("units", {})),
            "skipped": len((state or {}).get("skipped") or {}),
            "mode": (state or {}).get("mode"),
            "last_gate": (state or {}).get("last_gate"),
            "confidence": confidence_payload(child)["level"] if state else None,
        })
    return {"folder": str(folder), "tool_version": __version__, "projects": rows}


def cmd_projects(args):
    payload = projects_payload(args.folder)
    text = getattr(args, "filter", None)
    if text:
        payload = dict(payload)
        payload["projects"] = [row for row in payload["projects"] if text in row["name"] or text in row["path"]]
    order = getattr(args, "sort", None)
    if order:
        rows = list(payload["projects"])
        if order == "name":
            rows.sort(key=lambda row: row["name"])
        elif order == "units":
            rows.sort(key=lambda row: (-row["units"], row["name"]))
        elif order == "recorded":
            rows.sort(key=lambda row: (-row["recorded"], row["name"]))
        else:
            rank = {"unverified": 0, "partial": 1, "gated": 2}
            rows.sort(key=lambda row: (-rank.get(row.get("confidence"), -1), row["name"]))
        payload = dict(payload)
        payload["projects"] = rows
    limit = getattr(args, "limit", None)
    if limit is not None:
        payload = dict(payload)
        payload["projects"] = payload["projects"][:max(0, limit)]
    language = getattr(args, "language", None)
    if language:
        payload = dict(payload)
        payload["projects"] = [row for row in payload["projects"] if language in row["languages"]]
    minimum_units = getattr(args, "min_units", None)
    if minimum_units is not None:
        payload = dict(payload)
        payload["projects"] = [row for row in payload["projects"] if row["units"] >= minimum_units]
    if getattr(args, "summary", False):
        rows = payload["projects"]
        totals = {
            "projects": len(rows),
            "units": sum(row["units"] for row in rows),
            "recorded": sum(row["recorded"] for row in rows),
            "skipped": sum(row["skipped"] for row in rows),
        }
        summary_payload = {"folder": payload["folder"], "tool_version": __version__, "summary": totals}
        if getattr(args, "json", False):
            print(json.dumps(summary_payload, indent=2, sort_keys=True))
        else:
            print(f"projects: {totals['projects']} projects, {totals['units']} units, {totals['recorded']} recorded, {totals['skipped']} skipped")
        return 0
    out = getattr(args, "out", None)
    if out:
        out_path = write_json_out(out, payload)
        if not getattr(args, "json", False):
            print(f"wrote projects: {out_path}")
            return 0
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    if not payload["projects"]:
        print(f"projects: no projects found under {payload['folder']}")
        return 0
    for row in payload["projects"]:
        langs = ",".join(row["languages"]) or "unknown"
        print(f"{row['name']:24} {row['units']:4} units  {row['recorded']:4} recorded  {row['skipped']:3} skipped  {langs}  {row['path']}")
    return 0


def cmd_worth_it(args):
    project = Path(args.project).resolve()
    matched, total = profile_workload(project, args.workload, args.timeout)
    if not matched:
        raise SystemExit("worth-it: no project function matched the workload")
    rows = []
    for item in matched[: max(1, getattr(args, "limit", 5))]:
        remaining = total - item["tottime"]
        ceiling = round(total / remaining, 2) if remaining > 0 else None
        unit = item["unit"]
        rows.append({
            "key": unit["key"],
            "file": unit["file"],
            "line": unit.get("line"),
            "time_ms": round(item["tottime"] * 1000, 3),
            "share_percent": round(item["tottime"] / total * 100, 1) if total else 0.0,
            "ceiling_speedup": ceiling,
        })
    hot = rows[0]
    target = getattr(args, "target", 1.5)
    state_path = project / STATE_DIR / STATE_FILE
    estimate_cases = 0
    estimate_lines = 0
    if state_path.exists():
        try:
            st = load_state(project)
            estimate_cases = sum(len(info.get("records", [])) + len(info.get("errors", [])) for info in st.get("units", {}).values())
            source_file = project / (st.get("units", {}).get(hot["key"], {}).get("file") or "")
            if source_file.is_file():
                estimate_lines = len(source_file.read_text().splitlines())
        except Exception:
            pass
    estimated_tokens = 600 + estimate_cases * 60 + min(estimate_lines, 400) * 8
    payload = {
        "project": str(project),
        "tool_version": __version__,
        "workload": args.workload,
        "target": target,
        "hot_unit": hot["key"],
        "hot_time_ms": hot["time_ms"],
        "hot_share_percent": hot["share_percent"],
        "project_time_ms": round(sum(item["tottime"] for item in matched) * 1000, 3),
        "workload_time_ms": round(total * 1000, 3),
        "ceiling_speedup": hot["ceiling_speedup"],
        "meets_target": bool(hot["ceiling_speedup"] is not None and hot["ceiling_speedup"] >= target),
        "candidates": rows,
        "estimates": {
            "recorded_cases": estimate_cases,
            "source_lines": estimate_lines,
            "port_tokens_estimate": estimated_tokens,
            "port_minutes_estimate": round(estimated_tokens / 12000, 1),
            "basis": "rough planning estimate from recorded cases and source size; not a measured benchmark",
        },
    }
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    ceiling = "unbounded" if payload["ceiling_speedup"] is None else f"{payload['ceiling_speedup']}x"
    print(f"hot unit: {payload['hot_unit']} ({payload['hot_time_ms']} ms, {payload['hot_share_percent']}% of project time)")
    print(f"ceiling speedup if {payload['hot_unit']} becomes free: {ceiling}; target {target}x: {'met' if payload['meets_target'] else 'not met'}")
    for row in rows:
        row_ceiling = "unbounded" if row["ceiling_speedup"] is None else f"{row['ceiling_speedup']}x"
        print(f"  {row['time_ms']:9.3f} ms  {row['share_percent']:5.1f}%  {row_ceiling:>10}  {row['key']}")
    return 0


def languages_payload():
    return {
        "tool_version": __version__,
        "builtin": [
            {"name": "python", "extensions": [".py"], "recording": "built-in worker", "draft": True},
            {"name": "javascript", "extensions": [".js", ".mjs"], "recording": "node", "draft": True},
            {"name": "typescript", "extensions": [".ts", ".mts"], "recording": "node native type stripping (22.18+)", "draft": True},
            {"name": "go", "extensions": [".go"], "recording": "built-in go test harness", "draft": True},
            {"name": "c", "extensions": [".c"], "recording": "built-in C harness", "draft": True},
            {"name": "rust", "extensions": [".rs"], "recording": "built-in rustc harness", "draft": True},
            {"name": "ruby", "extensions": [".rb"], "recording": "built-in ruby harness", "draft": True},
            {"name": "cpp", "extensions": [".cpp", ".cc", ".cxx"], "recording": "built-in C++ harness", "draft": True},
            {"name": "java", "extensions": [".java"], "recording": "built-in javac harness", "draft": True},
            {"name": "bash", "extensions": [".sh", ".bash"], "recording": "built-in bash harness", "draft": False},
            {"name": "lua", "extensions": [".lua"], "recording": "built-in lua harness", "draft": True},
            {"name": "perl", "extensions": [".pl", ".pm"], "recording": "built-in perl harness", "draft": True},
            {"name": "awk", "extensions": [".awk"], "recording": "built-in awk harness", "draft": False},
            {"name": "php", "extensions": [".php"], "recording": "curated discovery + toolchain", "draft": True},
            {"name": "csharp", "extensions": [".cs"], "recording": "curated discovery + toolchain", "draft": True},
            {"name": "kotlin", "extensions": [".kt"], "recording": "curated discovery + toolchain", "draft": True},
            {"name": "swift", "extensions": [".swift"], "recording": "curated discovery + toolchain", "draft": True},
            {"name": "powershell", "extensions": [".ps1"], "recording": "curated discovery + toolchain", "draft": False},
        ],
        "adapter": {
            "protocol": "docs/adapters.md",
            "recording": "JSON adapter executable in .blood-anything/adapter",
            "draft_languages": [],
            "note": "any language can record through the adapter protocol",
        },
    }


def language_toolchains():
    node = shutil.which("node")
    typescript_available = False
    if node:
        try:
            version = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=10).stdout.strip().lstrip("v").split(".")
            typescript_available = (int(version[0]), int(version[1])) >= (22, 18)
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            typescript_available = False
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    cpp = shutil.which("g++") or shutil.which("clang++")
    javac = shutil.which("javac")
    java = shutil.which("java")
    lua = shutil.which("lua") or shutil.which("lua5.4") or shutil.which("lua5.3")
    return {
        "python": (sys.executable, True),
        "javascript": (node, bool(node)),
        "typescript": (node, typescript_available),
        "go": (shutil.which("go"), bool(shutil.which("go"))),
        "c": (cc, bool(cc)),
        "cpp": (cpp, bool(cpp)),
        "rust": (shutil.which("rustc"), bool(shutil.which("rustc"))),
        "ruby": (shutil.which("ruby"), bool(shutil.which("ruby"))),
        "java": (javac, bool(javac and java)),
        "bash": (shutil.which("bash"), bool(shutil.which("bash"))),
        "lua": (lua, bool(lua)),
        "perl": (shutil.which("perl"), bool(shutil.which("perl"))),
        "awk": (shutil.which("awk") or shutil.which("gawk") or shutil.which("mawk"), bool(shutil.which("awk") or shutil.which("gawk") or shutil.which("mawk"))),
        "php": (shutil.which("php"), bool(shutil.which("php"))),
        "csharp": (shutil.which("dotnet"), bool(shutil.which("dotnet"))),
        "kotlin": (shutil.which("kotlinc"), bool(shutil.which("kotlinc"))),
        "swift": (shutil.which("swiftc"), bool(shutil.which("swiftc"))),
        "powershell": (shutil.which("pwsh") or shutil.which("powershell"), bool(shutil.which("pwsh") or shutil.which("powershell"))),
    }


def cmd_languages(args):
    payload = languages_payload()
    if getattr(args, "check", False):
        tools = language_toolchains()
        payload = dict(payload)
        enriched = []
        for row in payload["builtin"]:
            row = dict(row)
            path, available = tools.get(row["name"], (None, False))
            row["toolchain"] = path
            row["available"] = bool(available)
            enriched.append(row)
        payload["builtin"] = enriched
        payload["toolchain_summary"] = {
            "available": sorted(row["name"] for row in enriched if row["available"]),
            "missing": sorted(row["name"] for row in enriched if not row["available"]),
        }
    language = getattr(args, "language", None)
    if language:
        payload = dict(payload)
        payload["builtin"] = [row for row in payload["builtin"] if row["name"] == language]
        if not payload["builtin"] and language != "adapter":
            raise SystemExit(f"languages failed: unknown language {language}")
    ext = getattr(args, "ext", None)
    if ext:
        ext = ext if ext.startswith(".") else "." + ext
        payload = dict(payload)
        payload["builtin"] = [row for row in payload["builtin"] if ext in row["extensions"]]
    if "toolchain_summary" in payload and (language or ext):
        payload = dict(payload)
        payload["toolchain_summary"] = {
            "available": sorted(row["name"] for row in payload["builtin"] if row["available"]),
            "missing": sorted(row["name"] for row in payload["builtin"] if not row["available"]),
        }
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    for row in payload["builtin"]:
        suffix = ""
        if getattr(args, "check", False):
            suffix = f"  [{'available: ' + str(row.get('toolchain')) if row.get('available') else 'not found'}]"
        print(f"{row['name']:12} {', '.join(row['extensions']):12} {row['recording']}{suffix}")
    print(f"adapter      {payload['adapter']['protocol']} (draft: {', '.join(payload['adapter']['draft_languages'])}; any language via adapter)")
    if getattr(args, "check", False):
        summary = payload.get("toolchain_summary") or {"available": [], "missing": []}
        missing = f", missing: {', '.join(summary['missing'])}" if summary["missing"] else ""
        print(f"toolchains: {len(summary['available'])}/{len(payload['builtin'])} available{missing}")
    return 0


def history_payload(project, limit=10):
    state_path = project / STATE_DIR / STATE_FILE
    if not state_path.exists():
        raise SystemExit("history failed: missing .blood-anything/state.json; run transfuse first")
    state = load_state(project)
    history = list(state.get("gate_history") or [])
    if not history and state.get("last_gate"):
        history = [state["last_gate"]]
    return {
        "project": str(project),
        "tool_version": __version__,
        "history": history[-limit:] if limit > 0 else history,
    }


def cmd_history(args):
    project = Path(args.project).resolve()
    payload = history_payload(project, getattr(args, "limit", 10))
    if getattr(args, "reverse", False):
        payload = dict(payload)
        payload["history"] = list(reversed(payload["history"]))
    if getattr(args, "latest", False):
        payload = dict(payload)
        payload["history"] = payload["history"][-1:] if payload["history"] else []
    if getattr(args, "count", False):
        count = len(payload["history"])
        if getattr(args, "json", False):
            print(json.dumps({"project": str(project), "tool_version": __version__, "count": count}, indent=2, sort_keys=True))
        else:
            print(count)
        return 0
    out = getattr(args, "out", None)
    if out:
        out_path = Path(out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        if not getattr(args, "json", False):
            print(f"wrote history: {out_path}")
            return 0
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    if not payload["history"]:
        print("history: no passing gates recorded yet")
        return 0
    for entry in payload["history"]:
        print(f"seed={entry.get('seed')} held_out={entry.get('held_out')} tool={entry.get('tool_version')} tests={entry.get('tests')}")
    return 0


def drift_payload(project, timeout=60):
    state_path = project / STATE_DIR / STATE_FILE
    if not state_path.exists():
        raise SystemExit("drift failed: missing .blood-anything/state.json; run transfuse first")
    state = load_state(project)
    extra = {}
    for key, info in state["units"].items():
        cases = [record["args"] for record in info.get("records", [])]
        cases += [error["args"] for error in info.get("errors", [])]
        if cases:
            extra[key] = cases
    if not extra:
        return {"project": str(project), "tool_version": __version__, "changed": False, "stale": [], "summary": {"units": 0, "changed": 0, "checked_cases": 0}, "units": []}
    infos = collect_heldout(project, state, extra, timeout)
    rows = []
    for key in sorted(extra):
        info = state["units"][key]
        current = infos.get(key)
        differences = []
        if current is None:
            differences.append({"args": None, "recorded": "recorded", "current": "recording failed"})
        else:
            recorded_map = {}
            for record in info.get("records", []):
                label = json.dumps(record["args"], sort_keys=True)
                recorded_map[label] = {"result": record.get("result"), "result_type": record.get("result_type")}
            for error in info.get("errors", []):
                label = json.dumps(error["args"], sort_keys=True)
                recorded_map[label] = {"error": error.get("error")}
            current_map = {}
            for record in current.get("records", []):
                label = json.dumps(record["args"], sort_keys=True)
                current_map[label] = {"result": record.get("result"), "result_type": record.get("result_type")}
            for error in current.get("errors", []):
                label = json.dumps(error["args"], sort_keys=True)
                current_map[label] = {"error": error.get("error")}
            for label in sorted(set(recorded_map) | set(current_map)):
                if recorded_map.get(label) != current_map.get(label):
                    differences.append({"args": json.loads(label), "recorded": recorded_map.get(label), "current": current_map.get(label)})
        rows.append({"key": key, "changed": bool(differences), "checked": len(extra[key]), "differences": differences[:20]})
    changed_count = sum(1 for row in rows if row["changed"])
    return {
        "project": str(project),
        "tool_version": __version__,
        "changed": changed_count > 0,
        "stale": stale_units(project, state) if state.get("schema") == SCHEMA else [],
        "summary": {"units": len(rows), "changed": changed_count, "checked_cases": sum(row["checked"] for row in rows)},
        "units": rows,
    }


def cmd_drift(args):
    project = Path(args.project).resolve()
    payload = drift_payload(project, getattr(args, "timeout", 60))
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 1 if payload["changed"] else 0
    summary = payload["summary"]
    if not payload["changed"]:
        print(f"drift: no behavior changes across {summary['units']} units, {summary['checked_cases']} cases")
        return 0
    print(f"drift: {summary['changed']}/{summary['units']} units changed across {summary['checked_cases']} cases")
    for row in payload["units"]:
        if not row["changed"]:
            continue
        print(f"  {row['key']}: {len(row['differences'])} differences")
        for diff in row["differences"][:5]:
            print(f"    args={diff['args']} recorded={diff['recorded']} current={diff['current']}")
    return 1


def cases_payload(project, unit=None):
    state_path = project / STATE_DIR / STATE_FILE
    if not state_path.exists():
        raise SystemExit("cases failed: missing .blood-anything/state.json; run transfuse first")
    state = load_state(project)
    keys = sorted(state["units"])
    if unit is not None:
        if unit not in state["units"]:
            raise SystemExit(f"cases failed: unknown unit {unit}")
        keys = [unit]
    units = {}
    total_records = 0
    total_errors = 0
    for key in keys:
        info = state["units"][key]
        records = [{"args": record.get("args"), "result": record.get("result"), "result_type": record.get("result_type")} for record in info.get("records", [])]
        errors = [{"args": error.get("args"), "error": error.get("error")} for error in info.get("errors", [])]
        total_records += len(records)
        total_errors += len(errors)
        units[key] = {
            "blood_fn": info.get("blood_fn"),
            "counts": {"records": len(records), "errors": len(errors)},
            "result_types": sorted({record.get("result_type") for record in records if record.get("result_type")}),
            "records": records,
            "errors": errors,
        }
    return {
        "project": str(project),
        "tool_version": __version__,
        "summary": {"units": len(units), "records": total_records, "errors": total_errors},
        "units": units,
    }


def cmd_cases(args):
    project = Path(args.project).resolve()
    payload = cases_payload(project, getattr(args, "unit", None))
    limit = getattr(args, "limit", None)
    if limit is not None:
        for info in payload["units"].values():
            info["records"] = info["records"][:max(0, limit)]
            info["errors"] = info["errors"][:max(0, limit)]
    search = getattr(args, "search", None)
    if search:
        needle = search.lower()
        units = {}
        for key, info in payload["units"].items():
            hay = key + " " + json.dumps({"records": info["records"], "errors": info["errors"]}, sort_keys=True)
            if needle in hay.lower():
                units[key] = info
        payload = dict(payload)
        payload["units"] = units
        payload["summary"] = {
            "units": len(units),
            "records": sum(info["counts"]["records"] for info in units.values()),
            "errors": sum(info["counts"]["errors"] for info in units.values()),
        }
    if getattr(args, "errors", False):
        units = {key: info for key, info in payload["units"].items() if info["counts"]["errors"] > 0}
        payload = dict(payload)
        payload["units"] = units
        payload["summary"] = {
            "units": len(units),
            "records": sum(info["counts"]["records"] for info in units.values()),
            "errors": sum(info["counts"]["errors"] for info in units.values()),
        }
    result_type = getattr(args, "result_type", None)
    if result_type:
        filtered = {}
        for key, info in payload["units"].items():
            records = [record for record in info["records"] if record.get("result_type") == result_type]
            if records:
                copy_info = dict(info)
                copy_info["records"] = records
                copy_info["counts"] = {"records": len(records), "errors": info["counts"]["errors"]}
                filtered[key] = copy_info
        payload = dict(payload)
        payload["units"] = filtered
        payload["summary"] = {
            "units": len(filtered),
            "records": sum(info["counts"]["records"] for info in filtered.values()),
            "errors": sum(info["counts"]["errors"] for info in filtered.values()),
        }
    order = getattr(args, "sort", None)
    if order:
        units = payload["units"]
        if order == "key":
            items = sorted(units.items())
        else:
            items = sorted(units.items(), key=lambda pair: (-pair[1]["counts"][order], pair[0]))
        payload = dict(payload)
        payload["units"] = dict(items)
        payload["sort"] = order
    out = getattr(args, "out", None)
    if out:
        out_path = write_json_out(out, payload)
        if not getattr(args, "json", False):
            print(f"wrote cases: {out_path}")
    if getattr(args, "summary_only", False):
        payload = dict(payload)
        payload.pop("units", None)
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    summary = payload["summary"]
    print(f"cases: {summary['units']} units, {summary['records']} records, {summary['errors']} errors")
    for key, info in (payload.get("units") or {}).items():
        counts = info["counts"]
        types = ",".join(info["result_types"]) or "-"
        print(f"{key}: {counts['records']} records, {counts['errors']} errors, types {types}")
        if getattr(args, "show", False):
            for record in info["records"]:
                print(f"  args={record['args']} -> {record['result']!r} ({record['result_type']})")
            for error in info["errors"]:
                print(f"  args={error['args']} -> raises {error['error']}")
    return 0


def contract_payload(project):
    state_path = project / STATE_DIR / STATE_FILE
    if not state_path.exists():
        raise SystemExit("contract failed: missing .blood-anything/state.json; run transfuse first")
    state = load_state(project)
    files = {}
    for rel in (f"{STATE_DIR}/{STATE_FILE}", "blood/port.blood", "blood/port_tests.blood"):
        path = project / rel
        if path.is_file():
            files[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    for info in state.get("units", {}).values():
        rel = info.get("file")
        if rel and rel not in files:
            path = project / rel
            if path.is_file():
                files[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    meta = state.get("adapter")
    if meta and meta.get("path") and meta["path"] not in files:
        path = project / meta["path"]
        if path.is_file():
            files[meta["path"]] = hashlib.sha256(path.read_bytes()).hexdigest()
    canonical = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    digest = hashlib.sha256(canonical).hexdigest()
    return {"project": str(project), "tool_version": __version__, "digest": digest, "files": files}


def cmd_contract(args):
    project = Path(args.project).resolve()
    payload = contract_payload(project)
    if getattr(args, "out", None):
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        if not getattr(args, "json", False):
            print(f"wrote contract: {out_path}")
    check = getattr(args, "check", None)
    if check:
        try:
            expected = json.loads(Path(check).read_text()).get("digest")
        except (OSError, json.JSONDecodeError) as error:
            raise SystemExit(f"contract failed: cannot read manifest {check}: {error}")
        payload["check"] = {"expected": expected, "matches": expected == payload["digest"]}
    diff_file = getattr(args, "diff", None)
    diff_changed = False
    if diff_file:
        try:
            manifest = json.loads(Path(diff_file).read_text())
        except (OSError, json.JSONDecodeError) as error:
            raise SystemExit(f"contract failed: cannot read manifest {diff_file}: {error}")
        expected_files = manifest.get("files", {}) if isinstance(manifest, dict) else {}
        if not isinstance(expected_files, dict):
            raise SystemExit("contract failed: manifest files must be an object")
        changed = sorted(path for path in set(expected_files) | set(payload["files"]) if expected_files.get(path) != payload["files"].get(path))
        payload["diff"] = {"changed": changed}
        diff_changed = bool(changed)
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        ok = (not check or payload["check"]["matches"]) and not diff_changed
        return 0 if ok else 1
    print(f"contract: {payload['digest']}")
    for rel, digest in payload["files"].items():
        print(f"  {digest}  {rel}")
    if check:
        match = payload["check"]["matches"]
        print(f"check: {'matches' if match else 'mismatch'} {check}")
        return 0 if match and not diff_changed else 1
    if diff_file:
        for path in payload["diff"]["changed"]:
            print(f"changed: {path}")
        if not payload["diff"]["changed"]:
            print(f"diff: no changed files against {diff_file}")
        return 0 if not diff_changed else 1
    return 0


EXPLAIN_TOPICS = {
    "stale_recordings": ("Stale recordings", "A recorded source file or adapter changed after recording. Run `blood-anything transfuse <project> --refresh` to re-record existing units while keeping the Blood port, then gate again."),
    "unported_units": ("Unported units", "blood/port.blood still has a stub or is missing a recorded function. Run `blood-anything draft <project>` for supported functions or fill the stub by hand, then run gate."),
    "tests_failed": ("Failing tests", "The Blood port differs from recorded or held-out cases. Run `blood-anything gate <project> --json` and inspect `tests.failures` and `diagnostics`; categories split syntax, types, ownership, stdlib and other errors."),
    "ownership": ("Ownership errors", "Blood rejects borrowed views that escape a scope. Clone string elements when pushing/indexing lists, clone map keys/values on insert, and avoid returning views borrowed from locals."),
    "types": ("Type mapping", "Python int maps to i64, float to f64, str to str, bool to bool; lists map to Vec<T>, dicts to Map<str, T>, and scalar tuples to Blood tuples. Mixed int/float expressions promote to float."),
    "exceptions": ("Exceptions", "Recorded exception kinds replay as Blood tests; explicit Python `raise Kind(...)` drafts into `fail PortError.Failed { kind: \"...\" }` and functions with recorded exceptions get `fails { PortError }`."),
    "held_out": ("Held-out inputs", "Every gate run adds fresh seeded inputs from the live original (default 8) to catch memorized ports. Use `--held-out 0` to replay only stored cases, or `fuzz --cases N --seed S` for a larger sweep."),
    "drift": ("Behavior drift", "`blood-anything drift <project>` re-asks the original for every stored input and reports result or exception changes since recording; exit code 1 means the original changed."),
    "coverage": ("Coverage", "`blood-anything coverage <project> --json` lists discovered units as recorded, skipped (with reason), or not_recorded, and `--fail-under N` turns low coverage into exit code 1."),
    "draft": ("Drafting", "`draft` translates a subset of Python, JavaScript, TypeScript, Go, C, C++, Rust, Ruby, Java, Lua and Perl into Blood stubs; every drafted function still must pass gate. Use `--dry-run --json` to preview and `--only module:func` for one unit."),
    "report": ("Reports", "`blood-anything report <project>` prints a Markdown migration report with summary counts, coverage, confidence, last gate and a unit status table; `--json` returns the payload and `--out PATH` writes it for CI artifacts."),
    "ci": ("CI workflow", "`blood-anything ci <project> --write` writes `.github/workflows/blood-anything.yml` that installs Blood and the matching blood-anything tag, then runs `gate .`; existing files are kept unless `--force` is passed."),
    "confidence": ("Confidence levels", "`confidence` reports `unverified` before any passing gate, `partial` when stubs, stale or unrecorded units remain, and `gated` when all discovered units are ported and a passing gate exists. It is evidence, not a proof of equivalence."),
    "rules": ("Project rules", "`rules <project> --add \"<rule>\"` stores corrected behavior notes in `.blood-anything/rules.json`; rules appear in reports and are listed by `rules <project>`."),
    "contract": ("Contract digest", "`contract <project>` hashes state, port, tests, recorded sources and adapter into a canonical manifest digest plus per-file SHA-256 values so two machines can confirm they share the same migration boundary."),
    "snippet": ("Pasted snippets", "`snippet --language <lang> [--gate] [--json]` reads a function from stdin, records it in a temporary project and prints the drafted Blood; `translate - --language <lang>` is the same entry point and MCP exposes `snippet`."),
    "convert": ("One-shot conversion", "`convert <project>` runs transfuse, draft and gate in sequence; add `--json` for combined output and MCP exposes the same as the `convert` tool."),
    "agent_status": ("Compact agent status", "`status <project> --agent` prints one-line JSON with summary counts, paths, unported keys, skipped reasons and the suggested next command."),
    "languages": ("Supported languages", "Built-in discovery, recording, drafting and gated checks cover Python, JavaScript/TypeScript, Go, C, C++, Rust, Ruby, Java, Bash, Lua and Perl. `scan --summary` or `languages --check` lists what this machine can execute."),
    "go": ("Go backend", "Go support records native functions with `go test` and drafts common `strings`, `strconv`, `math`, `fmt.Sprintf` helpers plus range loops and map keys."),
    "rust": ("Rust backend", "Rust support records functions with `rustc` and drafts string/collection helpers including `Vec`, `String` constructors, iterators, `trim*`, case conversions and numeric predicates."),
}


def cmd_explain(args):
    topic = getattr(args, "topic", None)
    if not topic:
        topics = sorted(EXPLAIN_TOPICS)
        search = getattr(args, "search", None)
        if search:
            needle = search.lower()
            topics = [name for name in topics if needle in name.lower() or needle in EXPLAIN_TOPICS[name][0].lower() or needle in EXPLAIN_TOPICS[name][1].lower()]
        if getattr(args, "count", False):
            if getattr(args, "json", False):
                print(json.dumps({"tool_version": __version__, "count": len(topics)}, indent=2, sort_keys=True))
            else:
                print(len(topics))
            return 0
        if getattr(args, "json", False):
            payload = {"tool_version": __version__, "topics": topics}
            if search:
                payload["search"] = search
            print(json.dumps(payload, indent=2, sort_keys=True))
            return 0
        print("topics: " + (", ".join(topics) if topics else "none"))
        return 0
    if topic not in EXPLAIN_TOPICS:
        print(f"explain failed: unknown topic {topic}; topics: {', '.join(sorted(EXPLAIN_TOPICS))}")
        return 1
    title, text = EXPLAIN_TOPICS[topic]
    if getattr(args, "json", False):
        print(json.dumps({"tool_version": __version__, "topic": topic, "title": title, "text": text}, indent=2, sort_keys=True))
        return 0
    print(f"{title}\n\n{text}")
    return 0


def cmd_next(args):
    project = Path(args.project).resolve()
    analyze = analyze_payload(project)
    language = getattr(args, "language", None)
    status_filter = getattr(args, "status", None)
    if language or status_filter:
        analyze = dict(analyze)
        rows = analyze["units"]
        if language:
            rows = [row for row in rows if row.get("language") == language]
        if status_filter:
            rows = [row for row in rows if row.get("status") == status_filter]
        analyze["units"] = rows
    top = analyze["units"][0] if analyze["units"] else None
    payload = {
        "project": str(project),
        "tool_version": __version__,
        "next_step": analyze["next_step"],
        "summary": analyze["summary"],
        "top_unit": top,
    }
    if getattr(args, "all", False):
        payload["units"] = analyze["units"]
    elif getattr(args, "limit", None) is not None:
        payload["units"] = analyze["units"][:max(0, args.limit)]
    out = getattr(args, "out", None)
    if out:
        out_path = write_json_out(out, payload)
        if not getattr(args, "json", False):
            print(f"wrote next: {out_path}")
            return 0
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    if getattr(args, "quiet", False):
        print(payload["next_step"])
        return 0
    print(f"next: {payload['next_step']}")
    if top:
        note = f" ({top['reason']})" if top.get("reason") else ""
        print(f"top unit: {top['key']} [{top['status']}/{top['readiness']}]{note}")
    if getattr(args, "all", False) or getattr(args, "limit", None) is not None:
        for row in payload["units"]:
            note = f" ({row['reason']})" if row.get("reason") else ""
            print(f"  {row['key']} [{row['status']}/{row['readiness']}]{note}")
    return 0


def map_payload(project):
    analyze = analyze_payload(project)
    state_path = project / STATE_DIR / STATE_FILE
    state = load_state(project) if state_path.exists() else None
    recorded = (state or {}).get("units", {})
    rows = []
    for row in analyze["units"]:
        info = recorded.get(row["key"], {})
        rows.append({
            "key": row["key"],
            "status": row["status"],
            "readiness": row["readiness"],
            "blood_fn": info.get("blood_fn"),
            "file": row.get("file"),
            "line": row.get("line"),
            "backend": info.get("backend", "python"),
            "cases": row.get("cases", 0),
            "errors": row.get("errors", 0),
            "reason": row.get("reason"),
        })
    return {"project": str(project), "tool_version": __version__, "summary": analyze["summary"], "units": rows}


def cmd_map(args):
    project = Path(args.project).resolve()
    payload = map_payload(project)
    status = getattr(args, "status", None)
    if status:
        payload["units"] = [row for row in payload["units"] if row["status"] == status]
    language = getattr(args, "language", None)
    if language:
        payload["units"] = [row for row in payload["units"] if row.get("backend") == language]
    if getattr(args, "ready", False):
        payload["units"] = [row for row in payload["units"] if row["readiness"] == "ready"]
    if getattr(args, "errors", False):
        payload["units"] = [row for row in payload["units"] if row["errors"] > 0]
    minimum_cases = getattr(args, "cases_min", None)
    if minimum_cases is not None:
        payload["units"] = [row for row in payload["units"] if row["cases"] >= minimum_cases]
    order = getattr(args, "sort", None)
    if order:
        rows = list(payload["units"])
        if order == "key":
            rows.sort(key=lambda row: row["key"])
        elif order in ("status", "readiness", "backend"):
            rows.sort(key=lambda row: (str(row.get(order) or ""), row["key"]))
        else:
            rows.sort(key=lambda row: (-row[order], row["key"]))
        payload["units"] = rows
    if getattr(args, "open", False):
        payload["units"] = [row for row in payload["units"] if row["status"] != "ported"]
    search = getattr(args, "search", None)
    if search:
        payload["units"] = [row for row in payload["units"] if search in row["key"] or search in str(row.get("file") or "")]
    limit = getattr(args, "limit", None)
    if limit is not None:
        payload["units"] = payload["units"][:max(0, limit)]
    if getattr(args, "summary", False):
        counts = {}
        for row in payload["units"]:
            counts[row["status"]] = counts.get(row["status"], 0) + 1
        payload = dict(payload)
        payload["shown"] = len(payload["units"])
        payload["counts"] = counts
        if getattr(args, "json", False):
            print(json.dumps(payload, indent=2, sort_keys=True))
        else:
            print(f"map: {payload['shown']} units")
            for status, count in sorted(counts.items()):
                print(f"{status:12} {count}")
        return 0
    out = getattr(args, "out", None)
    if out:
        out_path = write_json_out(out, payload)
        if not getattr(args, "json", False):
            print(f"wrote map: {out_path}")
            return 0
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    for row in payload["units"]:
        fn = row["blood_fn"] or "-"
        print(f"{row['status']:10} {row['key']:28} {fn:24} {row['cases']:4} cases  {row['errors']:3} errors")
    return 0


def cmd_diff(args):
    import contextlib
    import io
    project = Path(args.project).resolve()
    state_path = project / STATE_DIR / STATE_FILE
    if not state_path.exists():
        raise SystemExit("diff failed: missing .blood-anything/state.json; run transfuse first")
    original_state = state_path.read_text()
    state = load_state(project)
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = run_gate(project, state, timeout=getattr(args, "timeout", 120), held_out=0, seed=0, as_json=True)
    try:
        report = json.loads(buffer.getvalue())
    except json.JSONDecodeError:
        report = {"passed": False, "reason": "invalid_gate_output"}
    if state_path.exists():
        state_path.write_text(original_state)
    tests = report.get("tests") or {}
    payload = {
        "project": str(project),
        "tool_version": __version__,
        "passed": code == 0 and bool(report.get("passed")),
        "reason": report.get("reason"),
        "stale": report.get("stale", []),
        "unported": report.get("unported", []),
        "failures": tests.get("failures", []),
        "diagnostics": report.get("diagnostics", []),
        "categories": report.get("categories", {}),
        "tests": tests,
    }
    unit = getattr(args, "unit", None)
    if unit:
        payload["failures"] = [item for item in payload["failures"] if unit in str(item)]
        payload["diagnostics"] = [item for item in payload["diagnostics"] if unit in str(item)]
        payload["unit"] = unit
        payload["passed"] = not payload["failures"] and not payload["diagnostics"]
    category = getattr(args, "category", None)
    if category:
        payload["diagnostics"] = [item for item in payload["diagnostics"] if str(item.get("category", "")).lower() == category.lower()]
        payload["category"] = category
    known_file = getattr(args, "known_failures", None)
    if known_file:
        try:
            known = json.loads(Path(known_file).read_text())
        except (OSError, json.JSONDecodeError) as error:
            raise SystemExit(f"diff failed: cannot read known failures {known_file}: {error}")
        if not isinstance(known, list):
            raise SystemExit("diff failed: known failures file must be a JSON list")
        before = len(payload["failures"])
        payload["failures"] = [item for item in payload["failures"] if item not in set(known)]
        payload["known_matches"] = before - len(payload["failures"])
        if not payload["failures"] and not payload["diagnostics"]:
            payload["passed"] = True
    prune_file = getattr(args, "prune_known_failures", None)
    if prune_file:
        try:
            existing = json.loads(Path(prune_file).read_text())
        except (OSError, json.JSONDecodeError) as error:
            raise SystemExit(f"diff failed: cannot read known failures {prune_file}: {error}")
        if not isinstance(existing, list):
            raise SystemExit("diff failed: known failures file must be a JSON list")
        current = set(payload["failures"])
        pruned = [item for item in existing if item in current]
        Path(prune_file).write_text(json.dumps(pruned, indent=2) + "\n")
        payload["pruned_known"] = len(existing) - len(pruned)
    write_known = getattr(args, "write_known_failures", None)
    if write_known:
        known_path = Path(write_known)
        known_path.parent.mkdir(parents=True, exist_ok=True)
        known_path.write_text(json.dumps(payload["failures"], indent=2) + "\n")
    payload["summary"] = {"failures": len(payload["failures"]), "diagnostics": len(payload["diagnostics"])}
    out = getattr(args, "failures_out", None)
    if out:
        out_path = Path(out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps({"failures": payload["failures"], "diagnostics": payload["diagnostics"]}, indent=2, sort_keys=True) + "\n")
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0 if payload["passed"] else 1
    if getattr(args, "summary", False):
        print(f"diff: {'passed' if payload['passed'] else 'failed'}: {payload['summary']['failures']} failures, {payload['summary']['diagnostics']} diagnostics")
        return 0 if payload["passed"] else 1
    if payload["passed"]:
        print("diff: no differences across recorded cases")
        return 0
    if payload["reason"]:
        print(f"diff failed: {payload['reason']}")
    for failure in payload["failures"]:
        print(failure)
    for item in payload["diagnostics"]:
        print(f"{item.get('category')}: {item.get('file')}:{item.get('line')}:{item.get('column')} {item.get('message')}")
    return 1


def rules_path(project):
    return project / STATE_DIR / "rules.json"


def load_rules(project):
    path = rules_path(project)
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError:
        raise SystemExit(f"rules failed: invalid JSON in {path}")
    if not isinstance(data, list) or not all(isinstance(item, str) for item in data):
        raise SystemExit(f"rules failed: {path} must contain a JSON list of strings")
    return data


def cmd_rules(args):
    project = Path(args.project).resolve()
    rules = load_rules(project)
    added = None
    if getattr(args, "add", None):
        added = args.add.strip()
        if not added:
            raise SystemExit("rules failed: --add text is empty")
        if added not in rules:
            rules.append(added)
            write_text(rules_path(project), json.dumps(rules, indent=2) + "\n")
    removed = None
    if getattr(args, "remove", None):
        removed = args.remove.strip()
        if not removed:
            raise SystemExit("rules failed: --remove text is empty")
        if removed in rules:
            rules.remove(removed)
            write_text(rules_path(project), json.dumps(rules, indent=2) + "\n")
    cleared = None
    if getattr(args, "clear", False):
        cleared = len(rules)
        rules = []
        write_text(rules_path(project), json.dumps(rules, indent=2) + "\n")
    imported = None
    if getattr(args, "import_path", None):
        source = Path(args.import_path)
        try:
            incoming = json.loads(source.read_text())
        except (OSError, json.JSONDecodeError) as error:
            raise SystemExit(f"rules failed: cannot read {source}: {error}")
        if not isinstance(incoming, list) or not all(isinstance(item, str) for item in incoming):
            raise SystemExit(f"rules failed: {source} must contain a JSON list of strings")
        imported = 0
        for item in incoming:
            text = item.strip()
            if text and text not in rules:
                rules.append(text)
                imported += 1
        write_text(rules_path(project), json.dumps(rules, indent=2) + "\n")
    if getattr(args, "count", False):
        if getattr(args, "json", False):
            print(json.dumps({"project": str(project), "tool_version": __version__, "count": len(rules)}, indent=2, sort_keys=True))
        else:
            print(len(rules))
        return 0
    has = getattr(args, "has", None)
    found = None
    if has is not None:
        found = has.strip() in rules
    payload = {"project": str(project), "tool_version": __version__, "rules": rules}
    if found is not None:
        payload["has"] = has.strip()
        payload["found"] = found
    if imported is not None:
        payload["imported"] = imported
    if getattr(args, "export", None):
        out_path = Path(args.export)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(rules, indent=2) + "\n")
        payload["exported"] = str(out_path)
    if added is not None:
        payload["added"] = added
    if cleared is not None:
        payload["cleared"] = cleared
    if removed is not None:
        payload["removed"] = removed
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 1 if found is False else 0
    if found is not None:
        print(f"rule {'found' if found else 'missing'}: {has.strip()}")
    if added is not None:
        print(f"added rule: {added}")
    if removed is not None:
        print(f"removed rule: {removed}")
    if cleared is not None:
        print(f"cleared {cleared} rules")
    if not rules:
        print("rules: none recorded")
        return 0
    for index, rule in enumerate(rules, 1):
        print(f"{index}. {rule}")
    return 1 if found is False else 0


def confidence_payload(project):
    state_path = project / STATE_DIR / STATE_FILE
    if not state_path.exists():
        raise SystemExit("confidence failed: missing .blood-anything/state.json; run transfuse first")
    state = load_state(project)
    analyze = analyze_payload(project)
    coverage = coverage_payload(project)
    history = list(state.get("gate_history") or [])
    if not history and state.get("last_gate"):
        history = [state["last_gate"]]
    records = sum(len(info.get("records", [])) for info in state.get("units", {}).values())
    errors = sum(len(info.get("errors", [])) for info in state.get("units", {}).values())
    summary = analyze["summary"]
    if not history:
        level = "unverified"
    elif summary["stubs"] or summary["stale"] or summary["unrecorded"]:
        level = "partial"
    else:
        level = "gated"
    return {
        "project": str(project),
        "tool_version": __version__,
        "level": level,
        "evidence": {
            "units": summary["total"],
            "ported": summary["ported"],
            "stubs": summary["stubs"],
            "stale": summary["stale"],
            "unrecorded": summary["unrecorded"],
            "skipped": summary["skipped"],
            "records": records,
            "errors": errors,
            "coverage_percent": coverage["percent"],
            "passing_gates": len(history),
            "last_gate": history[-1] if history else None,
        },
    }


def cmd_confidence(args):
    project = Path(args.project).resolve()
    payload = confidence_payload(project)
    if getattr(args, "units", False):
        payload = dict(payload)
        payload["units"] = map_payload(project)["units"]
    minimum = getattr(args, "min", None)
    below = False
    if minimum:
        rank = {"unverified": 0, "partial": 1, "gated": 2}
        below = rank[payload["level"]] < rank[minimum]
        payload["required_level"] = minimum
        payload["meets_minimum"] = not below
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 1 if below else 0
    ev = payload["evidence"]
    print(f"confidence: {payload['level']}")
    print(f"  units: {ev['units']} total, {ev['ported']} ported, {ev['stubs']} stubs, {ev['stale']} stale, {ev['unrecorded']} unrecorded, {ev['skipped']} skipped")
    print(f"  evidence: {ev['records']} records, {ev['errors']} errors, coverage {ev['coverage_percent']}%, {ev['passing_gates']} passing gates")
    if getattr(args, "units", False):
        for row in payload["units"]:
            print(f"  {row['status']:10} {row['readiness']:7} {row['key']} ({row['cases']} cases, {row['errors']} errors)")
    if below:
        print(f"confidence failed: {payload['level']} is below required {minimum}")
    return 1 if below else 0


def cmd_scan(args):
    project = Path(args.project).resolve()
    units = scan_units(project)
    include = getattr(args, "include", None)
    exclude = getattr(args, "exclude", None)
    if include or exclude:
        units = [unit for unit in units if (not include or include in f"{unit['key']} {unit.get('file') or ''}") and not (exclude and exclude in f"{unit['key']} {unit.get('file') or ''}")]
    language = getattr(args, "language", None)
    if language:
        units = [unit for unit in units if unit.get("language") == language]
    sort_by = getattr(args, "sort", None)
    if sort_by in ("key", "file", "language"):
        units = sorted(units, key=lambda unit: (str(unit.get(sort_by) or ""), unit.get("key") or ""))
    if getattr(args, "async_only", False):
        units = [unit for unit in units if unit.get("async")]
    limit = getattr(args, "limit", None)
    if limit is not None:
        units = units[:max(0, limit)]
    adapter = adapter_command(project, getattr(args, "adapter", None))
    if getattr(args, "files", False):
        file_counts = {}
        for unit in units:
            path = unit.get("file") or "unknown"
            file_counts[path] = file_counts.get(path, 0) + 1
        if getattr(args, "json", False):
            print(json.dumps({"project": str(project), "tool_version": __version__, "files": file_counts}, indent=2, sort_keys=True))
        else:
            for path, count in sorted(file_counts.items()):
                print(f"{count:4} {path}")
            if not file_counts:
                print("files: none")
        return 0
    by_language = {}
    for unit in units:
        language = unit.get("language", "unknown")
        by_language[language] = by_language.get(language, 0) + 1
    summary = {"total": len(units), "async": sum(1 for unit in units if unit.get("async")), "by_language": by_language}
    payload = {"project": str(project), "tool_version": __version__, "summary": summary, "units": units, "adapter": bool(adapter)}
    out = getattr(args, "out", None)
    if out:
        out_path = write_json_out(out, payload)
        if not getattr(args, "json", False):
            print(f"wrote scan: {out_path}")
            return 0
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2))
        return 0
    if getattr(args, "summary", False):
        counts = {}
        for unit in units:
            language = unit.get("language", "unknown")
            counts[language] = counts.get(language, 0) + 1
        for language, count in sorted(counts.items()):
            print(f"{language:10} {count} units")
        print(f"{len(units)} static candidates; nothing was executed")
        return 0
    for unit in units:
        note = "async (skipped by recorder)" if unit.get("async") else "candidate"
        print(f"{unit['language']:10} {unit['file']}:{unit['line']}  {unit['key']}  {note}")
    if adapter:
        print("adapter present: run `blood-anything transfuse <project>` to list adapter units")
    print(f"{len(units)} static candidates; nothing was executed")
    return 0


def coverage_payload(project):
    state = load_state(project)
    discovered = scan_units(project)
    recorded = state.get("units", {})
    skipped = state.get("skipped") or {}
    unit_rows = []
    files = {}
    recorded_in_scan = 0
    for unit in discovered:
        key = unit["key"]
        if key in recorded:
            status = "recorded"
            recorded_in_scan += 1
        elif key in skipped:
            status = f"skipped: {skipped[key]}"
        else:
            status = "not_recorded"
        row = {"key": key, "file": unit["file"], "line": unit["line"], "language": unit["language"], "status": status}
        unit_rows.append(row)
        bucket = files.setdefault(unit["file"], {"discovered": 0, "recorded": 0})
        bucket["discovered"] += 1
        if key in recorded:
            bucket["recorded"] += 1
    extra_discovered = 0
    if state.get("adapter"):
        for key, info in sorted(recorded.items()):
            if any(row["key"] == key for row in unit_rows):
                continue
            unit_rows.append({"key": key, "file": info.get("file", ""), "line": 0, "language": info.get("backend", "adapter"), "status": "recorded"})
            bucket = files.setdefault(info.get("file", ""), {"discovered": 0, "recorded": 0})
            bucket["discovered"] += 1
            bucket["recorded"] += 1
            recorded_in_scan += 1
            extra_discovered += 1
        for key, reason in sorted(skipped.items()):
            if any(row["key"] == key for row in unit_rows):
                continue
            unit_rows.append({"key": key, "file": "", "line": 0, "language": "adapter", "status": f"skipped: {reason}"})
            extra_discovered += 1
    for key, reason in sorted(skipped.items()):
        if not any(row["key"] == key for row in unit_rows):
            unit_rows.append({"key": key, "file": "", "line": 0, "language": "unknown", "status": f"skipped: {reason}"})
    total = len(discovered) + extra_discovered
    by_language = {}
    for row in unit_rows:
        language = row.get("language") or "unknown"
        by_language[language] = by_language.get(language, 0) + 1
    percent = round((recorded_in_scan / total) * 100, 1) if total else (100.0 if recorded else 0.0)
    return {
        "project": str(project),
        "tool_version": __version__,
        "schema": state.get("schema"),
        "discovered": total,
        "recorded": len(recorded),
        "recorded_in_scan": recorded_in_scan,
        "percent": percent,
        "files": files,
        "by_language": dict(sorted(by_language.items())),
        "units": unit_rows,
        "skipped": skipped,
        "stale": stale_units(project, state) if state.get("schema") == SCHEMA else [],
    }


def filter_coverage_by_language(payload, language):
    rows = [row for row in payload["units"] if row.get("language") == language]
    keys = {row["key"] for row in rows}
    files = {}
    for row in rows:
        bucket = files.setdefault(row["file"], {"discovered": 0, "recorded": 0})
        bucket["discovered"] += 1
        if row["status"] == "recorded":
            bucket["recorded"] += 1
    recorded = sum(1 for row in rows if row["status"] == "recorded")
    discovered = len(rows)
    filtered = dict(payload)
    filtered["units"] = rows
    filtered["files"] = files
    filtered["discovered"] = discovered
    filtered["recorded"] = recorded
    filtered["recorded_in_scan"] = recorded
    filtered["percent"] = round((recorded / discovered) * 100, 1) if discovered else (100.0 if recorded else 0.0)
    filtered["skipped"] = {key: reason for key, reason in payload.get("skipped", {}).items() if key in keys}
    filtered["stale"] = [key for key in payload.get("stale", []) if key in keys]
    filtered["by_language"] = {language: discovered} if discovered else {}
    return filtered
