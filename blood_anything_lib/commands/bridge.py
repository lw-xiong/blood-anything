"""Generated module: commands.bridge (split from blood_anything.py)."""
from pathlib import Path
import json
import re
import subprocess
import sys
from blood_anything_lib.code_utils import (extract_function)
from blood_anything_lib.compiler import (blood_bin)
from blood_anything_lib.config import (NAMESPACE, SCHEMA, __version__)
from blood_anything_lib.gate.tests import (normalize_block)
from blood_anything_lib.state import (load_state, write_text)


BRIDGE_CTYPES = {"i64": "ctypes.c_int64", "f64": "ctypes.c_double", "bool": "ctypes.c_bool"}


def bridge_manifest(path, symbols):
    text = path.read_text() if path.exists() else 'Package {\n    name: "blood_port"\n    version: "0.1.0"\n}\n'
    listing = ", ".join(f'"{name}"' for name in symbols)
    if re.search(r"ffi\s*:\s*Ffi\s*\{", text):
        if re.search(r"symbols\s*:\s*\[[^\]]*\]", text):
            text = re.sub(r"symbols\s*:\s*\[[^\]]*\]", f"symbols: [{listing}]", text, count=1)
        else:
            text = re.sub(r"(ffi\s*:\s*Ffi\s*\{)", f"\\1 symbols: [{listing}]", text, count=1)
    else:
        text = re.sub(r"(?s)^(Package\s*\{.*?)\n\}\s*$", f"\\1\n    ffi: Ffi {{ symbols: [{listing}] }}\n}}\n", text)
    write_text(path, text)


