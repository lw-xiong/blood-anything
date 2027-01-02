"""Generated module: drafting (split from blood_anything.py)."""
import ast
import re
from blood_anything_lib.gate.tests import (sanitize_ident)
from blood_anything_lib.languages.c import (c_like_body_to_js, find_c_function)
from blood_anything_lib.languages.go import (GoParser, find_go_function, go_project_struct_defs, go_project_func_aliases, go_project_map_aliases)
from blood_anything_lib.languages.go_packages import (go_module_lookups)
from blood_anything_lib.languages.js import (JsParser, find_js_function)
from blood_anything_lib.languages.python import (PyTranslator, UnsupportedDraft, find_py_function)
from blood_anything_lib.languages.rust import (RustParser, find_rust_function)
from blood_anything_lib.recorders.common import (normalize_structured, tuple_parts, type_name)
from blood_anything_lib.recorders.curated import (CURATED_BACKENDS, curated_functions)
from blood_anything_lib.recorders.lua import (find_lua_function, lua_body_to_js)
from blood_anything_lib.recorders.perl_awk import (find_perl_function, perl_body_to_js)
from blood_anything_lib.recorders.ruby import (find_ruby_function, ruby_body_to_js)
from blood_anything_lib.state import (load_state)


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
        try:
            parser = GoParser(body, param_map, go_project_struct_defs(project), go_project_func_aliases(project), go_project_map_aliases(project), named_results)
            stmts = parser.program()
            template = ast.parse(f"def f({', '.join(info['params'])}):\n    pass\n").body[0]
            template.body = stmts
            type_map = {name: btype for name, btype in zip(info["params"], info["arg_types"])}
            type_map["__fn_name__"] = info["blood_fn"]
            functions, constants = go_module_lookups(project, info)
            code = PyTranslator(type_map, info["return_type"], fails=True, functions=functions, constants=constants, question_calls=True).translate(template)
        except UnsupportedDraft as error:
            return None, error.reason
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
