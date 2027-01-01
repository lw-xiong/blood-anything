"""Generated module: utils (split from blood_anything.py)."""
from pathlib import Path
import contextlib
import io
import json
from blood_anything_lib.config import (NAMESPACE, __version__)


def _parse_env_pairs(pairs):
    result = {}
    for item in pairs or []:
        if "=" not in item:
            raise SystemExit(f"invalid --env value (expected KEY=VALUE): {item}")
        key, value = item.split("=", 1)
        result[key] = value
    return result


def capture_call(func, *args, **kwargs):
    import contextlib
    import io
    buffer = io.StringIO()
    try:
        with contextlib.redirect_stdout(buffer):
            code = func(*args, **kwargs)
        return buffer.getvalue(), code != 0
    except SystemExit as error:
        return str(error), True


def write_json_out(path, payload):
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return out_path


def write_gate_artifacts(project, report, code, message, reason, junit, sarif):
    from xml.sax.saxutils import escape as xml_escape
    failures = (report.get("tests") or {}).get("failures") or []
    failure_count = len([line for line in failures if line.startswith(NAMESPACE + ".")]) or len(failures)
    if not code:
        failure_count = 0
    junit_path = Path(junit)
    if not junit_path.is_absolute():
        junit_path = Path(project) / junit_path
    junit_path.parent.mkdir(parents=True, exist_ok=True)
    cases = []
    if failures and code != 0:
        for index, failure in enumerate(failures, 1):
            name = failure.split()[0] if failure.split() else f"failure-{index}"
            cases.append(f'    <testcase classname="blood-anything" name="{xml_escape(name)}"><failure message="{xml_escape(failure[:500])}">{xml_escape(failure)}</failure></testcase>')
    else:
        label = "gate" if code == 0 else (reason or "gate_failed")
        if code != 0:
            detail = message or reason or "gate failed"
            cases.append(f'    <testcase classname="blood-anything" name="{xml_escape(label)}"><failure message="{xml_escape(detail[:500])}">{xml_escape(detail)}</failure></testcase>')
        else:
            cases.append(f'    <testcase classname="blood-anything" name="gate"/>')
    total = max(1, len(cases))
    junit_text = '<?xml version="1.0" encoding="UTF-8"?>\n' + f'<testsuite name="blood-anything" tests="{total}" failures="{failure_count or (0 if code == 0 else 1)}" errors="0">\n' + "\n".join(cases) + "\n</testsuite>\n"
    junit_path.write_text(junit_text)
    sarif_path = Path(sarif)
    if not sarif_path.is_absolute():
        sarif_path = Path(project) / sarif_path
    sarif_path.parent.mkdir(parents=True, exist_ok=True)
    rule_id = reason or ("passed" if code == 0 else "gate_failed")
    messages = [line for line in failures if line.strip()] if code != 0 else []
    if not messages and code != 0:
        messages = [message or reason or "gate failed"]
    results = []
    if code != 0:
        for text in messages or ["gate failed"]:
            results.append({"ruleId": f"blood-anything/{rule_id}", "level": "error", "message": {"text": text[:2000]}})
    payload = {
        "version": "2.1.0",
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "runs": [{
            "tool": {"driver": {"name": "blood-anything", "version": __version__, "rules": [{"id": f"blood-anything/{rule_id}", "name": rule_id}]}},
            "results": results,
            "properties": {"passed": code == 0, "reason": rule_id, "units": report.get("units"), "cases": report.get("cases")},
        }],
    }
    sarif_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
