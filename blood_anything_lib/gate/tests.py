"""Generated module: gate.tests (split from blood_anything.py)."""
import hashlib
import re
import subprocess
from blood_anything_lib.compiler import blood_bin
from blood_anything_lib.code_utils import (extract_function)
from blood_anything_lib.config import (BLOOD_KEYWORDS, NAMESPACE, PORT_ERROR)
from blood_anything_lib.recorders.common import (blood_default_literal, blood_literal, blood_literal_typed, blood_type, coerce_map_key, map_parts, option_inner, tuple_parts)
from blood_anything_lib.state import (ensure_state, file_sha, write_text)


def sanitize_ident(text):
    cleaned = re.sub(r"[^a-z0-9_]", "_", text.lower())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_") or "fn"
    if cleaned[0].isdigit():
        cleaned = "f_" + cleaned
    if cleaned in BLOOD_KEYWORDS:
        cleaned = "fn_" + cleaned
    return cleaned


def blood_fn_name(unit):
    module = str(unit.get("module", "")).replace(".", "_")
    return sanitize_ident(f"{module}_{unit.get('func', 'fn')}")


def allocate_blood_fn(unit, state):
    existing = state["units"].get(unit["key"])
    if existing and existing.get("blood_fn"):
        return existing["blood_fn"]
    base = blood_fn_name(unit)
    used = {info.get("blood_fn") for key, info in state["units"].items() if key != unit["key"]}
    if base not in used:
        return base
    return f"{base}_{hashlib.sha1(unit['key'].encode()).hexdigest()[:6]}"


def blood_zero(btype):
    if btype.startswith("list<") and btype.endswith(">"):
        return f"Vec.new<{blood_type(btype[5:-1])}>()"
    if btype.startswith("option<") and btype.endswith(">"):
        return f"Option<{blood_type(option_inner(btype))}>.None"
    if btype.startswith("map<") and btype.endswith(">"):
        key_type, value_type = map_parts(btype)
        return f"Map.new<{blood_type(key_type)}, {blood_type(value_type)}>()"
    parts = tuple_parts(btype)
    if parts is not None:
        return "(" + ", ".join(blood_zero(part) for part in parts) + ")"
    return {"i64": "0", "f64": "0.0", "str": '""', "bool": "false"}[btype]


def stub_for(info):
    defaults = info.get("param_defaults") or {}
    args = ", ".join(
        f"{name}: {blood_type(btype)}" + (f" = {blood_default_literal(btype, defaults[name])}" if name in defaults else "")
        for name, btype in zip(info["params"], info["arg_types"])
    )
    ret = info["return_type"]
    zero = blood_zero(ret)
    fails = " fails { PortError }" if info.get("errors") or info.get("backend") == "go" else ""
    return f"pub fn {info['blood_fn']}({args}) -> {blood_type(ret)}{fails} {{\n    // stub\n    {zero}\n}}"


def map_setup(args, arg_types, prefix):
    lines = []
    values = []
    for position, (arg, btype) in enumerate(zip(args, arg_types)):
        if isinstance(btype, str) and btype.startswith("map<") and btype.endswith(">"):
            key_type, value_type = map_parts(btype)
            variable = f"{prefix}_{position}"
            lines.append(f"    let {variable} = Map.new<{blood_type(key_type)}, {blood_type(value_type)}>()")
            for raw_key in sorted(arg.keys(), key=lambda key: str(key)):
                map_key = coerce_map_key(raw_key, key_type)
                lines.append(f"    {variable}.insert({blood_literal_typed(map_key, key_type)}, {blood_literal_typed(arg[raw_key], value_type)})")
            values.append(variable)
        elif isinstance(btype, str) and tuple_parts(btype) is not None and isinstance(arg, list):
            values.append(blood_literal_typed(arg, btype))
        elif isinstance(btype, str) and btype.startswith(("option<", "list<")):
            values.append(blood_literal_typed(arg, btype))
        else:
            values.append(blood_literal(arg))
    return lines, ", ".join(values)


def wrap_env_test(lines, env_wrap):
    if not env_wrap:
        return "\n".join(lines)
    return "\n".join([lines[0], "    provide { std.sys.Host } {"] + ["    " + line for line in lines[1:-1]] + ["    }", lines[-1]])


def port_function_needs(port_text):
    out = {}
    for name in re.findall(r"\bpub\s+fn\s+(\w+)\s*\(", port_text):
        block = extract_function(port_text, name)
        if block is None:
            continue
        header = block.split("\n", 1)[0]
        match = re.search(r"\bneeds\s*\{([^}]*)\}", header)
        if match:
            out[name] = {part.strip() for part in match.group(1).split(",") if part.strip()}
    return out


