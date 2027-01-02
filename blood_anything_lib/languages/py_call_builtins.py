"""Cross-language builtin and function-call handlers."""
import ast
import json
import copy
import types
from blood_anything_lib.languages.py_common import (UnsupportedDraft, blood_interp, signed_int_literal, http_parse_time_expr, time_ns_from_civil_expr, time_civil_from_ns_expr)
from blood_anything_lib.languages.go_regex_handlers import (find_pattern, match_pattern, replace_pattern)
from blood_anything_lib.languages.go_regex import (_rx_byte_cond, _rx_parse_class, _rx_tokens, _rx_simple_class_match)
from blood_anything_lib.languages.go_types import (go_blood_type, go_return_blood_type)
from blood_anything_lib.recorders.common import (blood_default_literal, blood_literal, blood_type, normalize_structured, option_inner, safe_str, tuple_parts, type_name)


class PyCallBuiltinsMixin:
    def _call_builtins(self, node, name, args):
        if name == "__go_len" and len(args) == 1 and args[0][1] == "json":
            return f"(std.json.Value.len({args[0][0]}).to_i64())", "i64"
        if name in ("__lua_len", "__rust_len", "__cpp_len", "__go_len") and len(args) == 1:
            return f"({args[0][0]}.len().to_i64())", "i64"
        if name == "__rust_is_empty" and len(args) == 1:
            return f"({args[0][0]}.len() == 0u64)", "bool"
        if name == "__rust_words" and len(args) == 1 and args[0][1] == "str":
            return f"std.text.split_whitespace({args[0][0]})", "list<str>"
        if name == "len" and len(args) == 1:
            parts = tuple_parts(args[0][1])
            if parts is not None:
                return str(len(parts)), "i64"
            if args[0][1] == "str":
                return f"(std.text.char_count({args[0][0]}).to_i64())", "i64"
            if args[0][1] == "json":
                return f"(std.json.Value.len({args[0][0]}).to_i64())", "i64"
            if str(args[0][1]).startswith(("list<", "map<")) or args[0][1] == "bytes":
                return f"({args[0][0]}.len().to_i64())", "i64"
        if name == "bool" and len(args) == 1 and args[0][1] in ("i64", "f64", "str"):
            code, btype = args[0]
            if btype == "str":
                return f"({code}.len() != 0u64)", "bool"
            zero = "0" if btype == "i64" else "0.0"
            return f"({code} != {zero})", "bool"
        if name == "abs" and len(args) == 1 and args[0][1] in ("i64", "f64"):
            code, btype = args[0]
            zero = "0" if btype == "i64" else "0.0"
            return f"(if {code} < {zero} {{ (-{code}) }} else {{ {code} }})", btype
        if name in ("floor", "ceil") and len(args) == 1:
            if args[0][1] == "i64":
                return args[0][0], "i64"
            if args[0][1] == "f64":
                return f"({args[0][0]}.{name}().to_i64())", "i64"
        if name == "sqrt" and len(args) == 1 and args[0][1] in ("i64", "f64"):
            code = args[0][0] if args[0][1] == "f64" else f"{args[0][0]}.to_f64()"
            return f"({code}.sqrt())", "f64"
        if name in ("sin", "cos", "tan", "exp", "ln", "log2") and len(args) == 1 and args[0][1] in ("i64", "f64"):
            code = args[0][0] if args[0][1] == "f64" else f"{args[0][0]}.to_f64()"
            return f"({code}.{name}())", "f64"
        if name == "round" and len(args) == 1 and args[0][1] in ("i64", "f64"):
            code = args[0][0] if args[0][1] == "f64" else f"{args[0][0]}.to_f64()"
            return f"({code}.round())", "f64"
        if name == "is_nan" and len(args) == 1 and args[0][1] == "f64":
            return f"({{ let go_nan: f64 = {args[0][0]}; go_nan != go_nan }})", "bool"
        if name == "is_inf" and len(args) == 2 and args[0][1] == "f64" and args[1][1] == "i64":
            return (
                f"({{ let go_inf_x: f64 = {args[0][0]}; let go_inf_s: i64 = {args[1][0]}; "
                "let go_inf_pos: bool = go_inf_x > 1.7976931348623157e308; "
                "let go_inf_neg: bool = go_inf_x < -1.7976931348623157e308; "
                "(if go_inf_s > 0 { go_inf_pos } else if go_inf_s < 0 { go_inf_neg } else { go_inf_pos || go_inf_neg }) })",
                "bool",
            )
        if name == "atan2" and len(args) == 2 and all(arg[1] in ("i64", "f64") for arg in args):
            code0 = args[0][0] if args[0][1] == "f64" else f"{args[0][0]}.to_f64()"
            code1 = args[1][0] if args[1][1] == "f64" else f"{args[1][0]}.to_f64()"
            return f"({code0}.atan2({code1}))", "f64"
        if name in ("min", "max") and len(args) >= 2 and all(arg[1] in ("i64", "f64") for arg in args) and any(arg[1] == "f64" for arg in args):
            op = "<" if name == "min" else ">"
            codes = [arg[0] if arg[1] == "f64" else (f"({arg[0]}i64).to_f64()" if isinstance(arg[0], str) and __import__("re").fullmatch(r"-?\d+", arg[0]) else f"({arg[0]}).to_f64()") for arg in args]
            expr = codes[0]
            for code in codes[1:]:
                expr = f"(if {code} {op} {expr} {{ {code} }} else {{ {expr} }})"
            return expr, "f64"
        if name in ("min", "max") and len(args) >= 2 and all(arg[1] == args[0][1] for arg in args) and args[0][1] in ("i64", "f64", "str"):
            op = "<" if name == "min" else ">"
            expr = args[0][0]
            for code, _btype in args[1:]:
                expr = f"(if {code} {op} {expr} {{ {code} }} else {{ {expr} }})"
            return expr, args[0][1]
        if name == "__go_string" and len(args) == 1:
            target_type = args[0][1]
            if target_type == "i64":
                c = args[0][0]
                if c.isdigit() or (c.startswith("-") and c[1:].isdigit()):
                    c = f"{c}i64"
                v = self.fresh("go_sc")
                return (
                    f'({{ let {v}: i64 = {c}; let {v}_b: str = ""; '
                    f'if {v} >= 0i64 && {v} <= 1114111i64 && !({v} >= 55296i64 && {v} <= 57343i64) '
                    f'{{ std.text.push_char(mut {v}_b, std.text.Char({v}.to_u32())) }} '
                    f'else {{ {v}_b = "\ufffd" }}; {v}_b }})', "str"
                )
            if target_type == "bytes":
                return f"(std.text.from_utf8_lossy({args[0][0]}))", "str"
            if target_type == "str":
                return args[0]
            if target_type == "list<i64>":
                lines = [
                    "{",
                    f"    let go_rs_items = ({args[0][0]}).clone()",
                    "    let go_rs_out = std.bytes.Bytes.new()",
                    "    for go_rs_ch in go_rs_items {",
                    '        let go_rs_buf = ""',
                    "        if go_rs_ch >= 0i64 && go_rs_ch <= 1114111i64 && !(go_rs_ch >= 55296i64 && go_rs_ch <= 57343i64) {",
                    "            std.text.push_char(mut go_rs_buf, std.text.Char(go_rs_ch.to_u32()))",
                    "        } else {",
                    '            go_rs_buf = "\ufffd"',
                    "        }",
                    "        go_rs_out.push_str(go_rs_buf)",
                    "    }",
                    '    go_rs_out.to_str() ?? ""',
                    "}",
                ]
                return "(" + "\n".join(lines) + ")", "str"
            raise UnsupportedDraft("unsupported Go string conversion")
        if name == "str" and len(args) == 1 and args[0][1] == "i64":
            return self.expr(ast.Call(func=ast.Name(id="__go_format_int", ctx=ast.Load()), args=[node.args[0], ast.Constant(value=10)], keywords=[]))
        if name == "str" and len(args) == 1 and args[0][1] == "bytes":
            return f"(std.text.from_utf8_lossy({args[0][0]}))", "str"
        if name == "str" and len(args) == 1 and args[0][1] == "str":
            return args[0]
        if name == "str" and len(args) == 1 and args[0][1] == "bool":
            return f'(if {args[0][0]} {{ "true" }} else {{ "false" }})', "str"
        if name == "int" and len(args) == 1 and args[0][1] == "f64":
            tmp = self.fresh("go_it")
            val = args[0][0]
            return (
                f"({{ let {tmp}: f64 = {val}; "
                f"if std.os.host_cpu() == std.os.CpuArch.Aarch64 {{ "
                f"if {tmp} != {tmp} {{ 0i64 }} else {{ {tmp}.to_i64() }} }} else if "
                f"{tmp} >= 9223372036854775808.0 || {tmp} < -9223372036854775808.0 || {tmp} != {tmp} "
                f"{{ -9223372036854775808i64 }} else {{ {tmp}.to_i64() }} }})",
                "i64",
            )
        if name == "int" and len(args) == 1 and args[0][1] == "i64":
            return args[0]
        if name == "float" and len(args) == 1 and args[0][1] == "f64":
            return args[0]
        if name == "bool" and len(args) == 1 and args[0][1] == "bool":
            return args[0]
        if name == "float" and len(args) == 1 and args[0][1] in ("i64", "f64"):
            if args[0][1] == "f64":
                return args[0][0], "f64"
            arg_node = node.args[0]
            if isinstance(arg_node, ast.Constant) and isinstance(arg_node.value, int) and not isinstance(arg_node.value, bool):
                return f"(({arg_node.value}i64).to_f64())", "f64"
            if args[0][0].lstrip("-").isdigit():
                return f"(({args[0][0]}i64).to_f64())", "f64"
            return f"({args[0][0]}.to_f64())", "f64"
        if name == "trunc" and len(args) == 1 and args[0][1] in ("i64", "f64"):
            code = args[0][0] if args[0][1] == "i64" else f"({args[0][0]}.to_i64())"
            return code, "i64"
        if name == "set" and len(args) == 1 and isinstance(args[0][1], str) and args[0][1].startswith("list<"):
            return f"({args[0][0]}.clone())", args[0][1]
        if name == "__go_to_valid_utf8" and len(node.args) == 2 and not node.keywords:
            s_code, s_type = self.expr(node.args[0])
            r_code, r_type = self.expr(node.args[1])
            if s_type != "str" or r_type != "str":
                raise UnsupportedDraft("ToValidUTF8 needs str arguments")
            v = self.fresh("go_tv")
            s_, r_, out_ = v + "_s", v + "_r", v + "_o"
            lines = [
                "({",
                f"    let {s_}: str = ({s_code}).clone()",
                f"    let {r_}: str = ({r_code}).clone()",
                f"    let {out_} = std.bytes.Bytes.new()",
                f"    let {v}_i: i64 = 0i64",
                f"    let {v}_bad: bool = false",
                f"    let {v}_n: i64 = {s_}.len().to_i64()",
                f"    while {v}_i < {v}_n {{",
                f"        let {v}_b: i64 = {s_}.byte({v}_i.to_u64()).to_i64()",
                f"        let {v}_k: i64 = 0i64",
                f"        if {v}_b < 128i64 {{ {v}_k = 1i64 }}",
                f"        else if {v}_b >= 194i64 && {v}_b <= 223i64 {{ if {v}_i + 1i64 < {v}_n {{ let b2: i64 = {s_}.byte(({v}_i + 1i64).to_u64()).to_i64(); if b2 >= 128i64 && b2 <= 191i64 {{ {v}_k = 2i64 }} }} }}",
                f"        else if {v}_b >= 224i64 && {v}_b <= 239i64 {{ if {v}_i + 2i64 < {v}_n {{ let b2: i64 = {s_}.byte(({v}_i + 1i64).to_u64()).to_i64(); let b3: i64 = {s_}.byte(({v}_i + 2i64).to_u64()).to_i64(); let ok2: bool = (b2 >= 128i64 && b2 <= 191i64) && (b3 >= 128i64 && b3 <= 191i64); if {v}_b == 224i64 {{ ok2 = b2 >= 160i64 && b2 <= 191i64 && b3 >= 128i64 && b3 <= 191i64 }}; if {v}_b == 237i64 {{ ok2 = b2 >= 128i64 && b2 <= 159i64 && b3 >= 128i64 && b3 <= 191i64 }}; if ok2 {{ {v}_k = 3i64 }} }} }}",
                f"        else if {v}_b >= 240i64 && {v}_b <= 244i64 {{ if {v}_i + 3i64 < {v}_n {{ let b2: i64 = {s_}.byte(({v}_i + 1i64).to_u64()).to_i64(); let b3: i64 = {s_}.byte(({v}_i + 2i64).to_u64()).to_i64(); let b4: i64 = {s_}.byte(({v}_i + 3i64).to_u64()).to_i64(); let ok2: bool = (b2 >= 128i64 && b2 <= 191i64) && (b3 >= 128i64 && b3 <= 191i64) && (b4 >= 128i64 && b4 <= 191i64); if {v}_b == 240i64 {{ ok2 = b2 >= 144i64 && b2 <= 191i64 && b3 >= 128i64 && b3 <= 191i64 && b4 >= 128i64 && b4 <= 191i64 }}; if {v}_b == 244i64 {{ ok2 = b2 >= 128i64 && b2 <= 143i64 && b3 >= 128i64 && b3 <= 191i64 && b4 >= 128i64 && b4 <= 191i64 }}; if ok2 {{ {v}_k = 4i64 }} }} }}",
                f"        if {v}_k > 0i64 {{",
                f"            {v}_bad = false",
                f"            let {v}_p: i64 = 0i64",
                f"            while {v}_p < {v}_k {{ {out_}.push_byte({s_}.byte(({v}_i + {v}_p).to_u64())); {v}_p = {v}_p + 1i64 }}",
                f"            {v}_i = {v}_i + {v}_k",
                f"        }} else {{",
                f"            if !{v}_bad {{ {out_}.push_str({r_}.clone()); {v}_bad = true }}",
                f"            {v}_i = {v}_i + 1i64",
                f"        }}",
                f"    }}",
                f"    ({out_}.to_str() ?? \"\")",
                "})",
            ]
            return "\n".join(lines), "str"
        if name == "parseDigits" and len(args) == 1 and not node.keywords:
            ac, at = args[0]
            if at != "str":
                raise UnsupportedDraft("parseDigits needs str")
            v = self.fresh("go_pd")
            s_ = v + "_s"
            return (
                f"({{ let {s_}: str = ({ac}).clone(); let {v}_ok: bool = {s_}.len() > 0u64; let {v}_v: i64 = 0i64; let {v}_i: i64 = 0i64; while {v}_ok && {v}_i < {s_}.len().to_i64() {{ let b: i64 = {s_}.byte({v}_i.to_u64()).to_i64(); if b >= 48i64 && b <= 57i64 {{ {v}_v = {v}_v * 10i64 + (b - 48i64) }} else {{ {v}_ok = false }}; {v}_i = {v}_i + 1i64 }}; ({v}_v, {v}_ok) }})",
                "tuple<i64, bool>",
            )
        if name == "firstNonEmpty" and args:
            v = self.fresh("go_fne")
            lets = []
            expr = '""'
            for idx in range(len(args) - 1, -1, -1):
                an = f"{v}_{idx}"
                expr = f'(if {an} != "" {{ {an}.clone() }} else {{ {expr} }})'
            for idx, (ac, at) in enumerate(args):
                if at != "str":
                    raise UnsupportedDraft("firstNonEmpty needs str args")
                lets.append(f"let {v}_{idx}: str = ({ac}).clone();")
            return "({ " + " ".join(lets) + " " + expr + " })", "str"
        if name in self.functions:
            fn_name, ret_type = self.functions[name]
            parts = []
            for code, btype in args:
                if btype in ("str", "list<str>", "map<str, str>") or (isinstance(btype, str) and btype.startswith(("list<", "map<", "option<"))):
                    parts.append(f"{code}.clone()")
                else:
                    parts.append(code)
            q = "?" if self.question_calls else ""
            return f"{fn_name}({', '.join(parts)}){q}", ret_type
        if name not in ("len", "bool", "abs", "sqrt", "atan2", "min", "max", "str", "int", "float", "trunc", "set", "range", "sum"):
            raise UnsupportedDraft(f"unresolved dependency: {name}")
        return None

