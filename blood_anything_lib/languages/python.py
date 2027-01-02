"""Generated module: languages.python (split from blood_anything.py)."""
import ast
import json
import copy
import types
from blood_anything_lib.languages.py_common import (UnsupportedDraft, blood_interp, signed_int_literal, http_parse_time_expr, time_ns_from_civil_expr, time_civil_from_ns_expr)
from blood_anything_lib.languages.go_regex_handlers import (find_pattern, match_pattern, replace_pattern)
from blood_anything_lib.languages.go_regex import (_rx_byte_cond, _rx_parse_class, _rx_tokens, _rx_simple_class_match)
from blood_anything_lib.languages.go_types import (go_blood_type, go_return_blood_type)
from blood_anything_lib.recorders.common import (blood_default_literal, blood_literal, blood_type, normalize_structured, option_inner, safe_str, tuple_parts, type_name)
from blood_anything_lib.languages.py_expr import PyExprMixin
from blood_anything_lib.languages.py_json import PyJsonMixin
from blood_anything_lib.languages.py_assign import PyAssignMixin
from blood_anything_lib.languages.py_control import PyControlMixin
from blood_anything_lib.languages.py_call_go_system import PyCallGoSystemMixin
from blood_anything_lib.languages.py_call_go_text import PyCallGoTextMixin
from blood_anything_lib.languages.py_call_go_collections import PyCallGoCollectionsMixin
from blood_anything_lib.languages.py_call_builtins import PyCallBuiltinsMixin