def env_needing_functions(port_text):
    return {name for name, services in port_function_needs(port_text).items() if "std.sys.Env" in services}


def any_needing_functions(port_text):
    return set(port_function_needs(port_text))


def add_env_needs(port_text):
    names = re.findall(r"\bpub\s+fn\s+(\w+)\s*\(", port_text)
    while True:
        services_by_name = port_function_needs(port_text)
        changed = False
        for name in names:
            block = extract_function(port_text, name)
            if block is None:
                continue
            body = block[block.find("{"): ]
            needed = set(services_by_name.get(name, set()))
            for callee, services in services_by_name.items():
                if re.search(rf"\b{re.escape(callee)}\s*\(", body):
                    needed |= services
            have = services_by_name.get(name, set())
            if needed <= have:
                continue
            header = block.split("\n", 1)[0]
            clause = "needs { " + ", ".join(sorted(needed)) + " }"
            if re.search(r"\bneeds\s*\{[^}]*\}", header):
                new_header = re.sub(r"\bneeds\s*\{[^}]*\}", clause, header, count=1)
            elif " fails {" in header:
                new_header = header.replace(" fails {", " " + clause + " fails {", 1)
            else:
                new_header = header[:-1].rstrip() + " " + clause + " {"
            port_text = port_text.replace(block, new_header + block[len(header):], 1)
            changed = True
        if not changed:
            return port_text


def failing_functions(port_text):
    return set(re.findall(r"(?m)^pub\s+fn\s+(\w+)[^\n]*\bfails\s*\{", port_text))


def tests_for_entry(key, info, env_wrap=False, failing_fns=()):
    fn = info["blood_fn"]
    fails = bool(info.get("errors"))
    arg_types = info.get("arg_types") or []
    return_type = info.get("return_type", "")
    map_result = isinstance(return_type, str) and return_type.startswith("map<") and return_type.endswith(">")
    blocks = []
    for index, record in enumerate(info.get("records", []), start=1):
        title = blood_literal(f"{key} case {index}")
        setup, args = map_setup(record["args"], arg_types, f"a{index}")
        call = f"{fn}({args})?" if fn in failing_fns else f"{fn}({args})"
        if map_result:
            variable = f"got_{index}"
            key_type, value_type = map_parts(return_type)
            lines = [f"test {title} {{"] + setup
            lines.append(f"    let {variable} = {call}")
            lines.append(f"    assert {variable}.len() == {len(record['result'])}")
            for raw_key in sorted(record["result"].keys(), key=lambda key: str(key)):
                map_key = coerce_map_key(raw_key, key_type)
                lines.append(f"    assert {variable}.get({blood_literal_typed(map_key, key_type)})? == {blood_literal_typed(record['result'][raw_key], value_type)}")
            lines.append("}")
            blocks.append(wrap_env_test(lines, env_wrap))
        else:
            expected = blood_literal_typed(record["result"], return_type)
            lines = [f"test {title} {{"] + setup + [f"    assert {call} == {expected}", "}"]
            blocks.append(wrap_env_test(lines, env_wrap))
    for index, error in enumerate(info.get("errors", []), start=1):
        title = blood_literal(f"{key} error {index}")
        setup, args = map_setup(error["args"], arg_types, f"e{index}")
        kind = blood_literal(error["error"])
        lines = [f"test {title} {{"] + setup
        lines.extend([
            "    try {",
            f"        let _ = {fn}({args})?",
            "        assert false",
            "    } catch {",
            f"        PortError.Failed {{ kind }} => assert kind == {kind}",
            "    }",
            "}",
        ])
        blocks.append(wrap_env_test(lines, env_wrap))
    return "\n\n".join(blocks)


def tests_text(state, env_fns=(), failing_fns=()):
    parts = [f"namespace {NAMESPACE}"]
    for key in sorted(state["units"]):
        info = state["units"][key]
        text = tests_for_entry(key, info, info.get("blood_fn") in env_fns, failing_fns)
        if text:
            parts.append(text)
    return "\n\n".join(parts) + "\n"


def write_tests(project, state):
    write_package(project)
    port_path = project / "blood/port.blood"
    port_text = port_path.read_text() if port_path.exists() else ""
    env_fns = any_needing_functions(port_text) if port_text else set()
    failing_fns = failing_functions(port_text)
    write_text(project / "blood/port_tests.blood", tests_text(state, env_fns, failing_fns))


