"""Go standard-library call handlers (formatting/net/text/encoding)."""
import ast
import json
import copy
import types
from blood_anything_lib.languages.py_common import (UnsupportedDraft, blood_interp, signed_int_literal, http_parse_time_expr, time_ns_from_civil_expr, time_civil_from_ns_expr)
from blood_anything_lib.languages.go_regex_handlers import (find_pattern, match_pattern, replace_pattern)
from blood_anything_lib.languages.go_regex import (_rx_byte_cond, _rx_parse_class, _rx_tokens, _rx_simple_class_match)
from blood_anything_lib.languages.go_types import (go_blood_type, go_return_blood_type)
from blood_anything_lib.recorders.common import (blood_default_literal, blood_literal, blood_type, normalize_structured, option_inner, safe_str, tuple_parts, type_name)


class PyCallGoTextMixin:
    def _call_go_text(self, node, name):
        if name == "__go_format_float_shortest" and len(node.args) == 1 and not node.keywords:
            xc, xt = self.expr(node.args[0])
            if xt != "f64":
                raise UnsupportedDraft("FormatFloat needs f64")
            fv = self.fresh("go_ffs")
            return "({ let " + fv + ": str = \"\"; std.text.push_f64_shortest_compact(mut " + fv + ", " + xc + "); " + fv + " })", "str"
        if name == "__go_format_float_fixed" and len(node.args) == 2 and not node.keywords:
            xc, xt = self.expr(node.args[0])
            nc_node = node.args[1]
            if xt != "f64" or not (isinstance(nc_node, ast.Constant) and isinstance(nc_node.value, int) and 0 <= nc_node.value <= 18):
                raise UnsupportedDraft("FormatFloat fixed needs f64 and int precision")
            return "std.text.fmt_f64_fixed_ties_even(" + xc + ", " + str(nc_node.value) + "u64)", "str"
        if name == "__go_quote" and len(node.args) == 1 and not node.keywords:
            sc, st = self.expr(node.args[0])
            if st != "str":
                raise UnsupportedDraft("strconv.Quote needs str")
            return "std.text.fmt_quoted(" + sc + ")", "str"
        if name == "__go_parse_ip" and len(node.args) == 1 and not node.keywords:
            s_code, s_type = self.expr(node.args[0])
            if s_type != "str":
                raise UnsupportedDraft("net.ParseIP needs str")
            return (
                "(try { let go_ip: std.sys.IpAddr = std.sys.IpAddr.parse((" + s_code + ").clone())?; std.sys.IpAddr.text(go_ip) } catch { std.Malformed { .. } => \"\" })",
                "ip",
            )
        if name == "__go_canonical_header_key" and len(node.args) == 1 and not node.keywords:
            s_code, s_type = self.expr(node.args[0])
            if s_type != "str":
                raise UnsupportedDraft("http.CanonicalHeaderKey needs str")
            cv = self.fresh("go_ch")
            return (
                "({ let " + cv + ": str = (" + s_code + ").clone(); "
                "if " + cv + ".len() == 0u64 { " + cv + " } else { "
                "let " + cv + "_parts: Vec<str> = Vec.new<str>(); "
                "for " + cv + "_part in " + cv + ".split(\"-\") { "
                "if " + cv + "_part.len() == 0u64 { " + cv + "_parts.push(\"\".clone()); } else { "
                "let " + cv + "_first: str = " + cv + "_part[0u64..1u64].clone().upper(); "
                "let " + cv + "_rest: str = " + cv + "_part[1u64.." + cv + "_part.len()].clone().lower(); "
                + cv + "_parts.push(\"${" + cv + "_first}${" + cv + "_rest}\"); } }; "
                "std.text.join(" + cv + "_parts, \"-\") } })",
                "str",
            )
        if name == "__go_net_join_host_port" and len(node.args) == 2 and not node.keywords:
            a_code, a_type = self.expr(node.args[0])
            b_code, b_type = self.expr(node.args[1])
            if a_type != "str" or b_type != "str":
                raise UnsupportedDraft("net helper needs str args")
            nv = self.fresh("go_np")
            return (
                "({ let " + nv + "_h: str = (" + a_code + ").clone(); let " + nv + "_p: str = (" + b_code + ").clone(); "
                "if std.text.contains(" + nv + "_h, \":\") { \"[${" + nv + "_h}]:${" + nv + "_p}\" } else { \"${" + nv + "_h}:${" + nv + "_p}\" } })",
                "str",
            )
        if name == "__go_net_split_host_port" and len(node.args) == 1 and not node.keywords:
            a_code, a_type = self.expr(node.args[0])
            if a_type != "str":
                raise UnsupportedDraft("net.SplitHostPort needs str")
            nv = self.fresh("go_np")
            tpl = """({
let @S@: str = (@A@).clone()
let @N@: i64 = @S@.len().to_i64()
let @H@: str = ""
let @P@: str = ""
let @OK@: bool = false
if @N@ > 0i64 {
    if @S@.byte(0u64).to_i64() == 91i64 {
        let @C@: i64 = -1i64
        let @I@: i64 = 1i64
        while @I@ < @N@ {
            if @S@.byte(@I@.to_u64()).to_i64() == 93i64 { @C@ = @I@; break }
            @I@ = @I@ + 1i64
        }
        if @C@ >= 0i64 && @C@ + 1i64 < @N@ && @S@.byte((@C@ + 1i64).to_u64()).to_i64() == 58i64 {
            @H@ = @S@[1u64..@C@.to_u64()].clone()
            @P@ = @S@[(@C@ + 2i64).to_u64()..@N@.to_u64()].clone()
            @OK@ = true
        }
    } else {
        let @C@: i64 = -1i64
        let @I@: i64 = 0i64
        while @I@ < @N@ {
            if @S@.byte(@I@.to_u64()).to_i64() == 58i64 { @C@ = @I@ }
            @I@ = @I@ + 1i64
        }
        if @C@ >= 0i64 {
            @H@ = @S@[0u64..@C@.to_u64()].clone()
            @P@ = @S@[(@C@ + 1i64).to_u64()..@N@.to_u64()].clone()
            @OK@ = true
        }
    }
}
(@H@, @P@, @OK@)
})"""
            code = tpl.replace("@A@", a_code).replace("@S@", nv + "_s").replace("@N@", nv + "_n").replace("@H@", nv + "_h").replace("@P@", nv + "_p").replace("@OK@", nv + "_ok").replace("@C@", nv + "_c").replace("@I@", nv + "_i")
            return code, "tuple<str, str, bool>"
        if name == "__go_url_values" and len(node.args) % 2 == 0 and not node.keywords:
            vv = self.fresh("go_uv")
            lines = ["({", "    let " + vv + ": Map<str, str> = Map.new<str, str>()"]
            for i in range(0, len(node.args), 2):
                kc, kt = self.expr(node.args[i])
                vc, vt = self.expr(node.args[i + 1])
                if kt != "str" or vt != "str":
                    raise UnsupportedDraft("url.Values entries need str")
                lines.append("    " + vv + ".insert((" + kc + ").clone(), (" + vc + ").clone())")
            lines.append("    " + vv)
            lines.append("})")
            return "\n".join(lines), "urlvalues"
        if name == "__go_url_parse" and len(node.args) == 1 and not node.keywords:
            c, t = self.expr(node.args[0])
            if t != "str":
                raise UnsupportedDraft("url.Parse needs str")
            names = {}
            for key in ["S","N","HS","SE","C0","SI","CC","SCHEME","REST","HOST","REM","RN","J","JC","AUTH","AN","AP","AI","RN2","FS","FI","WOF","FRAGRAW","WN","QP","QI","PATHRAW","RAWQ","PATHD","OKP","FRAGD","OKF","OK"]:
                names[key] = self.fresh("go_up_" + key.lower())
            tpl = """({
let @S@: str = (@C@).clone()
let @N@: i64 = @S@.len().to_i64()
let @HS@: bool = false
let @SE@: i64 = 0i64
if @N@ > 0i64 {
    let @C0@: i64 = @S@.byte(0u64).to_i64()
    if (@C0@ >= 65i64 && @C0@ <= 90i64) || (@C0@ >= 97i64 && @C0@ <= 122i64) {
        let @SI@: i64 = 1i64
        while @SI@ < @N@ {
            let @CC@: i64 = @S@.byte(@SI@.to_u64()).to_i64()
            if @CC@ == 58i64 {
                @HS@ = true
                @SE@ = @SI@
                @SI@ = @N@
            } else if (@CC@ >= 65i64 && @CC@ <= 90i64) || (@CC@ >= 97i64 && @CC@ <= 122i64) || (@CC@ >= 48i64 && @CC@ <= 57i64) || @CC@ == 43i64 || @CC@ == 45i64 || @CC@ == 46i64 {
                @SI@ = @SI@ + 1i64
            } else {
                @SI@ = @N@
            }
        }
    }
}
let @SCHEME@: str = ""
let @REST@: str = @S@.clone()
if @HS@ {
    @SCHEME@ = @S@[0u64..@SE@.to_u64()].clone().lower()
    @REST@ = @S@[(@SE@ + 1i64).to_u64()..@N@.to_u64()].clone()
}
let @HOST@: str = ""
let @REM@: str = ""
if std.text.starts_with(@REST@, "//") {
    let @RN@: i64 = @REST@.len().to_i64()
    let @J@: i64 = 2i64
    while @J@ < @RN@ {
        let @JC@: i64 = @REST@.byte(@J@.to_u64()).to_i64()
        if @JC@ == 47i64 || @JC@ == 63i64 || @JC@ == 35i64 { break }
        @J@ = @J@ + 1i64
    }
    let @AUTH@: str = @REST@[2u64..@J@.to_u64()].clone()
    let @AN@: i64 = @AUTH@.len().to_i64()
    let @AP@: i64 = -1i64
    let @AI@: i64 = 0i64
    while @AI@ < @AN@ {
        if @AUTH@.byte(@AI@.to_u64()).to_i64() == 64i64 { @AP@ = @AI@ }
        @AI@ = @AI@ + 1i64
    }
    if @AP@ >= 0i64 {
        @HOST@ = @AUTH@[(@AP@ + 1i64).to_u64()..@AN@.to_u64()].clone()
    } else {
        @HOST@ = @AUTH@.clone()
    }
    @REM@ = @REST@[@J@.to_u64()..@RN@.to_u64()].clone()
} else if @HS@ {
    @REM@ = ""
} else {
    @REM@ = @REST@.clone()
}
let @RN2@: i64 = @REM@.len().to_i64()
let @FS@: i64 = -1i64
let @FI@: i64 = 0i64
while @FI@ < @RN2@ {
    if @REM@.byte(@FI@.to_u64()).to_i64() == 35i64 { @FS@ = @FI@; break }
    @FI@ = @FI@ + 1i64
}
let @WOF@: str = ""
if @FS@ >= 0i64 {
    @WOF@ = @REM@[0u64..@FS@.to_u64()].clone()
} else {
    @WOF@ = @REM@.clone()
}
let @FRAGRAW@: str = ""
if @FS@ >= 0i64 {
    @FRAGRAW@ = @REM@[(@FS@ + 1i64).to_u64()..@RN2@.to_u64()].clone()
}
let @WN@: i64 = @WOF@.len().to_i64()
let @QP@: i64 = -1i64
let @QI@: i64 = 0i64
while @QI@ < @WN@ {
    if @WOF@.byte(@QI@.to_u64()).to_i64() == 63i64 { @QP@ = @QI@; break }
    @QI@ = @QI@ + 1i64
}
let @PATHRAW@: str = ""
if @QP@ >= 0i64 {
    @PATHRAW@ = @WOF@[0u64..@QP@.to_u64()].clone()
} else {
    @PATHRAW@ = @WOF@.clone()
}
let @RAWQ@: str = ""
if @QP@ >= 0i64 {
    @RAWQ@ = @WOF@[(@QP@ + 1i64).to_u64()..@WN@.to_u64()].clone()
}
let @PATHD@: str = ""
let @OKP@: bool = try { std.url.decode_component(@PATHRAW@, mut @PATHD@)?; true } catch { std.Malformed { .. } => false }
let @FRAGD@: str = ""
let @OKF@: bool = try { std.url.decode_component(@FRAGRAW@, mut @FRAGD@)?; true } catch { std.Malformed { .. } => false }
let @OK@: bool = @OKP@ && @OKF@
((@SCHEME@, @HOST@, @PATHD@, @RAWQ@, @FRAGD@), @OK@)
})"""
            code = tpl.replace("@C@", c)
            for key, name in sorted(names.items(), key=lambda kv: -len(kv[0])):
                code = code.replace("@" + key + "@", name)
            return code, "tuple<url, bool>"
        if name in ("__go_url_query_escape", "__go_url_path_escape") and len(node.args) == 1 and not node.keywords:
            s_code, s_type = self.expr(node.args[0])
            if s_type != "str":
                raise UnsupportedDraft("url escape needs str")
            out = self.fresh("go_url_o")
            fn = "std.url.encode_form" if name == "__go_url_query_escape" else "std.url.encode_component"
            reps = [("%7E", "~")] if name == "__go_url_query_escape" else [("%24", "$"), ("%26", "&"), ("%2B", "+"), ("%3A", ":"), ("%3D", "="), ("%40", "@")]
            expr = out
            for old_s, new_s in reps:
                expr = f"{expr}.replace({blood_literal(old_s)}, {blood_literal(new_s)})"
            return f'({{ let {out} = ""; {fn}(mut {out}, {s_code}); {expr} }})', "str"
        if name == "__go_html_escape_string" and len(node.args) == 1 and not node.keywords:
            s_code, s_type = self.expr(node.args[0])
            if s_type != "str":
                raise UnsupportedDraft("html.EscapeString needs str")
            out_expr = f"({s_code}).clone()"
            for old_s, new_s in (("&", "&amp;"), ("'", "&#39;"), ("<", "&lt;"), (">", "&gt;"), ('"', "&#34;")):
                out_expr = f"{out_expr}.replace({blood_literal(old_s)}, {blood_literal(new_s)})"
            return out_expr, "str"
        if name in ("__go_url_query_unescape", "__go_url_path_unescape") and len(node.args) == 1 and not node.keywords:
            s_code, s_type = self.expr(node.args[0])
            if s_type != "str":
                raise UnsupportedDraft("url unescape needs str")
            sv = self.fresh("go_url_s")
            ov = self.fresh("go_url_v")
            kv = self.fresh("go_url_k")
            prep = f'{s_code}.replace("+", " ")' if name == "__go_url_query_unescape" else s_code
            return (
                f"({{ let {sv}: str = ({prep}).clone(); let {ov}: str = \"\"; "
                f"let {kv}: bool = try {{ std.url.decode_component({sv}, mut {ov})?; true }} catch {{ std.Malformed {{ .. }} => false }}; "
                f"({ov}, {kv}) }})",
                "tuple<str, bool>",
            )
        if name == "__go_b64_encode" and len(node.args) == 2 and isinstance(node.args[0], ast.Constant) and not node.keywords:
            variant = "std.enc.Base64." + str(node.args[0].value)
            code, btype = self.expr(node.args[1])
            if btype == "str":
                code = f"std.bytes.of_str({code})"
            elif btype != "bytes":
                raise UnsupportedDraft("base64 encode needs bytes")
            return f"std.enc.base64_str({code}, {variant})", "str"
        if name == "__go_b64_decode" and len(node.args) == 2 and isinstance(node.args[0], ast.Constant) and not node.keywords:
            variant = "std.enc.Base64." + str(node.args[0].value)
            s_code, s_type = self.expr(node.args[1])
            if s_type != "str":
                raise UnsupportedDraft("base64 decode needs str")
            tv, okv = self.fresh("go_b64_v"), self.fresh("go_b64_k")
            sb = self.fresh("go_b64_s")
            return (
                f"({{ let {sb}: Vec<u8> = std.bytes.of_str({s_code}); "
                f"let {tv}: Vec<u8> = try {{ std.enc.base64_decode_vec({sb}, {variant})? }} catch {{ std.Malformed {{ .. }} => Vec.new<u8>() }}; "
                f"let {okv}: bool = try {{ let _ = std.enc.base64_decode_vec({sb}, {variant})?; true }} catch {{ std.Malformed {{ .. }} => false }}; "
                f"({tv}, {okv}) }})",
                "tuple<bytes, bool>",
            )
        if name == "__go_digest" and len(node.args) == 2 and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str) and not node.keywords:
            kind = node.args[0].value
            data_code, data_type = self.expr(node.args[1])
            if data_type == "str":
                data_code = f"std.bytes.of_str({data_code})"
            elif data_type != "bytes":
                raise UnsupportedDraft("digest needs bytes")
            fn = {"sha256": "std.crypto.sha256", "sha1": "std.crypto.sha1", "md5": "std.crypto.md5", "sha512": "std.crypto.sha512"}.get(kind)
            if fn is None:
                raise UnsupportedDraft(f"unsupported digest {kind}")
            var = self.fresh("go_dg")
            return f"({{ let {var}: Vec<u8> = {fn}({data_code}).to_vec(); {var} }})", "bytes"
        if (name == "__go_binary_read" and len(node.args) == 3 and not node.keywords
                and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, bool)
                and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str)):
            big = node.args[0].value
            method = node.args[1].value
            width = {"Uint8": 1, "Uint16": 2, "Uint32": 4, "Uint64": 8}.get(method)
            if width is None:
                raise UnsupportedDraft("unsupported binary read width")
            ac, at = self.expr(node.args[2])
            if at not in ("bytes", "list<i64>"):
                raise UnsupportedDraft("binary read needs bytes")
            p = self.fresh("go_br")
            elem = f"{p}_b[{p}_i.to_u64()].to_i64()" if at == "bytes" else f"{p}_b[{p}_i.to_u64()]"
            if big:
                step = f"    {p}_v = ({p}_v << 8i64) | {p}_x"
            else:
                step = f"    {p}_v = {p}_v | ({p}_x << ({p}_i * 8i64))"
            return (
                f"({{ let {p}_b: Vec<u8> = ({ac}).clone()\n"
                f"    let {p}_v: i64 = 0i64\n"
                f"    let {p}_i: i64 = 0i64\n"
                f"    while {p}_i < {width}i64 {{\n"
                f"        let {p}_x: i64 = {elem}\n"
                f"{step}\n"
                f"        {p}_i = {p}_i + 1i64\n"
                f"    }}\n"
                f"    {p}_v\n"
                f"}})",
                "i64",
            )
        if name == "__go_hex_encode" and len(node.args) == 1 and not node.keywords:
            data_code, data_type = self.expr(node.args[0])
            if data_type not in ("bytes", "str"):
                raise UnsupportedDraft("hex.EncodeToString needs bytes")
            if data_type == "str":
                data_code = f"std.bytes.of_str({data_code})"
            return f"std.enc.hex_str({data_code})", "str"
        if name == "__go_hex_decode" and len(node.args) == 1 and not node.keywords:
            text_code, text_type = self.expr(node.args[0])
            if text_type != "str":
                raise UnsupportedDraft("hex.DecodeString needs str")
            s = self.fresh("go_hx_s")
            out = self.fresh("go_hx_o")
            ok = self.fresh("go_hx_k")
            i = self.fresh("go_hx_i")
            a = self.fresh("go_hx_a")
            b = self.fresh("go_hx_b")
            ca = self.fresh("go_hx_ca")
            cb = self.fresh("go_hx_cb")
            lines = [
                "({",
                f"    let {s}: str = ({text_code}).clone()",
                f"    let {out} = Vec.new<u8>()",
                f"    let {ok}: bool = {s}.len() % 2u64 == 0u64",
                f"    let {i}: u64 = 0u64",
                f"    while {ok} && {i} < {s}.len() {{",
                f"        let {ca}: i64 = {s}.byte({i}).to_i64()",
                f"        let {cb}: i64 = {s}.byte({i} + 1u64).to_i64()",
                f"        let {a}: i64 = (if {ca} >= 48i64 && {ca} <= 57i64 {{ {ca} - 48i64 }} else if {ca} >= 97i64 && {ca} <= 102i64 {{ {ca} - 87i64 }} else if {ca} >= 65i64 && {ca} <= 70i64 {{ {ca} - 55i64 }} else {{ -1i64 }})",
                f"        let {b}: i64 = (if {cb} >= 48i64 && {cb} <= 57i64 {{ {cb} - 48i64 }} else if {cb} >= 97i64 && {cb} <= 102i64 {{ {cb} - 87i64 }} else if {cb} >= 65i64 && {cb} <= 70i64 {{ {cb} - 55i64 }} else {{ -1i64 }})",
                f"        if {a} < 0i64 || {b} < 0i64 {{ {ok} = false }} else {{ {out}.push(({a} * 16i64 + {b}).to_u8()) }}",
                f"        {i} = {i} + 2u64",
                "    }",
                f"    ({out}, {ok})",
                "})",
            ]
            return "\n".join(lines), "tuple<bytes, bool>"
        if name == "__go_ct_compare" and len(node.args) == 2 and not node.keywords:
            ac, at = self.expr(node.args[0])
            bc, bt = self.expr(node.args[1])
            if at == "str":
                ac, at = f"std.bytes.of_str({ac})", "bytes"
            if bt == "str":
                bc, bt = f"std.bytes.of_str({bc})", "bytes"
            if at != "bytes" or bt != "bytes":
                raise UnsupportedDraft("ConstantTimeCompare needs bytes")
            x = self.fresh("go_ct_x")
            y = self.fresh("go_ct_y")
            r = self.fresh("go_ct_r")
            i = self.fresh("go_ct_i")
            return (
                f"({{ let {x}: Vec<u8> = ({ac}).clone(); let {y}: Vec<u8> = ({bc}).clone(); "
                f"let {r}: i64 = (if {x}.len() == {y}.len() {{ 1 }} else {{ 0 }}); "
                f"if {x}.len() == {y}.len() {{ let {i}: u64 = 0u64; while {i} < {x}.len() {{ if {x}[{i}] != {y}[{i}] {{ {r} = 0 }}; {i} = {i} + 1u64 }} }}; {r} }})",
                "i64",
            )
        if name == "__go_parse_f64" and len(node.args) == 1 and not node.keywords:
            s_code, s_type = self.expr(node.args[0])
            if s_type != "str":
                raise UnsupportedDraft("ParseFloat needs str")
            v = self.fresh("go_pf_v")
            ok = self.fresh("go_pf_k")
            arg = self.fresh("go_pf_a")
            return (
                f"({{ let {arg}: str = {s_code}; "
                f"let {v}: f64 = try {{ std.num.parse_f64({arg}.clone())? }} catch {{ std.Malformed {{ .. }} => 0.0 }}; "
                f"let {ok}: bool = try {{ let _ = std.num.parse_f64({arg}.clone())?; true }} catch {{ std.Malformed {{ .. }} => false }}; "
                f"({v}, {ok}) }})",
                "tuple<f64, bool>",
            )
        if name == "__go_format_int" and len(node.args) == 2 and not node.keywords:
            x_code, x_type = self.expr(node.args[0])
            base_node = node.args[1]
            if x_type != "i64" or not (isinstance(base_node, ast.Constant) and isinstance(base_node.value, int) and base_node.value in (2, 8, 10, 16, 36)):
                raise UnsupportedDraft("FormatInt base")
            base = base_node.value
            value = self.fresh("go_fiv")
            neg = self.fresh("go_fin")
            q = self.fresh("go_fiq")
            buf = self.fresh("go_fib")
            d = self.fresh("go_fid")
            s = self.fresh("go_fis")
            i = self.fresh("go_fii")
            lines = [
                "({",
                f"        let {value}: i64 = ({x_code})",
                f"        let {neg}: bool = {value} < 0i64",
                f"        let {q}: i64 = if {neg} {{ -{value} }} else {{ {value} }}",
                f"        let {buf} = Vec.new<str>()",
                f'        if {q} == 0i64 {{ {buf}.push("0") }}',
                f"        while {q} > 0i64 {{",
                f"            let {d}: i64 = {q} % {base}i64",
                f"            {buf}.push(if {d} < 10i64 {{ std.text.from_scalar((48i64 + {d}).to_u32()) }} else {{ std.text.from_scalar((87i64 + {d}).to_u32()) }})",
                f"            {q} = {q} / {base}i64",
                "        }",
                f'        let {s}: str = ""',
                f"        let {i}: i64 = {buf}.len().to_i64() - 1i64",
                f"        while {i} >= 0i64 {{",
                f'            {s} = "${{{s}}}${{{buf}[{i}.to_u64()].clone()}}"',
                f"            {i} = {i} - 1i64",
                "        }",
                f'        if {neg} {{ "-${{{s}}}" }} else {{ {s} }}',
                "    })",
            ]
            return "\n".join(lines), "str"
        if name in ("__go_fields_func", "__go_contains_func", "__go_index_func") and len(node.args) == 2 and not node.keywords:
            s_code, s_type = self.expr(node.args[0])
            if s_type != "str":
                raise UnsupportedDraft("strings.Func helper needs str")
            closure_node = node.args[1]
            src_var = self.fresh("go_ff_s")
            out_var = self.fresh("go_ff_out")
            cur_var = self.fresh("go_ff_cur")
            pair_var = self.fresh("go_ff_pair")
            ch_var = self.fresh("go_ff_ch")
            u_var = self.fresh("go_ff_u")
            code_var = self.fresh("go_ff_c")
            if isinstance(closure_node, ast.Call) and isinstance(closure_node.func, ast.Name) and not closure_node.args and closure_node.func.id in self.functions:
                fn_name, ret_type = self.functions[closure_node.func.id]
                if ret_type != "bool":
                    raise UnsupportedDraft("Func predicate must return bool")
                q = "?" if self.question_calls else ""
                pred_code, pred_type = f"{fn_name}({code_var}){q}", "bool"
            else:
                pred_code, pred_type = self.inline_closure_expr(closure_node, arg_codes=[(code_var, "i64")])
            if pred_type != "bool":
                raise UnsupportedDraft("Func predicate must return bool")
            if name == "__go_contains_func":
                lines = [
                    "({",
                    f"    let {src_var}: str = ({s_code}).clone()",
                    f"    let {out_var}: bool = false",
                    f"    for {pair_var} in {src_var}.char_indices() {{",
                    f"        let {u_var}: u32 = {pair_var}.1",
                    f"        let {code_var}: i64 = {u_var}.to_i64()",
                    f"        let {ch_var}: bool = {pred_code}",
                    f"        if {ch_var} {{ {out_var} = true; break }}",
                    "    }",
                    f"    {out_var}",
                    "})",
                ]
                return "\n".join(lines), "bool"
            if name == "__go_index_func":
                lines = [
                    "({",
                    f"    let {src_var}: str = ({s_code}).clone()",
                    f"    let {out_var}: i64 = -1i64",
                    f"    for {pair_var} in {src_var}.char_indices() {{",
                    f"        let {u_var}: u32 = {pair_var}.1",
                    f"        let {code_var}: i64 = {u_var}.to_i64()",
                    f"        let {ch_var}: bool = {pred_code}",
                    f"        if {ch_var} {{ {out_var} = {pair_var}.0.to_i64(); break }}",
                    "    }",
                    f"    {out_var}",
                    "})",
                ]
                return "\n".join(lines), "i64"
            lines = [
                "({",
                f"    let {src_var}: str = ({s_code}).clone()",
                f"    let {out_var} = Vec.new<str>()",
                f"    let {cur_var} = std.bytes.Bytes.new()",
                f"    for {pair_var} in {src_var}.char_indices() {{",
                f"        let {u_var}: u32 = {pair_var}.1",
                f"        let {code_var}: i64 = {u_var}.to_i64()",
                f"        let {ch_var}: bool = {pred_code}",
                f"        if {ch_var} {{",
                f"            if {cur_var}.len() > 0u64 {{ {out_var}.push({cur_var}.to_str() ?? \"\"); {cur_var} = std.bytes.Bytes.new() }}",
                "        } else {",
                f'            let {cur_var}_b = ""',
                f"            std.text.push_char(mut {cur_var}_b, std.text.Char({u_var}))",
                f"            {cur_var}.push_str({cur_var}_b)",
                "        }",
                "    }",
                f'    if {cur_var}.len() > 0u64 {{ {out_var}.push({cur_var}.to_str() ?? "") }}',
                f"    {out_var}",
                "})",
            ]
            return "\n".join(lines), "list<str>"
        if name == "__go_fmt_value" and len(node.args) == 1 and not node.keywords:
            code, btype = self.expr(node.args[0])
            if btype == "str":
                return code, "str"
            if btype == "i64":
                return blood_interp([("expr", code)]), "str"
            if btype == "bool":
                return f'(if {code} {{ "true" }} else {{ "false" }})', "str"
            if btype == "f64":
                v = self.fresh("go_fv")
                return f"({{ let {v} = \"\"; std.text.push_f64_shortest(mut {v}, {code}); {v} }})", "str"
            raise UnsupportedDraft("unsupported %v value")
        if name == "__go_fmt_int" and len(node.args) == 2 and isinstance(node.args[1], ast.Constant) and not node.keywords:
            code, btype = self.expr(node.args[0])
            width = node.args[1].value
            if btype != "i64" or not isinstance(width, int):
                raise UnsupportedDraft("fmt %d needs int")
            if width == 0:
                return blood_interp([("expr", f"({code})")]), "str"
            v = self.fresh("go_fi_v")
            s = self.fresh("go_fi_s")
            d = self.fresh("go_fi_d")
            n = self.fresh("go_fi_n")
            pd = self.fresh("go_fi_p")
            lines = [
                "({",
                f"    let {v}: i64 = ({code})",
                f"    let {s}: str = {blood_interp([('expr', v)])}",
                f"    let {d}: str = if {v} < 0i64 {{ {s}[1u64..{s}.len()].clone() }} else {{ {s}.clone() }}",
                f"    let {n}: i64 = {width}i64 - {s}.len().to_i64()",
                f'    let {pd}: str = if {n} > 0i64 {{ std.text.repeat("0", {n}.to_u64()) }} else {{ "" }}',
                f'    if {v} < 0i64 {{ "-${{{pd}}}${{{d}}}" }} else {{ "${{{pd}}}${{{d}}}" }}',
                "})",
            ]
            return "\n".join(lines), "str"
        if name == "__go_fmt_hex" and len(node.args) == 3 and isinstance(node.args[1], ast.Constant) and isinstance(node.args[2], ast.Constant) and not node.keywords:
            code, btype = self.expr(node.args[0])
            width = node.args[1].value
            upper = bool(node.args[2].value)
            if not isinstance(width, int):
                raise UnsupportedDraft("fmt %x width")
            if btype in ("bytes", "str"):
                hx = self.fresh("go_fh_s")
                data = code if btype == "bytes" else f"std.bytes.of_str({code})"
                lines = ["({", f"    let {hx}: str = std.enc.hex_str({data})"]
                if upper:
                    lines.append(f"    let {hx}_u: str = {hx}.upper()")
                    hx = f"{hx}_u"
                if width:
                    n = self.fresh("go_fh_n")
                    pd = self.fresh("go_fh_p")
                    lines.append(f"    let {n}: i64 = {width}i64 - {hx}.len().to_i64()")
                    lines.append(f'    let {pd}: str = if {n} > 0i64 {{ std.text.repeat("0", {n}.to_u64()) }} else {{ "" }}')
                    lines.append(f'    "${{{pd}}}${{{hx}}}"')
                else:
                    lines.append(f"    {hx}")
                lines.append("})")
                return "\n".join(lines), "str"
            if btype != "i64":
                raise UnsupportedDraft("fmt %x needs int or bytes")
            v = self.fresh("go_fx_v")
            neg = self.fresh("go_fx_n")
            q = self.fresh("go_fx_q")
            buf = self.fresh("go_fx_b")
            dg = self.fresh("go_fx_d")
            s = self.fresh("go_fx_s")
            i = self.fresh("go_fx_i")
            n = self.fresh("go_fx_z")
            pd = self.fresh("go_fx_p")
            lines = [
                "({",
                f"    let {v}: i64 = ({code})",
                f"    let {neg}: bool = {v} < 0i64",
                f"    let {q}: i64 = if {neg} {{ -{v} }} else {{ {v} }}",
                f"    let {buf} = Vec.new<str>()",
                f'    if {q} == 0i64 {{ {buf}.push("0") }}',
                f"    while {q} > 0i64 {{",
                f"        let {dg}: i64 = {q} % 16i64",
                f'        {buf}.push(if {dg} < 10i64 {{ std.text.from_scalar((48i64 + {dg}).to_u32()) }} else {{ std.text.from_scalar(({87 if not upper else 55}i64 + {dg}).to_u32()) }})',
                f"        {q} = {q} / 16i64",
                "    }",
                f'    let {s}: str = ""',
                f"    let {i}: i64 = {buf}.len().to_i64() - 1i64",
                f"    while {i} >= 0i64 {{",
                f'        {s} = "${{{s}}}${{{buf}[{i}.to_u64()].clone()}}"',
                f"        {i} = {i} - 1i64",
                "    }",
            ]
            if width:
                lines.append(f"    let {n}: i64 = {width}i64 - {s}.len().to_i64() - (if {neg} {{ 1i64 }} else {{ 0i64 }})")
                lines.append(f'    let {pd}: str = if {n} > 0i64 {{ std.text.repeat("0", {n}.to_u64()) }} else {{ "" }}')
                lines.append(f'    if {neg} {{ "-${{{pd}}}${{{s}}}" }} else {{ "${{{pd}}}${{{s}}}" }}')
            else:
                lines.append(f'    if {neg} {{ "-${{{s}}}" }} else {{ {s} }}')
            lines.append("})")
            return "\n".join(lines), "str"
        if name == "__go_fmt_quote" and len(node.args) == 1 and not node.keywords:
            code, btype = self.expr(node.args[0])
            if btype != "str":
                raise UnsupportedDraft("fmt %q needs str")
            return f"std.text.fmt_quoted({code})", "str"
        if name == "__go_fmt_float" and len(node.args) == 2 and isinstance(node.args[1], ast.Constant) and not node.keywords:
            code, btype = self.expr(node.args[0])
            prec = node.args[1].value
            if btype not in ("i64", "f64") or not isinstance(prec, int) or prec < 0 or prec > 18:
                raise UnsupportedDraft("fmt %f needs float")
            value = code if btype == "f64" else f"({code}.to_f64())"
            return f"std.text.fmt_f64_fixed_ties_even({value}, {prec}u64)", "str"
        if name == "__go_fmt_char" and len(node.args) == 1 and not node.keywords:
            code, btype = self.expr(node.args[0])
            if btype != "i64":
                raise UnsupportedDraft("fmt %c needs int")
            v = self.fresh("go_fc")
            return f'({{ let {v} = ""; std.text.push_char(mut {v}, std.text.Char(({code}).to_u32())); {v} }})', "str"
        if name == "__go_hash_sum" and len(node.args) == 2 and isinstance(node.args[0], ast.Name) and isinstance(node.args[1], ast.Constant) and not node.keywords:
            hname = node.args[0].id
            kind = node.args[1].value
            if self.types.get(hname) != "builder":
                raise UnsupportedDraft("hash Sum on unknown hasher")
            data = f"{hname}.view_of()"
            if kind == "hmac_sha256":
                key_name = f"{hname}_key"
                if self.types.get(key_name) != "bytes":
                    raise UnsupportedDraft("hmac key missing")
                digest = f"std.crypto.hmac_sha256({key_name}.view_of(), {data})"
            else:
                fn = {"sha256": "std.crypto.sha256", "sha1": "std.crypto.sha1", "md5": "std.crypto.md5", "sha512": "std.crypto.sha512"}.get(kind)
                if fn is None:
                    raise UnsupportedDraft("unsupported hash algorithm")
                digest = f"{fn}({data})"
            var = self.fresh("go_hs")
            return f"({{ let {var}: Vec<u8> = {digest}.to_vec(); {var} }})", "bytes"
        if name == "__go_append" and len(node.args) >= 1 and not node.keywords:
            base_code, base_type = self.expr(node.args[0])
            if base_type == "bytes":
                var = self.fresh("go_ap")
                lines = [f"({{\n    let {var}: Vec<u8> = ({base_code}).clone()"]
                for arg in node.args[1:]:
                    if isinstance(arg, ast.Starred):
                        spread_code, spread_type = self.expr(arg.value)
                        if spread_type != "bytes":
                            raise UnsupportedDraft("append spread type mismatch")
                        item = self.fresh("go_ai")
                        lines.append(f"    for {item} in {spread_code} {{\n        {var}.push({item})\n    }}")
                    else:
                        code, etype = self.expr(arg)
                        if etype != "i64":
                            raise UnsupportedDraft("append element type mismatch")
                        if code.isdigit() or (code.startswith("-") and code[1:].isdigit()):
                            code = f"{code}i64"
                        lines.append(f"    {var}.push(({code}).to_u8())")
                lines.append(f"    {var}\n}})")
                return "\n".join(lines), "bytes"
            if not (isinstance(base_type, str) and base_type.startswith("list<") and base_type.endswith(">")):
                raise UnsupportedDraft("append target is not a list")
            inner = base_type[5:-1]
            var = self.fresh("go_ap")
            lines = [f"({{\n    let {var} = ({base_code}).clone()"]
            for arg in node.args[1:]:
                if isinstance(arg, ast.Starred):
                    spread_code, spread_type = self.expr(arg.value)
                    if spread_type != base_type:
                        raise UnsupportedDraft("append spread type mismatch")
                    item = self.fresh("go_ai")
                    pushed = f"{item}.clone()" if (inner == "str" or (isinstance(inner, str) and inner.startswith(("list<", "map<")))) else item
                    lines.append(f"    for {item} in {spread_code} {{\n        {var}.push({pushed})\n    }}")
                else:
                    code, etype = self.expr(arg)
                    if etype != inner:
                        raise UnsupportedDraft("append element type mismatch")
                    if inner == "str" and not isinstance(arg, ast.Constant):
                        code = f"{code}.clone()"
                    elif isinstance(inner, str) and inner.startswith(("list<", "map<")) and not isinstance(arg, ast.Call):
                        code = f"{code}.clone()"
                    lines.append(f"    {var}.push({code})")
            lines.append(f"    {var}\n}})")
            return "\n".join(lines), base_type
        if name == "__go_copy" and len(node.args) == 2 and not node.keywords:
            dst_node, src_node = node.args
            if isinstance(dst_node, ast.Subscript) and isinstance(dst_node.slice, ast.Slice) and dst_node.slice.lower is None and dst_node.slice.upper is None and isinstance(dst_node.value, ast.Name):
                dst_node = dst_node.value
            if not isinstance(dst_node, ast.Name):
                raise UnsupportedDraft("copy target must be a local list")
            dst_code, dst_type = self.expr(dst_node)
            src_code, src_type = self.expr(src_node)
            if dst_type == "bytes" and src_type == "bytes":
                var = self.fresh("go_cp")
                item = self.fresh("go_cpi")
                srcv = self.fresh("go_cps")
                return (
                    f"({{ let {srcv}: Vec<u8> = ({src_code}).clone(); let {var}: i64 = if {dst_code}.len() < {srcv}.len() {{ {dst_code}.len().to_i64() }} else {{ {srcv}.len().to_i64() }}; "
                    f"for {item} in 0..{var} {{ {dst_code}[{item}.to_u64()] = {srcv}[{item}.to_u64()] }}; {var} }})",
                    "i64",
                )
            if not (isinstance(dst_type, str) and dst_type.startswith("list<") and dst_type.endswith(">")) or dst_type != src_type:
                raise UnsupportedDraft("copy needs matching lists")
            inner = dst_type[5:-1]
            var = self.fresh("go_cp")
            item = self.fresh("go_cpi")
            value = f"{item}.clone()" if (inner == "str" or (isinstance(inner, str) and inner.startswith(("list<", "map<")))) else item
            return (
                f"({{ let {var}: i64 = if {dst_code}.len() < ({src_code}).len() {{ {dst_code}.len().to_i64() }} else {{ ({src_code}).len().to_i64() }}; "
                f"for {item} in 0..{var} {{ {dst_code}[{item}.to_u64()] = ({src_code})[{item}.to_u64()].clone() }}; {var} }})",
                "i64",
            )
        if name == "__go_byte" and len(node.args) == 1 and not node.keywords:
            code, btype = self.expr(node.args[0])
            if btype == "i64":
                return f"(({code}) & 255i64)", "i64"
            if btype == "f64":
                return f"(({code}.to_i64()) & 255i64)", "i64"
            raise UnsupportedDraft("byte conversion needs integer")
        if name == "__go_rune" and len(node.args) == 1 and not node.keywords:
            code, btype = self.expr(node.args[0])
            if btype == "i64":
                base = "(" + code + ")"
            elif btype == "f64":
                base = "(" + code + ".to_i64())"
            else:
                raise UnsupportedDraft("rune conversion needs integer")
            return (
                "{\n"
                "    let go_rune_t: i64 = " + base + " & 4294967295i64\n"
                "    (if go_rune_t >= 2147483648i64 { go_rune_t - 4294967296i64 } else { go_rune_t })\n"
                "}",
                "i64",
            )
        if name == "__go_runes" and len(node.args) == 1 and not node.keywords:
            s_code, s_type = self.expr(node.args[0])
            if s_type != "str":
                raise UnsupportedDraft("[]rune conversion needs str input")
            return (
                "({\n"
                f"    let go_ru_s: str = ({s_code}).clone()\n"
                "    let go_ru_out = Vec.new<i64>()\n"
                "    for go_ru_ch in go_ru_s.chars() {\n"
                "        let go_ru_u: u32 = go_ru_ch\n"
                "        go_ru_out.push(go_ru_u.to_i64())\n"
                "    }\n"
                "    go_ru_out\n"
                "})",
                "list<i64>",
            )
        if name == "__go_strings_map" and len(node.args) == 1 and not node.keywords and hasattr(node, "go_map_cases"):
            s_code, s_type = self.expr(node.args[0])
            if s_type != "str":
                raise UnsupportedDraft("strings.Map needs str input")
            if "go_map_r" in self.types:
                raise UnsupportedDraft("nested strings.Map")
            saved_types = dict(self.types)
            saved_declared = set(self.declared)
            self.types["go_map_r"] = "i64"
            try:
                translated_cases = []
                for cond_node, val_node in node.go_map_cases:
                    cond_code, cond_type = self.expr(cond_node)
                    if cond_type != "bool":
                        raise UnsupportedDraft("strings.Map condition must be bool")
                    translated_cases.append((cond_code, self.strings_map_value(val_node)))
                default_code = self.strings_map_value(node.go_map_default)
            finally:
                self.types = saved_types
                self.declared = saved_declared
            result = default_code
            for cond_code, val_code in reversed(translated_cases):
                result = f"(if {cond_code} {{ {val_code} }} else {{ {result} }})"
            lines = [
                "{",
                "    let go_sm_s: str = (" + s_code + ").clone()",
                "    let go_sm_out = std.bytes.Bytes.new()",
                "    for go_sm_ch in go_sm_s.chars() {",
                "        let go_sm_u: u32 = go_sm_ch",
                "        let go_map_r: i64 = go_sm_u.to_i64()",
                "        let go_sm_res: i64 = " + result,
                "        if go_sm_res >= 0i64 {",
                '            let go_sm_buf = ""',
                "            std.text.push_char(mut go_sm_buf, std.text.Char(go_sm_res.to_u32()))",
                "            go_sm_out.push_str(go_sm_buf)",
                "        }",
                "    }",
                '    go_sm_out.to_str() ?? ""',
                "}",
            ]
            return "(" + "\n".join(lines) + ")", "str"
        if name == "__go_replacer" and len(node.args) >= 3 and len(node.args) % 2 == 1 and not node.keywords:
            x_code, x_type = self.expr(node.args[0])
            if x_type != "str":
                raise UnsupportedDraft("strings.NewReplacer needs str input")
            pairs = []
            for index in range(1, len(node.args), 2):
                o_code, o_type = self.expr(node.args[index])
                n_code, n_type = self.expr(node.args[index + 1])
                if o_type != "str" or n_type != "str":
                    raise UnsupportedDraft("strings.NewReplacer needs str pairs")
                old_node = node.args[index]
                if isinstance(old_node, ast.Constant) and old_node.value == "":
                    raise UnsupportedDraft("unsupported empty NewReplacer old")
                pairs.append((o_code, n_code))
            lines = [
                "{",
                "    let go_rp_s: str = (" + x_code + ").clone()",
                "    let go_rp_out = std.bytes.Bytes.new()",
                "    let go_rp_pos: i64 = 0",
                "    let go_rp_len: i64 = go_rp_s.len().to_i64()",
            ]
            for index, (o_code, n_code) in enumerate(pairs):
                lines.append(f"    let go_rp_o{index}: str = ({o_code}).clone()")
                lines.append(f"    let go_rp_n{index}: str = ({n_code}).clone()")
            lines.append("    while go_rp_pos < go_rp_len {")
            lines.append("        let go_rp_next: i64 = -1")
            lines.append('        let go_rp_new: str = ""')
            for index in range(len(pairs)):
                lines.append(
                    f"        if go_rp_next < 0 && go_rp_pos + go_rp_o{index}.len().to_i64() <= go_rp_len && go_rp_s.is_char_boundary(go_rp_pos.to_u64() + go_rp_o{index}.len()) && go_rp_s[go_rp_pos.to_u64()..(go_rp_pos.to_u64() + go_rp_o{index}.len())].clone() == go_rp_o{index} {{ go_rp_next = go_rp_pos + go_rp_o{index}.len().to_i64(); go_rp_new = go_rp_n{index}.clone() }}"
                )
            lines.extend([
                "        if go_rp_next >= 0 {",
                "            if go_rp_new.len() > 0u64 { go_rp_out.push_str(go_rp_new) }",
                "            go_rp_pos = go_rp_next",
                "        } else {",
                "            let go_rp_j: i64 = go_rp_pos + 1",
                "            while go_rp_j < go_rp_len && !go_rp_s.is_char_boundary(go_rp_j.to_u64()) { go_rp_j = go_rp_j + 1 }",
                "            go_rp_out.push_str(go_rp_s[go_rp_pos.to_u64()..go_rp_j.to_u64()].clone())",
                "            go_rp_pos = go_rp_j",
                "        }",
                "    }",
                '    go_rp_out.to_str() ?? ""',
                "}",
            ])
            return "(" + "\n".join(lines) + ")", "str"
        return None

