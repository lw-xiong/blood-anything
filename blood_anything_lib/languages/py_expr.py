"""Expression translation mixin for the Python-family Blood translator."""
import ast
import json
import copy
import types
from blood_anything_lib.languages.py_common import (UnsupportedDraft, blood_interp, signed_int_literal, http_parse_time_expr, time_ns_from_civil_expr, time_civil_from_ns_expr)
from blood_anything_lib.languages.go_regex_handlers import (find_pattern, match_pattern, replace_pattern)
from blood_anything_lib.languages.go_regex import (_rx_byte_cond, _rx_parse_class, _rx_tokens, _rx_simple_class_match)
from blood_anything_lib.languages.go_types import (go_blood_type, go_return_blood_type)
from blood_anything_lib.recorders.common import (blood_default_literal, blood_literal, blood_type, normalize_structured, option_inner, safe_str, tuple_parts, type_name)


class PyExprMixin:
    def expr(self, node):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "__go_json_new" and not node.args and not node.keywords:
            return "std.json.Value.Null", "json"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "__go_zero_btype" and len(node.args) == 1 and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str) and not node.keywords:
            kind = node.args[0].value
            if kind.startswith("list<") and kind.endswith(">"):
                return f"Vec.new<{blood_type(kind[5:-1])}>()", kind
            if kind.startswith("map<") and kind.endswith(">"):
                kt, vt = kind[4:-1].split(",", 1)
                return f"Map.new<{blood_type(kt.strip())}, {blood_type(vt.strip())}>()", kind
            if kind.startswith("option<") and kind.endswith(">"):
                return ".None", kind
            raise UnsupportedDraft("unsupported zero value")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "__go_addr" and len(node.args) == 1 and not node.keywords:
            ac, at = self.expr(node.args[0])
            if not (at in ("i64", "f64", "bool", "str", "time", "json") or (isinstance(at, str) and at.startswith(("struct{", "list<", "map<", "option<")))):
                raise UnsupportedDraft("unsupported Go address-of")
            if isinstance(at, str) and (at == "str" or at.startswith(("struct{", "list<", "map<"))):
                return f".Some({ac}.clone())", f"option<{at}>"
            return f".Some({ac})", f"option<{at}>"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "__go_deref" and len(node.args) == 1 and not node.keywords:
            ac, at = self.expr(node.args[0])
            if isinstance(at, str) and at.startswith("option<") and at.endswith(">"):
                inner = option_inner(at)
                v = self.fresh("go_drv")
                out = v + "_v"
                return (f"({{ let {v}: {blood_type(at)} = {ac}; match {v} {{ .Some({out}) => {out}, .None => fail PortError.Failed {{ kind: \"runtime error: invalid memory address or nil pointer dereference\" }} }} }})", inner)
            raise UnsupportedDraft("unsupported Go pointer dereference")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("__go_type_ok", "__go_type_get") and len(node.args) == 2 and not node.keywords:
            if not (isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str)):
                raise UnsupportedDraft("bad Go type switch metadata")
            base_code, base_type = self.expr(node.args[0])
            if base_type != "json":
                raise UnsupportedDraft("unsupported Go type switch base")
            kind = node.args[1].value
            if node.func.id == "__go_type_ok":
                test = {"str": "std.json.Value.is_str", "bool": "std.json.Value.is_bool",
                        "f64": "std.json.Value.is_number", "i64": "std.json.Value.is_number",
                        "object": "std.json.Value.is_object", "array": "std.json.Value.is_array"}.get(kind)
                if test is None:
                    raise UnsupportedDraft("unsupported Go type switch kind")
                return f"{test}({base_code})", "bool"
            if kind == "str":
                return f"((std.json.Value.as_str({base_code}) ?? \"\").clone())", "str"
            if kind == "bool":
                return f"(std.json.Value.as_bool({base_code}) ?? false)", "bool"
            if kind == "f64":
                return f"(std.json.Value.as_f64({base_code}) ?? 0.0)", "f64"
            if kind == "i64":
                return f"(std.json.Value.as_i64({base_code}) ?? 0i64)", "i64"
            if kind in ("object", "array"):
                return base_code, "json"
            raise UnsupportedDraft("unsupported Go type switch kind")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "__go_type_assert" and len(node.args) == 2 and not node.keywords:
            if not (isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str)):
                raise UnsupportedDraft("bad Go type assertion metadata")
            base_code, base_type = self.expr(node.args[0])
            if base_type != "json":
                raise UnsupportedDraft("unsupported Go type assertion base")
            kind = node.args[1].value
            tmp = self.fresh("go_jt")
            if kind == "str":
                return (f"({{ let {tmp}: std.json.Value = {base_code}; "
                        f"(((std.json.Value.as_str({tmp}) ?? \"\").clone()), std.json.Value.is_str({tmp})) }})",
                        "tuple<str, bool>")
            if kind == "bool":
                return (f"({{ let {tmp}: std.json.Value = {base_code}; "
                        f"((std.json.Value.as_bool({tmp}) ?? false), std.json.Value.is_bool({tmp})) }})",
                        "tuple<bool, bool>")
            if kind == "f64":
                return (f"({{ let {tmp}: std.json.Value = {base_code}; "
                        f"((std.json.Value.as_f64({tmp}) ?? 0.0), std.json.Value.is_number({tmp})) }})",
                        "tuple<f64, bool>")
            if kind == "i64":
                return (f"({{ let {tmp}: std.json.Value = {base_code}; "
                        f"((std.json.Value.as_i64({tmp}) ?? 0i64), std.json.Value.is_number({tmp})) }})",
                        "tuple<i64, bool>")
            if kind == "json":
                return (f"({{ let {tmp}: std.json.Value = {base_code}; "
                        f"({tmp}, std.json.Value.is_object({tmp})) }})",
                        "tuple<json, bool>")
            raise UnsupportedDraft("unsupported Go type assertion kind")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "__go_json_field" and len(node.args) == 3 and not node.keywords:
            if not (isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str)
                    and isinstance(node.args[2], ast.Constant) and isinstance(node.args[2].value, str)):
                raise UnsupportedDraft("bad Go JSON field metadata")
            base_code, base_type = self.expr(node.args[0])
            if base_type != "json":
                raise UnsupportedDraft("unsupported Go JSON field base")
            tag = blood_literal(node.args[1].value)
            get = f"(std.json.Value.get({base_code}, {tag}) ?? std.json.Value.Null)"
            kind = node.args[2].value
            if kind == "str":
                return f"((std.json.Value.as_str({get}) ?? \"\").clone())", "str"
            if kind == "bool":
                return f"(std.json.Value.as_bool({get}) ?? false)", "bool"
            if kind == "f64":
                return f"(std.json.Value.as_f64({get}) ?? 0.0)", "f64"
            if kind == "i64":
                return f"(std.json.Value.as_i64({get}) ?? 0i64)", "i64"
            if kind in ("json", "struct"):
                return get, "json"
            raise UnsupportedDraft("unsupported Go JSON field kind")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "__go_json_deref" and len(node.args) == 2 and not node.keywords:
            if not (isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str)):
                raise UnsupportedDraft("bad Go pointer kind")
            base_code, base_type = self.expr(node.args[0])
            if base_type != "json":
                raise UnsupportedDraft("unsupported Go pointer dereference")
            kind = node.args[1].value
            if kind == "str":
                return f"((std.json.Value.as_str({base_code}) ?? \"\").clone())", "str"
            if kind == "bool":
                return f"(std.json.Value.as_bool({base_code}) ?? false)", "bool"
            if kind == "f64":
                return f"(std.json.Value.as_f64({base_code}) ?? 0.0)", "f64"
            if kind == "i64":
                return f"(std.json.Value.as_i64({base_code}) ?? 0i64)", "i64"
            if kind == "json":
                return base_code, "json"
            raise UnsupportedDraft("unsupported Go pointer kind")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "__go_json_unmarshal" and len(node.args) == 2 and not node.keywords:
            target = node.args[0]
            if not isinstance(target, ast.Name):
                raise UnsupportedDraft("unsupported json.Unmarshal target")
            data_code, data_type = self.expr(node.args[1])
            if data_type == "bytes":
                parse_call = f"std.json.Value.parse_bytes(({data_code}).clone())"
            elif data_type == "str":
                parse_call = f"std.json.Value.parse(({data_code}).clone())"
            else:
                raise UnsupportedDraft("unsupported json.Unmarshal data type")
            ok_var = self.fresh("go_jok")
            code = (
                f"({{ let {ok_var}: bool = false\n"
                f"{ok_var} = try {{ {target.id} = {parse_call}?; true }} catch {{ std.json.Bad {{ .. }} => false }}\n"
                f"{ok_var} }})"
            )
            return code, "bool"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("__go_map_keys", "__go_map_values") and len(node.args) == 1 and not node.keywords:
            mc, mt = self.expr(node.args[0])
            if not (isinstance(mt, str) and mt.startswith("map<str, ") and mt.endswith(">")):
                raise UnsupportedDraft("maps.Keys needs map")
            if node.func.id == "__go_map_keys":
                return f"({mc}).keys()", "list<str>"
            inner = mt[9:-1]
            if inner not in ("i64", "f64", "bool", "str"):
                raise UnsupportedDraft("maps.Values unsupported value type")
            return f"({mc}).values()", f"list<{inner}>"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "__go_lo_index_of" and len(node.args) == 2 and not node.keywords:
            seq_code, seq_type = self.expr(node.args[0])
            val_code, val_type = self.expr(node.args[1])
            if not (isinstance(seq_type, str) and seq_type.startswith("list<") and seq_type.endswith(">")):
                raise UnsupportedDraft("lo.IndexOf needs list")
            inner = seq_type[5:-1]
            if val_type != inner:
                raise UnsupportedDraft("lo.IndexOf element type mismatch")
            if inner == "str":
                val_code = f"({val_code}).clone()"
            pfx = self.fresh("go_li")
            items, val, res, ii = pfx+"_s", pfx+"_v", pfx+"_r", pfx+"_i"
            el = f"{items}[{ii}].clone()" if inner == "str" else f"{items}[{ii}]"
            return (
                f"({{ let {items} = ({seq_code}).clone()\n"
                f"    let {val}: {blood_type(inner)} = {val_code}\n"
                f"    let {res}: i64 = -1i64\n"
                f"    let {ii}: u64 = 0u64\n"
                f"    while {ii} < {items}.len() {{\n"
                f"        if {el} == {val} {{ {res} = {ii}.to_i64(); break }}\n"
                f"        {ii} = {ii} + 1u64\n"
                f"    }}\n"
                f"    {res}\n"
                f"}})",
                "i64",
            )
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "__go_lo_uniq" and len(node.args) == 1 and not node.keywords:
            seq_code, seq_type = self.expr(node.args[0])
            if not (isinstance(seq_type, str) and seq_type.startswith("list<") and seq_type.endswith(">")):
                raise UnsupportedDraft("lo.Uniq needs list")
            inner = seq_type[5:-1]
            pfx = self.fresh("go_lu")
            items, out, it = pfx+"_s", pfx+"_o", pfx+"_v"
            push_val = f"{it}.clone()" if inner == "str" else it
            check_val = f"{it}.clone()" if inner == "str" else it
            return (
                f"({{ let {out}: Vec<{blood_type(inner)}> = Vec.new<{blood_type(inner)}>()\n"
                f"    for {it} in ({seq_code}).clone() {{\n"
                f"        if !{out}.contains({check_val}) {{ {out}.push({push_val}) }}\n"
                f"    }}\n"
                f"    {out}\n"
                f"}})",
                seq_type,
            )
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "__go_uuid_new_sha1" and len(node.args) == 2 and not node.keywords:
            ns_code, ns_type = self.expr(node.args[0])
            data_code, data_type = self.expr(node.args[1])
            if ns_type != "str" or data_type != "bytes":
                raise UnsupportedDraft("uuid.NewSHA1 needs namespace str and name bytes")
            pfx = self.fresh("go_u5")
            bb, ns_hex, pb, hh, hx, nn = (pfx+"_b", pfx+"_nh", pfx+"_pb", pfx+"_h", pfx+"_hx", pfx+"_n")
            return (
                f"({{ let {bb} = std.bytes.Bytes.new()\n"
                f"    let {ns_hex}: str = ({ns_code}).replace(\"-\", \"\").lower()\n"
                f"    let {nn}: u64 = try {{ {bb}.push_hex_decoded({ns_hex})? }} catch {{ std.Malformed {{ .. }} => 0u64 }}\n"
                f"    let {pb}: Vec<u8> = ({data_code}).clone()\n"
                f"    {bb}.push_bytes({pb}.view_of())\n"
                f"    let {hh}: Vec<u8> = std.crypto.sha1({bb}.view_of()).to_vec()\n"
                f"    {hh}[6u64] = (({hh}[6u64].to_i64() & 15i64) | 80i64).to_u8()\n"
                f"    {hh}[8u64] = (({hh}[8u64].to_i64() & 63i64) | 128i64).to_u8()\n"
                f"    let {hx}: str = std.enc.hex_str({hh})\n"
                f"    \"${{{hx}[0u64..8u64].clone()}}-${{{hx}[8u64..12u64].clone()}}-${{{hx}[12u64..16u64].clone()}}-${{{hx}[16u64..20u64].clone()}}-${{{hx}[20u64..32u64].clone()}}\" }})\n",
                "str",
            )
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "__go_uuid_new_string" and not node.args and not node.keywords:
            return '"00000000-0000-0000-0000-000000000000"', "str"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "__go_uuid_from_bytes" and len(node.args) == 1 and not node.keywords:
            b_code, b_type = self.expr(node.args[0])
            if b_type not in ("bytes", "list<u8>"):
                raise UnsupportedDraft("uuid.FromBytes needs bytes")
            pfx = self.fresh("go_uf")
            bb, bx, ok = pfx + "_b", pfx + "_x", pfx + "_ok"
            return (
                f"({{ let {bb}: Vec<u8> = ({b_code}).clone()\n"
                f"    let {ok}: bool = {bb}.len() == 16u64\n"
                f"    let {bx}: str = if {ok} {{ std.enc.hex_str({bb}) }} else {{ \"\" }}\n"
                f"    let {pfx}_u: str = if {ok} {{ \"${{{bx}[0u64..8u64].clone()}}-${{{bx}[8u64..12u64].clone()}}-${{{bx}[12u64..16u64].clone()}}-${{{bx}[16u64..20u64].clone()}}-${{{bx}[20u64..32u64].clone()}}\" }} else {{ \"\" }}\n"
                f"    ({pfx}_u, {ok})\n"
                f"}})",
                "tuple<str, bool>",
            )
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "__go_uuid_parse" and len(node.args) == 1 and not node.keywords:
            s_code, s_type = self.expr(node.args[0])
            if s_type != "str":
                raise UnsupportedDraft("uuid.Parse needs str")
            pfx = self.fresh("go_up")
            ss, out, ok, ii, ch, hxok = pfx+"_s", pfx+"_out", pfx+"_ok", pfx+"_i", pfx+"_c", pfx+"_h"
            code = (
                f"({{ let {ss}: str = ({s_code}).clone()\n"
                f"    let {out}: str = \"\"\n"
                f"    let {ok}: bool = {ss}.len() == 36u64\n"
                f"    if {ok} {{\n"
                f"        let {ii}: u64 = 0u64\n"
                f"        while {ii} < 36u64 {{\n"
                f"            let {ch}: i64 = {ss}.byte({ii}).to_i64()\n"
                f"            if {ii} == 8u64 || {ii} == 13u64 || {ii} == 18u64 || {ii} == 23u64 {{\n"
                f"                if {ch} != 45i64 {{ {ok} = false }}\n"
                f"            }} else {{\n"
                f"                let {hxok}: bool = ({ch} >= 48i64 && {ch} <= 57i64) || ({ch} >= 65i64 && {ch} <= 70i64) || ({ch} >= 97i64 && {ch} <= 102i64)\n"
                f"                if !{hxok} {{ {ok} = false }}\n"
                f"            }}\n"
                f"            {ii} = {ii} + 1u64\n"
                f"        }}\n"
                f"    }}\n"
                f"    if {ok} {{ {out} = {ss}.lower() }} else {{ {out} = \"00000000-0000-0000-0000-000000000000\" }}\n"
                f"    ({out}, {ok})\n"
                f"}}) "
            )
            return code, "tuple<str, bool>"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("__go_time_parse", "__go_time_parse_duration", "__go_time_date", "__go_time_unix_micro", "__go_time_unix_milli", "__go_time_now", "__go_time_since", "__go_time_until", "__go_time_unix") and not node.keywords:
            fname = node.func.id
            if fname == "__go_time_now":
                if len(node.args) != 0:
                    raise UnsupportedDraft("time.Now takes no arguments")
                self.needs.add("std.sys.Clock")
                return "(std.time.wall_ns())", "time"
            if fname in ("__go_time_since", "__go_time_until"):
                if len(node.args) != 1:
                    raise UnsupportedDraft("time duration helper needs one argument")
                arg_code, arg_type = self.expr(node.args[0])
                if arg_type != "time":
                    raise UnsupportedDraft("time duration helper needs time")
                self.needs.add("std.sys.Clock")
                if fname == "__go_time_since":
                    return f"(std.time.wall_ns() - ({arg_code}))", "i64"
                return f"(({arg_code}) - std.time.wall_ns())", "i64"
            if fname == "__go_time_unix":
                if len(node.args) != 2:
                    raise UnsupportedDraft("time.Unix needs two arguments")
                sec_code, sec_type = self.expr(node.args[0])
                nsec_code, nsec_type = self.expr(node.args[1])
                if sec_type != "i64" or nsec_type != "i64":
                    raise UnsupportedDraft("time.Unix needs i64 arguments")
                return f"((({sec_code}) * 1000000000i64) + ({nsec_code}))", "time"
            if fname == "__go_time_date":
                if len(node.args) != 8:
                    raise UnsupportedDraft("time.Date needs eight arguments")
                vals = []
                for arg in node.args[:7]:
                    code, typ = self.expr(arg)
                    if typ != "i64":
                        raise UnsupportedDraft("time.Date needs integer fields")
                    vals.append(code)
                return time_ns_from_civil_expr(self.fresh("go_td"), vals[0], vals[1], vals[2], vals[3], vals[4], vals[5], vals[6]), "time"
            if fname == "__go_time_parse_duration":
                if len(node.args) != 1:
                    raise UnsupportedDraft("time.ParseDuration needs one argument")
                arg_code, arg_type = self.expr(node.args[0])
                if arg_type != "str":
                    raise UnsupportedDraft("time.ParseDuration value must be str")
                v = self.fresh("go_pd")
                s_ = v + "_s"
                unit_checks = [
                    ("ms", 1000000), ("us", 1000), ("ns", 1), ("s", 1000000000),
                    ("m", 60000000000), ("h", 3600000000000),
                ]
                unit_lines = []
                for idx, (suffix, mult) in enumerate(unit_checks):
                    slen = len(suffix)
                    cond = f"{v}_i + {slen}i64 == {v}_n"
                    for pos, ch in enumerate(suffix):
                        cond += f" && {s_}.byte(({v}_i + {pos}i64).to_u64()).to_i64() == {ord(ch)}i64"
                    kw = "if" if idx == 0 else "else if"
                    unit_lines.append(f"if {cond} {{ {v}_unit = {mult}i64 }}")
                unit_chain = " else ".join(unit_lines)
                code = (
                    f"({{ let {s_}: str = ({arg_code}).clone(); let {v}_n: i64 = {s_}.len().to_i64(); "
                    f"let {v}_i: i64 = 0i64; let {v}_neg: bool = false; "
                    f"if {v}_n > 0i64 && ({s_}.byte(0u64).to_i64() == 43i64 || {s_}.byte(0u64).to_i64() == 45i64) {{ "
                    f"{v}_neg = {s_}.byte(0u64).to_i64() == 45i64; {v}_i = 1i64 }}; "
                    f"let {v}_int: i64 = 0i64; let {v}_digits: i64 = 0i64; "
                    f"while {v}_i < {v}_n && {s_}.byte({v}_i.to_u64()).to_i64() >= 48i64 && {s_}.byte({v}_i.to_u64()).to_i64() <= 57i64 {{ "
                    f"{v}_int = {v}_int * 10i64 + ({s_}.byte({v}_i.to_u64()).to_i64() - 48i64); {v}_digits = {v}_digits + 1i64; {v}_i = {v}_i + 1i64 }}; "
                    f"let {v}_frac: i64 = 0i64; let {v}_scale: i64 = 1i64; "
                    f"if {v}_i < {v}_n && {s_}.byte({v}_i.to_u64()).to_i64() == 46i64 {{ {v}_i = {v}_i + 1i64; "
                    f"while {v}_i < {v}_n && {s_}.byte({v}_i.to_u64()).to_i64() >= 48i64 && {s_}.byte({v}_i.to_u64()).to_i64() <= 57i64 {{ "
                    f"{v}_frac = {v}_frac * 10i64 + ({s_}.byte({v}_i.to_u64()).to_i64() - 48i64); {v}_scale = {v}_scale * 10i64; {v}_digits = {v}_digits + 1i64; {v}_i = {v}_i + 1i64 }} }}; "
                    f"let {v}_unit: i64 = 0i64; {unit_chain}; "
                    f"let {v}_ok: bool = {v}_digits > 0i64 && {v}_unit > 0i64; "
                    f"let {v}_total: i64 = {v}_int * {v}_unit + (({v}_frac * {v}_unit) / {v}_scale); "
                    f"if {v}_neg {{ {v}_total = 0i64 - {v}_total }}; ({v}_total, {v}_ok) }})"
                )
                return code, "tuple<i64, bool>"
            if fname == "__go_time_parse":
                if len(node.args) != 2 or not isinstance(node.args[0], ast.Constant) or not isinstance(node.args[0].value, str):
                    raise UnsupportedDraft("time.Parse needs a constant layout")
                layout = node.args[0].value
                value_code, value_type = self.expr(node.args[1])
                if value_type != "str":
                    raise UnsupportedDraft("time.Parse value must be str")
                tmp = self.fresh("go_ts")
                if layout in ("RFC3339", "RFC3339Nano"):
                    call = f"std.time.parse_rfc3339(({value_code}).clone())"
                    code = f"(try {{ let {tmp} = {call}?; ({tmp}.ns, true) }} catch {{ std.Malformed {{ .. }} => (0i64, false) }})"
                elif layout == "2006-01-02":
                    call = f"std.time.parse_date(({value_code}).clone())"
                    code = f"(try {{ let {tmp} = {call}?; (std.time.days_from_civil({tmp}) * 86400000000000i64, true) }} catch {{ std.Malformed {{ .. }} => (0i64, false) }})"
                else:
                    raise UnsupportedDraft("unsupported Go time layout")
                return code, "tuple<time, bool>"
            if len(node.args) != 1:
                raise UnsupportedDraft("time Unix helper needs one argument")
            value_code, value_type = self.expr(node.args[0])
            if value_type != "i64":
                raise UnsupportedDraft("time Unix helper needs i64")
            factor = "1000i64" if fname == "__go_time_unix_micro" else "1000000i64"
            return f"(({value_code}) * {factor})", "time"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and not node.keywords:
            method = node.func.attr
            if method in ("Year", "Month", "Day") and not node.args:
                base_code, base_type = self.expr(node.func.value)
                if base_type == "time":
                    field = {"Year": "y", "Month": "m", "Day": "d"}[method]
                    return time_civil_from_ns_expr(base_code, field, self.fresh("go_tc")), "i64"
            if method == "AddDate" and len(node.args) == 3:
                base_code, base_type = self.expr(node.func.value)
                if base_type == "time":
                    # shortcut: AddDate only shifts whole days (years/months must be zero).
                    for arg in node.args[:2]:
                        if not (isinstance(arg, ast.Constant) and arg.value == 0):
                            raise UnsupportedDraft("time.AddDate years/months unsupported")
                    c, t = self.expr(node.args[2])
                    if t != "i64":
                        raise UnsupportedDraft("time.AddDate needs integer days")
                    return f"(({base_code}) + ({c}) * 86400000000000i64)", "time"
            if method in ("UTC", "Format", "Truncate", "Sub", "Before", "After", "Add", "Unix", "UnixMilli", "UnixMicro", "UnixNano", "IsZero", "Zone"):
                base_code, base_type = self.expr(node.func.value)
                if base_type == "time":
                    if method in ("Unix", "UnixMilli", "UnixMicro", "UnixNano") and not node.args:
                        factor = {"Unix": 1000000000, "UnixMilli": 1000000, "UnixMicro": 1000, "UnixNano": 1}[method]
                        if factor == 1:
                            return f"(({base_code}))", "i64"
                        return f"((({base_code}) / {factor}i64))", "i64"
                    if method == "IsZero" and not node.args:
                        return f"(({base_code}) == 0i64)", "bool"
                    if method == "Add" and len(node.args) == 1:
                        dur_code, dur_type = self.expr(node.args[0])
                        if dur_type != "i64":
                            raise UnsupportedDraft("time.Add needs duration")
                        return f"(({base_code}) + ({dur_code}))", "time"
                    if method == "Zone" and not node.args:
                        self.needs.add("std.sys.Clock")
                        tz = self.fresh("go_tz")
                        return (
                            f"(({{ let {tz}: i64 = try {{ std.sys.Clock.zone_offset(std.time.Timestamp {{ ns: ({base_code}) }})? }}"
                            f" catch {{ std.sys.IoError {{ .. }} => 0i64 }}; (\"\", {tz}) }}))",
                            "tuple<str, i64>",
                        )
                    if method == "UTC" and not node.args:
                        return base_code, "time"
                    if method == "Format" and len(node.args) == 1 and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                        layout = node.args[0].value
                        if layout == "RFC3339":
                            return f"std.time.format_rfc3339(std.time.Timestamp {{ ns: ((({base_code}) / 1000000000i64) * 1000000000i64) }})", "str"
                        if layout == "RFC3339Nano":
                            return f"std.time.format_rfc3339(std.time.Timestamp {{ ns: {base_code} }})", "str"
                        formatted = self.go_time_format_code(base_code, layout)
                        if formatted is not None:
                            return formatted
                        raise UnsupportedDraft("unsupported Go time format layout")
                    if method == "Truncate" and len(node.args) == 1:
                        dur_code, dur_type = self.expr(node.args[0])
                        if dur_type != "i64":
                            raise UnsupportedDraft("time.Truncate needs duration")
                        return f"(({base_code}) - (({base_code}) % ({dur_code})))", "time"
                    if method in ("Sub", "Before", "After") and len(node.args) == 1:
                        other_code, other_type = self.expr(node.args[0])
                        if other_type != "time":
                            raise UnsupportedDraft("time comparison needs time")
                        if method == "Sub":
                            return f"(({base_code}) - ({other_code}))", "i64"
                        sym = "<" if method == "Before" else ">"
                        return f"(({base_code}) {sym} ({other_code}))", "bool"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and self.types.get(node.func.value.id) == "fileinfo" and not node.keywords and not node.args and node.func.attr in ("IsDir", "Size", "Mode"):
            var = node.func.value.id
            if node.func.attr == "IsDir":
                return "(" + var + ".0)", "bool"
            if node.func.attr == "Size":
                return "(" + var + ".1)", "i64"
            return "(" + var + ".2)", "i64"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and self.types.get(node.func.value.id) == "urlvalues" and node.func.attr == "Get" and not node.keywords and len(node.args) == 1:
            kc, kt = self.expr(node.args[0])
            if kt != "str":
                raise UnsupportedDraft("url.Values.Get needs str")
            var = node.func.value.id
            return f"(({var}).get(({kc}).clone()) ?? \"\").clone()", "str"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and self.types.get(node.func.value.id) == "urlvalues" and node.func.attr == "Encode" and not node.keywords and not node.args:
            var = node.func.value.id
            vp = self.fresh("go_uv")
            tpl = """({
    let @KEY@: str = ""
    let @VAL@: str = ""
    let @OUT@: str = ""
    let @KEYS@: Vec<str> = Vec.new<str>()
    for @ENTRY@ in (@VAR@).entries() {
        @KEYS@.push(@ENTRY@.0.clone())
    }
    @KEYS@.sort()
    for @KEY@ in @KEYS@ {
        @VAL@ = ((@VAR@).get(@KEY@.clone()) ?? "").clone()
        let @EK@: str = ""
        std.url.encode_form(mut @EK@, @KEY@.clone())
        @EK@ = @EK@.replace("%7E", "~")
        let @EV@: str = ""
        std.url.encode_form(mut @EV@, @VAL@.clone())
        @EV@ = @EV@.replace("%7E", "~")
        if @OUT@.len() > 0u64 {
            @OUT@ = "${@OUT@}&"
        }
        @OUT@ = "${@OUT@}${@EK@}=${@EV@}"
    }
    @OUT@
})"""
            code = tpl.replace("@VAR@", var).replace("@KEY@", vp + "_k").replace("@VAL@", vp + "_v").replace("@OUT@", vp + "_o").replace("@KEYS@", vp + "_ks").replace("@ENTRY@", vp + "_e").replace("@EK@", vp + "_ek").replace("@EV@", vp + "_ev")
            return code, "str"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and self.types.get(node.func.value.id) == "ip" and not node.keywords and not node.args and node.func.attr in ("IsLoopback", "IsPrivate", "IsLinkLocalUnicast", "IsLinkLocalMulticast", "IsUnspecified", "IsMulticast"):
            var = node.func.value.id
            method = node.func.attr
            m = {
                "IsLoopback": ("((@B@ & 0xff000000u64) == 0x7f000000u64)", "(@HI@ == 0u64 && @LO@ == 1u64) || (@HI@ == 0u64 && (@LO@ >> 32u64) == 0x0000ffffu64 && ((@LO@ & 0xffffffffu64) & 0xff000000u64) == 0x7f000000u64)"),
                "IsPrivate": ("(((@B@ & 0xff000000u64) == 0x0a000000u64) || ((@B@ & 0xfff00000u64) == 0xac100000u64) || ((@B@ & 0xffff0000u64) == 0xc0a80000u64))", "(@HI@ == 0u64 && (@LO@ >> 32u64) == 0x0000ffffu64 && ((((@LO@ & 0xffffffffu64) & 0xff000000u64) == 0x0a000000u64) || (((@LO@ & 0xffffffffu64) & 0xfff00000u64) == 0xac100000u64) || (((@LO@ & 0xffffffffu64) & 0xffff0000u64) == 0xc0a80000u64))) || ((((@HI@ >> 56u64) & 0xfeu64) == 0xfcu64))"),
                "IsLinkLocalUnicast": ("((@B@ & 0xffff0000u64) == 0xa9fe0000u64)", "((@HI@ >> 48u64) & 0xffc0u64) == 0xfe80u64"),
                "IsLinkLocalMulticast": ("((@B@ & 0xffffff00u64) == 0xe0000000u64)", "(@HI@ >> 56u64) == 0xffu64 && ((@HI@ >> 48u64) & 0x0fu64) == 0x02u64"),
                "IsUnspecified": ("(@B@ == 0u64)", "(@HI@ == 0u64 && @LO@ == 0u64) || (@HI@ == 0u64 && (@LO@ >> 32u64) == 0x0000ffffu64 && (@LO@ & 0xffffffffu64) == 0u64)"),
                "IsMulticast": ("((@B@ & 0xf0000000u64) == 0xe0000000u64)", "((@HI@ >> 56u64) == 0xffu64) || (@HI@ == 0u64 && (@LO@ >> 32u64) == 0x0000ffffu64 && (((@LO@ & 0xffffffffu64) & 0xf0000000u64) == 0xe0000000u64))"),
            }
            e4, e6 = m[method]
            return (
                "(try { let go_ipm = std.sys.IpAddr.parse((" + var + ").clone())?; match go_ipm { "
                "std.sys.IpAddr.V4(a) => " + e4.replace("@B@", "(a.bits().to_u64())") + ", "
                "std.sys.IpAddr.V6(v) => " + e6.replace("@HI@", "v.hi").replace("@LO@", "v.lo") + " } } "
                "catch { std.Malformed { .. } => false })",
                "bool",
            )
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and self.types.get(node.value.id) == "url":
            fields = {"Scheme": 0, "Host": 1, "Path": 2, "RawQuery": 3, "Fragment": 4}
            if node.attr in fields:
                return "(" + node.value.id + "." + str(fields[node.attr]) + ".clone())", "str"
        if (
            isinstance(node, ast.Call)
            and len(node.args) == 1
            and not node.keywords
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in ("Get", "Has")
            and isinstance(node.func.value, ast.Call)
            and not node.func.value.keywords
            and not node.func.value.args
            and isinstance(node.func.value.func, ast.Attribute)
            and node.func.value.func.attr == "Query"
            and isinstance(node.func.value.func.value, ast.Name)
            and self.types.get(node.func.value.func.value.id) == "url"
        ):
            var = node.func.value.func.value.id
            qkey, qkt = self.expr(node.args[0])
            if qkt != "str":
                raise UnsupportedDraft("url.Values.Get key must be str")
            if node.func.attr == "Get":
                return (
                    "(try { std.url.query_param((" + var + ".3).clone(), " + qkey + ")? } catch { std.NotFound { .. } => \"\".clone(), std.Malformed { .. } => \"\".clone() })",
                    "str",
                )
            return (
                "(try { let _ = std.url.query_param((" + var + ".3).clone(), " + qkey + ")?; true } catch { std.NotFound { .. } => false, std.Malformed { .. } => false })",
                "bool",
            )
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and self.types.get(node.func.value.id) == "url" and not node.keywords and not node.args:
            var = node.func.value.id
            method = node.func.attr
            hv = self.fresh("go_uh")
            if method == "IsAbs":
                return "(" + var + ".0.len() > 0u64)", "bool"
            if method == "Hostname":
                tpl = """({ let @H@: str = (@V@.1).clone(); if std.text.starts_with(@H@, "[") { let @C@: i64 = -1i64; let @I@: i64 = 0i64; let @N@: i64 = @H@.len().to_i64(); while @I@ < @N@ { if @H@.byte(@I@.to_u64()).to_i64() == 93i64 { @C@ = @I@; break }; @I@ = @I@ + 1i64 }; if @C@ > 0i64 { @H@[1u64..@C@.to_u64()].clone() } else { @H@.clone() } } else { let @C@: i64 = -1i64; let @I@: i64 = 0i64; let @N@: i64 = @H@.len().to_i64(); while @I@ < @N@ { if @H@.byte(@I@.to_u64()).to_i64() == 58i64 { @C@ = @I@; break }; @I@ = @I@ + 1i64 }; if @C@ >= 0i64 { @H@[0u64..@C@.to_u64()].clone() } else { @H@.clone() } } })"""
                code = tpl.replace("@H@", hv).replace("@C@", hv + "_c").replace("@I@", hv + "_i").replace("@N@", hv + "_n").replace("@V@", var)
                return code, "str"
            if method == "Port":
                tpl = """({ let @H@: str = (@V@.1).clone(); let @C@: i64 = -1i64; let @I@: i64 = 0i64; let @N@: i64 = @H@.len().to_i64(); let @B@: bool = std.text.starts_with(@H@, "["); while @I@ < @N@ { let @D@: i64 = @H@.byte(@I@.to_u64()).to_i64(); if @B@ { if @D@ == 93i64 { @C@ = @I@; break } } else { if @D@ == 58i64 { @C@ = @I@; break } }; @I@ = @I@ + 1i64 }; if @C@ < 0i64 || @C@ + 1i64 >= @N@ { "".clone() } else if @B@ { if @H@.byte((@C@ + 1i64).to_u64()).to_i64() == 58i64 { @H@[(@C@ + 2i64).to_u64()..@N@.to_u64()].clone() } else { "".clone() } } else { @H@[(@C@ + 1i64).to_u64()..@N@.to_u64()].clone() } })"""
                code = tpl.replace("@H@", hv).replace("@C@", hv + "_c").replace("@I@", hv + "_i").replace("@N@", hv + "_n").replace("@B@", hv + "_b").replace("@D@", hv + "_d").replace("@V@", var)
                return code, "str"
            raise UnsupportedDraft("unsupported url method " + method)
        if isinstance(node, ast.Constant):
            value = node.value
            if value is None:
                return "Map.new()", "map<str, str>"
            if isinstance(value, bool):
                return ("true" if value else "false"), "bool"
            if isinstance(value, int):
                return str(value), "i64"
            if isinstance(value, float):
                return repr(value), "f64"
            if isinstance(value, str) and safe_str(value):
                return blood_literal(value), "str"
            raise UnsupportedDraft("unsupported constant")
        if isinstance(node, ast.Name):
            if node.id in self.types:
                return node.id, self.types[node.id]
            if node.id in self.constants:
                return self.constant_code(self.constants[node.id])
            raise UnsupportedDraft(f"unknown name {node.id}")
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name):
                rt = self.types.get(node.value.id)
                if isinstance(rt, str) and rt.startswith("struct{") and rt.endswith("}"):
                    return self.struct_field(rt, node.attr, node.value.id)
                if isinstance(rt, str) and rt.startswith("option<struct{") and rt.endswith("}>"):
                    inner = rt[7:-1]
                    v = self.fresh("go_op")
                    sv = v + "_s"
                    fcode, ftype = self.struct_field(inner, node.attr, sv)
                    return (f"({{ let {v}: {blood_type(rt)} = {node.value.id}.clone(); match {v} {{ .Some({sv}) => {fcode}, .None => fail PortError.Failed {{ kind: \"runtime error: invalid memory address or nil pointer dereference\" }} }} }})", ftype)
                if isinstance(rt, str) and rt.startswith("map<str, ") and rt.endswith(">"):
                    inner = rt[9:-1]
                    zero = {"i64": "0i64", "f64": "0.0", "bool": "false", "str": "\"\""}.get(inner)
                    if zero is not None:
                        fetch = f"({node.value.id}.get({blood_literal(node.attr)}) ?? {zero})"
                        if inner == "str":
                            fetch += ".clone()"
                        return fetch, inner
                if isinstance(rt, str) and rt.startswith("row:"):
                    return self.row_field_code(rt[4:], node.attr, node.value.id)
            if isinstance(node.value, ast.Subscript):
                rv_code, rv_type = self.expr(node.value)
                if isinstance(rv_type, str) and rv_type.startswith("row:"):
                    return self.row_field_code(rv_type[4:], node.attr, rv_code)
                if isinstance(rv_type, str) and rv_type.startswith("struct{") and rv_type.endswith("}"):
                    return self.struct_field(rv_type, node.attr, rv_code)
            if not isinstance(node.value, ast.Name):
                rv_code, rv_type = self.expr(node.value)
                if isinstance(rv_type, str) and rv_type.startswith("option<struct{") and rv_type.endswith("}>"):
                    inner = rv_type[7:-1]
                    v = self.fresh("go_op")
                    sv = v + "_s"
                    fcode, ftype = self.struct_field(inner, node.attr, sv)
                    return (f"({{ let {v}: {blood_type(rv_type)} = {rv_code}; match {v} {{ .Some({sv}) => {fcode}, .None => fail PortError.Failed {{ kind: \"runtime error: invalid memory address or nil pointer dereference\" }} }} }})", ftype)
                if isinstance(rv_type, str) and rv_type.startswith("struct{") and rv_type.endswith("}"):
                    return self.struct_field(rv_type, node.attr, rv_code)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            raw_const = self.constants.get(node.value.id)
            if isinstance(raw_const, dict) and node.attr in raw_const:
                return self.constant_code(raw_const[node.attr])
            qualified = f"{node.value.id}.{node.attr}"
            if qualified in self.constants:
                return self.constant_code(self.constants[qualified])
            raise UnsupportedDraft(f"unknown name {node.value.id}")
        if isinstance(node, ast.UnaryOp):
            code, btype = self.expr(node.operand)
            if isinstance(node.op, ast.USub) and btype in ("i64", "f64"):
                return f"(-{code})", btype
            if isinstance(node.op, ast.UAdd) and btype in ("i64", "f64"):
                return code, btype
            if isinstance(node.op, ast.Not) and btype == "bool":
                return f"(!{code})", "bool"
            if isinstance(node.op, ast.Invert) and btype == "i64":
                return f"(~{code})", "i64"
            raise UnsupportedDraft("unsupported unary op")
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Eq, ast.NotEq)):
            left_none = isinstance(node.left, ast.Constant) and node.left.value is None
            right_none = isinstance(node.right, ast.Constant) and node.right.value is None
            if left_none != right_none:
                other = node.right if left_none else node.left
                oc, ot = self.expr(other)
                if isinstance(ot, str) and (ot.startswith("list<") or ot.startswith("map<")):
                    op = "==" if isinstance(node.op, ast.Eq) else "!="
                    return f"({oc}.len() {op} 0u64)", "bool"
        if isinstance(node, ast.BinOp):
            left, lt = self.expr(node.left)
            right, rt = self.expr(node.right)
            if isinstance(node.op, ast.Div):
                if lt not in ("i64", "f64") or rt not in ("i64", "f64"):
                    raise UnsupportedDraft("unsupported division")
                l = f"({left}.to_f64())" if lt == "i64" else left
                r = f"({right}.to_f64())" if rt == "i64" else right
                return f"({l} / {r})", "f64"
            if isinstance(node.op, ast.Pow):
                if lt not in ("i64", "f64") or rt not in ("i64", "f64") or (lt == "i64" and rt == "i64"):
                    raise UnsupportedDraft("unsupported power operands")
                l = self.as_f64(node.left, left) if lt == "i64" else left
                r = self.as_f64(node.right, right) if rt == "i64" else right
                return f"std.f64.pow({l}, {r})", "f64"
            if isinstance(node.op, ast.Mult) and lt == "str" and rt == "i64":
                count = f"{right}i64" if isinstance(node.right, ast.Constant) and isinstance(node.right.value, int) else right
                return f"(if {count} <= 0 {{ \"\" }} else {{ std.text.repeat({left}, {count}.to_u64()) }})", "str"
            if isinstance(node.op, ast.Mult) and lt == "i64" and rt == "str":
                count = f"{left}i64" if isinstance(node.left, ast.Constant) and isinstance(node.left.value, int) else left
                return f"(if {count} <= 0 {{ \"\" }} else {{ std.text.repeat({right}, {count}.to_u64()) }})", "str"
            if isinstance(node.op, ast.Add) and lt == "str" and rt == "str":
                chunks = []
                self.string_chunks(node.left, chunks)
                self.string_chunks(node.right, chunks)
                return blood_interp(chunks), "str"
            op = self.OPS.get(type(node.op))
            if not op:
                bitwise = {ast.LShift: "<<", ast.RShift: ">>", ast.BitAnd: "&", ast.BitOr: "|", ast.BitXor: "^"}
                if type(node.op) in bitwise:
                    if lt != "i64" or rt != "i64":
                        raise UnsupportedDraft("bitwise operands must be i64")
                    return f"({left} {bitwise[type(node.op)]} {right})", "i64"
                raise UnsupportedDraft("unsupported binary op")
            if lt == rt and lt in ("i64", "f64"):
                return f"({left} {op} {right})", lt
            if lt in ("i64", "f64") and rt in ("i64", "f64") and op in ("+", "-", "*"):
                l = self.as_f64(node.left, left) if lt == "i64" else left
                r = self.as_f64(node.right, right) if rt == "i64" else right
                return f"({l} {op} {r})", "f64"
            raise UnsupportedDraft("unsupported binary operand types")
        if isinstance(node, ast.BoolOp):
            op = "&&" if isinstance(node.op, ast.And) else "||"
            parts = []
            for value in node.values:
                code, btype = self.expr(value)
                if btype != "bool":
                    raise UnsupportedDraft("unsupported boolean operand")
                parts.append(code)
            return "(" + f" {op} ".join(parts) + ")", "bool"
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.In, ast.NotIn)):
            left_code, left_type = self.expr(node.left)
            right_code, right_type = self.expr(node.comparators[0])
            container = right_type if isinstance(right_type, str) else ""
            if container.startswith("map<str, ") and container.endswith(">") and left_type == "str":
                arg = left_code
            elif container.startswith("list<") and container.endswith(">") and left_type == container[5:-1]:
                arg = f"{left_code}.clone()" if left_type == "str" else left_code
            elif container == "str" and left_type == "str":
                arg = left_code
            else:
                raise UnsupportedDraft("unsupported membership test")
            test = f"{right_code}.contains({arg})"
            return (test if isinstance(node.ops[0], ast.In) else f"(!{test})"), "bool"
        if isinstance(node, ast.Compare):
            left_node = node.left
            chunks = []
            prev_code, prev_type = self.expr(left_node)
            prev_node = left_node
            for op, comparator in zip(node.ops, node.comparators):
                sym = self.CMP.get(type(op))
                if not sym:
                    raise UnsupportedDraft("unsupported comparison")
                if isinstance(comparator, ast.Constant) and comparator.value is None:
                    if prev_type == "ip":
                        chunks.append(f"({prev_code} {sym} \"\")")
                        prev_code, prev_type, prev_node = "true", "bool", comparator
                        continue
                    if isinstance(prev_type, str) and (prev_type.startswith("list<") or prev_type.startswith("map<")):
                        sym = "==" if isinstance(op, ast.Eq) else "!="
                        chunks.append(f"({prev_code}.len() {sym} 0u64)")
                        prev_code, prev_type, prev_node = "true", "bool", comparator
                        continue
                    if prev_type == "json":
                        test = f"std.json.Value.is_null({prev_code})"
                        chunks.append(test if isinstance(op, ast.Eq) else f"!{test}")
                        prev_code, prev_type, prev_node = "true", "bool", comparator
                        continue
                    if isinstance(prev_type, str) and prev_type.startswith("option<"):
                        test = f"({prev_code} is .None)"
                        chunks.append(test if isinstance(op, ast.Eq) else f"!{test}")
                        prev_code, prev_type, prev_node = "true", "bool", comparator
                        continue
                    if prev_type != "bool":
                        raise UnsupportedDraft(f"unsupported nil value: {prev_type}")
                    right_code, right_type = "true", "bool"
                else:
                    right_code, right_type = self.expr(comparator)
                if prev_type != right_type:
                    if not ({prev_type, right_type} <= {"i64", "f64"}):
                        raise UnsupportedDraft("comparison type mismatch")
                    if prev_type == "i64" and right_type == "f64":
                        prev_code = self.as_f64(prev_node, prev_code)
                    elif prev_type == "f64" and right_type == "i64":
                        right_code = self.as_f64(comparator, right_code)
                    prev_type = "f64"
                    right_type = "f64"
                chunks.append(f"({prev_code} {sym} {right_code})")
                prev_code, prev_type, prev_node = right_code, right_type, comparator
            return ("(" + " && ".join(chunks) + ")" if len(chunks) > 1 else chunks[0]), "bool"
        if isinstance(node, ast.IfExp):
            cond_code, cond_type = self.expr(node.test)
            if cond_type != "bool":
                raise UnsupportedDraft("if condition is not bool")
            a_code, a_type = self.expr(node.body)
            b_code, b_type = self.expr(node.orelse)
            if a_type != b_type:
                raise UnsupportedDraft("if branch type mismatch")
            return f"(if {cond_code} {{ {a_code} }} else {{ {b_code} }})", a_type
        if isinstance(node, ast.JoinedStr):
            chunks = []
            self.string_chunks(node, chunks)
            return blood_interp(chunks), "str"
        if isinstance(node, ast.Call):
            return self.call(node)
        if isinstance(node, ast.List):
            if not node.elts:
                if isinstance(self.ret, str) and self.ret.startswith("list<"):
                    return f"Vec.new<{blood_type(self.ret[5:-1])}>()", self.ret
                raise UnsupportedDraft("empty list type is unknown")
            parts = [self.expr(element) for element in node.elts]
            inner = parts[0][1]
            if any(btype != inner for _, btype in parts):
                raise UnsupportedDraft("unsupported list element types")
            codes = []
            for (code, _btype), element in zip(parts, node.elts):
                if inner == "str" and not isinstance(element, ast.Constant):
                    code = f"{code}.clone()"
                elif isinstance(inner, str) and inner.startswith(("list<", "map<")) and not isinstance(element, ast.Call):
                    code = f"{code}.clone()"
                codes.append(code)
            return "[" + ", ".join(codes) + "]", f"list<{inner}>"
        if isinstance(node, ast.Dict):
            explicit_map = getattr(node, "_go_map_type", None)
            if not node.keys and explicit_map:
                return f"Map.new<str, {blood_type(explicit_map[9:-1])}>()", explicit_map
            if not node.keys:
                raise UnsupportedDraft("empty map literal type is unknown")
            if explicit_map == "map<str, json_raw>":
                parts = []
                self.go_raw_json_node(node, parts)
                jp = self.fresh("go_rj")
                body = [f"let {jp}: Vec<str> = Vec.new<str>()"] + [f"{jp}.push({part})" for part in parts]
                return "({\n    " + "\n    ".join(body) + f'\n    std.text.join({jp}, "")\n}})', "json_raw"
            entries = []
            inner = None
            for key_node, val_node in zip(node.keys, node.values):
                if key_node is None:
                    raise UnsupportedDraft("dict unpacking is unsupported")
                kc, kt = self.expr(key_node)
                if kt != "str":
                    raise UnsupportedDraft("map key must be str")
                vc, vt = self.expr(val_node)
                if vt not in ("i64", "f64", "bool", "str"):
                    raise UnsupportedDraft("unsupported map value type in draft")
                if inner is None:
                    inner = vt
                elif inner != vt:
                    raise UnsupportedDraft("map value type mismatch")
                kout = f"{kc}.clone()" if not isinstance(key_node, ast.Constant) else kc
                vout = f"{vc}.clone()" if vt == "str" and not isinstance(val_node, ast.Constant) else vc
                entries.append((kout, vout))
            mp = self.fresh("go_dm")
            body = [f"let {mp} = Map.new<str, {blood_type(inner)}>()"]
            for kc, vc in entries:
                body.append(f"{mp}.insert({kc}, {vc})")
            body.append(mp)
            return "({\n    " + "\n    ".join(body) + "\n})", f"map<str, {inner}>"
        if isinstance(node, ast.Tuple):
            if len(node.elts) < 2:
                raise UnsupportedDraft("tuple literals need at least two elements")
            parts = []
            types = []
            for elt in node.elts:
                code, btype = self.expr(elt)
                if not (btype in ("i64", "f64", "str", "bool", "time", "json") or (isinstance(btype, str) and btype.startswith(("list<", "map<", "option<", "struct{", "tuple<")))):
                    raise UnsupportedDraft("unsupported tuple element type")
                if btype == "str" and isinstance(elt, ast.Name):
                    code = f"{code}.clone()"
                elif isinstance(btype, str) and btype.startswith(("list<", "map<")) and isinstance(elt, ast.Name):
                    code = f"{code}.clone()"
                parts.append(code)
                types.append(btype)
            if getattr(node, "_go_struct_type", None):
                return "(" + ", ".join(parts) + ")", node._go_struct_type
            return "(" + ", ".join(parts) + ")", "tuple<" + ", ".join(types) + ">"
        if isinstance(node, ast.Subscript):
            if not isinstance(node.slice, ast.Slice):
                if isinstance(node.value, ast.Name) and node.value.id in self.float_maps:
                    key_code, key_type = self.expr(node.slice)
                    if key_type != "f64":
                        raise UnsupportedDraft("float map key must be f64")
                    out = self.fresh("go_fm")
                    lines = ["({", f"    let {out}: str = \"\""]
                    for fkey, val_code, val_node in self.float_maps[node.value.id]:
                        if not isinstance(val_node, ast.Constant):
                            val_code = f"{val_code}.clone()"
                        lines.append(f"    if ({key_code}) == {fkey} {{ {out} = {val_code} }}")
                    lines.append(f"    {out}")
                    lines.append("})")
                    return "\n".join(lines), "str"
                if isinstance(node.value, ast.Name) and node.value.id in self.constants:
                    int_map = self.constants[node.value.id]
                    if (isinstance(int_map, dict) and int_map
                            and all(isinstance(k, int) and not isinstance(k, bool) for k in int_map)):
                        key_code, key_type = self.expr(node.slice)
                        if key_type != "i64":
                            raise UnsupportedDraft("integer map key must be i64")
                        vals = list(int_map.values())
                        if all(isinstance(v, bool) for v in vals):
                            btype, zero = "bool", "false"
                        elif all(isinstance(v, int) and not isinstance(v, bool) for v in vals):
                            btype, zero = "i64", "0i64"
                        elif all(isinstance(v, float) for v in vals):
                            btype, zero = "f64", "0.0"
                        elif all(isinstance(v, str) for v in vals):
                            btype, zero = "str", '""'
                        else:
                            raise UnsupportedDraft("unsupported integer map constant type")
                        out = self.fresh("go_im")
                        kk = self.fresh("go_ik")
                        lines = ["({", f"    let {kk}: i64 = {key_code}", f"    let {out}: {blood_type(btype)} = {zero}"]
                        for k, v in sorted(int_map.items()):
                            if btype == "bool":
                                lit = "true" if v else "false"
                            elif btype == "i64":
                                lit = f"{v}i64"
                            elif btype == "f64":
                                lit = repr(float(v))
                            else:
                                lit = blood_literal(v) + ".clone()"
                            lines.append(f"    if {kk} == {k}i64 {{ {out} = {lit} }}")
                        lines.append(f"    {out}")
                        lines.append("})")
                        return "\n".join(lines), btype
                if isinstance(node.value, ast.Name) and self.ret == "map<str, str>":
                    raw_map = self.constants.get(node.value.id)
                    if (isinstance(raw_map, dict) and raw_map
                            and all(isinstance(row, dict) and all(isinstance(vv, str) for vv in row.values())
                                    for row in raw_map.values())):
                        key_code, key_type = self.expr(node.slice)
                        if key_type != "str":
                            raise UnsupportedDraft("map key must be str")
                        mcode, _ = self.constant_code(raw_map)
                        tmp = self.fresh("go_nm")
                        return (
                            f"({{ let {tmp} = {mcode}\n"
                            f"    ({tmp}.get(({key_code}).clone()) ?? Map.new<str, str>()).clone()\n"
                            f"}})",
                            "map<str, str>",
                        )
                st = self.struct_table(node.value)
                if st is not None:
                    key_code, key_type = self.expr(node.slice)
                    if key_type != "str":
                        raise UnsupportedDraft("map key must be str")
                    return f"({key_code}).clone()", f"row:{st[0]}"
                base_code, base_type = self.expr(node.value)
                if base_type == "json":
                    key_code, key_type = self.expr(node.slice)
                    if key_type != "str":
                        raise UnsupportedDraft("map key must be str")
                    return f"(std.json.Value.get({base_code}, {key_code}) ?? std.json.Value.Null)", "json"
            if isinstance(node.slice, ast.Slice):
                base_code, base_type = self.expr(node.value)
                if node.slice.step is not None:
                    raise UnsupportedDraft("list slicing is unsupported")
                is_str = base_type == "str"
                is_bytes = base_type == "bytes"
                is_list = isinstance(base_type, str) and base_type.startswith("list<") and base_type.endswith(">")
                if not (is_str or is_bytes or is_list):
                    raise UnsupportedDraft("list slicing is unsupported")
                lo_node, hi_node = node.slice.lower, node.slice.upper
                if self.fails and (lo_node is not None or hi_node is not None):
                    lo_code, lo_type = self.expr(lo_node) if lo_node is not None else ("0i64", "i64")
                    hi_code, hi_type = self.expr(hi_node) if hi_node is not None else (f"{base_code}.len().to_i64()", "i64")
                    if lo_type != "i64" or hi_type != "i64":
                        raise UnsupportedDraft("slice bounds must be i64")
                    lv, hv, nv = self.fresh("go_sl_l"), self.fresh("go_sl_h"), self.fresh("go_sl_n")
                    msg_lo = blood_interp([("text", "runtime error: slice bounds out of range ["), ("expr", lv), ("text", ":]")])
                    msg_hi = blood_interp([("text", "runtime error: slice bounds out of range [:"), ("expr", hv), ("text", "]")])
                    msg_pair = blood_interp([("text", "runtime error: slice bounds out of range ["), ("expr", lv), ("text", ":"), ("expr", hv), ("text", "]")])
                    suffix = "length" if is_str else "capacity"
                    msg_hi_len = blood_interp([("text", "runtime error: slice bounds out of range [:"), ("expr", hv), ("text", "] with " + suffix + " "), ("expr", nv)])
                    lines = [
                        "({",
                        f"    let {lv}: i64 = {lo_code}",
                        f"    let {hv}: i64 = {hi_code}",
                        f"    let {nv}: i64 = {base_code}.len().to_i64()",
                        f"    if {lv} < 0i64 {{ fail PortError.Failed {{ kind: {msg_lo} }} }}",
                        f"    if {hv} < 0i64 {{ fail PortError.Failed {{ kind: {msg_hi} }} }}",
                        f"    if {lv} > {hv} {{ fail PortError.Failed {{ kind: {msg_pair} }} }}",
                        f"    if {hv} > {nv} {{ fail PortError.Failed {{ kind: {msg_hi_len} }} }}",
                        f"    if {lv} > {nv} {{ fail PortError.Failed {{ kind: {msg_pair} }} }}",
                    ]
                    if is_str:
                        lines.append(f"    {base_code}[{lv}.to_u64()..{hv}.to_u64()].clone()")
                    else:
                        lines.append(f"    {base_code}[{lv}.to_u64()..{hv}.to_u64()].to_vec()")
                    lines.append("})")
                    return "\n".join(lines), base_type
                lower = "0u64" if lo_node is None else self.slice_bound(lo_node)
                upper = f"{base_code}.len()" if hi_node is None else self.slice_bound(hi_node)
                if is_str:
                    return f"({base_code}[{lower}..{upper}].clone())", "str"
                if is_bytes:
                    return f"({base_code}[{lower}..{upper}].to_vec())", "bytes"
                return f"({base_code}[{lower}..{upper}].to_vec())", base_type
            base_code, base_type = self.expr(node.value)
            if base_type in ("bytes", "str"):
                index_code, index_type = self.expr(node.slice)
                if index_type != "i64":
                    raise UnsupportedDraft("index must be i64")
                if self.fails:
                    iv, nv = self.fresh("go_ix_i"), self.fresh("go_ix_n")
                    msg_neg = blood_interp([("text", "runtime error: index out of range ["), ("expr", iv), ("text", "]")])
                    msg_hi = blood_interp([("text", "runtime error: index out of range ["), ("expr", iv), ("text", "] with length "), ("expr", nv)])
                    access = f"{base_code}.byte({iv}.to_u64()).to_i64()" if base_type == "str" else f"{base_code}[{iv}.to_u64()].to_i64()"
                    return (
                        f"({{\n    let {iv}: i64 = {index_code}\n    let {nv}: i64 = {base_code}.len().to_i64()\n"
                        f"    if {iv} < 0i64 {{ fail PortError.Failed {{ kind: {msg_neg} }} }}\n"
                        f"    if {iv} >= {nv} {{ fail PortError.Failed {{ kind: {msg_hi} }} }}\n"
                        f"    {access}\n}})",
                        "i64",
                    )
                if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, int) and not isinstance(node.slice.value, bool) and node.slice.value < 0 and base_type == "str":
                    raise UnsupportedDraft("negative str index")
                if base_type == "bytes":
                    if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, int) and not isinstance(node.slice.value, bool):
                        index_code = f"{node.slice.value}u64"
                    else:
                        index_code = f"{index_code}.to_u64()"
                    return f"({base_code}[{index_code}].to_i64())", "i64"
                if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, int) and not isinstance(node.slice.value, bool) and node.slice.value < 0:
                    raise UnsupportedDraft("negative str index")
                index_code = f"{node.slice.value}u64" if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, int) and not isinstance(node.slice.value, bool) else f"{index_code}.to_u64()"
                return f"({base_code}.byte({index_code}).to_i64())", "i64"
            if isinstance(base_type, str) and base_type.startswith("map<str, ") and base_type.endswith(">"):
                key_code, key_type = self.expr(node.slice)
                if key_type != "str":
                    raise UnsupportedDraft("map key must be str")
                inner = base_type[9:-1]
                if inner.startswith("list<") and inner.endswith(">"):
                    sub = inner[5:-1]
                    if sub not in ("i64", "f64", "bool", "str"):
                        raise UnsupportedDraft("unsupported map subscript type")
                    zero = f"Vec.new<{blood_type(sub)}>()"
                    return f"({base_code}.get({key_code}) ?? {zero}).clone()", inner
                zero = {"i64": "0", "f64": "0.0", "bool": "false", "str": "\"\""}.get(inner)
                if zero is None:
                    raise UnsupportedDraft("unsupported map subscript type")
                if inner.startswith("map<str, ") and inner.endswith(">"):
                    sub_inner = inner[9:-1]
                    return f"({base_code}.get({key_code}) ?? Map.new<str, {blood_type(sub_inner)}>()).clone()", inner
                if inner.startswith("map<") and inner.endswith(">"):
                    return f"({base_code}.get({key_code}) ?? Map.new<str, str>()).clone()", inner
                if inner == "str":
                    return f"({base_code}.get({key_code}) ?? {zero}).clone()", inner
                return f"({base_code}.get({key_code}) ?? {zero})", inner
            parts = tuple_parts(base_type)
            if parts is not None:
                if not isinstance(node.value, ast.Name) or not (isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, int) and not isinstance(node.slice.value, bool)):
                    raise UnsupportedDraft("tuple index must be a constant integer on a parameter")
                index = node.slice.value
                if not 0 <= index < len(parts):
                    raise UnsupportedDraft("tuple index out of range")
                part_type = parts[index]
                code = f"{base_code}.{index}"
                if part_type == "str":
                    code = f"{code}.clone()"
                return code, part_type
            if not (base_type.startswith("list<") and base_type.endswith(">")):
                raise UnsupportedDraft("unsupported subscript target")
            negative = (
                isinstance(node.slice, ast.Constant)
                and isinstance(node.slice.value, int)
                and not isinstance(node.slice.value, bool)
                and node.slice.value < 0
            ) or (
                isinstance(node.slice, ast.UnaryOp)
                and isinstance(node.slice.op, ast.USub)
                and isinstance(node.slice.operand, ast.Constant)
                and isinstance(node.slice.operand.value, int)
                and not isinstance(node.slice.operand.value, bool)
            )
            if negative:
                raise UnsupportedDraft("negative list index")
            index_code, index_type = self.expr(node.slice)
            if index_type != "i64":
                raise UnsupportedDraft("list index must be i64")
            inner = base_type[5:-1]
            if self.fails:
                iv, nv = self.fresh("go_ix_i"), self.fresh("go_ix_n")
                msg_neg = blood_interp([("text", "runtime error: index out of range ["), ("expr", iv), ("text", "]")])
                msg_hi = blood_interp([("text", "runtime error: index out of range ["), ("expr", iv), ("text", "] with length "), ("expr", nv)])
                access = f"{base_code}[{iv}.to_u64()].clone()" if inner == "str" else f"{base_code}[{iv}.to_u64()]"
                return (
                    f"({{\n    let {iv}: i64 = {index_code}\n    let {nv}: i64 = {base_code}.len().to_i64()\n"
                    f"    if {iv} < 0i64 {{ fail PortError.Failed {{ kind: {msg_neg} }} }}\n"
                    f"    if {iv} >= {nv} {{ fail PortError.Failed {{ kind: {msg_hi} }} }}\n"
                    f"    {access}\n}})",
                    inner,
                )
            if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, int) and not isinstance(node.slice.value, bool):
                index_code = f"{node.slice.value}u64"
            else:
                index_code = f"{index_code}.to_u64()"
            if inner == "str":
                return f"({base_code}[{index_code}].clone())", "str"
            return f"({base_code}[{index_code}])", inner
        raise UnsupportedDraft(f"unsupported expression {type(node).__name__}")

    def string_chunks(self, node, chunks):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and safe_str(node.value):
            chunks.append(("text", node.value))
            return
        if isinstance(node, ast.Name) and node.id in self.constants and isinstance(self.constants[node.id], str) and safe_str(self.constants[node.id]):
            chunks.append(("text", self.constants[node.id]))
            return
        if isinstance(node, ast.JoinedStr):
            for value in node.values:
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    chunks.append(("text", value.value))
                elif isinstance(value, ast.FormattedValue) and value.format_spec is None and value.conversion in (-1, 115):
                    code, btype = self.expr(value.value)
                    if btype not in ("i64", "f64", "str", "bool"):
                        raise UnsupportedDraft("unsupported f-string value")
                    chunks.append(("expr", code))
                else:
                    raise UnsupportedDraft("unsupported f-string part")
            return
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            self.string_chunks(node.left, chunks)
            self.string_chunks(node.right, chunks)
            return
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "str" and len(node.args) == 1 and not node.keywords:
            code, btype = self.expr(node.args[0])
            if btype == "i64":
                chunks.append(("expr", code))
                return
            full_code, full_type = self.expr(node)
            if full_type != "str":
                raise UnsupportedDraft("str() conversion supports i64 only")
            chunks.append(("expr", full_code))
            return
        code, btype = self.expr(node)
        if btype != "str":
            raise UnsupportedDraft("string concatenation needs str operands")
        chunks.append(("expr", code))

    def closure_bind(self, node, arg_codes=None):
        closure = getattr(node, "go_closure", None) or node
        params = list(getattr(closure, "go_closure_params", []) or [])
        if arg_codes is None:
            arg_codes = [self.expr(arg) for arg in node.args]
        if len(params) != len(arg_codes):
            raise UnsupportedDraft("closure argument count mismatch")
        mapping = {}
        binds = []
        for (pname, ptype_text), (code, btype) in zip(params, arg_codes):
            if btype in ("str", "bytes") or (isinstance(btype, str) and btype.startswith(("list<", "map<"))):
                code = f"{code}.clone()"
            ptype = go_blood_type(ptype_text) or btype
            if ptype != btype and not ({ptype, btype} <= {"i64", "f64"}):
                raise UnsupportedDraft("closure parameter type mismatch")
            if ptype == "f64" and btype == "i64":
                code = f"({code}.to_f64())"
            fresh = self.fresh("go_cl")
            mapping[pname] = fresh
            binds.append((fresh, ptype, code))
        body = copy.deepcopy(getattr(closure, "go_closure_body", []))
        module = ast.Module(body=body, type_ignores=[])
        for sub in ast.walk(module):
            if isinstance(sub, ast.Name) and sub.id in mapping:
                sub.id = mapping[sub.id]
        return body, binds, getattr(closure, "go_closure_ret", "").strip()

    def inline_closure_expr(self, node, arg_codes=None):
        body, binds, ret_text = self.closure_bind(node, arg_codes=arg_codes)
        ret_btype = go_return_blood_type(ret_text) if ret_text else None
        if ret_btype is None:
            raise UnsupportedDraft("unsupported closure return type")
        saved_types = dict(self.types)
        saved_declared = set(self.declared)
        saved_ret = self.ret
        try:
            lines = ["({" ]
            for fresh, ptype, code in binds:
                self.types[fresh] = ptype
                self.declared.add(fresh)
                lines.append(f"    let {fresh}: {blood_type(ptype)} = {code}")
            self.ret = ret_btype
            ret_var = None
            default_code = None
            has_early = any(isinstance(sub, ast.Return) for st in body[:-1] for sub in ast.walk(st))
            if has_early and body and isinstance(body[-1], ast.Return) and body[-1].value is not None:
                ret_var = self.fresh("go_ret")
                default_code, _ = self.expr(body[-1].value)
                body = self.rewrite_closure_returns(body[:-1], ret_var)
                self.declared.add(ret_var)
                self.types[ret_var] = ret_btype
                lines.append(f"    let {ret_var}: {blood_type(ret_btype)} = {default_code}")
                body = list(body) + [ast.Return(value=ast.Name(id=ret_var, ctx=ast.Load()))]
            items = self.block(body)
            for _kind, text in items:
                lines.extend("    " + line for line in text.splitlines())
            lines.append("})")
            return "\n".join(lines), ret_btype
        finally:
            self.types = saved_types
            self.declared = saved_declared
            self.ret = saved_ret

    def rewrite_closure_returns(self, stmts, ret_var, in_loop=False):
        out = []
        index = 0
        while index < len(stmts):
            st = stmts[index]
            if isinstance(st, ast.Return):
                if st.value is None:
                    raise UnsupportedDraft("unsupported closure early return")
                out.append(ast.Assign(targets=[ast.Name(id=ret_var, ctx=ast.Store())], value=st.value))
                if in_loop:
                    out.append(ast.Break())
                return out
            if isinstance(st, ast.If):
                has_ret = any(isinstance(sub, ast.Return) for branch in (st.body, st.orelse) for sub in branch)
                st.body = self.rewrite_closure_returns(st.body, ret_var, in_loop)
                if st.orelse:
                    st.orelse = self.rewrite_closure_returns(st.orelse, ret_var, in_loop)
                elif not in_loop and has_ret and index + 1 < len(stmts):
                    st.orelse = self.rewrite_closure_returns(stmts[index + 1:], ret_var, in_loop)
                    out.append(st)
                    return out
                out.append(st)
                if not in_loop and has_ret:
                    return out
                index += 1
                continue
            if isinstance(st, (ast.For, ast.While)):
                has_ret = any(isinstance(sub, ast.Return) for sub in ast.walk(ast.Module(body=st.body, type_ignores=[])))
                if has_ret:
                    if not in_loop and index + 1 < len(stmts):
                        raise UnsupportedDraft("closure loop early return with trailing code")
                    st.body = self.rewrite_closure_returns(st.body, ret_var, True)
                else:
                    st.body = self.rewrite_closure_returns(st.body, ret_var, in_loop)
                if getattr(st, "orelse", None):
                    st.orelse = self.rewrite_closure_returns(st.orelse, ret_var, in_loop)
            out.append(st)
            index += 1
        return out

    def closure_void_lines(self, stmts):
        out = []
        body = list(stmts)
        index = 0
        while index < len(body):
            st = body[index]
            if isinstance(st, ast.Return):
                if st.value is not None:
                    raise UnsupportedDraft("unsupported closure return value")
                return out
            if (isinstance(st, ast.If) and not st.orelse and len(st.body) == 1
                    and isinstance(st.body[0], ast.Return) and st.body[0].value is None):
                cond, cond_type = self.expr(st.test)
                if cond_type != "bool":
                    raise UnsupportedDraft("if condition is not bool")
                rest = self.closure_void_lines(body[index + 1:])
                inner = "\n".join("    " + line for line in rest) if rest else "    let _: bool = true"
                out.append(f"if !({cond}) {{\n{inner}\n}}")
                return out
            if isinstance(st, ast.If):
                if any(isinstance(sub, ast.Return) for sub in ast.walk(ast.Module(body=st.body + st.orelse, type_ignores=[]))):
                    raise UnsupportedDraft("unsupported closure return branch")
            out.append("\n".join(self._stmt_lines([st])))
            index += 1
        return out

    def inline_closure_stmt(self, node):
        body, binds, ret_text = self.closure_bind(node)
        if ret_text and go_return_blood_type(ret_text) is not None:
            code, _btype = self.inline_closure_expr(node)
            return f"let _ = {code}"
        saved_types = dict(self.types)
        saved_declared = set(self.declared)
        try:
            lines = []
            for fresh, ptype, code in binds:
                self.types[fresh] = ptype
                self.declared.add(fresh)
                lines.append(f"let {fresh}: {blood_type(ptype)} = {code}")
            lines.extend(self.closure_void_lines(body))
            return "\n".join(lines) if lines else "let _: bool = true"
        finally:
            self.types = saved_types
            self.declared = saved_declared

    def regex_match_code(self, pattern, arg_node):
        ac, at = self.expr(arg_node)
        if at != "str":
            raise UnsupportedDraft("regex MatchString needs str")
        pfx = self.fresh("go_rx")
        matched = match_pattern(pattern, self, ac, pfx)
        if matched is not None:
            return matched
        simple_matcher = _rx_simple_class_match(pattern, ac, pfx)
        if simple_matcher is not None:
            return simple_matcher, "bool"
        m_ = pfx + "_m"
        return (
            f"({{ let {m_}: regex.PcreMatcher = try {{ regex.compile_pcre({blood_literal(pattern)})? }} catch {{ regex.Refused {{ .. }} => fail PortError.Failed {{ kind: \"regexp: Compile failed\" }} }}; {m_}.is_match(({ac}).clone()) }})",
            "bool",
        )

    def go_time_format_code(self, base_code, layout):
        tokens = [("2006", "y4"), ("000", "ms3"), ("15", "h2"), ("04", "mi2"),
                  ("05", "s2"), ("01", "mo2"), ("02", "d2")]
        template_parts = []
        used = set()
        i = 0
        while i < len(layout):
            matched = None
            for tok, field in tokens:
                if layout.startswith(tok, i):
                    matched = (tok, field)
                    break
            if matched is not None:
                template_parts.append("\x00" + matched[1] + "\x00")
                used.add(matched[1])
                i += len(matched[0])
            else:
                ch = layout[i]
                if ch in "$\\\"\n\r\t":
                    template_parts.append("$$" if ch == "$" else ("\\" + ch if ch in "\\\"\n\r\t" else ch))
                else:
                    template_parts.append(ch)
                i += 1
        if not used:
            return None
        v = self.fresh("go_tf")
        template = "".join(template_parts)
        for field in used:
            template = template.replace("\x00" + field + "\x00", "${" + v + "_" + field + "}")
        lines = [
            f"({{ let {v}_ns: i64 = ({base_code})",
            f"    let {v}_secs: i64 = if {v}_ns >= 0i64 {{ {v}_ns / 1000000000i64 }} else {{ ({v}_ns - 999999999i64) / 1000000000i64 }}",
            f"    let {v}_rem: i64 = {v}_ns - {v}_secs * 1000000000i64",
            f"    let {v}_days: i64 = if {v}_secs >= 0i64 {{ {v}_secs / 86400i64 }} else {{ ({v}_secs - 86399i64) / 86400i64 }}",
            f"    let {v}_sod: i64 = {v}_secs - {v}_days * 86400i64",
            f"    let {v}_h: i64 = {v}_sod / 3600i64",
            f"    let {v}_mi: i64 = ({v}_sod % 3600i64) / 60i64",
            f"    let {v}_s: i64 = {v}_sod % 60i64",
            f"    let {v}_ms: i64 = {v}_rem / 1000000i64",
        ]
        for field in ("y4", "mo2", "d2"):
            if field not in used:
                continue
            civil_field = {"y4": "y", "mo2": "m", "d2": "d"}[field]
            expr = time_civil_from_ns_expr(f"{v}_ns", civil_field, v + "_" + civil_field).replace("\n", "\n    ")
            lines.append(f"    let {v}_{civil_field}: i64 = {expr}")
        def emit_pad(name, var, width):
            if width == 1:
                lines.append(f'    let {name}: str = "${{{var}}}"')
                return
            lines.append(f'    let {name}: str = ""')
            parts = []
            for k in range(1, width):
                lim = 10 ** k
                zeros = "0" * (width - k)
                kw = "if" if k == 1 else "else if"
                parts.append(f'{kw} {var} < {lim}i64 {{ {name} = "{zeros}${{{var}}}" }}')
            parts.append(f'else {{ {name} = "${{{var}}}" }}')
            lines.append("    " + " ".join(parts))
        pads = {
            "y4": (f"{v}_y", 4),
            "mo2": (f"{v}_m", 2),
            "d2": (f"{v}_d", 2),
            "h2": (f"{v}_h", 2),
            "mi2": (f"{v}_mi", 2),
            "s2": (f"{v}_s", 2),
            "ms3": (f"{v}_ms", 3),
        }
        for field, (var, width) in pads.items():
            if field in used:
                emit_pad(f"{v}_{field}", var, width)
        lines.append('    "' + template + '"')
        lines.append("})")
        return "\n".join(lines), "str"

    def regex_replace_func_code(self, pat_code, sc, closure_node, pfx):
        s_, m_, o_, pos_, done_ = pfx+"_s", pfx+"_m", pfx+"_o", pfx+"_p", pfx+"_d"
        mv, rep = pfx+"_mv", pfx+"_rep"
        rep_code, rep_type = self.inline_closure_expr(closure_node, arg_codes=[(mv, "str")])
        if rep_type != "str":
            raise UnsupportedDraft("regex ReplaceAllStringFunc closure must return str")
        rep_indented = rep_code.replace("\n", "\n                        ")
        lines = [
            f"({{ let {s_}: str = ({sc}).clone()",
            f"    let {m_}: regex.PcreMatcher = try {{ regex.compile_pcre(({pat_code}).clone())? }} catch {{ regex.Refused {{ .. }} => fail PortError.Failed {{ kind: \"regexp: Compile failed\" }} }}",
            f"    let {o_}: str = \"\"",
            f"    let {pos_}: u64 = 0u64",
            f"    let {done_}: bool = false",
            f"    let {pfx}_ne: bool = false",
            f"    while {pos_} <= {s_}.len() && !{done_} {{",
            f"        match {m_}.captures_at({s_}.clone(), {pos_}) {{",
            f"            .Some(rx_groups) => {{",
            f"                if rx_groups.len() > 0u64 {{ match rx_groups[0u64] {{",
            f"                    .Some(sp) => {{ if sp.lo < {pos_} {{ {done_} = true }} else {{",
            f"                        if sp.lo == sp.hi && {pfx}_ne && sp.lo == {pos_} {{",
            f"                            if {pos_} < {s_}.len() {{ {o_}.push({s_}[{pos_}..({pos_} + 1u64)].clone()); {pos_} = {pos_} + 1u64; {pfx}_ne = false }} else {{ {done_} = true }}",
            f"                        }} else {{",
            f"                            {o_}.push({s_}[{pos_}..sp.lo].clone())",
            f"                            let {mv}: str = {s_}[sp.lo..sp.hi].clone()",
            f"                            let {rep}: str = {rep_indented}",
            f"                            {o_}.push({rep}.clone())",
            f"                            if sp.lo == sp.hi {{",
            f"                                if sp.hi < {s_}.len() {{ {o_}.push({s_}[sp.hi..(sp.hi + 1u64)].clone()); {pos_} = sp.hi + 1u64; {pfx}_ne = false }} else {{ {pos_} = {s_}.len() + 1u64; {pfx}_ne = false }}",
            f"                            }} else {{ {pos_} = sp.hi; {pfx}_ne = true }}",
            f"                        }}",
            f"                    }} }}",
            f"                    .None => {{ {done_} = true }}",
            f"                }} }} else {{ {done_} = true }}",
            f"            }}",
            f"            .None => {{ {done_} = true }}",
            f"        }}",
            f"    }}",
            f"    if {pos_} <= {s_}.len() {{ {o_}.push({s_}[{pos_}..].clone()) }}",
            f"    {o_}",
            f"}})",
        ]
        return "\n".join(lines), "str"

    def regex_replace_generic_code(self, pat_code, sc, rc, repl_node, pfx):
        m_, s_, r_, o_, pos_, done_, pref_ = pfx+"_m", pfx+"_s", pfx+"_r", pfx+"_o", pfx+"_p", pfx+"_d", pfx+"_rest"
        lines = [
            f"({{ let {s_}: str = ({sc}).clone()",
            f"    let {r_}: str = ({rc}).clone()",
            f"    let {m_}: regex.PcreMatcher = try {{ regex.compile_pcre(({pat_code}).clone())? }} catch {{ regex.Refused {{ .. }} => fail PortError.Failed {{ kind: \"regexp: Compile failed\" }} }}",
            f"    let {o_}: str = \"\"",
            f"    let {pos_}: u64 = 0u64",
            f"    let {done_}: bool = false",
            f"    let {pfx}_ne: bool = false",
            f"    while {pos_} <= {s_}.len() && !{done_} {{",
            f"        match {m_}.captures_at({s_}.clone(), {pos_}) {{",
            f"            .Some(rx_groups) => {{",
            f"                if rx_groups.len() > 0u64 {{ match rx_groups[0u64] {{",
            f"                    .Some(sp) => {{ if sp.lo < {pos_} {{ {done_} = true }} else {{",
            f"                        if sp.lo == sp.hi && {pfx}_ne && sp.lo == {pos_} {{",
            f"                            if {pos_} < {s_}.len() {{ {o_}.push({s_}[{pos_}..({pos_} + 1u64)].clone()); {pos_} = {pos_} + 1u64; {pfx}_ne = false }} else {{ {done_} = true }}",
            f"                        }} else {{",
            f"                            {o_}.push({s_}[{pos_}..sp.lo].clone())",
            f"                            {o_}.push({r_}.clone())",
            f"                            if sp.lo == sp.hi {{",
            f"                                if sp.hi < {s_}.len() {{ {o_}.push({s_}[sp.hi..(sp.hi + 1u64)].clone()); {pos_} = sp.hi + 1u64; {pfx}_ne = false }} else {{ {pos_} = {s_}.len() + 1u64; {pfx}_ne = false }}",
            f"                            }} else {{ {pos_} = sp.hi; {pfx}_ne = true }}",
            f"                        }}",
            f"                    }} }}",
            f"                    .None => {{ {done_} = true }}",
            f"                }} }} else {{ {done_} = true }}",
            f"            }}",
            f"            .None => {{ {done_} = true }}",
            f"        }}",
            f"    }}",
            f"    if {pos_} <= {s_}.len() {{ {o_}.push({s_}[{pos_}..].clone()) }}",
            f"    {o_}\n}})",
        ]
        # handle static replacement expansion for $N / ${N}
        import ast as _ast
        if isinstance(repl_node, _ast.Constant) and isinstance(repl_node.value, str):
            text = repl_node.value
            # simpler: build expansion logic replacing push_str(r_...) line
            segs = []
            i = 0
            while i < len(text):
                if text[i] == "$":
                    if i+1 < len(text) and text[i+1] == "$":
                        segs.append(("lit", "$")); i += 2; continue
                    j = i+1
                    if j < len(text) and text[j] == "{":
                        k = text.find("}", j)
                        if k > j and text[j+1:k].isdigit():
                            segs.append(("grp", int(text[j+1:k]))); i = k+1; continue
                    k = j
                    while k < len(text) and text[k].isdigit():
                        k += 1
                    if k > j:
                        segs.append(("grp", int(text[j:k]))); i = k; continue
                    segs.append(("lit", "$")); i += 1
                else:
                    k = i
                    while k < len(text) and text[k] != "$":
                        k += 1
                    segs.append(("lit", text[i:k])); i = k
            if any(kind == "grp" for kind, _ in segs):
                exp_lines = [f"                        let rx_rep: str = \"\""]
                for kind, val in segs:
                    if kind == "lit":
                        exp_lines.append(f"                        rx_rep.push({blood_literal(val)})")
                    else:
                        exp_lines.append(f"                        if rx_groups.len() > {val}u64 {{ match rx_groups[{val}u64] {{ .Some(gsp) => rx_rep.push({s_}[gsp.lo..gsp.hi].clone()), .None => {{}} }} }}")
                exp_lines.append(f"                        {o_}.push(rx_rep.clone())")
                old_line = f"                        {o_}.push({r_}.clone())"
                lines = [l for l in lines if l != old_line]
                idx = next(i for i, l in enumerate(lines) if l.startswith(f"                        {o_}.push({s_}[{pos_}..sp.lo]"))
                lines = lines[:idx+1] + exp_lines + lines[idx+1:]
        return "\n".join(lines), "str"

    def regex_replace_code(self, pattern, src_node, repl_node):
        sc, st = self.expr(src_node)
        rc, rt = self.expr(repl_node)
        if st != "str" or rt != "str":
            raise UnsupportedDraft("regex ReplaceAllString needs str")
        pfx = self.fresh("go_rr")
        matched = replace_pattern(pattern, self, sc, rc, pfx)
        if matched is not None:
            return matched
        if not any(ch in pattern for ch in ".\\*+?()[]{}|^$"):
            return f"std.text.replace(({sc}).clone(), {blood_literal(pattern)}, ({rc}).clone())", "str"
        return self.regex_replace_generic_code(blood_literal(pattern), sc, rc, repl_node, pfx)