def write_package(project):
    blood_dir = project / "blood"
    manifest = blood_dir / "package.blood"
    uses_regex = "regex." in "\n".join(p.read_text() for p in blood_dir.glob("*.blood"))
    if not manifest.exists():
        deps = '    deps: [Dep { name: "regex", source: .Blood }]\n' if uses_regex else ""
        write_text(manifest, f'Package {{\n    name: "{NAMESPACE}"\n    version: "0.1.0"\n{deps}}}\n')
    elif uses_regex:
        manifest_text = manifest.read_text()
        if "name: \"regex\"" not in manifest_text:
            manifest_text = re.sub(r"}\s*$", '    deps: [Dep { name: "regex", source: .Blood }]\n}\n', manifest_text, count=1)
            write_text(manifest, manifest_text)
    lock = blood_dir / "package.lock"
    if uses_regex and (not lock.exists() or '"regex"' not in lock.read_text()):
        if lock.exists():
            lock.unlink()
        subprocess.run([blood_bin(), "pkg", "lock"], cwd=blood_dir, capture_output=True, text=True, timeout=60)
    agents = blood_dir / "AGENTS.md"
    if not agents.exists():
        write_text(agents, """# Blood port

This package is a Blood port prepared by blood-anything.

1. Read `port_tests.blood` for recorded cases. It is regenerated from state on every gate.
2. Replace each stub in `port.blood` with Blood code. Keep generated function names and signatures.
3. Run `blood-anything gate .` from the project root until it passes.

Add more cases with `blood-anything transfuse . --inputs cases.json --refresh` when a boundary is missing.

Use `blood-anything audit .`, `canary . --strict`, `diff . --summary`, `contract . --check`, `rules .` and `verifier .` to inspect the migration before cutover.
""")


def ensure_port_error(port_text):
    if "enum PortError" in port_text:
        return port_text
    marker = f"namespace {NAMESPACE}\n"
    if marker in port_text:
        return port_text.replace(marker, marker + "\n" + PORT_ERROR + "\n", 1)
    return f"namespace {NAMESPACE}\n\n{PORT_ERROR}\n{port_text}"


def prepare(project, state, unit, info, write_tests_now=True):
    ensure_state(state)
    write_package(project)
    port_path = project / "blood/port.blood"
    port_text = port_path.read_text() if port_path.exists() else f"namespace {NAMESPACE}\n"
    info = dict(info)
    info["blood_fn"] = allocate_blood_fn(unit, state)
    stub = stub_for(info)
    if not re.search(rf"\bpub\s+fn\s+{re.escape(info['blood_fn'])}\b", port_text):
        if info.get("errors") or info.get("backend") == "go":
            port_text = ensure_port_error(port_text)
        port_text = port_text.rstrip() + "\n\n" + stub + "\n"
        write_text(port_path, port_text)
    state["units"][unit["key"]] = {
        "key": unit["key"],
        "blood_fn": info["blood_fn"],
        "module": unit.get("module", ""),
        "func": unit.get("func", ""),
        "file": unit.get("file", ""),
        "line": unit.get("line", 0),
        "params": info["params"],
        "arg_types": info["arg_types"],
        "return_type": info["return_type"],
        "param_defaults": info.get("param_defaults", {}),
        "state_transitions": info.get("state_transitions", []),
        "file_effects": info.get("file_effects", []),
        "records": info.get("records", []),
        "errors": info.get("errors", []),
        "cases": len(info.get("records", [])),
        "errors_count": len(info.get("errors", [])),
        "skipped": info.get("skipped", 0),
        "stub": stub,
        "source_sha256": file_sha(project, unit.get("file", "")),
        "backend": info.get("backend", "python"),
        "class": unit.get("class") or info.get("class"),
        "method": unit.get("method") or info.get("method"),
        "kind": unit.get("kind") or info.get("kind"),
    }
    if write_tests_now:
        write_tests(project, state)


def normalize_block(text):
    return " ".join(text.split())


def unported_units(port_text, state):
    out = []
    for key, info in state["units"].items():
        block = extract_function(port_text, info["blood_fn"])
        if block is None:
            out.append((key, "missing function"))
            continue
        if normalize_block(block) == normalize_block(info["stub"]):
            out.append((key, "stub"))
    return out


def stale_units(project, state):
    stale = []
    for key, info in state["units"].items():
        if info.get("source_sha256") != file_sha(project, info.get("file", "")):
            stale.append(key)
    meta = state.get("adapter")
    if meta and meta.get("path"):
        if meta.get("sha256") != file_sha(project, meta["path"]):
            stale.append("adapter")
    return stale
