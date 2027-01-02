"""Go standard-library call handlers (system/path/process basics)."""
import ast
import json
import copy
import types
from blood_anything_lib.languages.py_common import (UnsupportedDraft, blood_interp, signed_int_literal, http_parse_time_expr, time_ns_from_civil_expr, time_civil_from_ns_expr)
from blood_anything_lib.languages.go_regex_handlers import (find_pattern, match_pattern, replace_pattern)
from blood_anything_lib.languages.go_regex import (_rx_byte_cond, _rx_parse_class, _rx_tokens, _rx_simple_class_match)
from blood_anything_lib.languages.go_types import (go_blood_type, go_return_blood_type)
from blood_anything_lib.recorders.common import (blood_default_literal, blood_literal, blood_type, normalize_structured, option_inner, safe_str, tuple_parts, type_name)


class PyCallGoSystemMixin:
    def _call_go_system(self, node, name):
        if name == "LoadLocation" and len(node.args) == 1 and not node.keywords:
            ac, at = self.expr(node.args[0])
            if at != "str":
                raise UnsupportedDraft("LoadLocation needs str")
            self.needs.add("std.sys.Fs")
            pfx = self.fresh("go_lz")
            nm, ok, path, _st = pfx+"_name", pfx+"_ok", pfx+"_path", pfx+"_st"
            return (
                f"({{ let {nm}: str = ({ac}).clone()\n"
                f"    let {ok}: bool = false\n"
                f"    if {nm} == \"\" || {nm} == \"UTC\" || {nm} == \"Local\" {{ {ok} = true }}\n"
                f"    else {{\n"
                f"        if !std.text.starts_with({nm}, \"/\") && !std.text.contains({nm}, \"..\") && !std.text.contains({nm}, \"\\\\\") {{\n"
                f"            let {path}: str = std.path.join_in(std.path.PathFlavor.Posix, \"/usr/share/zoneinfo\", {nm})\n"
                f"            {ok} = try {{ let {_st} = std.sys.Fs.stat({path})?; true }} catch {{ std.sys.IoError {{ .. }} => false }}\n"
                f"        }}\n"
                f"    }}\n"
                f"    (0i64, {ok})\n"
                f"}})",
                "tuple<i64, bool>",
            )
        if name == "__go_inline_closure" and hasattr(node, "go_closure"):
            return self.inline_closure_expr(node)
        if name == "__go_typed_list" and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str) and not node.keywords:
            go_type = node.args[0].value
            anon_fields = getattr(node, "_anon_struct_fields", None)
            if anon_fields:
                elements = node.args[1:]
                if not elements:
                    return "Vec.new<Map<str, str>>()", "list<map<str, str>>"
                evaluated = []
                inner = None
                for element in elements:
                    if not isinstance(element, ast.List) or len(element.elts) != len(anon_fields):
                        raise UnsupportedDraft("unsupported Go struct slice element")
                    vals = []
                    for val in element.elts:
                        vc, vt = self.expr(val)
                        if vt not in ("i64", "f64", "bool", "str"):
                            raise UnsupportedDraft("unsupported Go struct slice field type")
                        if inner is None:
                            inner = vt
                        elif inner != vt:
                            raise UnsupportedDraft("mixed Go struct slice field types")
                        vals.append((vc, vt))
                    evaluated.append(vals)
                outer = self.fresh("go_sl")
                lines = [f"({{\n    let {outer} = Vec.new<Map<str, {blood_type(inner)}>>()"]
                for vals in evaluated:
                    row = self.fresh("go_sr")
                    lines.append(f"    let {row} = Map.new<str, {blood_type(inner)}>()")
                    for field, (vc, vt) in zip(anon_fields, vals):
                        if vt == "str":
                            vc = f"{vc}.clone()"
                        lines.append(f"    {row}.insert({blood_literal(field)}, {vc})")
                    lines.append(f"    {outer}.push({row})")
                lines.append(f"    {outer}\n}})")
                return "\n".join(lines), f"list<map<str, {inner}>>"
            if go_type.startswith("[]*"):
                btype = "list<json>"
            else:
                btype = go_blood_type(go_type)
            if btype == "bytes":
                if not node.args[1:]:
                    return "Vec.new<u8>()", "bytes"
                var = self.fresh("go_tl")
                lines = [f"({{\n    let {var} = Vec.new<u8>()"]
                for element in node.args[1:]:
                    code, etype = self.expr(element)
                    if etype != "i64":
                        raise UnsupportedDraft("Go byte literal element type mismatch")
                    lines.append(f"    {var}.push(({code}).to_u8())")
                lines.append(f"    {var}\n}})")
                return "\n".join(lines), "bytes"
            if not (isinstance(btype, str) and btype.startswith("list<") and btype.endswith(">")):
                if go_type.startswith("[]") and node.args[1:]:
                    parts = [self.expr(el) for el in node.args[1:]]
                    inner = parts[0][1]
                    if inner not in ("i64", "f64", "str", "bool") or any(t != inner for _, t in parts):
                        raise UnsupportedDraft("unsupported Go slice type")
                    var = self.fresh("go_tl")
                    lines = [f"({{\n    let {var} = Vec.new<{blood_type(inner)}>()"]
                    for (code, _t), element in zip(parts, node.args[1:]):
                        if inner == "str" and not isinstance(element, ast.Constant):
                            code = f"{code}.clone()"
                        lines.append(f"    {var}.push({code})")
                    lines.append(f"    {var}\n}})")
                    return "\n".join(lines), f"list<{inner}>"
                raise UnsupportedDraft("unsupported Go slice type")
            inner = btype[5:-1]
            if not node.args[1:]:
                return f"Vec.new<{blood_type(inner)}>()", btype
            var = self.fresh("go_tl")
            lines = [f"({{\n    let {var} = Vec.new<{blood_type(inner)}>()"]
            for element in node.args[1:]:
                code, etype = self.expr(element)
                if etype != inner:
                    raise UnsupportedDraft("Go slice literal element type mismatch")
                if inner == "str" and not isinstance(element, ast.Constant):
                    code = f"{code}.clone()"
                elif isinstance(inner, str) and inner.startswith(("list<", "map<")) and not isinstance(element, ast.Call):
                    code = f"{code}.clone()"
                lines.append(f"    {var}.push({code})")
            lines.append(f"    {var}\n}})")
            return "\n".join(lines), btype
        if name == "__go_slice_conv" and len(node.args) == 2 and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str) and not node.keywords:
            go_type = node.args[0].value
            btype = go_blood_type(go_type)
            source = node.args[1]
            if isinstance(source, ast.Constant) and source.value is None:
                if btype == "bytes":
                    return "Vec.new<u8>()", "bytes"
                if isinstance(btype, str) and btype.startswith("list<") and btype.endswith(">"):
                    return f"Vec.new<{blood_type(btype[5:-1])}>()", btype
                raise UnsupportedDraft("unsupported Go slice type")
            if btype == "bytes":
                code, stype = self.expr(source)
                if stype == "bytes":
                    return f"{code}.clone()", "bytes"
                if go_type in ("[]byte", "[]uint8") and stype == "str":
                    return f"std.bytes.of_str({code})", "bytes"
                raise UnsupportedDraft("unsupported Go byte conversion")
            if not (isinstance(btype, str) and btype.startswith("list<") and btype.endswith(">")):
                raise UnsupportedDraft("unsupported Go slice type")
            inner = btype[5:-1]
            code, stype = self.expr(source)
            if stype == btype:
                return f"{code}.clone()", btype
            if go_type == "[]rune" and stype == "str":
                return self.expr(ast.Call(func=ast.Name(id="__go_runes", ctx=ast.Load()), args=[source], keywords=[]))
            raise UnsupportedDraft("unsupported Go slice conversion")
        if name in ("__go_utf8_count_str", "__go_utf8_valid_str") and len(node.args) == 1 and not node.keywords:
            c, t = self.expr(node.args[0])
            if t != "str":
                raise UnsupportedDraft("utf8 helper needs str")
            if name == "__go_utf8_count_str":
                return f"std.text.char_count({c}).to_i64()", "i64"
            return f"try {{ let _ = std.text.from_utf8(std.bytes.of_str({c}))?; true }} catch {{ std.Malformed {{ .. }} => false }}", "bool"
        if name in ("__go_utf8_count_bytes", "__go_utf8_valid_bytes") and len(node.args) == 1 and not node.keywords:
            c, t = self.expr(node.args[0])
            if t != "bytes":
                raise UnsupportedDraft("utf8 bytes helper needs bytes")
            if name == "__go_utf8_count_bytes":
                return f"std.text.char_count(std.text.from_utf8_lossy({c})).to_i64()", "i64"
            return f"try {{ let _ = std.text.from_utf8(({c}).clone())?; true }} catch {{ std.Malformed {{ .. }} => false }}", "bool"
        if name == "__go_path_identity" and len(node.args) == 1 and not node.keywords:
            c, t = self.expr(node.args[0])
            if t != "str":
                raise UnsupportedDraft("path helper needs str")
            return f"({c}).clone()", "str"
        if name == "__go_path_is_abs" and len(node.args) == 1 and not node.keywords:
            c, t = self.expr(node.args[0])
            if t != "str":
                raise UnsupportedDraft("filepath.IsAbs needs str")
            return f"std.path.is_abs_in(std.path.PathFlavor.Posix, {c})", "bool"
        if name == "__go_sscanf_ints" and len(node.args) == 3 and not node.keywords:
            ac, at = self.expr(node.args[0])
            if at != "str" or not (isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str)) or not (isinstance(node.args[2], ast.Constant) and isinstance(node.args[2].value, str)):
                raise UnsupportedDraft("fmt.Sscanf needs str and variable names")
            n1, n2 = node.args[1].value, node.args[2].value
            v = self.fresh("go_sc")
            s_ = v+"_s"
            lines = [
                f"({{ let {s_}: str = ({ac}).clone()",
                f"    let {v}_ok: bool = false",
                f"    let {v}_i: i64 = 0i64",
                f"    let {v}_v1: i64 = 0i64",
                f"    let {v}_v2: i64 = 0i64",
                f"    let {v}_d: i64 = 0i64",
                f"    while {v}_i < {s_}.len().to_i64() && {s_}.byte({v}_i.to_u64()).to_i64() >= 48i64 && {s_}.byte({v}_i.to_u64()).to_i64() <= 57i64 {{ {v}_v1 = {v}_v1 * 10i64 + ({s_}.byte({v}_i.to_u64()).to_i64() - 48i64); {v}_d = {v}_d + 1i64; {v}_i = {v}_i + 1i64 }}",
                f"    if {v}_d > 0i64 && {v}_i < {s_}.len().to_i64() && {s_}.byte({v}_i.to_u64()).to_i64() == 120i64 {{",
                f"        {v}_i = {v}_i + 1i64",
                f"        let {v}_st: i64 = {v}_i",
                f"        let {v}_d2: i64 = 0i64",
                f"        while {v}_i < {s_}.len().to_i64() && {s_}.byte({v}_i.to_u64()).to_i64() >= 48i64 && {s_}.byte({v}_i.to_u64()).to_i64() <= 57i64 {{ {v}_v2 = {v}_v2 * 10i64 + ({s_}.byte({v}_i.to_u64()).to_i64() - 48i64); {v}_d2 = {v}_d2 + 1i64; {v}_i = {v}_i + 1i64 }}",
                f"        if {v}_d2 > 0i64 && {v}_i == {s_}.len().to_i64() {{ {v}_ok = true }}",
                f"    }}",
                f"    if {v}_ok {{ {n1} = {v}_v1; {n2} = {v}_v2 }}",
                f"    (if {v}_ok {{ 2i64 }} else {{ 0i64 }}, {v}_ok)",
                f"}})",
            ]
            return "\n".join(lines), "tuple<i64, bool>"
        if name == "__go_url_parse_query" and len(node.args) == 1 and not node.keywords:
            ac, at = self.expr(node.args[0])
            if at != "str":
                raise UnsupportedDraft("url.ParseQuery needs str")
            v = self.fresh("go_upq")
            s_, m_, parts_, part_, kv_, k_, val_ = v+"_s", v+"_m", v+"_parts", v+"_part", v+"_kv", v+"_k", v+"_v"
            return (
                f"({{ let {s_}: str = ({ac}).clone()\n"
                f"    let {m_}: Map<str, str> = Map.new<str, str>()\n"
                f"    let {parts_} = std.text.split({s_}, \"&\")\n"
                f"    for {part_} in {parts_} {{\n"
                f"        if {part_}.len() > 0u64 {{\n"
                f"            let {kv_} = std.text.splitn({part_}.clone(), \"=\", 2u64)\n"
                f"            let {k_}: str = {kv_}[0u64].clone()\n"
                f"            let {val_}: str = if {kv_}.len() > 1u64 {{ {kv_}[1u64].clone() }} else {{ \"\" }}\n"
                f"            if {k_}.len() > 0u64 && !{m_}.contains({k_}.clone()) {{ {m_}.insert({k_}, {val_}) }}\n"
                f"        }}\n"
                f"    }}\n"
                f"    ({m_}, true)\n"
                f"}})",
                "tuple<urlvalues, bool>",
            )
        if name == "__go_regexp_match_str" and len(node.args) == 2 and not node.keywords:
            if not (isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                raise UnsupportedDraft("regexp.MatchString needs constant pattern")
            pat = node.args[0].value
            sc, st = self.expr(node.args[1])
            if st != "str":
                raise UnsupportedDraft("regexp.MatchString needs str")
            if pat == r"^([a-f0-9]{7,40}\s|commit\s[a-f0-9]{7,})":
                v = self.fresh("go_gl")
                s_, i_, b_ = v+"_s", v+"_i", v+"_b"
                lines = [
                    f"({{ let {s_}: str = ({sc}).clone()",
                    f"    let {v}_ok: bool = false",
                    f"    let {i_}: i64 = 0i64",
                    f"    if std.text.starts_with({s_}, \"commit \") {{",
                    f"        {i_} = 7i64",
                    f"        let {v}_n: i64 = 0i64",
                    f"        while {i_} < {s_}.len().to_i64() {{",
                    f"            let {b_}: i64 = {s_}.byte({i_}.to_u64()).to_i64()",
                    f"            if ({b_} >= 97i64 && {b_} <= 102i64) || ({b_} >= 48i64 && {b_} <= 57i64) {{ {v}_n = {v}_n + 1i64 }} else {{ break }}",
                    f"            {i_} = {i_} + 1i64",
                    f"        }}",
                    f"        if {v}_n >= 7i64 {{ {v}_ok = true }}",
                    f"    }} else {{",
                    f"        while {i_} < {s_}.len().to_i64() && {i_} < 40i64 {{",
                    f"            let {b_}: i64 = {s_}.byte({i_}.to_u64()).to_i64()",
                    f"            if ({b_} >= 97i64 && {b_} <= 102i64) || ({b_} >= 48i64 && {b_} <= 57i64) {{ {i_} = {i_} + 1i64 }} else {{ break }}",
                    f"        }}",
                    f"        if {i_} >= 7i64 && {i_} < {s_}.len().to_i64() {{",
                    f"            let {v}_c: i64 = {s_}.byte({i_}.to_u64()).to_i64()",
                    f"            if {v}_c == 32i64 || {v}_c == 9i64 || {v}_c == 10i64 || {v}_c == 13i64 {{ {v}_ok = true }}",
                    f"        }}",
                    f"    }}",
                    f"    ({v}_ok, true)",
                    f"}})",
                ]
                return "\n".join(lines), "tuple<bool, bool>"
            raise UnsupportedDraft("unsupported regexp.MatchString pattern")
        if name == "__go_regexp_dyn_match" and len(node.args) == 2 and not node.keywords:
            pc, pt = self.expr(node.args[0])
            sc, st = self.expr(node.args[1])
            if pt != "str" or st != "str":
                raise UnsupportedDraft("regexp.MatchString needs str")
            m_ = self.fresh("go_rdm")
            return (
                f"({{ let {m_}: regex.PcreMatcher = try {{ regex.compile_pcre(({pc}).clone())? }} catch {{ regex.Refused {{ .. }} => fail PortError.Failed {{ kind: \"regexp: Compile failed\" }} }}; {m_}.is_match(({sc}).clone()) }})",
                "bool",
            )
        if name == "__go_regexp_dyn_replace" and len(node.args) == 3 and not node.keywords:
            pc, pt = self.expr(node.args[0])
            sc, st = self.expr(node.args[1])
            rc, rt = self.expr(node.args[2])
            if pt != "str" or st != "str" or rt != "str":
                raise UnsupportedDraft("regexp.ReplaceAllString needs str")
            return self.regex_replace_generic_code(pc, sc, rc, node.args[2], self.fresh("go_rr"))
        if name == "__go_regexp_dyn_replace_func" and len(node.args) == 3 and not node.keywords:
            pc, pt = self.expr(node.args[0])
            sc, st = self.expr(node.args[1])
            if pt != "str" or st != "str":
                raise UnsupportedDraft("regexp.ReplaceAllStringFunc needs str")
            return self.regex_replace_func_code(pc, sc, node.args[2], self.fresh("go_rf"))
        if name in ("__go_regexp_compile", "__go_regexp_compile_ok") and len(node.args) == 1 and not node.keywords:
            ac, at = self.expr(node.args[0])
            if at != "str":
                raise UnsupportedDraft("regexp.Compile needs str")
            v = self.fresh("go_rc")
            s_, i_, b_ = v+"_s", v+"_i", v+"_b"
            lines = [
                f"({{ let {s_}: str = ({ac}).clone()",
                f"    let {v}_ok: bool = true",
                f"    let {v}_paren: i64 = 0i64",
                f"    let {v}_br: bool = false",
                f"    let {i_}: i64 = 0i64",
                f"    while {v}_ok && {i_} < {s_}.len().to_i64() {{",
                f"        let {b_}: i64 = {s_}.byte({i_}.to_u64()).to_i64()",
                f"        if {b_} == 92i64 {{",
                f"            {i_} = {i_} + 2i64",
                f"            if {i_} > {s_}.len().to_i64() + 1i64 {{ {v}_ok = false }}",
                f"        }} else {{",
                f"            if {v}_br {{",
                f"                if {b_} == 93i64 {{ {v}_br = false }}",
                f"            }} else {{",
                f"                if {b_} == 91i64 {{ {v}_br = true }}",
                f"                else {{",
                f"                    if {b_} == 40i64 {{ {v}_paren = {v}_paren + 1i64 }}",
                f"                    else {{",
                f"                        if {b_} == 41i64 {{ {v}_paren = {v}_paren - 1i64; if {v}_paren < 0i64 {{ {v}_ok = false }} }}",
                f"                        else {{",
                f"                            if {i_} == 0i64 && ({b_} == 42i64 || {b_} == 43i64 || {b_} == 63i64) {{ {v}_ok = false }}",
                f"                        }}",
                f"                    }}",
                f"                }}",
                f"            }}",
                f"            {i_} = {i_} + 1i64",
                f"        }}",
                f"    }}",
                f"    if {v}_paren != 0i64 || {v}_br {{ {v}_ok = false }}",
                f"    " + (f"{v}_ok" if name == "__go_regexp_compile_ok" else f"(1i64, {v}_ok)"),
                f"}})",
            ]
            return "\n".join(lines), ("bool" if name == "__go_regexp_compile_ok" else "tuple<i64, bool>")
        if name == "__go_regexp_quote_meta" and len(node.args) == 1 and not node.keywords:
            ac, at = self.expr(node.args[0])
            if at != "str":
                raise UnsupportedDraft("regexp.QuoteMeta needs str")
            v = self.fresh("go_rq")
            s_, o_, i_, b_ = v+"_s", v+"_o", v+"_i", v+"_b"
            lines = [
                f"({{ let {s_}: str = ({ac}).clone()",
                f"    let {o_} = std.bytes.Bytes.new()",
                f"    let {i_}: i64 = 0i64",
                f"    while {i_} < {s_}.len().to_i64() {{",
                f"        let {b_}: i64 = {s_}.byte({i_}.to_u64()).to_i64()",
                f"        if {b_} == 92i64 || {b_} == 46i64 || {b_} == 43i64 || {b_} == 42i64 || {b_} == 63i64 || {b_} == 40i64 || {b_} == 41i64 || {b_} == 124i64 || {b_} == 91i64 || {b_} == 93i64 || {b_} == 123i64 || {b_} == 125i64 || {b_} == 94i64 || {b_} == 36i64 {{ {o_}.push_byte(92u8) }}",
                f"        {o_}.push_byte({s_}.byte({i_}.to_u64()))",
                f"        {i_} = {i_} + 1i64",
                f"    }}",
                f"    {o_}.to_str() ?? \"\"",
                f"}})",
            ]
            return "\n".join(lines), "str"
        if name == "__go_path_match" and len(node.args) == 2 and not node.keywords:
            pc, pt = self.expr(node.args[0])
            sc, st = self.expr(node.args[1])
            if pt != "str" or st != "str":
                raise UnsupportedDraft("path.Match needs str")
            v = self.fresh("go_pm")
            p_, s_ = v+"_p", v+"_s"
            lines = [
                f"({{ let {p_}: str = ({pc}).clone()",
                f"    let {s_}: str = ({sc}).clone()",
                f"    let {v}_pi: i64 = 0i64",
                f"    let {v}_si: i64 = 0i64",
                f"    let {v}_star: i64 = -1i64",
                f"    let {v}_mark: i64 = 0i64",
                f"    let {v}_ok: bool = true",
                f"    while {v}_si < {s_}.len().to_i64() {{",
                f"        if {v}_pi < {p_}.len().to_i64() && ({p_}.byte({v}_pi.to_u64()).to_i64() == 63i64 || {p_}.byte({v}_pi.to_u64()) == {s_}.byte({v}_si.to_u64())) {{",
                f"            {v}_pi = {v}_pi + 1i64",
                f"            {v}_si = {v}_si + 1i64",
                f"        }} else {{",
                f"            if {v}_pi < {p_}.len().to_i64() && {p_}.byte({v}_pi.to_u64()).to_i64() == 42i64 {{",
                f"                {v}_star = {v}_pi",
                f"                {v}_mark = {v}_si",
                f"                {v}_pi = {v}_pi + 1i64",
                f"            }} else {{",
                f"                if {v}_star >= 0i64 {{",
                f"                    {v}_pi = {v}_star + 1i64",
                f"                    {v}_mark = {v}_mark + 1i64",
                f"                    {v}_si = {v}_mark",
                f"                }} else {{ {v}_ok = false; break }}",
                f"            }}",
                f"        }}",
                f"    }}",
                f"    if {v}_ok {{",
                f"        while {v}_pi < {p_}.len().to_i64() && {p_}.byte({v}_pi.to_u64()).to_i64() == 42i64 {{ {v}_pi = {v}_pi + 1i64 }}",
                f"        if {v}_pi != {p_}.len().to_i64() {{ {v}_ok = false }}",
                f"    }}",
                f"    ({v}_ok, true)",
                f"}})",
            ]
            return "\n".join(lines), "tuple<bool, bool>"
        if name == "__go_mime_type_by_ext" and len(node.args) == 1 and not node.keywords:
            ac, at = self.expr(node.args[0])
            if at != "str":
                raise UnsupportedDraft("mime.TypeByExtension needs str")
            table = {".wasm": "application/wasm", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
                     ".webp": "image/webp", ".pdf": "application/pdf", ".xml": "text/xml; charset=utf-8",
                     ".zip": "application/zip", ".mp4": "video/mp4", ".mp3": "audio/mpeg", ".csv": "text/csv; charset=utf-8",
                     ".avif": "image/avif", ".bmp": "image/bmp", ".ico": "image/vnd.microsoft.icon", ".mjs": "text/javascript; charset=utf-8"}
            pfx = self.fresh("go_mt")
            e = pfx+"_e"
            lines = [f"({{ let {e}: str = ({ac}).clone()", f"    let {pfx}_r: str = \"\""]
            for ext, mime_val in table.items():
                lines.append(f"    if {e} == {blood_literal(ext)} {{ {pfx}_r = {blood_literal(mime_val)} }}")
            lines.append(f"    {pfx}_r\n}})")
            return "\n".join(lines), "str"
        if name == "__go_path_rel" and len(node.args) == 2 and not node.keywords:
            bc, bt = self.expr(node.args[0])
            tc, tt = self.expr(node.args[1])
            if bt != "str" or tt != "str":
                raise UnsupportedDraft("filepath.Rel needs str")
            ba_, bb_, ta_, tb_ = self.fresh("go_pr_b"), self.fresh("go_pr_c"), self.fresh("go_pr_t"), self.fresh("go_pr_u")
            return (
                f"({{ let {ba_}: str = ({bc}).clone()\n"
                f"    let {ta_}: str = ({tc}).clone()\n"
                f"    let {bb_}: bool = std.path.is_abs_in(std.path.PathFlavor.Posix, {ba_})\n"
                f"    let {tb_}: bool = std.path.is_abs_in(std.path.PathFlavor.Posix, {ta_})\n"
                f"    if {bb_} == {tb_} {{ (std.path.relative_in(std.path.PathFlavor.Posix, {ba_}, {ta_}), true) }} else {{ ({ta_}, false) }}\n"
                f"}})",
                "tuple<str, bool>",
            )
        if name == "__go_compare" and len(node.args) == 2 and not node.keywords:
            ac, at = self.expr(node.args[0])
            bc, bt = self.expr(node.args[1])
            if at != bt or at not in ("i64", "f64", "str"):
                raise UnsupportedDraft("cmp.Compare needs matching ordered operands")
            av, bv, cv = self.fresh("go_cmp_a"), self.fresh("go_cmp_b"), self.fresh("go_cmp_r")
            return (
                f"({{ let {av} = {ac}; let {bv} = {bc}; let {cv}: i64 = 0i64; "
                f"if {av} < {bv} {{ {cv} = -1i64 }} else if {av} > {bv} {{ {cv} = 1i64 }}; {cv} }})",
                "i64",
            )
        if name == "__go_parse_bool" and len(node.args) == 1 and not node.keywords:
            c, t = self.expr(node.args[0])
            if t != "str":
                raise UnsupportedDraft("strconv.ParseBool needs str")
            sv = self.fresh("go_pb_s")
            ok = "( " + " || ".join(f"{sv} == {blood_literal(x)}" for x in ["1", "t", "T", "TRUE", "true", "True"]) + " )"
            bad = "( " + " || ".join(f"{sv} == {blood_literal(x)}" for x in ["0", "f", "F", "FALSE", "false", "False"]) + " )"
            return f"({{ let {sv}: str = ({c}).clone(); if {bad} {{ (false, true) }} else if {ok} {{ (true, true) }} else {{ (false, false) }} }})", "tuple<bool, bool>"
        if name in ("__go_unicode_is_letter", "__go_unicode_is_digit", "__go_unicode_is_space",
                    "__go_unicode_to_upper", "__go_unicode_to_lower") and len(node.args) == 1 and not node.keywords:
            c, t = self.expr(node.args[0])
            if t != "i64":
                raise UnsupportedDraft("unicode helper needs i64 codepoint")
            rv, cv = self.fresh("go_uc_r"), self.fresh("go_uc_c")
            base = f"({{ let {rv}: i64 = {c}; let {cv} = std.text.Char({rv}.to_u32()); "
            if name == "__go_unicode_is_letter":
                return base + f"std.text.is_alphabetic({cv}) }})", "bool"
            if name == "__go_unicode_is_space":
                return base + f"std.text.is_whitespace({cv}) }})", "bool"
            if name == "__go_unicode_is_digit":
                return base + f"(std.text.is_alphanumeric({cv}) && !std.text.is_alphabetic({cv})) }})", "bool"
            fn = "std.text.upper_char" if name == "__go_unicode_to_upper" else "std.text.lower_char"
            uv = self.fresh("go_uc_u")
            return base + f"let {uv} = {fn}({cv}); let {uv}_n: u32 = {uv}; {uv}_n.to_i64() }})", "i64"
        if name == "__go_utf8_runelen" and len(node.args) == 1 and not node.keywords:
            c, t = self.expr(node.args[0])
            if t != "i64":
                raise UnsupportedDraft("utf8.RuneLen needs i64")
            rv = self.fresh("go_rl")
            return (
                f"({{ let {rv}: i64 = {c}; if {rv} < 0i64 || {rv} > 1114111i64 || ({rv} >= 55296i64 && {rv} <= 57343i64) {{ -1i64 }} "
                f"else if {rv} < 128i64 {{ 1i64 }} else if {rv} < 2048i64 {{ 2i64 }} else if {rv} < 65536i64 {{ 3i64 }} else {{ 4i64 }} }})",
                "i64",
            )
        if name == "__go_path_join" and node.args and not node.keywords:
            codes = []
            for a in node.args:
                c, t = self.expr(a)
                if t != "str":
                    raise UnsupportedDraft("filepath.Join needs str arguments")
                codes.append(c)
            rv = self.fresh("go_pj")
            body = [f"let {rv}: str = ({codes[0]}).clone()"]
            for c in codes[1:]:
                body.append(f"{rv} = std.path.join_in(std.path.PathFlavor.Posix, {rv}, {c})")
            body.append(rv)
            return "({\n" + "\n".join(body) + "\n})", "str"
        if name == "__go_path_base" and len(node.args) == 1 and not node.keywords:
            c, t = self.expr(node.args[0])
            if t != "str":
                raise UnsupportedDraft("filepath helper needs str")
            return f'try {{ std.path.file_name_in(std.path.PathFlavor.Posix, {c})? }} catch {{ std.NotFound {{ .. }} => "." }}', "str"
        if name == "__go_path_ext" and len(node.args) == 1 and not node.keywords:
            c, t = self.expr(node.args[0])
            if t != "str":
                raise UnsupportedDraft("filepath helper needs str")
            pv, sv, dv, ev = self.fresh("go_pe_p"), self.fresh("go_pe_s"), self.fresh("go_pe_d"), self.fresh("go_pe_e")
            return (
                f"({{ let {pv}: str = ({c}).clone(); "
                f"let {sv}: i64 = try {{ std.text.rfind({pv}, \"/\")?.to_i64() }} catch {{ std.NotFound {{ .. }} => -1i64 }}; "
                f"let {dv}: i64 = try {{ std.text.rfind({pv}, \".\")?.to_i64() }} catch {{ std.NotFound {{ .. }} => -1i64 }}; "
                f"if {dv} > {sv} {{ {pv}[{dv}.to_u64()..{pv}.len()].clone() }} else {{ {blood_literal('')} }} }})",
                "str",
            )
        if name == "__go_path_dir" and len(node.args) == 1 and not node.keywords:
            c, t = self.expr(node.args[0])
            if t != "str":
                raise UnsupportedDraft("filepath.Dir needs str")
            dv = self.fresh("go_pd")
            return f'({{ let {dv}: str = try {{ std.path.parent_in(std.path.PathFlavor.Posix, {c})? }} catch {{ std.NotFound {{ .. }} => "." }}; if {dv} == "" {{ "." }} else {{ {dv} }} }})', "str"
        if name == "__go_path_eval_symlinks" and len(node.args) == 1 and not node.keywords:
            c, t = self.expr(node.args[0])
            if t != "str":
                raise UnsupportedDraft("filepath.EvalSymlinks needs str")
            self.needs.add("std.sys.Fs")
            return (
                "(try { let _ = std.sys.Fs.stat((" + c + ").clone())?; let go_es: str = std.path.resolve((" + c + ").clone())?; (go_es, true) } "
                "catch { std.sys.IoError { .. } => (\"\", false) })",
                "tuple<str, bool>",
            )
        if name == "__go_path_clean" and len(node.args) == 1 and not node.keywords:
            c, t = self.expr(node.args[0])
            if t != "str":
                raise UnsupportedDraft("filepath.Clean needs str")
            return f"std.path.normalize({c})", "str"
        if name == "__go_user_home_dir" and not node.args and not node.keywords:
            self.needs.add("std.sys.Env")
            return (
                "({ let go_home_ok: bool = try { let _ = std.os.env(\"HOME\")?; true } catch { std.NotFound { .. } => false }; "
                "let go_home: str = try { std.os.env(\"HOME\")? } catch { std.NotFound { .. } => \"\" }; (go_home, go_home_ok) })",
                "tuple<str, bool>",
            )
        if name == "__go_time_local_string" and not node.args and not node.keywords:
            self.needs.add("std.sys.Env")
            return '(try { let go_tz_name: str = std.os.env("TZ")?; if go_tz_name == "" { "Local" } else { go_tz_name } } catch { std.NotFound { .. } => "Local" })', "str"
        if name == "__go_http_parse_time" and len(node.args) == 1 and not node.keywords:
            arg_code, arg_type = self.expr(node.args[0])
            if arg_type != "str":
                raise UnsupportedDraft("http.ParseTime value must be str")
            return http_parse_time_expr(arg_code, self.fresh("go_hp")), "tuple<time, bool>"
        if name in ("__go_getenv", "__go_lookup_env") and len(node.args) == 1 and not node.keywords:
            key_code, key_type = self.expr(node.args[0])
            if key_type != "str":
                raise UnsupportedDraft("os.Getenv key needs str")
            self.needs.add("std.sys.Env")
            if name == "__go_getenv":
                return "(try { std.os.env(" + key_code + ")? } catch { std.NotFound { .. } => \"\" })", "str"
            return (
                "({ let go_env_v: str = try { std.os.env(" + key_code + ")? } catch { std.NotFound { .. } => \"\" }; "
                "let go_env_ok: bool = try { let _ = std.os.env(" + key_code + ")?; true } catch { std.NotFound { .. } => false }; "
                "(go_env_v, go_env_ok) })",
                "tuple<str, bool>",
            )
        if name == "__go_hostname" and not node.args and not node.keywords:
            self.needs.add("std.sys.Env")
            return (
                "(try { (std.sys.Env.hostname()?, true) } "
                "catch { std.sys.IoError { .. } => (\"\", false) })",
                "tuple<str, bool>",
            )
        if name == "__go_geteuid" and not node.args and not node.keywords:
            return "(std.os.current_euid() ?? 0u32).to_i64()", "i64"
        if name == "__go_look_path_str" and len(node.args) == 1 and not node.keywords:
            inner = ast.Call(func=ast.Name(id="__go_look_path", ctx=ast.Load()), args=node.args, keywords=[])
            inner_code, _ = self.expr(inner)
            tmp = self.fresh("go_lps")
            return f"({{ let {tmp} = {inner_code}; {tmp}.0.clone() }})", "str"
        if name == "__go_is_dir" and len(node.args) == 1 and not node.keywords:
            pcode, ptype = self.expr(node.args[0])
            if ptype != "str":
                raise UnsupportedDraft("isDir needs str")
            self.needs.add("std.sys.Fs")
            tmp = self.fresh("go_isd")
            return (f"(try {{ let {tmp} = std.sys.Fs.stat(({pcode}).clone())?; "
                    f"match {tmp}.kind {{ std.sys.FileKind.Dir => true, _ => false }} }} "
                    f"catch {{ std.sys.IoError {{ .. }} => false }})", "bool")
        if name == "__go_look_path" and len(node.args) == 1 and not node.keywords:
            fc, ft = self.expr(node.args[0])
            if ft != "str":
                raise UnsupportedDraft("exec.LookPath needs str")
            self.needs.add("std.sys.Env")
            self.needs.add("std.sys.Fs")
            lv = self.fresh("go_lp")
            tpl = """({
let @FILE@: str = (@F@).clone()
let @FOUND@: str = ""
if std.text.contains(@FILE@, "/") {
    let @OK@: bool = try { let @RES1@ = std.sys.Fs.resolve(@FILE@.clone())?; let @ST@ = std.sys.Fs.stat(@RES1@)?; match @ST@.kind { std.sys.FileKind.File => true, _ => false } } catch { std.sys.IoError { .. } => false }
    if @OK@ { @FOUND@ = @FILE@.clone() }
} else if @FILE@.len() > 0u64 {
    let @PATHV@: str = try { std.os.env("PATH")? } catch { std.NotFound { .. } => "" }
    for @DIR@ in std.text.split(@PATHV@, ":") {
        if @DIR@.len() == 0u64 { continue }
        let @CAND@: str = "${@DIR@}/${@FILE@}"
        let @OK@: bool = try { let @RES2@ = std.sys.Fs.resolve(@CAND@.clone())?; let @ST@ = std.sys.Fs.stat(@RES2@)?; match @ST@.kind { std.sys.FileKind.File => true, _ => false } } catch { std.sys.IoError { .. } => false }
        if @OK@ {
            @FOUND@ = @CAND@.clone()
            break
        }
    }
}
(@FOUND@.clone(), @FOUND@.len() > 0u64)
})"""
            code = (tpl.replace("@F@", fc).replace("@FILE@", lv + "_f").replace("@FOUND@", lv + "_out")
                   .replace("@OK@", lv + "_ok").replace("@ST@", lv + "_st").replace("@PATHV@", lv + "_path")
                   .replace("@DIR@", lv + "_dir").replace("@CAND@", lv + "_cand")
                   .replace("@RES1@", lv + "_r1").replace("@RES2@", lv + "_r2"))
            return code, "tuple<str, bool>"
        if name in ("__go_bytes_contains", "__go_bytes_has_prefix", "__go_bytes_has_suffix", "__go_bytes_equal") and len(node.args) == 2 and not node.keywords:
            a_code, a_type = self.expr(node.args[0])
            b_code, b_type = self.expr(node.args[1])
            def to_text(code, typ):
                if typ == "str":
                    return code
                if typ == "bytes":
                    return "std.text.from_utf8_lossy(" + code + ")"
                raise UnsupportedDraft("bytes helper needs bytes or str")
            ac = to_text(a_code, a_type)
            bc = to_text(b_code, b_type)
            if name == "__go_bytes_has_prefix":
                return "std.text.starts_with(" + ac + ", " + bc + ")", "bool"
            if name == "__go_bytes_has_suffix":
                return "std.text.ends_with(" + ac + ", " + bc + ")", "bool"
            if name == "__go_bytes_equal":
                return "(" + ac + " == " + bc + ")", "bool"
            return "std.text.contains(" + ac + ", " + bc + ")", "bool"
        if name == "__go_bytes_repeat" and len(node.args) == 2 and not node.keywords:
            ac, at = self.expr(node.args[0])
            nc, nt = self.expr(node.args[1])
            if at != "bytes" or nt != "i64":
                raise UnsupportedDraft("bytes.Repeat needs bytes and int")
            v = self.fresh("go_br")
            data, cnt, out, i_, j_ = v+"_d", v+"_n", v+"_o", v+"_i", v+"_j"
            lines = [
                f"({{ let {data}: Vec<u8> = ({ac}).clone()",
                f"    let {cnt}: i64 = {nc}",
                f"    if {cnt} < 0i64 {{ fail PortError.Failed {{ kind: \"bytes: negative Repeat count\" }} }}",
                f"    let {out} = Vec.new<u8>()",
                f"    let {i_}: i64 = 0i64",
                f"    while {i_} < {cnt} {{",
                f"        let {j_}: u64 = 0u64",
                f"        while {j_} < {data}.len() {{ {out}.push({data}[{j_}]); {j_} = {j_} + 1u64 }}",
                f"        {i_} = {i_} + 1i64",
                f"    }}",
                f"    {out}",
                f"}})",
            ]
            return "\n".join(lines), "bytes"
        if name == "__go_utf8_decode_str" and len(node.args) == 1 and not node.keywords:
            ac, at = self.expr(node.args[0])
            if at != "str":
                raise UnsupportedDraft("utf8.DecodeRuneInString needs str")
            v = self.fresh("go_ud")
            s_, r_, n_, b0, b1, b2, b3 = (v+"_s", v+"_r", v+"_n", v+"_b0", v+"_b1", v+"_b2", v+"_b3")
            return (
                f"({{ let {s_}: str = ({ac}).clone()\n"
                f"    let {r_}: i64 = 65533i64\n"
                f"    let {n_}: i64 = 0i64\n"
                f"    if {s_}.len() > 0u64 {{\n"
                f"        let {b0}: i64 = {s_}.byte(0u64).to_i64()\n"
                f"        if {b0} < 128i64 {{ {r_} = {b0}; {n_} = 1i64 }}\n"
                f"        else {{\n"
                f"            if ({b0} & 224i64) == 192i64 && {s_}.len() >= 2u64 {{\n"
                f"                let {b1}: i64 = {s_}.byte(1u64).to_i64()\n"
                f"                {r_} = (({b0} & 31i64) << 6i64) | ({b1} & 63i64); {n_} = 2i64\n"
                f"            }} else {{\n"
                f"                if ({b0} & 240i64) == 224i64 && {s_}.len() >= 3u64 {{\n"
                f"                    let {b1}: i64 = {s_}.byte(1u64).to_i64()\n"
                f"                    let {b2}: i64 = {s_}.byte(2u64).to_i64()\n"
                f"                    {r_} = (({b0} & 15i64) << 12i64) | (({b1} & 63i64) << 6i64) | ({b2} & 63i64); {n_} = 3i64\n"
                f"                }} else {{\n"
                f"                    if ({b0} & 248i64) == 240i64 && {s_}.len() >= 4u64 {{\n"
                f"                        let {b1}: i64 = {s_}.byte(1u64).to_i64()\n"
                f"                        let {b2}: i64 = {s_}.byte(2u64).to_i64()\n"
                f"                        let {b3}: i64 = {s_}.byte(3u64).to_i64()\n"
                f"                        {r_} = (({b0} & 7i64) << 18i64) | (({b1} & 63i64) << 12i64) | (({b2} & 63i64) << 6i64) | ({b3} & 63i64); {n_} = 4i64\n"
                f"                    }} else {{ {n_} = 1i64 }}\n"
                f"                }}\n"
                f"            }}\n"
                f"        }}\n"
                f"    }}\n"
                f"    ({r_}, {n_})\n"
                f"}})",
                "tuple<i64, i64>",
            )
        if name == "__go_bytes_index_byte" and len(node.args) == 2 and not node.keywords:
            ac, at = self.expr(node.args[0])
            bc, bt = self.expr(node.args[1])
            if at != "bytes" or bt not in ("i64", "u8"):
                raise UnsupportedDraft("bytes.IndexByte needs bytes and byte")
            pfx = self.fresh("go_bib")
            data, needle, ii, res = pfx+"_s", pfx+"_n", pfx+"_i", pfx+"_r"
            return (
                f"({{ let {data} = ({ac}).clone()\n"
                f"    let {needle}: u8 = ({bc}).to_u8()\n"
                f"    let {res}: i64 = -1i64\n"
                f"    let {ii}: u64 = 0u64\n"
                f"    while {ii} < {data}.len() {{\n"
                f"        if {data}[{ii}] == {needle} {{ {res} = {ii}.to_i64(); break }}\n"
                f"        {ii} = {ii} + 1u64\n"
                f"    }}\n"
                f"    {res}\n"
                f"}})",
                "i64",
            )
        if name == "__go_sorted_list" and len(node.args) == 1 and not node.keywords:
            ac, at = self.expr(node.args[0])
            if not (isinstance(at, str) and at.startswith("list<") and at.endswith(">")) or at[5:-1] not in ("i64", "f64", "str"):
                raise UnsupportedDraft("slices.Sorted needs scalar list")
            pfx = self.fresh("go_sl")
            out = pfx+"_o"
            return f"({{ let {out} = ({ac}).clone(); {out}.sort(); {out} }})", at
        if name == "__go_json_marshal" and len(node.args) == 1 and not node.keywords:
            if isinstance(node.args[0], ast.Dict) and getattr(node.args[0], "_go_map_type", None) == "map<str, json_raw>":
                vc, vt = self.expr(node.args[0])
                if vt != "json_raw":
                    raise UnsupportedDraft("json.Marshal any map")
                return f"(std.bytes.of_str({vc}), true)", "tuple<bytes, bool>"
            if isinstance(node.args[0], ast.Dict):
                pairs = []
                for key_node, val_node in zip(node.args[0].keys, node.args[0].values):
                    if not (isinstance(key_node, ast.Constant) and isinstance(key_node.value, str)):
                        raise UnsupportedDraft("json.Marshal map keys must be string constants")
                    vc, vt = self.expr(val_node)
                    if vt != "str":
                        raise UnsupportedDraft("json.Marshal map values must be str")
                    pairs.append((key_node.value, vc))
                jv = self.fresh("go_jm")
                parts = jv + "_parts"
                lines = ["({", "    let " + parts + ": Vec<str> = Vec.new<str>()", "    " + parts + ".push(\"{\")"]
                for idx, (key, vc) in enumerate(sorted(pairs, key=lambda kv: kv[0])):
                    if idx > 0:
                        lines.append("    " + parts + ".push(\",\")")
                    kv_name = jv + "_k" + str(idx)
                    vv_name = jv + "_v" + str(idx)
                    lines.append("    let " + kv_name + ": str = std.json.encode(" + blood_literal(key) + ")")
                    lines.append("    let " + vv_name + ": str = std.json.encode(" + vc + ")")
                    lines.append(f'    {parts}.push("${{{kv_name}}}:${{{vv_name}}}")')
                lines.append("    " + parts + ".push(\"}\")")
                lines.append("    (std.bytes.of_str(std.text.join(" + parts + ", \"\")), true)")
                lines.append("})")
                return "\n".join(lines), "tuple<bytes, bool>"
            vc, vt = self.expr(node.args[0])
            if vt == "str":
                return "(std.bytes.of_str(std.json.encode(" + vc + ")), true)", "tuple<bytes, bool>"
            if vt in ("list<i64>", "list<f64>", "list<bool>", "list<str>"):
                jv = self.fresh("go_jm")
                parts, item = jv + "_parts", jv + "_it"
                enc = f"std.json.encode(({item}).clone())" if vt == "list<str>" else f"std.json.encode({item})"
                return (
                    f"({{ let {parts}: Vec<str> = Vec.new<str>()\n"
                    f"    {parts}.push(\"[\")\n"
                    f"    let {jv}_first: bool = true\n"
                    f"    for {item} in ({vc}).clone() {{\n"
                    f"        if !{jv}_first {{ {parts}.push(\",\") }}\n"
                    f"        {jv}_first = false\n"
                    f"        {parts}.push({enc})\n"
                    f"    }}\n"
                    f"    {parts}.push(\"]\")\n"
                    f"    (std.bytes.of_str(std.text.join({parts}, \"\")), true)\n"
                    f"}})",
                    "tuple<bytes, bool>",
                )
            if isinstance(vt, str) and vt == "map<str, str>":
                jv = self.fresh("go_jm")
                qk = self.fresh("go_jk")
                qv = self.fresh("go_jv")
                tpl = """({
let @M@: Map<str, str> = (@V@).clone()
let @KEYS@: Vec<str> = Vec.new<str>()
for @ENTRY@ in @M@.entries() {
    @KEYS@.push(@ENTRY@.0.clone())
}
@KEYS@.sort()
let @PARTS@: Vec<str> = Vec.new<str>()
@PARTS@.push("{")
let @FIRST@: bool = true
for @KEY@ in @KEYS@ {
    if !@FIRST@ { @PARTS@.push(",") }
    @FIRST@ = false
    let @VAL@: str = (@M@.get(@KEY@.clone()) ?? "").clone()
    let @EK@: str = std.json.encode(@KEY@.clone())
    let @EV@: str = std.json.encode(@VAL@)
    @PARTS@.push("${@EK@}:${@EV@}")
}
@PARTS@.push("}")
(std.bytes.of_str(std.text.join(@PARTS@, "")), true)
})"""
                code = (tpl.replace("@V@", vc).replace("@M@", jv).replace("@KEYS@", qk + "_ks").replace("@ENTRY@", qk + "_e")
                        .replace("@PARTS@", jv + "_p").replace("@FIRST@", jv + "_f").replace("@KEY@", qk)
                        .replace("@VAL@", qv).replace("@EK@", jv + "_ek").replace("@EV@", jv + "_ev"))
                return code, "tuple<bytes, bool>"
            if vt == "json":
                return f"(std.bytes.of_str({self.json_sorted_encode(vc)}), true)", "tuple<bytes, bool>"
            if vt == "json_raw":
                return f"(std.bytes.of_str({vc}), true)", "tuple<bytes, bool>"
            raise UnsupportedDraft("unsupported json.Marshal type")
        if name == "__go_read_file" and len(node.args) == 1 and not node.keywords:
            pc, pt = self.expr(node.args[0])
            if pt != "str":
                raise UnsupportedDraft("os.ReadFile needs str")
            self.needs.add("std.sys.Fs")
            return (
                "(try { let go_rf: Vec<u8> = std.sys.Fs.read((" + pc + ").clone())?; (go_rf, true) } catch { std.sys.IoError { .. } => (Vec.new<u8>(), false) })",
                "tuple<bytes, bool>",
            )
        if name == "__go_os_args" and not node.args and not node.keywords:
            self.needs.add("std.sys.Env")
            return "std.os.args()", "list<str>"
        if name == "__go_stdin_stat" and len(node.args) == 1 and not node.keywords:
            fc, ft = self.expr(node.args[0])
            if ft != "i64":
                raise UnsupportedDraft("os.Stdin.Stat selector")
            self.needs.add("std.sys.Fs")
            call = "std.sys.stdin_stat()" if any(isinstance(a, ast.Constant) and a.value == 0 for a in node.args) else "std.sys.stdout_stat()"
            return (
                f"({{ let go_si = {call}\n"
                "if go_si.is_none() { ((false, 0i64, 0i64), false) } else {\n"
                "let go_st = go_si ?? std.sys.Stat { kind: std.sys.FileKind.Other, len: 0u64, modified: std.time.Timestamp { ns: 0 }, inode: 0u64 }\n"
                "let go_md: i64 = ((if (go_st.mode & 0xF000u16) == 0x2000u16 { 2097152i64 } else { 0i64 }) | (go_st.mode & 0x1FFu16).to_i64())\n"
                "((false, go_st.len.to_i64(), go_md), true)\n"
                "} })",
                "tuple<fileinfo, bool>",
            )
        if name == "__go_stat" and len(node.args) == 1 and not node.keywords:
            pc, pt = self.expr(node.args[0])
            if pt != "str":
                raise UnsupportedDraft("os.Stat needs str")
            self.needs.add("std.sys.Fs")
            return (
                "(try { let go_st = std.sys.Fs.stat((" + pc + ").clone())?; "
                "let go_md: i64 = ((if (go_st.mode & 0xF000u16) == 0x2000u16 { 2097152i64 } else { 0i64 }) | (go_st.mode & 0x1FFu16).to_i64()); "
                "((match go_st.kind { std.sys.FileKind.Dir => true, _ => false }, go_st.len.to_i64(), go_md), true) } "
                "catch { std.sys.IoError { .. } => ((false, 0i64, 0i64), false) })",
                "tuple<fileinfo, bool>",
            )
        if name == "__go_fnv_new32a" and not node.args and not node.keywords:
            return "2166136261i64", "fnv32"
        if name == "__go_is_not_exist" and len(node.args) == 1 and not node.keywords:
            ec, et = self.expr(node.args[0])
            if et != "bool":
                raise UnsupportedDraft("os.IsNotExist needs error result")
            return f"(!{ec})", "bool"
        if name == "__go_rename" and len(node.args) == 2 and not node.keywords:
            ac, at = self.expr(node.args[0])
            bc, bt = self.expr(node.args[1])
            if at != "str" or bt != "str":
                raise UnsupportedDraft("os.Rename needs str paths")
            self.needs.add("std.sys.Fs")
            return f"(try {{ std.sys.Fs.rename(({ac}).clone(), ({bc}).clone())?; true }} catch {{ std.sys.IoError {{ .. }} => false }})", "bool"
        if name == "__go_mkdir_all" and len(node.args) == 2 and not node.keywords:
            pc, pt = self.expr(node.args[0])
            if pt != "str":
                raise UnsupportedDraft("os.MkdirAll needs str")
            self.needs.add("std.sys.Fs")
            return f"(try {{ std.sys.Fs.make_dir_all(({pc}).clone())?; true }} catch {{ std.sys.IoError {{ .. }} => false }})", "bool"
        if name == "__go_read_link" and len(node.args) == 1 and not node.keywords:
            pc, pt = self.expr(node.args[0])
            if pt != "str":
                raise UnsupportedDraft("os.Readlink needs str")
            self.needs.add("std.sys.Fs")
            return (
                "(try { let go_rl: str = std.sys.Fs.read_link((" + pc + ").clone())?; (go_rl, true) } catch { std.sys.IoError { .. } => (\"\", false) })",
                "tuple<str, bool>",
            )
        return None