class PyTranslator(PyExprMixin, PyJsonMixin, PyAssignMixin, PyControlMixin, PyCallGoSystemMixin, PyCallGoTextMixin, PyCallGoCollectionsMixin, PyCallBuiltinsMixin):
    OPS = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Mod: "%"}
    CMP = {ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">="}
    def __init__(self, param_types, return_type, drop_first=0, fails=False, defaults=None, functions=None, constants=None, question_calls=False):
        self.types = dict(param_types)
        self.params = {name for name in param_types if name != "__fn_name__"}
        self.ret = return_type
        self.declared = set()
        self.drop_first = drop_first
        self.fails = fails
        self.needs = set()
        self.defaults = dict(defaults or {})
        self.functions = dict(functions or {})
        self.question_calls = question_calls
        self.constants = dict(constants or {})
        self.float_maps = {}
        self._tmp_counter = 0
    def fresh(self, base):
        self._tmp_counter += 1
        return f"{base}{self._tmp_counter}"
    def as_f64(self, node, code):
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            return f"{node.value}.0"
        if (
            isinstance(node, ast.UnaryOp)
            and isinstance(node.op, ast.USub)
            and isinstance(node.operand, ast.Constant)
            and isinstance(node.operand.value, int)
            and not isinstance(node.operand.value, bool)
        ):
            return f"-{node.operand.value}.0"
        if code.lstrip("-").isdigit():
            return f"{code}.0"
        return f"({code}.to_f64())"
    def strings_map_value(self, node):
        if isinstance(node, ast.Name) and node.id == "go_map_r":
            return "go_map_r"
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            value = node.value
            if value < 0:
                return f"(-{abs(value)}i64)"
            if 0 <= value <= 0x10FFFF and not (0xD800 <= value <= 0xDFFF):
                return f"({value}i64)"
        if (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub)
                and isinstance(node.operand, ast.Constant) and isinstance(node.operand.value, int)
                and not isinstance(node.operand.value, bool)):
            return f"(-{abs(node.operand.value)}i64)"
        raise UnsupportedDraft("unsupported strings.Map result")
    def coerce_return_constant(self, node, code, btype, target=None):
        target_type = target or self.ret
        if isinstance(node, ast.Constant) and node.value is None and isinstance(target_type, str):
            if target_type.startswith("option<"):
                return ".None", target_type
            if target_type.startswith("list<") and target_type.endswith(">"):
                return f"Vec.new<{blood_type(target_type[5:-1])}>()", target_type
            if target_type.startswith("map<") and target_type.endswith(">"):
                kt, vt = target_type[4:-1].split(",", 1)
                return f"Map.new<{blood_type(kt.strip())}, {blood_type(vt.strip())}>()", target_type
        if btype == "i64" and (target or self.ret) == "f64":
            value = None
            if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
                value = node.value
            elif (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub)
                    and isinstance(node.operand, ast.Constant) and isinstance(node.operand.value, int)
                    and not isinstance(node.operand.value, bool)):
                value = -node.operand.value
            if value is not None:
                return blood_literal(float(value)), "f64"
        return code, btype
    def return_value(self, node, code, btype):
        if isinstance(node, ast.Name) and node.id in self.params and (btype == "str" or btype.startswith(("list<", "map<"))):
            return f"{code}.clone()"
        return code
    def slice_bound(self, node):
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            if node.value < 0:
                raise UnsupportedDraft("negative slice bound")
            return f"{node.value}u64"
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant) and isinstance(node.operand.value, int) and not isinstance(node.operand.value, bool):
            raise UnsupportedDraft("negative slice bound")
        code, btype = self.expr(node)
        if btype != "i64":
            raise UnsupportedDraft("slice bound must be i64")
        return f"{code}.to_u64()"
    def constant_code(self, raw):
        def build(value):
            if isinstance(value, bytes):
                try:
                    text = value.decode("utf-8")
                except UnicodeDecodeError:
                    raise UnsupportedDraft("binary constant")
                return f"std.bytes.of_str({blood_literal(text)})", "bytes"
            if isinstance(value, bool):
                return ("true" if value else "false"), "bool"
            if isinstance(value, int):
                if (1 << 63) <= value < (1 << 64):
                    value -= 1 << 64
                return str(value), "i64"
            if isinstance(value, float):
                return repr(value), "f64"
            if isinstance(value, str):
                return blood_literal(value), "str"
            norm = normalize_structured(value)
            btype = type_name(norm)
            if isinstance(norm, list) and isinstance(btype, str) and btype.startswith("list<") and btype.endswith(">"):
                inner = btype[5:-1]
                var = self.fresh("go_c")
                lines = [f"let {var} = Vec.new<{blood_type(inner)}>()"]
                for item in norm:
                    item_code, item_type = build(item)
                    if item_type != inner:
                        raise UnsupportedDraft("unsupported constant list type")
                    if inner == "str":
                        item_code += ".clone()"
                    lines.append(f"{var}.push({item_code})")
                return "({\n" + "\n".join(lines) + f"\n{var}\n}})", btype
            if isinstance(norm, dict) and isinstance(btype, str) and btype.startswith("map<str, ") and btype.endswith(">"):
                inner = btype[9:-1]
                var = self.fresh("go_c")
                lines = [f"let {var} = Map.new<str, {blood_type(inner)}>()"]
                for key, item in norm.items():
                    if not isinstance(key, str):
                        raise UnsupportedDraft("unsupported constant map key")
                    item_code, item_type = build(item)
                    if item_type != inner:
                        raise UnsupportedDraft("unsupported constant map value")
                    if inner == "str":
                        item_code += ".clone()"
                    lines.append(f"{var}.insert({blood_literal(key)}, {item_code})")
                return "({\n" + "\n".join(lines) + f"\n{var}\n}})", btype
            raise UnsupportedDraft("unsupported constant type")
        return build(raw)
    def struct_table(self, node):
        name = None
        if isinstance(node, ast.Name):
            name = node.id
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            q = f"{node.value.id}.{node.attr}"
            if q in self.constants:
                name = q
        if name is None or name not in self.constants:
            return None
        val = self.constants[name]
        if isinstance(val, dict) and val and all(isinstance(row, dict) for row in val.values()):
            if all(str(field).isidentifier() for row in val.values() for field in row):
                return name, val
        return None
    def row_field_code(self, table_name, field, key_code):
        table = self.constants.get(table_name)
        if not isinstance(table, dict):
            raise UnsupportedDraft("unknown struct table")
        fmap = {}
        for k, row in table.items():
            if isinstance(row, dict) and field in row and isinstance(row[field], (str, bool, int, float)):
                fmap[k] = row[field]
        if not fmap:
            nested = {k: row[field] for k, row in table.items()
                      if isinstance(row, dict) and isinstance(row.get(field), dict)}
            if nested:
                btype = type_name(nested)
                if btype != "map<str, map<str, str>>":
                    raise UnsupportedDraft(f"unsupported struct table field {field}")
                mcode, _ = self.constant_code(nested)
                tmp = self.fresh("go_rf")
                get = f"({tmp}.get(({key_code}).clone()) ?? Map.new<str, str>())"
                return f"({{ let {tmp} = {mcode}\n    ({get}).clone()\n}})", "map<str, str>"
            return ("false", "bool") if field not in ("",) else ('""', "str")
        btype = type_name(fmap)
        if btype == "map<str, bool>":
            zero, rtype = "false", "bool"
        elif btype == "map<str, str>":
            zero, rtype = '""', "str"
        elif btype == "map<str, i64>":
            zero, rtype = "0i64", "i64"
        elif btype == "map<str, f64>":
            zero, rtype = "0.0", "f64"
        else:
            raise UnsupportedDraft(f"unsupported struct table field {field}")
        mcode, _ = self.constant_code(fmap)
        tmp = self.fresh("go_rf")
        get = f"({tmp}.get(({key_code}).clone()) ?? {zero})"
        if rtype == "str":
            get += ".clone()"
        return f"({{ let {tmp} = {mcode}\n    {get}\n}})", rtype

    def struct_field(self, stype, attr, code):
        fields = [part for part in stype[7:-1].split(",") if part]
        for idx, entry in enumerate(fields):
            fname, kind = entry.split(":", 1)
            if fname == attr:
                return f"({code}).{idx}", kind
        raise UnsupportedDraft("unknown Go struct field")
    def call(self, node):
        if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and not node.keywords:
            pat = self.constants.get(node.func.value.id)
            if isinstance(pat, str) and node.func.attr == "MatchString" and len(node.args) == 1:
                return self.regex_match_code(pat, node.args[0])
            if isinstance(pat, str) and node.func.attr == "ReplaceAllString" and len(node.args) == 2:
                return self.regex_replace_code(pat, node.args[0], node.args[1])
            if isinstance(pat, str) and node.func.attr == "ReplaceAllStringFunc" and len(node.args) == 2:
                sc, st = self.expr(node.args[0])
                if st != "str":
                    raise UnsupportedDraft("regex ReplaceAllStringFunc needs str")
                return self.regex_replace_func_code(blood_literal(pat), sc, node.args[1], self.fresh("go_rf"))
            if isinstance(pat, str) and len(node.args) == 1:
                found = find_pattern(node.func.attr, pat, self, node)
                if found is not None:
                    return found
            if isinstance(pat, str) and node.func.attr in ("FindString", "FindStringIndex", "FindStringSubmatch", "FindAllStringSubmatch", "FindAllStringIndex") and node.args:
                ac, at = self.expr(node.args[0])
                if at != "str":
                    raise UnsupportedDraft("regex find needs str")
                pfx = self.fresh("go_rf")
                m_, s_ = pfx + "_m", pfx + "_s"
                comp = f"try {{ regex.compile_pcre({blood_literal(pat)})? }} catch {{ regex.Refused {{ .. }} => fail PortError.Failed {{ kind: \"regexp: Compile failed\" }} }}"
                line0 = [f"({{ let {s_}: str = ({ac}).clone()", f"    let {m_}: regex.PcreMatcher = {comp}"]
                meth = node.func.attr
                if meth == "FindString":
                    body = [
                        f"    match {m_}.find({s_}.clone()) {{",
                        f"        .Some(sp) => {s_}[sp.lo..sp.hi].clone(),",
                        f"        .None => \"\"",
                        f"    }}",
                    ]
                    return ("\n".join(line0 + body + ["})"]), "str")
                if meth == "FindStringIndex":
                    body = [
                        f"    match {m_}.find({s_}.clone()) {{",
                        f"        .Some(sp) => {{ let rx_out = Vec.new<i64>(); rx_out.push(sp.lo.to_i64()); rx_out.push(sp.hi.to_i64()); rx_out }},",
                        f"        .None => Vec.new<i64>()",
                        f"    }}",
                    ]
                    return ("\n".join(line0 + body + ["})"]), "list<i64>")
                if meth == "FindStringSubmatch":
                    body = [
                        f"    match {m_}.captures_at({s_}.clone(), 0u64) {{",
                        f"        .Some(rx_groups) => {{ let rx_out = Vec.new<str>(); let rx_i: u64 = 0u64; while rx_i < rx_groups.len() {{ match rx_groups[rx_i] {{ .Some(sp) => rx_out.push({s_}[sp.lo..sp.hi].clone()), .None => rx_out.push(\"\") }}; rx_i = rx_i + 1u64 }}; rx_out }},",
                        f"        .None => Vec.new<str>()",
                        f"    }}",
                    ]
                    return ("\n".join(line0 + body + ["})"]), "list<str>")
                limit = "-1"
                if len(node.args) >= 2:
                    lc, lt = self.expr(node.args[1])
                    limit = lc
                if meth in ("FindAllStringSubmatch", "FindAllStringIndex"):
                    if meth == "FindAllStringSubmatch":
                        pre = f"let rx_out = Vec.new<Vec<str>>();"
                    else:
                        pre = f"let rx_out = Vec.new<Vec<i64>>();"
                    body = [
                        f"    {pre} let rx_pos: u64 = 0u64 let rx_lim: i64 = {limit} let rx_n: i64 = 0i64 let rx_done: bool = false",
                        f"    while rx_pos <= {s_}.len() && !rx_done {{",
                        f"        if rx_lim >= 0i64 && rx_n >= rx_lim {{ rx_done = true }} else {{",
                        f"        match {m_}.captures_at({s_}.clone(), rx_pos) {{",
                        f"            .Some(rx_groups) => {{",
                        f"                match rx_groups[0u64] {{",
                        f"                    .Some(sp) => {{",
                    ]
                    if meth == "FindAllStringSubmatch":
                        body += [
                            f"                        let rx_row = Vec.new<str>(); let rx_i: u64 = 0u64; while rx_i < rx_groups.len() {{ match rx_groups[rx_i] {{ .Some(gsp) => rx_row.push({s_}[gsp.lo..gsp.hi].clone()), .None => rx_row.push(\"\") }}; rx_i = rx_i + 1u64 }}; rx_out.push(rx_row)",
                        ]
                    else:
                        body += [
                            f"                        let rx_row = Vec.new<i64>(); rx_row.push(sp.lo.to_i64()); rx_row.push(sp.hi.to_i64()); rx_out.push(rx_row)",
                        ]
                    body += [
                        f"                        rx_n = rx_n + 1i64",
                        f"                        if sp.hi == sp.lo {{ if sp.hi < {s_}.len() {{ rx_pos = sp.hi + 1u64 }} else {{ rx_done = true }} }} else {{ rx_pos = sp.hi }}",
                        f"                    }}",
                        f"                    .None => {{ rx_done = true }}",
                        f"                }}",
                        f"            }}",
                        f"            .None => {{ rx_done = true }}",
                        f"        }}",
                        f"        }}",
                        f"    }}",
                        f"    rx_out",
                    ]
                    vt = "list<list<str>>" if meth == "FindAllStringSubmatch" else "list<list<i64>>"
                    return ("\n".join(line0 + body + ["})"]), vt)
            if isinstance(pat, str) and node.func.attr in ("FindStringIndex", "FindStringSubmatch") and len(node.args) == 1 and not any(ch in pat for ch in ".\\\\*+?()[]{}|^$"):
                ac, at = self.expr(node.args[0])
                if at != "str":
                    raise UnsupportedDraft("regex find needs str")
                pfx = self.fresh("go_rf")
                s_, f_ = pfx+"_s", pfx+"_f"
                if node.func.attr == "FindStringIndex":
                    return (
                        f"({{ let {s_}: str = ({ac}).clone()\n"
                        f"    if std.text.contains({s_}, {blood_literal(pat)}) {{\n"
                        f"        let {f_}: u64 = std.text.find({s_}, {blood_literal(pat)}) ?? 0u64\n"
                        f"        [{f_}.to_i64(), ({f_}.to_i64() + {len(pat)}i64)]\n"
                        f"    }} else {{ Vec.new<i64>() }}\n"
                        f"}})",
                        "list<i64>",
                    )
                return (
                    f"({{ let {s_}: str = ({ac}).clone()\n"
                    f"    if std.text.contains({s_}, {blood_literal(pat)}) {{ [{blood_literal(pat)}.clone()] }} else {{ Vec.new<str>() }}\n"
                    f"}})",
                    "list<str>",
                )
            qualified = f"{node.func.value.id}.{node.func.attr}"
            if qualified in self.functions:
                fn_name, ret_type = self.functions[qualified]
                parts = []
                for arg in node.args:
                    code, btype = self.expr(arg)
                    if btype in ("str", "list<str>", "map<str, str>") or (isinstance(btype, str) and btype.startswith(("list<", "map<", "option<"))):
                        parts.append(f"{code}.clone()")
                    else:
                        parts.append(code)
                q = "?" if self.question_calls else ""
                return f"{fn_name}({', '.join(parts)}){q}", ret_type
        if (
            isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and not node.keywords
            and self.types.get(node.func.value.id) == "fnv32"
        ):
            hname = node.func.value.id
            method = node.func.attr
            if method == "Write" and len(node.args) == 1:
                ac, at = self.expr(node.args[0])
                if at != "bytes":
                    raise UnsupportedDraft("fnv.Write needs bytes")
                data = self.fresh("go_fnv_d")
                idx = self.fresh("go_fnv_i")
                return (
                    f"({{ let {data}: Vec<u8> = ({ac}).clone()\n"
                    f"    let {idx}: u64 = 0u64\n"
                    f"    while {idx} < {data}.len() {{\n"
                    f"        {hname} = (({hname} ^ {data}[{idx}].to_i64()) * 16777619i64) & 4294967295i64\n"
                    f"        {idx} = {idx} + 1u64\n"
                    f"    }}\n"
                    f"    ({data}.len().to_i64(), true) }})",
                    "tuple<i64, bool>",
                )
            if method == "Sum32" and not node.args:
                return f"({hname} & 4294967295i64)", "i64"
            raise UnsupportedDraft(f"unsupported fnv32 method {method}")
        if (
            isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "math"
            and "math" not in self.types
            and len(node.args) in (1, 2)
            and not node.keywords
        ):
            method = node.func.attr
            if method == "pow" and len(node.args) == 2:
                return self.expr(ast.BinOp(left=node.args[0], op=ast.Pow(), right=node.args[1]))
            if method == "hypot" and len(node.args) == 2:
                a, b = node.args
                sq = lambda v: ast.BinOp(left=v, op=ast.Mult(), right=v)
                return self.expr(ast.Call(func=ast.Name(id="sqrt", ctx=ast.Load()), args=[ast.BinOp(left=sq(a), op=ast.Add(), right=sq(b))], keywords=[]))
            if method == "atan2" and len(node.args) == 2:
                return self.expr(ast.Call(func=ast.Name(id="atan2", ctx=ast.Load()), args=node.args, keywords=[]))
            if len(node.args) != 1:
                raise UnsupportedDraft(f"unsupported math.{method}")
            code, btype = self.expr(node.args[0])
            if method in ("floor", "ceil") and btype in ("i64", "f64"):
                if btype == "i64":
                    return code, "i64"
                return f"({code}.{method}().to_i64())", "i64"
            if method == "sqrt" and btype in ("i64", "f64"):
                value = code if btype == "f64" else f"({code}.to_f64())"
                return f"({value}.sqrt())", "f64"
            if method in ("sin", "cos", "tan") and btype in ("i64", "f64"):
                value = code if btype == "f64" else f"({code}.to_f64())"
                return f"({value}.{method}())", "f64"
            if method in ("exp", "log", "log2") and btype in ("i64", "f64"):
                value = code if btype == "f64" else f"({code}.to_f64())"
                mapped = "ln" if method == "log" else method
                return f"({value}.{mapped}())", "f64"
            if method == "trunc" and btype in ("i64", "f64"):
                return (code if btype == "i64" else f"({code}.to_i64())"), "i64"
            if method == "fabs" and btype in ("i64", "f64"):
                value = code if btype == "f64" else f"({code}.to_f64())"
                return f"(if {value} < 0.0 {{ (-{value}) }} else {{ {value} }})", "f64"
            raise UnsupportedDraft(f"unsupported math.{method}")
        if isinstance(node.func, ast.Name):
            name = node.func.id
            result = self._call_go_system(node, name)
            if result is not None:
                return result
            result = self._call_go_text(node, name)
            if result is not None:
                return result
            result = self._call_go_collections(node, name)
            if result is not None:
                return result
            args = [self.expr(arg) for arg in node.args]
            result = self._call_builtins(node, name, args)
            if result is not None:
                return result
            raise UnsupportedDraft(f"unsupported call {name}")
        if isinstance(node.func, ast.Attribute):
            recv_code, recv_type = self.expr(node.func.value)
            if isinstance(recv_type, str) and recv_type.startswith("map<str, ") and recv_type.endswith(">"):
                method = node.func.attr
                inner = recv_type[9:-1]
                if method == "copy" and not node.args and not node.keywords:
                    return f"{recv_code}.clone()", recv_type
                if method == "keys" and not node.args:
                    return f"{recv_code}.keys()", "list<str>"
                if method == "values" and not node.args and inner in ("i64", "f64", "bool"):
                    return f"{recv_code}.values()", f"list<{inner}>"
                if method == "get" and len(node.args) == 2:
                    key_code, key_type = self.expr(node.args[0])
                    if key_type != "str":
                        raise UnsupportedDraft("map key must be str")
                    default_code, default_type = self.expr(node.args[1])
                    if default_type != inner:
                        raise UnsupportedDraft("map default type mismatch")
                    if inner == "str" and not isinstance(node.args[1], ast.Constant):
                        default_code = f"{default_code}.clone()"
                    return f"({recv_code}.get({key_code}) ?? {default_code})", inner
                if method == "pop" and len(node.args) == 2 and not node.keywords:
                    if not (isinstance(node.func.value, ast.Name) and node.func.value.id in self.declared):
                        raise UnsupportedDraft("map pop requires a local map")
                    key_code, key_type = self.expr(node.args[0])
                    if key_type != "str":
                        raise UnsupportedDraft("map key must be str")
                    default_code, default_type = self.expr(node.args[1])
                    if default_type != inner:
                        raise UnsupportedDraft("map default type mismatch")
                    if inner == "str" and not isinstance(node.args[1], ast.Constant):
                        default_code = f"{default_code}.clone()"
                    return f"{recv_code}.take_or({key_code}, {default_code})", inner
                raise UnsupportedDraft(f"unsupported map method {method}")
            if isinstance(recv_type, str) and recv_type.startswith("list<") and recv_type.endswith(">"):
                method = node.func.attr
                if method == "copy" and not node.args and not node.keywords:
                    return f"{recv_code}.clone()", recv_type
                if method == "contains" and len(node.args) == 1:
                    arg_code, arg_type = self.expr(node.args[0])
                    inner = recv_type[5:-1]
                    if arg_type != inner:
                        raise UnsupportedDraft("list membership type mismatch")
                    if inner == "str":
                        arg_code = f"{arg_code}.clone()"
                    return f"({recv_code}.contains({arg_code}))", "bool"
                raise UnsupportedDraft(f"unsupported list method {method}")
            if recv_type == "str":
                method = node.func.attr
                args = [self.expr(arg) for arg in node.args]
                if method == "clone" and not args:
                    return f"({recv_code}.clone())", "str"
                simple = {"strip": "trim", "lstrip": "trim_start", "rstrip": "trim_end", "upper": "upper", "lower": "lower"}
                if method in simple and not args:
                    return f"({recv_code}.{simple[method]}())", "str"
                if method == "strip" and len(args) == 1 and args[0][1] == "str":
                    return f"std.text.trim_matches({recv_code}, {args[0][0]})", "str"
                if method in ("startswith", "endswith") and len(args) == 1 and args[0][1] == "str":
                    fn = "starts_with" if method == "startswith" else "ends_with"
                    return f"({recv_code}.{fn}({args[0][0]}))", "bool"
                if method == "contains" and len(args) == 1 and args[0][1] == "str" and not node.keywords:
                    return f"std.text.contains({recv_code}, {args[0][0]})", "bool"
                if method == "replace" and len(args) == 2 and all(a[1] == "str" for a in args):
                    return f"({recv_code}.replace({args[0][0]}, {args[1][0]}))", "str"
                if method in ("removeprefix", "removesuffix") and len(args) == 1 and args[0][1] == "str" and not node.keywords:
                    check = "starts_with" if method == "removeprefix" else "ends_with"
                    strip = "strip_prefix" if method == "removeprefix" else "strip_suffix"
                    return f"(if std.text.{check}({recv_code}, {args[0][0]}) {{ std.text.{strip}({recv_code}, {args[0][0]}) ?? {recv_code}.clone() }} else {{ {recv_code}.clone() }})", "str"
                if method == "find" and len(args) == 1 and args[0][1] == "str" and not node.keywords:
                    return f"(if std.text.contains({recv_code}, {args[0][0]}) {{ std.text.char_count({recv_code}[0u64..(std.text.find({recv_code}, {args[0][0]}) ?? 0u64)]).to_i64() }} else {{ -1i64 }})", "i64"
                if method == "index" and len(args) == 1 and args[0][1] == "str" and not node.keywords:
                    return f"std.text.char_count({recv_code}[0u64..(std.text.find({recv_code}, {args[0][0]}) ?? 0u64)]).to_i64()", "i64"
                if method == "splitlines" and not args and not node.keywords:
                    return f"std.text.lines({recv_code})", "list<str>"
                if method == "join" and len(args) == 1 and args[0][1] == "list<str>" and not node.keywords:
                    return f"std.text.join({args[0][0]}, {recv_code})", "str"
                if method == "split" and not args and not node.keywords:
                    return f"std.text.split_whitespace(({recv_code}).clone())", "list<str>"
                if method == "rsplit" and not args and not node.keywords:
                    return f"std.text.split_whitespace(({recv_code}).clone())", "list<str>"
                if method == "rsplit" and len(args) == 1 and args[0][1] == "str" and not node.keywords:
                    return f"std.text.split(({recv_code}).clone(), {args[0][0]})", "list<str>"
                if method == "split" and len(args) == 1 and args[0][1] == "str":
                    return f"std.text.split(({recv_code}).clone(), {args[0][0]})", "list<str>"
                if method == "split" and len(args) == 2 and args[0][1] == "str" and args[1][1] == "i64" and not node.keywords:
                    limit = None
                    arg_node = node.args[1]
                    if isinstance(arg_node, ast.Constant) and isinstance(arg_node.value, int) and not isinstance(arg_node.value, bool):
                        limit = arg_node.value
                    elif isinstance(arg_node, ast.UnaryOp) and isinstance(arg_node.op, ast.USub) and isinstance(arg_node.operand, ast.Constant) and isinstance(arg_node.operand.value, int) and not isinstance(arg_node.operand.value, bool):
                        limit = -arg_node.operand.value
                    if limit is not None:
                        if limit < 0:
                            return f"std.text.split(({recv_code}).clone(), {args[0][0]})", "list<str>"
                        return f"std.text.splitn(({recv_code}).clone(), {args[0][0]}, {limit + 1}u64)", "list<str>"
                    limit_code = args[1][0]
                    return f"(if {limit_code} < 0 {{ std.text.split(({recv_code}).clone(), {args[0][0]}) }} else {{ std.text.splitn(({recv_code}).clone(), {args[0][0]}, ({limit_code} + 1).to_u64()) }})", "list<str>"
                if method == "count" and len(args) == 1 and args[0][1] == "str":
                    needle = args[0][0]
                    return f"(if {needle}.len() == 0 {{ (std.text.char_count({recv_code}).to_i64() + 1) }} else {{ {recv_code}.count({needle}).to_i64() }})", "i64"
                if method == "String" and not args and not node.keywords:
                    return f"({recv_code}).clone()", "str"
                raise UnsupportedDraft(f"unsupported string method {method}")
            if recv_type == "i64":
                method = node.func.attr
                if not node.args and not node.keywords:
                    divisions = {"Seconds": ("to_f64", "1000000000.0"), "Minutes": ("to_f64", "60000000000.0"),
                                 "Hours": ("to_f64", "3600000000000.0")}
                    if method in divisions:
                        conv, factor = divisions[method]
                        return f"(({recv_code}).{conv}() / {factor})", "f64"
                    int_divs = {"Milliseconds": 1000000, "Microseconds": 1000}
                    if method in int_divs:
                        return f"(({recv_code}) / {int_divs[method]}i64)", "i64"
                    if method == "Nanoseconds":
                        return f"(({recv_code}))", "i64"
            raise UnsupportedDraft("unsupported method call")
        raise UnsupportedDraft("unsupported call")


def find_py_function(project, info):
    path = project / info["file"]
    tree = ast.parse(path.read_bytes())
    if info.get("class"):
        for node in tree.body:
            if not (isinstance(node, ast.ClassDef) and node.name == info["class"]):
                continue
            for method in node.body:
                if isinstance(method, ast.FunctionDef) and method.name == info.get("method"):
                    return method
        return None
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == info["func"] and not isinstance(node, ast.AsyncFunctionDef):
            return node
    return None