def cmd_bridge(args):
    project = Path(args.project).resolve()
    state = load_state(project)
    if state.get("schema") != SCHEMA:
        print("bridge failed: state schema is old; run transfuse --refresh")
        return 1
    port_path = project / "blood/port.blood"
    if not port_path.exists():
        print("bridge failed: blood/port.blood missing")
        return 1
    port_text = port_path.read_text()
    selected = getattr(args, "unit", None)
    if selected and selected not in state["units"]:
        print(f"bridge failed: unknown unit {selected}")
        return 1
    language = getattr(args, "language", None)
    exported = []
    skipped = {}
    for key in sorted(state["units"]):
        if selected and key != selected:
            continue
        info = state["units"][key]
        if language and info.get("backend", "python") != language:
            continue
        block = extract_function(port_text, info["blood_fn"])
        if block is None or normalize_block(block) == normalize_block(info["stub"]):
            skipped[key] = "stub not ported"
            continue
        if info.get("errors"):
            skipped[key] = "recorded exceptions need manual error handling"
            continue
        if re.search(r"\b(?:needs|fails)\s*\{", block):
            skipped[key] = "signatures with needs or fails clauses are not bridged"
            continue
        bridge_lists = {"list<i64>": "i64", "list<f64>": "f64", "list<bool>": "bool"}
        ret_type = info.get("return_type", "")
        arg_type_list = list(info.get("arg_types") or [])
        bridge_maps = {"map<str, i64>": ("i64", "c_int64"), "map<str, f64>": ("f64", "c_double"), "map<str, bool>": ("bool", "c_bool")}
        if ret_type not in BRIDGE_CTYPES and ret_type not in ("str", "list<str>") and ret_type not in bridge_lists and ret_type not in bridge_maps:
            skipped[key] = "C ABI bridge returns support i64, f64, bool, str, list<i64>, list<f64>, list<bool>, list<str> and numeric/bool string-keyed maps only"
            continue
        if any(btype not in BRIDGE_CTYPES and btype != "str" and btype not in bridge_lists and btype != "list<str>" and btype not in bridge_maps for btype in arg_type_list):
            skipped[key] = "C ABI bridge arguments support i64, f64, bool, str, list<i64>, list<f64>, list<bool>, list<str> and numeric/bool string-keyed maps only"
            continue
        exported.append(info)
    artifact_dir = project / ".blood-anything"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    bridge_source = [f"namespace {NAMESPACE}", ""]
    wrapper = [
        "import ctypes",
        "import pathlib",
        "",
        'LIB_PATH = pathlib.Path(__file__).with_name("' + ("libbridge.dylib" if sys.platform == "darwin" else "libbridge.so") + '")',
        "_lib = ctypes.CDLL(str(LIB_PATH))",
        "",
        "class BloodTrapError(RuntimeError):",
        "    pass",
        "",
        "def _check_trap(name):",
        '    trap = getattr(_lib, "blood_last_trap_code", None)',
        "    if trap is None:",
        "        return",
        "    trap.restype = ctypes.c_int32",
        "    code = trap()",
        "    if code:",
        '        raise BloodTrapError(f"blood trap {code} in {name}")',
        "",
    ]
    bridge_lists = {"list<i64>": ("i64", "c_int64"), "list<f64>": ("f64", "c_double"), "list<bool>": ("bool", "c_bool")}
    symbols = []
    for info in exported:
        stub = f"ba_{info['blood_fn']}"
        prefix = "_ba_"
        while any(name.startswith(prefix) for name in info["params"]):
            prefix = "_" + prefix
        ret = info["return_type"]
        str_ret = ret == "str"
        str_list_ret = ret == "list<str>"
        map_ret = bridge_maps.get(ret)
        list_ret = bridge_lists.get(ret)
        buffered_ret = str_ret or list_ret is not None or str_list_ret or map_ret is not None
        blood_params = []
        c_argtypes = []
        py_conversions = []
        py_call_args = []
        blood_setup = []
        call_parts = []
        for index, (name, btype) in enumerate(zip(info["params"], info["arg_types"])):
            if btype == "str":
                blood_params.append(f"p{index}: [u8]")
                py_conversions.append(f'    {prefix}data{index} = {name}.encode("utf-8") if isinstance({name}, str) else bytes({name})')
                py_call_args.extend([f"{prefix}data{index}", f"len({prefix}data{index})"])
                c_argtypes.extend(["ctypes.c_char_p", "ctypes.c_size_t"])
                blood_setup.append(f'    let s{index} = try {{ std.text.from_utf8_slice(p{index})? }} catch {{ std.Malformed {{ .. }} => "" }}')
                call_parts.append(f"s{index}")
            elif btype in bridge_lists:
                elem, ctype = bridge_lists[btype]
                blood_params.append(f"p{index}: [{elem}]")
                py_conversions.append(f"    {prefix}values{index} = list({name})")
                py_conversions.append(f"    {prefix}data{index} = (ctypes.{ctype} * len({prefix}values{index}))(*{prefix}values{index})")
                py_call_args.extend([f"{prefix}data{index}", f"len({prefix}data{index})"])
                c_argtypes.extend([f"ctypes.POINTER(ctypes.{ctype})", "ctypes.c_size_t"])
                blood_setup.extend([
                    f"    let v{index} = Vec.new<{elem}>()",
                    f"    for item{index} in p{index} {{",
                    f"        v{index}.push(item{index}.clone())",
                    "    }",
                ])
                call_parts.append(f"v{index}")
            elif btype == "list<str>":
                blood_params.append(f"p{index}: [u8]")
                blood_params.append(f"p{index}_lens: [u64]")
                py_conversions.append(f'    {prefix}parts{index} = [part.encode("utf-8") if isinstance(part, str) else bytes(part) for part in {name}]')
                py_conversions.append(f'    {prefix}data{index} = b"".join({prefix}parts{index})')
                py_conversions.append(f"    {prefix}buffer{index} = (ctypes.c_uint8 * max(len({prefix}data{index}), 1))(*{prefix}data{index})")
                py_conversions.append(f"    {prefix}lens{index} = (ctypes.c_uint64 * len({prefix}parts{index}))(*[len(part) for part in {prefix}parts{index}])")
                py_call_args.extend([f"{prefix}buffer{index}", f"len({prefix}data{index})", f"{prefix}lens{index}", f"len({prefix}lens{index})"])
                c_argtypes.extend(["ctypes.POINTER(ctypes.c_uint8)", "ctypes.c_size_t", "ctypes.POINTER(ctypes.c_uint64)", "ctypes.c_size_t"])
                blood_setup.extend([
                    f"    let v{index} = Vec.new<str>()",
                    f"    let off{index} = 0",
                    f"    for k{index} in 0..p{index}_lens.len() {{",
                    f"        let n{index} = p{index}_lens[k{index}]",
                    f'        let part{index} = try {{ std.text.from_utf8_slice(p{index}[off{index}..off{index} + n{index}])? }} catch {{ std.Malformed {{ .. }} => "" }}',
                    f"        v{index}.push(part{index})",
                    f"        off{index} = off{index} + n{index}",
                    "    }",
                ])
                call_parts.append(f"v{index}")
            elif btype in bridge_maps:
                elem, ctype = bridge_maps[btype]
                blood_params.append(f"p{index}: [u8]")
                blood_params.append(f"p{index}_lens: [u64]")
                blood_params.append(f"p{index}_values: [{elem}]")
                py_conversions.append(f"    {prefix}items{index} = list({name}.items())")
                py_conversions.append(f'    {prefix}keys{index} = [key.encode("utf-8") if isinstance(key, str) else bytes(key) for key, _ in {prefix}items{index}]')
                py_conversions.append(f'    {prefix}keydata{index} = b"".join({prefix}keys{index})')
                py_conversions.append(f"    {prefix}keybuffer{index} = (ctypes.c_uint8 * max(len({prefix}keydata{index}), 1))(*{prefix}keydata{index})")
                py_conversions.append(f"    {prefix}keylens{index} = (ctypes.c_uint64 * len({prefix}keys{index}))(*[len(key) for key in {prefix}keys{index}])")
                py_conversions.append(f"    {prefix}values{index} = (ctypes.{ctype} * len({prefix}items{index}))(*[value for _, value in {prefix}items{index}])")
                py_call_args.extend([f"{prefix}keybuffer{index}", f"len({prefix}keydata{index})", f"{prefix}keylens{index}", f"len({prefix}keylens{index})", f"{prefix}values{index}", f"len({prefix}values{index})"])
                c_argtypes.extend(["ctypes.POINTER(ctypes.c_uint8)", "ctypes.c_size_t", "ctypes.POINTER(ctypes.c_uint64)", "ctypes.c_size_t", f"ctypes.POINTER(ctypes.{ctype})", "ctypes.c_size_t"])
                blood_setup.extend([
                    f"    let m{index} = Map.new<str, {elem}>()",
                    f"    let off{index} = 0",
                    f"    for k{index} in 0..p{index}_lens.len() {{",
                    f"        let n{index} = p{index}_lens[k{index}]",
                    f'        let key{index} = try {{ std.text.from_utf8_slice(p{index}[off{index}..off{index} + n{index}])? }} catch {{ std.Malformed {{ .. }} => "" }}',
                    f"        m{index}.insert(key{index}, p{index}_values[k{index}])",
                    f"        off{index} = off{index} + n{index}",
                    "    }",
                ])
                call_parts.append(f"m{index}")
            else:
                blood_params.append(f"p{index}: {btype}")
                py_call_args.append(name)
                c_argtypes.append(BRIDGE_CTYPES[btype])
                call_parts.append(f"p{index}")
        if buffered_ret:
            if str_list_ret:
                blood_params.append("mut out: [u8]")
                blood_params.append("mut out_lens: [u64]")
                c_argtypes.extend(["ctypes.POINTER(ctypes.c_uint8)", "ctypes.c_size_t", "ctypes.POINTER(ctypes.c_uint64)", "ctypes.c_size_t"])
            elif map_ret is not None:
                map_elem, map_ctype = map_ret
                blood_params.append("mut out_keys: [u8]")
                blood_params.append("mut out_lens: [u64]")
                blood_params.append(f"mut out_values: [{map_elem}]")
                c_argtypes.extend(["ctypes.POINTER(ctypes.c_uint8)", "ctypes.c_size_t", "ctypes.POINTER(ctypes.c_uint64)", "ctypes.c_size_t", f"ctypes.POINTER(ctypes.{map_ctype})", "ctypes.c_size_t"])
            else:
                blood_params.append(f"mut out: [{'u8' if str_ret else list_ret[0]}]")
                c_argtypes.extend(["ctypes.POINTER(ctypes.c_uint8)" if str_ret else f"ctypes.POINTER(ctypes.{list_ret[1]})", "ctypes.c_size_t"])
        return_type_blood = "i64" if buffered_ret else ret
        bridge_source.append(f'@export("{stub}")')
        bridge_source.append(f"pub fn {stub}({', '.join(blood_params)}) -> {return_type_blood} {{")
        bridge_source.extend(blood_setup)
        if str_list_ret:
            bridge_source.append(f"    let result = {info['blood_fn']}({', '.join(call_parts)})")
            bridge_source.append("    let total: u64 = 0")
            bridge_source.append("    for i in 0..result.len() {")
            bridge_source.append("        total = total + result[i].len()")
            bridge_source.append("    }")
            bridge_source.append("    if result.len() > out_lens.len() || total > out.len() {")
            bridge_source.append("        return -(total + result.len()).to_i64()")
            bridge_source.append("    }")
            bridge_source.append("    let cursor: u64 = 0")
            bridge_source.append("    for i in 0..result.len() {")
            bridge_source.append("        out_lens[i] = result[i].len()")
            bridge_source.append("        for j in 0..result[i].len() {")
            bridge_source.append("            out[cursor] = result[i].byte(j)")
            bridge_source.append("            cursor = cursor + 1")
            bridge_source.append("        }")
            bridge_source.append("    }")
            bridge_source.append("    result.len().to_i64()")
        elif map_ret is not None:
            bridge_source.append(f"    let result = {info['blood_fn']}({', '.join(call_parts)})")
            bridge_source.append("    let entries = result.entries()")
            bridge_source.append("    let total: u64 = 0")
            bridge_source.append("    for i in 0..entries.len() {")
            bridge_source.append("        total = total + entries[i].0.len()")
            bridge_source.append("    }")
            bridge_source.append("    if entries.len() > out_lens.len() || entries.len() > out_values.len() || total > out_keys.len() {")
            bridge_source.append("        return -(total + entries.len()).to_i64()")
            bridge_source.append("    }")
            bridge_source.append("    let cursor: u64 = 0")
            bridge_source.append("    for i in 0..entries.len() {")
            bridge_source.append("        out_lens[i] = entries[i].0.len()")
            bridge_source.append("        out_values[i] = entries[i].1")
            bridge_source.append("        for j in 0..entries[i].0.len() {")
            bridge_source.append("            out_keys[cursor] = entries[i].0.byte(j)")
            bridge_source.append("            cursor = cursor + 1")
            bridge_source.append("        }")
            bridge_source.append("    }")
            bridge_source.append("    entries.len().to_i64()")
        elif buffered_ret:
            bridge_source.append(f"    let result = {info['blood_fn']}({', '.join(call_parts)})")
            bridge_source.append("    let needed = result.len()")
            bridge_source.append("    if needed > out.len() {")
            bridge_source.append("        return -needed.to_i64()")
            bridge_source.append("    }")
            bridge_source.append("    for i in 0..needed {")
            bridge_source.append("        out[i] = result.byte(i)" if str_ret else "        out[i] = result[i]")
            bridge_source.append("    }")
            bridge_source.append("    needed.to_i64()")
        else:
            bridge_source.append(f"    {info['blood_fn']}({', '.join(call_parts)})")
        bridge_source.append("}")
        bridge_source.append("")
        symbols.append(stub)
        py_signature = ", ".join(info["params"])
        wrapper.extend([
            f"_lib.{stub}.argtypes = [{', '.join(c_argtypes)}]",
            f"_lib.{stub}.restype = {'ctypes.c_int64' if buffered_ret else BRIDGE_CTYPES[ret]}",
            "",
            f"def {info['blood_fn']}({py_signature}):",
        ])
        wrapper.extend(py_conversions)
        if str_list_ret:
            wrapper.extend([
                f"    {prefix}bytes = 256",
                f"    {prefix}count = 32",
                "    while True:",
                f"        {prefix}buffer = (ctypes.c_uint8 * max({prefix}bytes, 1))()",
                f"        {prefix}lens = (ctypes.c_uint64 * max({prefix}count, 1))()",
                f"        {prefix}result = _lib.{stub}({', '.join(py_call_args + [prefix + 'buffer', prefix + 'bytes', prefix + 'lens', prefix + 'count'])} )".replace(" )", ")"),
                f'        _check_trap("{stub}")',
                f"        if {prefix}result < 0:",
                f"            {prefix}bytes = -{prefix}result",
                f"            {prefix}count = -{prefix}result",
                "            continue",
                f"        {prefix}out = []",
                f"        {prefix}offset = 0",
                f"        for {prefix}index in range({prefix}result):",
                f"            {prefix}length = {prefix}lens[{prefix}index]",
                f'            {prefix}out.append(bytes({prefix}buffer[{prefix}offset:{prefix}offset + {prefix}length]).decode("utf-8"))',
                f"            {prefix}offset += {prefix}length",
                f"        return {prefix}out",
            ])
        elif map_ret is not None:
            map_elem, map_ctype = map_ret
            wrapper.extend([
                f"    {prefix}bytes = 256",
                f"    {prefix}count = 32",
                "    while True:",
                f"        {prefix}keybuffer = (ctypes.c_uint8 * max({prefix}bytes, 1))()",
                f"        {prefix}keylens = (ctypes.c_uint64 * max({prefix}count, 1))()",
                f"        {prefix}valbuf = (ctypes.{map_ctype} * max({prefix}count, 1))()",
                f"        {prefix}result = _lib.{stub}({', '.join(py_call_args + [prefix + 'keybuffer', prefix + 'bytes', prefix + 'keylens', prefix + 'count', prefix + 'valbuf', prefix + 'count'])} )".replace(" )", ")"),
                f'        _check_trap("{stub}")',
                f"        if {prefix}result < 0:",
                f"            {prefix}bytes = -{prefix}result",
                f"            {prefix}count = -{prefix}result",
                "            continue",
                f"        {prefix}out = {{}}",
                f"        {prefix}offset = 0",
                f"        for {prefix}index in range({prefix}result):",
                f"            {prefix}length = {prefix}keylens[{prefix}index]",
                f'            {prefix}key = bytes({prefix}keybuffer[{prefix}offset:{prefix}offset + {prefix}length]).decode("utf-8")',
                f"            {prefix}out[{prefix}key] = {prefix}valbuf[{prefix}index]",
                f"            {prefix}offset += {prefix}length",
                f"        return {prefix}out",
            ])
        elif buffered_ret:
            buffer_ctype = "ctypes.c_uint8" if str_ret else f"ctypes.{list_ret[1]}"
            result_expr = f'bytes({prefix}buffer[:{prefix}result]).decode("utf-8")' if str_ret else f"list({prefix}buffer[:{prefix}result])"
            wrapper.extend([
                f"    {prefix}size = 256",
                "    while True:",
                f"        {prefix}buffer = ({buffer_ctype} * max({prefix}size, 1))()",
                f"        {prefix}result = _lib.{stub}({', '.join(py_call_args + [prefix + 'buffer', prefix + 'size'])})",
                f'        _check_trap("{stub}")',
                f"        if {prefix}result < 0:",
                f"            {prefix}size = -{prefix}result",
                "            continue",
                f"        return {result_expr}",
            ])
        else:
            wrapper.extend([
                f"    {prefix}result = _lib.{stub}({', '.join(py_call_args)})",
                f'    _check_trap("{stub}")',
                f"    return {prefix}result",
            ])
        wrapper.append("")
    if not exported:
        report = {"built": False, "exported": [], "skipped": skipped, "tool_version": __version__}
        if args.json:
            print(json.dumps(report, indent=2, sort_keys=True))
        else:
            print("bridge failed: no exportable units")
            for key, reason in skipped.items():
                print(f"skipped {key}: {reason}")
        return 1
    write_text(project / "blood/bridge.blood", "\n".join(bridge_source).rstrip() + "\n")
    bridge_manifest(project / "blood/package.blood", symbols)
    lib_name = "libbridge.dylib" if sys.platform == "darwin" else "libbridge.so"
    lib_path = artifact_dir / lib_name
    header_path = artifact_dir / "bridge.h"
    command = [blood_bin(), "build", ".", "--emit", "cdylib", "--emit-header", str(header_path), "-o", str(lib_path)]
    completed = subprocess.run(command, cwd=project / "blood", capture_output=True, text=True, timeout=args.timeout)
    if completed.returncode != 0:
        print("bridge failed: blood build rejected the bridge")
        print((completed.stderr or completed.stdout).strip())
        return 1
    write_text(artifact_dir / "bridge.py", "\n".join(wrapper).rstrip() + "\n")
    scalar_c = {"i64": "int64_t", "f64": "double", "bool": "bool"}
    rust_lines = ["#![allow(non_snake_case)]", "#[link(name = \"bridge\")]", "extern \"C\" {"]
    rust_wrappers = []
    go_lines = ["package bridge", "", "/*", "#cgo LDFLAGS: -L${SRCDIR} -lbridge", "#include \"bridge.h\"", "*/", "import \"C\"", ""]
    for info in exported:
        arg_types = info.get("arg_types") or []
        ret_type = info.get("return_type")
        if ret_type not in scalar_c or any(t not in scalar_c for t in arg_types):
            continue
        blood_fn = info["blood_fn"]
        params = [(name, btype) for name, btype in zip(info["params"], arg_types)]
        rust_args = ", ".join(f"{name}: {btype}" for name, btype in params)
        rust_call = ", ".join(name for name, _ in params)
        rust_lines.append(f"    fn ba_{blood_fn}({rust_args}) -> {ret_type};")
        rust_wrappers.append(f"pub fn {blood_fn}({rust_args}) -> {ret_type} {{ unsafe {{ ba_{blood_fn}({rust_call}) }} }}")
        go_name = "".join(part[:1].upper() + part[1:] for part in blood_fn.split("_") if part)
        c_args = ", ".join(f"C.{scalar_c[btype]}({name})" for name, btype in params)
        c_call = f"C.ba_{blood_fn}({c_args})"
        if ret_type == "bool":
            c_call = f"bool({c_call})"
        elif ret_type == "f64":
            c_call = f"float64({c_call})"
        else:
            c_call = f"int64({c_call})" if ret_type == "i64" else c_call
        go_args = ", ".join(f"{name} {('int64' if btype == 'i64' else 'float64' if btype == 'f64' else 'bool')}" for name, btype in params)
        go_lines.extend([f"func {go_name}({go_args}) {('int64' if ret_type == 'i64' else 'float64' if ret_type == 'f64' else 'bool')} {{", f"\treturn {c_call}", "}", ""])
    rust_lines.append("}")
    rust_lines.extend(rust_wrappers)
    write_text(artifact_dir / "bridge.rs", "\n".join(rust_lines) + "\n")
    write_text(artifact_dir / "bridge.go", "\n".join(go_lines).rstrip() + "\n")
    report = {"built": True, "library": str(lib_path), "module": str(artifact_dir / "bridge.py"), "rust": str(artifact_dir / "bridge.rs"), "go": str(artifact_dir / "bridge.go"), "exported": [info["blood_fn"] for info in exported], "skipped": skipped, "tool_version": __version__}
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"bridged {len(exported)} units: {', '.join(report['exported'])}")
        print(f"library {lib_path}")
        print(f"module {artifact_dir / 'bridge.py'}")
        for key, reason in skipped.items():
            print(f"skipped {key}: {reason}")
    return 0
