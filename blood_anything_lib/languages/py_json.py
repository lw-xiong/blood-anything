"""JSON/raw value helpers for the Python-family Blood translator."""
import ast
import json
import copy
import types
from blood_anything_lib.languages.py_common import (UnsupportedDraft, blood_interp, signed_int_literal, http_parse_time_expr, time_ns_from_civil_expr, time_civil_from_ns_expr)
from blood_anything_lib.languages.go_regex_handlers import (find_pattern, match_pattern, replace_pattern)
from blood_anything_lib.languages.go_regex import (_rx_byte_cond, _rx_parse_class, _rx_tokens, _rx_simple_class_match)
from blood_anything_lib.languages.go_types import (go_blood_type, go_return_blood_type)
from blood_anything_lib.recorders.common import (blood_default_literal, blood_literal, blood_type, normalize_structured, option_inner, safe_str, tuple_parts, type_name)


class PyJsonMixin:
    def append_text(self, stmt):
        if (
            isinstance(stmt, ast.Expr)
            and isinstance(stmt.value, ast.Call)
            and isinstance(stmt.value.func, ast.Attribute)
            and stmt.value.func.attr in ("Lock", "Unlock", "RLock", "RUnlock")
            and not stmt.value.args
            and not stmt.value.keywords
        ):
            return "let _ = 0i64"
        if (
            isinstance(stmt, ast.Expr)
            and isinstance(stmt.value, ast.Call)
            and isinstance(stmt.value.func, ast.Attribute)
            and stmt.value.func.attr == "Set"
            and isinstance(stmt.value.func.value, ast.Name)
            and self.types.get(stmt.value.func.value.id) == "urlvalues"
            and len(stmt.value.args) == 2
            and not stmt.value.keywords
        ):
            kc, kt = self.expr(stmt.value.args[0])
            vc, vt = self.expr(stmt.value.args[1])
            if kt != "str" or vt != "str":
                raise UnsupportedDraft("url.Values.Set needs str")
            return stmt.value.func.value.id + ".insert((" + kc + ").clone(), (" + vc + ").clone())"
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call) and isinstance(stmt.value.func, ast.Name) and stmt.value.func.id == "__go_for_init_while":
            saved_declared = set(self.declared)
            saved_types = dict(self.types)
            try:
                init_lines = self._stmt_lines([stmt.value.go_init])
                return "\n".join(init_lines + [self.while_text(stmt.value.go_while)])
            finally:
                self.declared = saved_declared
                self.types = saved_types
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call) and isinstance(stmt.value.func, ast.Name) and stmt.value.func.id in ("__go_builder_str_push", "__go_builder_byte", "__go_builder_rune"):
            call = stmt.value
            if len(call.args) != 2 or call.keywords:
                raise UnsupportedDraft("bad Builder call")
            b_code, b_type = self.expr(call.args[0])
            if b_type != "builder":
                raise UnsupportedDraft("unsupported Builder value")
            if call.func.id == "__go_builder_str_push":
                s_code, s_type = self.expr(call.args[1])
                if s_type != "str":
                    raise UnsupportedDraft("Builder WriteString needs str")
                return f"{b_code}.push_str({s_code})"
            if call.func.id == "__go_builder_byte":
                node = call.args[1]
                if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool) and 0 <= node.value < 256:
                    return f"{b_code}.push_byte({node.value}u8)"
                c_code, c_type = self.expr(node)
                if c_type != "i64":
                    raise UnsupportedDraft("Builder WriteByte needs i64")
                return f"{b_code}.push_byte(({c_code}).to_u8())"
            node = call.args[1]
            if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool) and 0 <= node.value < 128:
                r_code = f"{node.value}u32"
            else:
                r_code_value, r_type = self.expr(node)
                if r_type != "i64":
                    raise UnsupportedDraft("Builder WriteRune needs i64")
                r_code = f"({r_code_value}).to_u32()"
            return f"let go_rune_buf = \"\"\nstd.text.push_char(mut go_rune_buf, std.text.Char({r_code}))\n{b_code}.push_str(go_rune_buf)"
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call) and isinstance(stmt.value.func, ast.Name):
            builtin = stmt.value.func.id
            if builtin == "__go_delete" and len(stmt.value.args) == 2 and not stmt.value.keywords:
                base_code, base_type = self.expr(stmt.value.args[0])
                key_code, key_type = self.expr(stmt.value.args[1])
                if base_type == "json":
                    if key_type != "str":
                        raise UnsupportedDraft("map key must be str")
                    return f"{base_code} = {self.json_delete_expr(base_code, key_code)}"
                if not (isinstance(base_type, str) and base_type.startswith("map<str, ") and base_type.endswith(">")):
                    raise UnsupportedDraft("delete needs a map")
                key_code, key_type = self.expr(stmt.value.args[1])
                if key_type != "str":
                    raise UnsupportedDraft("map key must be str")
                return f"let _ = {base_code}.remove({key_code})"
            if builtin == "__go_sort_slice" and len(stmt.value.args) == 2 and not stmt.value.keywords:
                target = stmt.value.args[0]
                if not isinstance(target, ast.Name):
                    raise UnsupportedDraft("sort.Slice needs a local list")
                name = target.id
                base_type = self.types.get(name)
                if not (isinstance(base_type, str) and base_type.startswith("list<") and base_type.endswith(">")):
                    raise UnsupportedDraft("sort.Slice needs a list")
                inner = base_type[5:-1]
                closure_node = stmt.value.args[1]
                iv = self.fresh("go_ss_i")
                jv = self.fresh("go_ss_j")
                lv = self.fresh("go_ss_n")
                less_var = self.fresh("go_ss_less")
                tmp = self.fresh("go_ss_t")
                less_code, less_type = self.inline_closure_expr(closure_node, arg_codes=[(jv, "i64"), (f"({jv} - 1i64)", "i64")])
                if less_type != "bool":
                    raise UnsupportedDraft("sort.Slice comparator must return bool")
                clone = ".clone()" if inner == "str" or (isinstance(inner, str) and inner.startswith(("list<", "map<"))) else ""
                return (
                    f"let {lv}: i64 = {name}.len().to_i64()\n"
                    f"let {iv}: i64 = 1\n"
                    f"while {iv} < {lv} {{\n"
                    f"    let {jv}: i64 = {iv}\n"
                    f"    while {jv} > 0i64 {{\n"
                    f"        let {less_var}: bool = {less_code}\n"
                    f"        if !{less_var} {{ break }}\n"
                    f"        let {tmp}{': ' + blood_type(inner) if inner not in ('i64','f64','bool') else ''} = {name}[({jv} - 1i64).to_u64()]{clone}\n"
                    f"        {name}[({jv} - 1i64).to_u64()] = {name}[{jv}.to_u64()]{clone}\n"
                    f"        {name}[{jv}.to_u64()] = {tmp}\n"
                    f"        {jv} = {jv} - 1i64\n"
                    f"    }}\n"
                    f"    {iv} = {iv} + 1i64\n"
                    f"}}"
                )
            if builtin == "__go_inline_closure" and hasattr(stmt.value, "go_closure"):
                return self.inline_closure_stmt(stmt.value)
            if builtin == "__go_hash_write" and len(stmt.value.args) == 2 and not stmt.value.keywords:
                h_code, h_type = self.expr(stmt.value.args[0])
                if h_type != "builder":
                    raise UnsupportedDraft("hash Write on unknown hasher")
                d_code, d_type = self.expr(stmt.value.args[1])
                if d_type == "str":
                    d_code = f"std.bytes.of_str({d_code})"
                elif d_type != "bytes":
                    raise UnsupportedDraft("hash Write needs bytes")
                return f"{h_code}.push_bytes({d_code}.view_of())"
            if builtin == "__go_copy":
                code, _btype = self.call(stmt.value)
                return f"let _ = {code}"
            if builtin == "__go_append":
                code, _btype = self.call(stmt.value)
                return f"let _ = {code}"
        if not (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call) and isinstance(stmt.value.func, ast.Attribute)):
            return None
        call = stmt.value
        method = call.func.attr
        if isinstance(call.func.value, ast.Name) and method == "push" and self.types.get(call.func.value.id) == "str" and len(call.args) == 1 and not call.keywords:
            arg_code, arg_type = self.expr(call.args[0])
            if arg_type != "str":
                raise UnsupportedDraft("string push needs str argument")
            if not isinstance(call.args[0], ast.Constant):
                arg_code = f"{arg_code}.clone()"
            return f"{call.func.value.id}.push({arg_code})"
        if isinstance(call.func.value, ast.Name) and method == "clear" and not call.args:
            target_type = self.types.get(call.func.value.id)
            if isinstance(target_type, str) and target_type.startswith("map<") and target_type.endswith(">"):
                return f"{call.func.value.id}.clear()"
        if isinstance(call.func.value, ast.Name) and method == "update" and len(call.args) == 1 and not call.keywords:
            name = call.func.value.id
            map_type = self.types.get(name)
            if isinstance(map_type, str) and map_type.startswith("map<str, ") and map_type.endswith(">") and isinstance(call.args[0], ast.Dict):
                inner = map_type[9:-1]
                entries = []
                for key_node, value_node in zip(call.args[0].keys, call.args[0].values):
                    if key_node is None:
                        raise UnsupportedDraft("dict unpacking is unsupported")
                    key_code, key_type = self.expr(key_node)
                    if key_type != "str":
                        raise UnsupportedDraft("map key must be str")
                    val_code, val_type = self.expr(value_node)
                    if val_type != inner:
                        raise UnsupportedDraft("map update value type mismatch")
                    if not isinstance(key_node, ast.Constant):
                        key_code = f"{key_code}.clone()"
                    if inner == "str" and not isinstance(value_node, ast.Constant):
                        val_code = f"{val_code}.clone()"
                    entries.append(f"{name}.insert({key_code}, {val_code})")
                if not entries:
                    raise UnsupportedDraft("empty map update")
                return "\n".join(entries)
            if isinstance(map_type, str) and map_type.startswith("map<str, ") and map_type.endswith(">"):
                other_code, other_type = self.expr(call.args[0])
                if other_type == map_type:
                    inner = map_type[9:-1]
                    entry_var = "update_entry"
                    while entry_var in self.types or entry_var in self.params:
                        entry_var += "_"
                    val_expr = f"{entry_var}.1.clone()" if inner == "str" else f"{entry_var}.1"
                    return f"for {entry_var} in {other_code}.entries() {{\n    {name}.insert({entry_var}.0.clone(), {val_expr})\n}}"
            return None
        if not isinstance(call.func.value, ast.Name) or method not in ("append", "extend", "clear", "reverse", "sort"):
            return None
        name = call.func.value.id
        list_type = self.types.get(name)
        if not (isinstance(list_type, str) and list_type.startswith("list<") and list_type.endswith(">")):
            raise UnsupportedDraft(f"{method} target is not a list")
        inner = list_type[5:-1]
        if method == "append":
            if len(call.args) != 1:
                raise UnsupportedDraft("append takes one argument")
            arg_code, arg_type = self.expr(call.args[0])
            if arg_type != inner:
                raise UnsupportedDraft("append element type mismatch")
            if inner == "str":
                arg_code = f"{arg_code}.clone()"
            return f"{name}.push({arg_code})"
        if method == "extend" and len(call.args) == 1:
            arg_code, arg_type = self.expr(call.args[0])
            if arg_type != list_type:
                raise UnsupportedDraft("extend element type mismatch")
            item_var = "extend_item"
            while item_var in self.types or item_var in self.params:
                item_var += "_"
            item = f"{item_var}.clone()" if inner == "str" else item_var
            return f"for {item_var} in {arg_code} {{\n    {name}.push({item})\n}}"
        if method in ("clear", "reverse") and not call.args:
            return f"{name}.{method}()"
        if method == "sort" and not call.args and inner in ("i64", "str"):
            reverse = False
            valid = True
            for keyword in call.keywords:
                if keyword.arg == "reverse" and isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, bool):
                    reverse = keyword.value.value
                else:
                    valid = False
            if not valid:
                raise UnsupportedDraft("unsupported list sort keyword")
            if reverse:
                return f"{name}.sort()\n{name}.reverse()"
            return f"{name}.sort()"
        raise UnsupportedDraft(f"unsupported list method {method}")
    def go_raw_json_node(self, node, parts):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "__go_typed_list" and not node.keywords:
            parts.append('"["')
            for idx, element in enumerate(node.args[1:]):
                if idx:
                    parts.append('","')
                self.go_raw_json_node(element, parts)
            parts.append('"]"')
            return
        if isinstance(node, ast.List):
            parts.append('"["')
            for idx, element in enumerate(node.elts):
                if idx:
                    parts.append('","')
                self.go_raw_json_node(element, parts)
            parts.append('"]"')
            return
        if isinstance(node, ast.Dict):
            keys = []
            for key_node, val_node in zip(node.keys, node.values):
                if not (isinstance(key_node, ast.Constant) and isinstance(key_node.value, str)):
                    raise UnsupportedDraft("json_raw map keys must be string constants")
                keys.append((key_node.value, val_node))
            parts.append('"{"')
            for idx, (key, val_node) in enumerate(sorted(keys, key=lambda kv: kv[0])):
                if idx:
                    parts.append('","')
                parts.append(blood_literal(json.dumps(key) + ":"))
                self.go_raw_json_node(val_node, parts)
            parts.append('"}"')
            return
        vc, vt = self.expr(node)
        if vt not in ("i64", "f64", "bool", "str"):
            raise UnsupportedDraft("unsupported json_raw value type")
        if vt == "i64" and vc.lstrip("-").isdigit():
            vc = vc + "i64"
        if vt == "f64" and vc.lstrip("-").replace(".", "", 1).isdigit():
            if "." not in vc:
                vc = vc + ".0"
            vc = vc + "f64"
        parts.append(f"std.json.encode({vc})")
    def json_sorted_encode(self, vc):
        p = self.fresh("go_je")
        keys, values = p + "_keys", p + "_values"
        m, n, i, k, vv, ks, b, obj, entry = (p + "_m", p + "_n", p + "_i", p + "_k",
                                              p + "_vv", p + "_ks", p + "_b", p + "_o", p + "_e")
        return (
            f"({{\n"
            f"    let {p}_v: std.json.Value = {vc}\n"
            f"    let {obj}: std.json.Value = match {p}_v {{\n"
            f"        std.json.Value.Object {{ keys, values }} => {{\n"
            f"            let {m}: Map<str, std.json.Value> = Map.new<str, std.json.Value>()\n"
            f"            let {n}: u64 = keys.len()\n"
            f"            let {i}: u64 = 0u64\n"
            f"            while {i} < {n} {{\n"
            f"                {m}.insert(keys.get({i}).clone(), values.get({i}).clone())\n"
            f"                {i} = {i} + 1u64\n"
            f"            }}\n"
            f"            let {ks}: Vec<str> = Vec.new<str>()\n"
            f"            for {k} in {m}.keys() {{ {ks}.push({k}.clone()) }}\n"
            f"            {ks}.sort()\n"
            f"            let {b} = std.json.object()\n"
            f"            for {k} in {ks} {{\n"
            f"                let {vv}: std.json.Value = {m}.get({k}.clone()) ?? std.json.Value.Null\n"
            f"                {b}.push({k}.clone(), {vv})\n"
            f"            }}\n"
            f"            {b}.finish()\n"
            f"        }},\n"
            f"        _ => {p}_v,\n"
            f"    }}\n"
            f"    std.json.Value.encode({obj})\n"
            f"}})"
        )
    def json_set_expr(self, base_code, key_code, value_code, value_type):
        p = self.fresh("go_js")
        bv, nv, k, i, n, obj, b, keys, values = (p + "_v", p + "_nv", p + "_k", p + "_i",
                                                  p + "_n", p + "_o", p + "_b", p + "_keys", p + "_values")
        if value_type == "json":
            convert = f"let {nv}: std.json.Value = {value_code}"
        elif value_type in ("str", "bool"):
            convert = (f"let {nv}: std.json.Value = try {{ std.json.Value.parse(std.json.encode({value_code}))? }} "
                       f"catch {{ std.json.Bad {{ .. }} => std.json.Value.Null }}")
        elif value_type == "i64":
            convert = f"let {nv}: std.json.Value = std.json.Value.from_i64({value_code})"
        elif value_type == "f64":
            convert = f"let {nv}: std.json.Value = std.json.Value.from_f64({value_code})"
        else:
            raise UnsupportedDraft("unsupported JSON map value type")
        return (
            f"({{\n"
            f"    let {bv}: std.json.Value = {base_code}\n"
            f"    {convert}\n"
            f"    match {bv} {{\n"
            f"        std.json.Value.Object {{ keys, values }} => {{\n"
            f"            let {b} = std.json.object()\n"
            f"            let {i}: u64 = 0u64\n"
            f"            let {n}: u64 = keys.len()\n"
            f"            while {i} < {n} {{\n"
            f"                let {k}: str = keys.get({i}).clone()\n"
            f"                if {k} != {key_code} {{\n"
            f"                    {b}.push({k}, values.get({i}).clone())\n"
            f"                }}\n"
            f"                {i} = {i} + 1u64\n"
            f"            }}\n"
            f"            {b}.push({key_code}.clone(), {nv})\n"
            f"            {b}.finish()\n"
            f"        }},\n"
            f"        _ => {bv},\n"
            f"    }}\n"
            f"}})"
        )
    def json_delete_expr(self, base_code, key_code):
        p = self.fresh("go_jd")
        bv, k, i, n, obj, b = (p + "_v", p + "_k", p + "_i", p + "_n", p + "_o", p + "_b")
        return (
            f"({{\n"
            f"    let {bv}: std.json.Value = {base_code}\n"
            f"    match {bv} {{\n"
            f"        std.json.Value.Object {{ keys, values }} => {{\n"
            f"            let {b} = std.json.object()\n"
            f"            let {i}: u64 = 0u64\n"
            f"            let {n}: u64 = keys.len()\n"
            f"            while {i} < {n} {{\n"
            f"                let {k}: str = keys.get({i}).clone()\n"
            f"                if {k} != {key_code} {{\n"
            f"                    {b}.push({k}, values.get({i}).clone())\n"
            f"                }}\n"
            f"                {i} = {i} + 1u64\n"
            f"            }}\n"
            f"            {b}.finish()\n"
            f"        }},\n"
            f"        _ => {bv},\n"
            f"    }}\n"
            f"}})"
        )
