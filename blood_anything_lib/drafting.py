"""Generated module: drafting (split from blood_anything.py)."""
import ast
import re
from pathlib import Path
from blood_anything_lib.gate.tests import (sanitize_ident)
from blood_anything_lib.languages.c import (c_like_body_to_js, find_c_function)
from blood_anything_lib.languages.go import (GoParser, find_go_function, go_project_struct_defs, go_project_func_aliases, go_project_map_aliases)
from blood_anything_lib.languages.go_packages import (go_module_lookups)
from blood_anything_lib.languages.go_types import (go_blood_type, go_named_types, go_return_blood_type, parse_go_params)
from blood_anything_lib.languages.js import (JsParser, find_js_function)
from blood_anything_lib.languages.python import (PyTranslator, UnsupportedDraft, find_py_function)
from blood_anything_lib.languages.rust import (RustParser, find_rust_function)
from blood_anything_lib.recorders.common import (normalize_structured, tuple_parts, type_name)
from blood_anything_lib.recorders.curated import (CURATED_BACKENDS, curated_functions)
from blood_anything_lib.recorders.lua import (find_lua_function, lua_body_to_js)
from blood_anything_lib.recorders.perl_awk import (find_perl_function, perl_body_to_js)
from blood_anything_lib.recorders.ruby import (find_ruby_function, ruby_body_to_js)
from blood_anything_lib.state import (load_state)


def _go_has_external_callers(project, info):
    path = project / info["file"]
    try:
        source = path.read_text(errors="replace")
    except OSError:
        return True
    norm = lambda text: re.sub(r"[^a-z0-9]", "", str(text).lower())
    name = None
    for match in re.finditer(r"(?m)^\s*func\s+([A-Za-z_]\w*)\s*\(", source):
        if norm(match.group(1)) == norm(info["func"]):
            name = match.group(1)
            break
    if not name:
        return True
    pattern = re.compile(r"\b" + re.escape(name) + r"\b")
    for go_file in project.rglob("*.go"):
        try:
            text = go_file.read_text(errors="replace")
        except OSError:
            continue
        occurrences = len(pattern.findall(text))
        if go_file == path:
            occurrences -= len(re.findall(r"(?m)^\s*func\s+" + re.escape(name) + r"\b", text))
        if occurrences > 0:
            return True
    return False


def _go_catch_wildcards(code):
    """Pass remaining error cases through when a Go function can fail PortError."""
    index = 0
    while True:
        start = code.find("catch {", index)
        if start < 0:
            return code
        open_brace = code.find("{", start)
        depth = 0
        quote = None
        i = open_brace
        while i < len(code):
            ch = code[i]
            if quote:
                if ch == "\\" and quote != "`":
                    i += 2
                    continue
                if ch == quote:
                    quote = None
            elif ch in ('"', "`"):
                quote = ch
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        if i >= len(code):
            return code
        block = code[open_brace: i + 1]
        try_start = code.rfind("try {", 0, start)
        needs_wildcard = False
        if try_start >= 0 and "_ =>" not in block:
            t_open = code.find("{", try_start)
            t_depth = 0
            t_quote = None
            j = t_open
            while j < start:
                ch = code[j]
                if t_quote:
                    if ch == "\\" and t_quote != "`":
                        j += 2
                        continue
                    if ch == t_quote:
                        t_quote = None
                elif ch in ('"', "`"):
                    t_quote = ch
                elif ch == "{":
                    t_depth += 1
                elif ch == "}":
                    t_depth -= 1
                    if t_depth == 0:
                        break
                j += 1
            try_body = code[t_open:j + 1]
            needs_wildcard = "PortError" in try_body
        if needs_wildcard:
            before = code[:i].rstrip()
            sep = " " if before.endswith(",") else ", "
            code = code[:i] + sep + "_ => ? " + code[i:]
            index = i + 16
        else:
            index = i + 1


def _go_blank_literals(code):
    out = []
    i = 0
    n = len(code)
    while i < n:
        if code[i] != '"':
            out.append(code[i])
            i += 1
            continue
        out.append('"')
        i += 1
        while i < n:
            ch = code[i]
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                out.append('"')
                i += 1
                break
            if ch == "$" and i + 1 < n and code[i + 1] == "{":
                depth = 1
                out.append("${")
                i += 2
                while i < n and depth:
                    if code[i] == "{":
                        depth += 1
                    elif code[i] == "}":
                        depth -= 1
                    out.append(code[i])
                    i += 1
                continue
            i += 1
    return "".join(out)


def _go_finish_code(code, strip_unused=True):
    code = _go_catch_wildcards(code)
    if not strip_unused:
        return code
    first, sep, body = code.partition("\n")
    if " fails { PortError }" not in first:
        return code
    clean = _go_blank_literals(body)
    if "PortError" in clean or "?" in clean or "try " in clean or "fail " in clean:
        return code
    return first.replace(" fails { PortError }", "", 1) + sep + body


def draft_unit(project, info):
    backend = info.get("backend", "python")
    for btype in info.get("arg_types") or []:
        simple = isinstance(btype, str) and (btype in ("i64", "f64", "str", "bool") or (btype.startswith("list<") and btype.endswith(">") and btype[5:-1] in ("i64", "f64", "str", "bool")) or (btype.startswith("map<str, ") and btype.endswith(">") and btype[9:-1] in ("i64", "f64", "str", "bool")) or (tuple_parts(btype) is not None and all(part in ("i64", "f64", "str", "bool") for part in tuple_parts(btype))))
        if not simple:
            return None, "unsupported parameter type"
    if info.get("errors") and backend != "python" and not (backend == "go" and str(info.get("file", "")).endswith(".go")):
        return None, "functions with recorded exceptions need manual fails"
    return_type = info.get("return_type")
    list_return = isinstance(return_type, str) and return_type.startswith("list<") and return_type.endswith(">") and return_type[5:-1] in ("i64", "f64", "str", "bool")
    map_return = isinstance(return_type, str) and return_type.startswith("map<str, ") and return_type.endswith(">") and return_type[9:-1] in ("i64", "f64", "bool", "str")
    tuple_return = isinstance(return_type, str) and tuple_parts(return_type) is not None and len(tuple_parts(return_type)) >= 2 and all(part in ("i64", "f64", "str", "bool") for part in tuple_parts(return_type))
    if not (return_type in ("i64", "f64", "str", "bool") or list_return or map_return or tuple_return):
        return None, "unsupported return type"
    if backend == "python":
        drop_first = 1 if info.get("class") and info.get("kind") in ("class", "instance") else 0
        node = find_py_function(project, info)
        if node is None:
            return None, "source function not found"
        if node.args.vararg or node.args.kwarg:
            return None, "unsupported parameter shape"
        if len(node.args.args) + len(node.args.kwonlyargs) - drop_first != len(info["params"]):
            return None, "parameter count mismatch"
        if info.get("errors"):
            raised = set()
            for sub in ast.walk(node):
                if isinstance(sub, ast.Raise) and sub.exc is not None:
                    target = sub.exc.func if isinstance(sub.exc, ast.Call) else sub.exc
                    if isinstance(target, ast.Name):
                        raised.add(target.id)
            if any(error.get("error") not in raised for error in info["errors"]):
                return None, "functions with recorded exceptions need manual fails"
        type_map = {name: btype for name, btype in zip(info["params"], info["arg_types"])}
        type_map["__fn_name__"] = info["blood_fn"]
        functions = {}
        constants = {}
        extra_defs = []
        try:
            state_units = load_state(project).get("units", {})
        except BaseException:
            state_units = {}
        for unit_info in state_units.values():
            if unit_info.get("module") == info.get("module") and unit_info.get("func"):
                functions[unit_info["func"]] = (unit_info.get("blood_fn"), unit_info.get("return_type"))
        source_path = project / info["file"]
        module_funcs = {}
        try:
            module_tree = ast.parse(source_path.read_bytes())
        except (OSError, SyntaxError):
            module_tree = None
        if module_tree is not None:
            for item in module_tree.body:
                if isinstance(item, ast.FunctionDef):
                    module_funcs[item.name] = item
                elif isinstance(item, ast.Assign) and len(item.targets) == 1 and isinstance(item.targets[0], ast.Name):
                    try:
                        literal = ast.literal_eval(item.value)
                    except Exception:
                        continue
                    literal = normalize_structured(literal)
                    if type_name(literal) in ("i64", "f64", "str", "bool"):
                        constants[item.targets[0].id] = literal

        def ann_type(annotation):
            if isinstance(annotation, ast.Name):
                return {"int": "i64", "str": "str", "float": "f64", "bool": "bool"}.get(annotation.id)
            if isinstance(annotation, ast.Subscript) and isinstance(annotation.value, ast.Name):
                inner_node = annotation.slice
                if isinstance(inner_node, ast.Tuple) and annotation.value.id in ("dict", "Dict"):
                    parts = inner_node.elts
                    if len(parts) == 2:
                        key_t, val_t = ann_type(parts[0]), ann_type(parts[1])
                        if key_t in ("str", "i64", "bool") and val_t in ("i64", "f64", "str", "bool"):
                            return f"map<{key_t}, {val_t}>"
                    return None
                inner = ann_type(inner_node)
                if annotation.value.id in ("list", "List") and inner in ("i64", "f64", "str", "bool"):
                    return f"list<{inner}>"
                if annotation.value.id in ("set", "Set", "frozenset") and inner in ("i64", "f64", "str", "bool"):
                    return f"list<{inner}>"
            return None

        def translate_dep(name, depth=0):
            if name in functions or name in constants:
                return
            if name in state_units:
                return
            helper = module_funcs.get(name)
            if helper is None or depth > 2 or helper.args.vararg or helper.args.kwarg or helper.args.kwonlyargs:
                return
            if not helper.args.args or helper.args.defaults:
                return
            helper_params = [arg.arg for arg in helper.args.args]
            helper_types = [ann_type(arg.annotation) for arg in helper.args.args]
            helper_ret = ann_type(helper.returns) if helper.returns is not None else None
            if helper_ret is None or any(item is None for item in helper_types):
                return
            for sub in ast.walk(helper):
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name):
                    translate_dep(sub.func.id, depth + 1)
            function_map = {"__fn_name__": "dep_" + sanitize_ident(name), **dict(zip(helper_params, helper_types))}
            try:
                helper_code = PyTranslator(function_map, helper_ret, functions=functions, constants=constants).translate(helper)
            except UnsupportedDraft:
                return
            extra_defs.append(helper_code)
            functions[name] = ("dep_" + sanitize_ident(name), helper_ret)

        for call in ast.walk(node):
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name):
                translate_dep(call.func.id)
        translator = PyTranslator(type_map, info["return_type"], drop_first=drop_first, fails=bool(info.get("errors")), defaults=info.get("param_defaults"), functions=functions, constants=constants)
        try:
            code = translator.translate(node)
        except UnsupportedDraft as error:
            return None, error.reason
        if extra_defs:
            code = "\n\n".join(extra_defs + [code])
        return code, None
    if backend in CURATED_BACKENDS:
        if not CURATED_BACKENDS[backend].get("draft"):
            return None, f"{backend} draft parser not available"
        source_path = project / info["file"]
        try:
            source_text = source_path.read_text()
        except OSError:
            return None, "source function not found"
        matches = [fn for fn in curated_functions(source_text, backend) if fn["name"] == info["func"]]
        if not matches:
            return None, "source function not found"
        fn = matches[0]
        body = re.sub(r"\$([A-Za-z_]\w*)", r"\1", fn["body"]) if backend == "php" else fn["body"]
        param_map = {name: name for name in fn["params"]}
        try:
            stmts = JsParser(c_like_body_to_js(body, byte_length=False), param_map).program()
            template = ast.parse(f"def f({', '.join(fn['params'])}):\n    pass\n").body[0]
            template.body = stmts
            type_map = {name: btype for name, btype in zip(info["params"], info["arg_types"])}
            type_map["__fn_name__"] = info["blood_fn"]
            code = PyTranslator(type_map, info["return_type"]).translate(template)
        except UnsupportedDraft as error:
            return None, error.reason
        return code, None
    if backend == "js":
        try:
            source_params, body = find_js_function(project, info)
        except UnsupportedDraft as error:
            return None, error.reason
        if len(source_params) != len(info["params"]):
            return None, "parameter count mismatch"
        param_map = dict(zip(source_params, info["params"]))
        try:
            parser = JsParser(body, param_map)
            stmts = parser.program()
            template = ast.parse(f"def f({', '.join(info['params'])}):\n    pass\n").body[0]
            template.body = stmts
            type_map = {name: btype for name, btype in zip(info["params"], info["arg_types"])}
            type_map["__fn_name__"] = info["blood_fn"]
            code = PyTranslator(type_map, info["return_type"]).translate(template)
        except UnsupportedDraft as error:
            return None, error.reason
        return code, None
    if backend in ("adapter", "go") and str(info.get("file", "")).endswith(".go"):
        try:
            source_params, body, named_results = find_go_function(project, info)
        except UnsupportedDraft as error:
            return None, error.reason
        if len(source_params) != len(info["params"]):
            return None, "parameter count mismatch"
        param_map = dict(zip(source_params, info["params"]))
        functions, constants = go_module_lookups(project, info)
        named = go_named_types(project, info["file"])
        struct_defs = go_project_struct_defs(project)
        for sname, fields in struct_defs.items():
            parts = []
            for fname, meta in fields.items():
                ftype = meta.get("type", {})
                kind = ftype.get("kind")
                if kind in ("i64", "f64", "bool", "str", "time"):
                    base = kind
                else:
                    gotype = ftype.get("gotype", "")
                    base = "time" if gotype == "time.Time" else (go_blood_type(gotype, named) if gotype else None)
                if base is None:
                    parts = []
                    break
                if ftype.get("pointer"):
                    base = f"option<{base}>"
                parts.append(f"{fname}:{base}")
            if parts:
                named.setdefault(sname, "struct{" + ",".join(parts) + "}")
        func_aliases = go_project_func_aliases(project)
        map_aliases = go_project_map_aliases(project)
        rel_dir = Path(info["file"]).parent
        dir_sources = {}
        try:
            for src_path in sorted((project / rel_dir).glob("*.go")):
                if not src_path.name.endswith("_test.go"):
                    dir_sources[src_path.relative_to(project).as_posix()] = src_path.read_text(errors="replace")
        except OSError:
            pass
        helper_defs = []
        helper_names = {}

        def add_go_helper(go_name, depth=0, stack=()):
            if go_name in functions or go_name in helper_names or depth > 4 or go_name in stack:
                return False
            sig = None
            for rel, text in dir_sources.items():
                m = re.search(r"(?m)^\s*func\s+" + re.escape(go_name) + r"\s*\(([^)]*)\)\s*([^{]*)\{", text)
                if m:
                    src_start = m.end() - 1
                    depth = 0
                    quote = None
                    si = src_start
                    src_end = None
                    while si < len(text):
                        ch = text[si]
                        if quote:
                            if ch == "\\" and quote != "`":
                                si += 2
                                continue
                            if ch == quote:
                                quote = None
                        elif ch in ('"', "`", "'"):
                            quote = ch
                        elif ch == "/" and si + 1 < len(text) and text[si + 1] == "/":
                            nl = text.find("\n", si)
                            si = len(text) if nl < 0 else nl
                            continue
                        elif ch == "{":
                            depth += 1
                        elif ch == "}":
                            depth -= 1
                            if depth == 0:
                                src_end = si
                                break
                        si += 1
                    if src_end is None:
                        continue
                    sig = (rel, m.group(1), m.group(2).strip(), text[src_start + 1:src_end])
                    break
            if sig is None:
                return False
            rel, raw_params, returns, h_body = sig
            if "..." in raw_params:
                return False
            try:
                parsed_params = parse_go_params(raw_params)
            except ValueError:
                return False
            if not parsed_params:
                return False
            helper_param_names = []
            helper_param_types = []
            for pname, ptype in parsed_params:
                bt = go_blood_type(ptype, named)
                if bt is None:
                    return False
                helper_param_names.append(pname)
                helper_param_types.append(bt)
            helper_ret = go_return_blood_type(returns, named)
            if helper_ret is None:
                return False
            helper_fn = "dep_" + sanitize_ident(info["blood_fn"]) + "_" + sanitize_ident(go_name)
            if helper_fn in helper_names.values():
                return False
            helper_names[go_name] = helper_fn
            h_named = []
            h_map = {name: name for name in helper_param_names}
            h_functions = dict(functions)
            for hk, hv in helper_names.items():
                h_functions[hk] = (hv, hv)  # return type filled below after success
            added_deps = []
            for _attempt in range(12):
                try:
                    hp = GoParser(h_body, h_map, struct_defs, func_aliases, map_aliases, h_named)
                    h_stmts = hp.program()
                    h_tmpl = ast.parse(f"def f({', '.join(helper_param_names)}):\n    pass\n").body[0]
                    h_tmpl.body = h_stmts
                    h_types = {n: t for n, t in zip(helper_param_names, helper_param_types)}
                    h_types["__fn_name__"] = helper_fn
                    h_functions2 = dict(functions)
                    for hk, hv in helper_names.items():
                        if hk != go_name:
                            h_functions2[hk] = (hv, helper_info_rets.get(hk, "str"))
                    h_code = PyTranslator(h_types, helper_ret, fails=True, functions=h_functions2, constants=constants, question_calls=True).translate(h_tmpl)
                    h_code = _go_finish_code(h_code, strip_unused=False)
                    break
                except UnsupportedDraft as error:
                    dep = None
                    if error.reason.startswith("unresolved dependency: "):
                        dep = error.reason.split(": ", 1)[1]
                    if dep and dep not in helper_names and add_go_helper(dep, depth + 1, stack + (go_name,)):
                        added_deps.append(dep)
                        continue
                    helper_names.pop(go_name, None)
                    return False
            else:
                helper_names.pop(go_name, None)
                return False
            helper_info_rets[go_name] = helper_ret
            functions[go_name] = (helper_fn, helper_ret)
            if depth == 0:
                # dependencies were appended when translated; add this helper now
                pass
            helper_defs.append(h_code)
            return True

        helper_info_rets = {}
        # Translate root, resolving missing same-package helpers on demand.
        last_error = None
        for _attempt in range(24):
            for hk, hv in helper_names.items():
                functions[hk] = (hv, helper_info_rets.get(hk, "str"))
            try:
                parser = GoParser(body, param_map, struct_defs, func_aliases, map_aliases, named_results)
                stmts = parser.program()
                template = ast.parse(f"def f({', '.join(info['params'])}):\n    pass\n").body[0]
                template.body = stmts
                type_map = {name: btype for name, btype in zip(info["params"], info["arg_types"])}
                type_map["__fn_name__"] = info["blood_fn"]
                code = PyTranslator(type_map, info["return_type"], fails=True, functions=functions, constants=constants, question_calls=True).translate(template)
                code = _go_finish_code(code, strip_unused=not _go_has_external_callers(project, info))
                last_error = None
                break
            except UnsupportedDraft as error:
                last_error = error
                if error.reason.startswith("unresolved dependency: "):
                    dep = error.reason.split(": ", 1)[1]
                    if add_go_helper(dep):
                        continue
                return None, error.reason
        if last_error is not None:
            return None, last_error.reason
        if helper_defs:
            # helper_defs are appended in translation order; dependencies first may be nested; keep unique by name
            seen = set()
            ordered = []
            for hcode in helper_defs:
                m = re.search(r"(?m)^pub fn (\w+)", hcode)
                if m and m.group(1) not in seen:
                    seen.add(m.group(1))
                    ordered.append(hcode)
            code = "\n\n".join(ordered + [code])
        return code, None
    if backend in ("adapter", "c", "cpp", "java") and str(info.get("file", "")).endswith((".c", ".cpp", ".cc", ".cxx", ".java")):
        try:
            source_params, body = find_c_function(project, info)
        except UnsupportedDraft as error:
            return None, error.reason
        if len(source_params) != len(info["params"]):
            return None, "parameter count mismatch"
        param_map = dict(zip(source_params, info["params"]))
        try:
            stmts = JsParser(c_like_body_to_js(body, byte_length=backend in ("c", "cpp")), param_map).program()
            template = ast.parse(f"def f({', '.join(info['params'])}):\n    pass\n").body[0]
            template.body = stmts
            type_map = {name: btype for name, btype in zip(info["params"], info["arg_types"])}
            type_map["__fn_name__"] = info["blood_fn"]
            code = PyTranslator(type_map, info["return_type"]).translate(template)
        except UnsupportedDraft as error:
            return None, error.reason
        return code, None
    if backend in ("adapter", "rust") and str(info.get("file", "")).endswith(".rs"):
        source_params, body = find_rust_function(project, info)
        if len(source_params) != len(info["params"]):
            return None, "parameter count mismatch"
        param_map = dict(zip(source_params, info["params"]))
        try:
            stmts = RustParser(body, param_map).program()
            template = ast.parse(f"def f({', '.join(info['params'])}):\n    pass\n").body[0]
            template.body = stmts
            type_map = {name: btype for name, btype in zip(info["params"], info["arg_types"])}
            type_map["__fn_name__"] = info["blood_fn"]
            code = PyTranslator(type_map, info["return_type"]).translate(template)
        except UnsupportedDraft as error:
            return None, error.reason
        return code, None
    if backend == "ruby" and str(info.get("file", "")).endswith(".rb"):
        source_params, body_lines = find_ruby_function(project, info)
        if len(source_params) != len(info["params"]):
            return None, "parameter count mismatch"
        param_map = dict(zip(source_params, info["params"]))
        try:
            js_body = ruby_body_to_js(body_lines, source_params)
            stmts = JsParser(js_body, param_map).program()
            template = ast.parse(f"def f({', '.join(info['params'])}):\n    pass\n").body[0]
            template.body = stmts
            type_map = {name: btype for name, btype in zip(info["params"], info["arg_types"])}
            type_map["__fn_name__"] = info["blood_fn"]
            code = PyTranslator(type_map, info["return_type"]).translate(template)
        except UnsupportedDraft as error:
            return None, error.reason
        return code, None
    if backend == "lua" and str(info.get("file", "")).endswith(".lua"):
        source_params, body_lines = find_lua_function(project, info)
        if len(source_params) != len(info["params"]):
            return None, "parameter count mismatch"
        param_map = dict(zip(source_params, info["params"]))
        try:
            js_body = lua_body_to_js(body_lines, source_params)
            stmts = JsParser(js_body, param_map).program()
            template = ast.parse(f"def f({', '.join(info['params'])}):\n    pass\n").body[0]
            template.body = stmts
            type_map = {name: btype for name, btype in zip(info["params"], info["arg_types"])}
            type_map["__fn_name__"] = info["blood_fn"]
            code = PyTranslator(type_map, info["return_type"]).translate(template)
        except UnsupportedDraft as error:
            return None, error.reason
        return code, None
    if backend == "perl" and str(info.get("file", "")).endswith((".pl", ".pm")):
        source_params, body = find_perl_function(project, info)
        if len(source_params) != len(info["params"]):
            return None, "parameter count mismatch"
        param_map = dict(zip(source_params, info["params"]))
        try:
            js_body = perl_body_to_js(body, param_map)
            stmts = JsParser(js_body, param_map).program()
            template = ast.parse(f"def f({', '.join(info['params'])}):\n    pass\n").body[0]
            template.body = stmts
            type_map = {name: btype for name, btype in zip(info["params"], info["arg_types"])}
            type_map["__fn_name__"] = info["blood_fn"]
            code = PyTranslator(type_map, info["return_type"]).translate(template)
        except UnsupportedDraft as error:
            return None, error.reason
        return code, None
    return None, "draft supports Python, JavaScript, TypeScript, Go, C, C++, Rust, Ruby, Java, Lua and Perl functions"
