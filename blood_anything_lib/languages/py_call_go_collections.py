"""Go standard-library call handlers (collections/slices/strings)."""
import ast
import json
import copy
import types
from blood_anything_lib.languages.py_common import (UnsupportedDraft, blood_interp, signed_int_literal, http_parse_time_expr, time_ns_from_civil_expr, time_civil_from_ns_expr)
from blood_anything_lib.languages.go_regex_handlers import (find_pattern, match_pattern, replace_pattern)
from blood_anything_lib.languages.go_regex import (_rx_byte_cond, _rx_parse_class, _rx_tokens, _rx_simple_class_match)
from blood_anything_lib.languages.go_types import (go_blood_type, go_return_blood_type)
from blood_anything_lib.recorders.common import (blood_default_literal, blood_literal, blood_type, normalize_structured, option_inner, safe_str, tuple_parts, type_name)


class PyCallGoCollectionsMixin:
    def _call_go_collections(self, node, name):
        if name == "__go_div" and len(node.args) == 2 and not node.keywords:
            left, lt = self.expr(node.args[0])
            right, rt = self.expr(node.args[1])
            if lt == "i64" and rt == "i64":
                return f"({left} / {right})", "i64"
            if lt in ("i64", "f64") and rt in ("i64", "f64"):
                l = self.as_f64(node.args[0], left) if lt == "i64" else left
                r = self.as_f64(node.args[1], right) if rt == "i64" else right
                return f"({l} / {r})", "f64"
            raise UnsupportedDraft("unsupported division")
        if name == "__go_index_byte" and len(node.args) == 2 and not node.keywords:
            s_code, s_type = self.expr(node.args[0])
            c_code, c_type = self.expr(node.args[1])
            if s_type != "str" or c_type != "i64":
                raise UnsupportedDraft("strings.IndexByte needs str and integer arguments")
            return (
                f"({{ let go_ib_s: str = ({s_code}).clone(); let go_ib_c: i64 = {c_code}; "
                "let go_ib_res: i64 = -1; let go_ib_i: u64 = 0u64; "
                "while go_ib_i < go_ib_s.len() { if go_ib_s.byte(go_ib_i).to_i64() == go_ib_c { go_ib_res = go_ib_i.to_i64(); break }; go_ib_i = go_ib_i + 1u64 }; go_ib_res })",
                "i64",
            )
        if name == "__go_slices_index" and len(node.args) == 2 and not node.keywords:
            seq_code, seq_type = self.expr(node.args[0])
            elem_code, elem_type = self.expr(node.args[1])
            if not (isinstance(seq_type, str) and seq_type.startswith("list<") and seq_type.endswith(">")):
                raise UnsupportedDraft("slices.Index needs a list")
            inner = seq_type[5:-1]
            if elem_type != inner or inner not in ("i64", "f64", "bool", "str"):
                raise UnsupportedDraft("slices.Index element type")
            elem_suffix = ".clone()" if inner == "str" else ""
            lines = [
                "{",
                f"    let go_si_xs: {blood_type(seq_type)} = ({seq_code}).clone()",
                f"    let go_si_v: {blood_type(inner)} = ({elem_code}){elem_suffix}",
                "    let go_si_res: i64 = -1",
                "    let go_si_i: i64 = 0",
                "    while go_si_i < go_si_xs.len().to_i64() {",
                f"        if go_si_xs[go_si_i.to_u64()]{elem_suffix} == go_si_v {{ go_si_res = go_si_i; break }}",
                "        go_si_i = go_si_i + 1",
                "    }",
                "    go_si_res",
                "}",
            ]
            return "(" + "\n".join(lines) + ")", "i64"
        if name == "__go_replace_one" and len(node.args) == 3 and not node.keywords:
            s_code, s_type = self.expr(node.args[0])
            o_code, o_type = self.expr(node.args[1])
            n_code, n_type = self.expr(node.args[2])
            if s_type != "str" or o_type != "str" or n_type != "str":
                raise UnsupportedDraft("strings.Replace needs str arguments")
            lines = [
                "{",
                f"    let go_ro_s: str = ({s_code}).clone()",
                f"    let go_ro_old: str = ({o_code}).clone()",
                f"    let go_ro_new: str = ({n_code}).clone()",
                "    if go_ro_old.len() == 0u64 {",
                '        "${go_ro_new}${go_ro_s}"',
                "    } else if std.text.contains(go_ro_s, go_ro_old) {",
                "        let go_ro_i: u64 = std.text.find(go_ro_s, go_ro_old) ?? 0u64",
                '        "${go_ro_s[0u64..go_ro_i].clone()}${go_ro_new}${go_ro_s[(go_ro_i + go_ro_old.len())..go_ro_s.len()].clone()}"',
                "    } else { go_ro_s }",
                "}",
            ]
            return "(" + "\n".join(lines) + ")", "str"
        if name == "__go_split_after" and len(node.args) == 2 and not node.keywords:
            s_code, s_type = self.expr(node.args[0])
            sep_code, sep_type = self.expr(node.args[1])
            if s_type != "str" or sep_type != "str":
                raise UnsupportedDraft("strings.SplitAfter needs str arguments")
            lines = [
                "{",
                f"    let go_sa_s: str = ({s_code}).clone()",
                f"    let go_sa_sep: str = ({sep_code}).clone()",
                "    let go_sa_out = Vec.new<str>()",
                "    let go_sa_rest: str = go_sa_s.clone()",
                '    if go_sa_s.len() == 0u64 { go_sa_out.push("") }',
                "    while std.text.contains(go_sa_rest, go_sa_sep) {",
                "        let go_sa_i: u64 = std.text.find(go_sa_rest, go_sa_sep) ?? 0u64",
                "        let go_sa_cut: u64 = go_sa_i + go_sa_sep.len()",
                "        go_sa_out.push(go_sa_rest[0u64..go_sa_cut].clone())",
                "        go_sa_rest = go_sa_rest[go_sa_cut..go_sa_rest.len()].clone()",
                "    }",
                "    if go_sa_rest.len() > 0u64 { go_sa_out.push(go_sa_rest.clone()) }",
                "    go_sa_out",
                "}",
            ]
            return "(" + "\n".join(lines) + ")", "list<str>"
        if name == "__go_index2" and len(node.args) == 2 and not node.keywords:
            if isinstance(node.args[0], ast.Name):
                raw_nested = self.constants.get(node.args[0].id)
                if (isinstance(raw_nested, dict) and raw_nested
                        and all(isinstance(row, dict) for row in raw_nested.values())
                        and all(isinstance(vv, (list, dict)) for row in raw_nested.values() for vv in row.values())):
                    vals = [vv for row in raw_nested.values() for vv in row.values()]
                    sample = vals[0]
                    if isinstance(sample, list):
                        sub = "str" if sample and isinstance(sample[0], str) else "i64"
                        inner_t = f"list<{sub}>"
                    elif isinstance(sample, dict):
                        sv = next(iter(sample.values()), "")
                        inner_t = "map<str, str>" if isinstance(sv, str) else "map<str, i64>"
                    else:
                        raise UnsupportedDraft("unsupported nested map value")
                    key_code, key_type = self.expr(node.args[1])
                    if key_type != "str":
                        raise UnsupportedDraft("map key must be str")
                    mtype = f"map<str, {inner_t}>"
                    if inner_t.startswith("map<") and inner_t.endswith(">"):
                        zero_map = f"Map.new<{inner_t[4:-1]}>()"
                    else:
                        zero_map = f"Map.new<str, {blood_type(inner_t)}>()"
                    mcode, _ = self.constant_code(raw_nested)
                    tmp, kk = self.fresh("go_tb"), self.fresh("go_tk")
                    return (
                        f"({{ let {tmp} = {mcode}\n"
                        f"    let {kk}: str = ({key_code}).clone()\n"
                        f"    if {tmp}.contains({kk}.clone()) {{ (({tmp}.get({kk}.clone()) ?? {zero_map}).clone(), true) }}"
                        f" else {{ ({zero_map}, false) }}\n"
                        f"}})",
                        f"tuple<{mtype}, bool>",
                    )
            st = self.struct_table(node.args[0])
            if st is not None:
                key_code, key_type = self.expr(node.args[1])
                if key_type != "str":
                    raise UnsupportedDraft("map key must be str")
                keys_map = {k: True for k in st[1]}
                mcode, _ = self.constant_code(keys_map)
                tmp, kk = self.fresh("go_tb"), self.fresh("go_tk")
                return (
                    f"({{ let {tmp} = {mcode}\n"
                    f"    let {kk}: str = ({key_code}).clone()\n"
                    f"    if {tmp}.contains({kk}) {{ ({kk}.clone(), true) }} else {{ (\"\", false) }}\n"
                    f"}})",
                    f"tuple<row:{st[0]}, bool>",
                )
            base_code, base_type = self.expr(node.args[0])
            if base_type == "json":
                key_code, key_type = self.expr(node.args[1])
                if key_type != "str":
                    raise UnsupportedDraft("map key must be str")
                tmp = self.fresh("go_jm")
                val = self.fresh("go_jv")
                return (f"({{ let {tmp}: std.json.Value = {base_code}; "
                        f"let {val}: std.json.Value = (std.json.Value.get({tmp}, {key_code}) ?? std.json.Value.Null); "
                        f"({val}, !std.json.Value.is_null({val})) }})", "tuple<json, bool>")
            if not (isinstance(base_type, str) and base_type.startswith("map<str, ") and base_type.endswith(">")):
                raise UnsupportedDraft("unsupported multiple assignment target")
            key_code, key_type = self.expr(node.args[1])
            if key_type != "str":
                raise UnsupportedDraft("map key must be str")
            inner = base_type[9:-1]
            if inner.startswith("map<str, ") and inner.endswith(">"):
                empty_map = f"Map.new<str, {blood_type(inner[9:-1])}>()"
                return (
                    f"(if {base_code}.contains({key_code}) {{ (({base_code}.get({key_code}) ?? {empty_map}).clone(), true) }} else {{ ({empty_map}, false) }})",
                    f"tuple<{inner}, bool>",
                )
            zero = {"i64": "0i64", "f64": "0.0", "bool": "false", "str": "\"\""}.get(inner)
            if zero is None:
                raise UnsupportedDraft("unsupported map subscript type")
            absent = {"i64": "0i64", "f64": "0.0", "bool": "false", "str": "\"\""}[inner]
            if inner == "str":
                return (
                    f"(if {base_code}.contains({key_code}) {{ (({base_code}.get({key_code}) ?? {zero}).clone(), true) }} else {{ ({absent}, false) }})",
                    "tuple<str, bool>",
                )
            return (
                f"(if {base_code}.contains({key_code}) {{ ({base_code}.get({key_code}) ?? {zero}, true) }} else {{ ({absent}, false) }})",
                f"tuple<{inner}, bool>",
            )
        if name == "__go_cutlast" and len(node.args) == 2 and not node.keywords:
            s_code, s_type = self.expr(node.args[0])
            p_code, p_type = self.expr(node.args[1])
            if s_type != "str" or p_type != "str":
                raise UnsupportedDraft("strings.CutLast needs str arguments")
            return (
                "({\n"
                f"    let go_cl_s: str = ({s_code}).clone()\n"
                f"    let go_cl_p: str = ({p_code}).clone()\n"
                "    let go_cl_i: i64 = go_cl_s.len().to_i64() - go_cl_p.len().to_i64()\n"
                "    let go_cl_res: i64 = -1\n"
                "    while go_cl_i >= 0 {\n"
                "        if go_cl_s.is_char_boundary(go_cl_i.to_u64()) && go_cl_s.is_char_boundary(go_cl_i.to_u64() + go_cl_p.len()) && go_cl_s[go_cl_i.to_u64()..(go_cl_i.to_u64() + go_cl_p.len())].clone() == go_cl_p { go_cl_res = go_cl_i; break }\n"
                "        go_cl_i = go_cl_i - 1\n"
                "    }\n"
                "    if go_cl_res >= 0 {\n"
                "        (go_cl_s[0u64..go_cl_res.to_u64()].clone(), go_cl_s[(go_cl_res.to_u64() + go_cl_p.len())..go_cl_s.len()].clone(), true)\n"
                "    } else {\n"
                "        (go_cl_s.clone(), \"\", false)\n"
                "    }\n"
                "})",
                "tuple<str, str, bool>",
            )
        if name == "__go_index_any" and len(node.args) == 2 and not node.keywords:
            s_code, s_type = self.expr(node.args[0])
            c_code, c_type = self.expr(node.args[1])
            if s_type != "str" or c_type != "str":
                raise UnsupportedDraft("strings.IndexAny needs str arguments")
            return (
                "({\n"
                f"    let go_ia_s: str = ({s_code}).clone()\n"
                f"    let go_ia_chars: str = ({c_code}).clone()\n"
                "    let go_ia_res: i64 = -1\n"
                "    for go_ia_pair in go_ia_s.char_indices() {\n"
                "        let go_ia_idx: u64 = go_ia_pair.0\n"
                "        let go_ia_ch: u32 = go_ia_pair.1\n"
                "        for go_ib_pair in go_ia_chars.char_indices() {\n"
                "            let go_ib_ch: u32 = go_ib_pair.1\n"
                "            if go_ia_ch == go_ib_ch && go_ia_res < 0 { go_ia_res = go_ia_idx.to_i64() }\n"
                "        }\n"
                "    }\n"
                "    go_ia_res\n"
                "})",
                "i64",
            )
        if name == "__go_contains_rune" and len(node.args) == 2 and not node.keywords:
            s_code, s_type = self.expr(node.args[0])
            r_code, r_type = self.expr(node.args[1])
            if s_type != "str" or r_type != "i64":
                raise UnsupportedDraft("strings.ContainsRune needs str and rune arguments")
            return (
                "({\n"
                f"    let go_cr_s: str = ({s_code}).clone()\n"
                f"    let go_cr_r: i64 = {r_code}\n"
                "    let go_cr_found: bool = false\n"
                "    for go_cr_pair in go_cr_s.char_indices() {\n"
                "        let go_cr_ch: u32 = go_cr_pair.1\n"
                "        if go_cr_ch.to_i64() == go_cr_r { go_cr_found = true }\n"
                "    }\n"
                "    go_cr_found\n"
                "})",
                "bool",
            )
        if name in ("__go_trim_cut_right", "__go_trim_cut_left") and len(node.args) == 2 and not node.keywords:
            s_code, s_type = self.expr(node.args[0])
            cut_code, cut_type = self.expr(node.args[1])
            if s_type != "str" or cut_type != "str":
                raise UnsupportedDraft("strings.Trim needs str arguments")
            if name == "__go_trim_cut_right":
                return (
                    "({\n"
                    f"    let go_tr_s: str = ({s_code}).clone()\n"
                    f"    let go_tr_cut: str = ({cut_code}).clone()\n"
                    "    let go_tr_end: i64 = 0\n"
                    "    for go_tr_pair in go_tr_s.char_indices() {\n"
                    "        let go_tr_idx: u64 = go_tr_pair.0\n"
                    "        let go_tr_ch: u32 = go_tr_pair.1\n"
                    "        let go_tr_in: bool = false\n"
                    "        for go_tc_pair in go_tr_cut.char_indices() {\n"
                    "            let go_tc_ch: u32 = go_tc_pair.1\n"
                    "            if go_tr_ch == go_tc_ch { go_tr_in = true }\n"
                    "        }\n"
                    "        if !go_tr_in {\n"
                    "            let go_tr_w: i64 = (if go_tr_ch.to_i64() < 128 { 1 } else if go_tr_ch.to_i64() < 2048 { 2 } else if go_tr_ch.to_i64() < 65536 { 3 } else { 4 })\n"
                    "            go_tr_end = go_tr_idx.to_i64() + go_tr_w\n"
                    "        }\n"
                    "    }\n"
                    "    go_tr_s[0u64..go_tr_end.to_u64()].clone()\n"
                    "})",
                    "str",
                )
            return (
                "({\n"
                f"    let go_tl_s: str = ({s_code}).clone()\n"
                f"    let go_tl_cut: str = ({cut_code}).clone()\n"
                "    let go_tl_start: i64 = go_tl_s.len().to_i64()\n"
                "    let go_tl_done: bool = false\n"
                "    for go_tl_pair in go_tl_s.char_indices() {\n"
                "        if !go_tl_done {\n"
                "            let go_tl_idx: u64 = go_tl_pair.0\n"
                "            let go_tl_ch: u32 = go_tl_pair.1\n"
                "            let go_tl_in: bool = false\n"
                "            for go_tlc_pair in go_tl_cut.char_indices() {\n"
                "                let go_tlc_ch: u32 = go_tlc_pair.1\n"
                "                if go_tl_ch == go_tlc_ch { go_tl_in = true }\n"
                "            }\n"
                "            if !go_tl_in { go_tl_start = go_tl_idx.to_i64(); go_tl_done = true }\n"
                "        }\n"
                "    }\n"
                "    go_tl_s[go_tl_start.to_u64()..go_tl_s.len()].clone()\n"
                "})",
                "str",
            )
        if name == "__go_contains_any" and len(node.args) == 2 and not node.keywords:
            s_code, s_type = self.expr(node.args[0])
            c_code, c_type = self.expr(node.args[1])
            if s_type != "str" or c_type != "str":
                raise UnsupportedDraft("strings.ContainsAny needs str arguments")
            return (
                "({\n"
                f"    let go_ca_s: str = ({s_code}).clone()\n"
                f"    let go_ca_chars: str = ({c_code}).clone()\n"
                "    let go_ca_found: bool = false\n"
                "    for go_ca_ch in go_ca_s.chars() {\n"
                "        let go_ca_u: u32 = go_ca_ch\n"
                "        for go_cb_ch in go_ca_chars.chars() {\n"
                "            let go_cb_u: u32 = go_cb_ch\n"
                "            if go_ca_u == go_cb_u { go_ca_found = true }\n"
                "        }\n"
                "    }\n"
                "    go_ca_found\n"
                "})",
                "bool",
            )
        if name == "__go_parse_int" and len(node.args) == 3 and not node.keywords and isinstance(node.args[1], ast.Constant) and node.args[1].value in (2, 8, 16) and isinstance(node.args[2], ast.Constant) and node.args[2].value in (0, 32, 64):
            s_code, s_type = self.expr(node.args[0])
            if s_type != "str":
                raise UnsupportedDraft("strconv.ParseInt needs str argument")
            base = node.args[1].value
            bits = node.args[2].value
            if bits in (0, 64):
                lim_pos = 9223372036854775807
                lim_neg = 9223372036854775808
            else:
                lim_pos = (1 << (bits - 1)) - 1
                lim_neg = 1 << (bits - 1)
            return (
                "({ \n"
                f"    let go_pi_s: str = ({s_code}).clone()\n"
                "    let go_pi_neg: bool = false\n"
                "    let go_pi_digits: i64 = 0\n"
                "    let go_pi_value: i64 = 0\n"
                "    let go_pi_ok: bool = go_pi_s.len() > 0\n"
                "    let go_pi_pos: i64 = 0\n"
                "    for go_pi_ch in go_pi_s.chars() {\n"
                "        let go_pi_u: u32 = go_pi_ch\n"
                "        let go_pi_c: i64 = go_pi_u.to_i64()\n"
                "        if go_pi_ok {\n"
                "            if go_pi_pos == 0 && (go_pi_c == 43 || go_pi_c == 45) {\n"
                "                go_pi_neg = go_pi_c == 45\n"
                "            } else {\n"
                "                let go_pi_d: i64 = if go_pi_c >= 48 && go_pi_c <= 57 { go_pi_c - 48 } else if go_pi_c >= 97 && go_pi_c <= 102 { go_pi_c - 87 } else if go_pi_c >= 65 && go_pi_c <= 70 { go_pi_c - 55 } else { -1 }\n"
                f"                if go_pi_d >= 0 && go_pi_d < {base} {{ let go_pi_lim: i64 = if go_pi_neg {{ {lim_neg}i64 }} else {{ {lim_pos}i64 }}; if go_pi_value > (go_pi_lim - go_pi_d) / {base} {{ go_pi_ok = false }} else {{ go_pi_value = go_pi_value * {base} + go_pi_d; go_pi_digits = go_pi_digits + 1 }} }} else {{ go_pi_ok = false }}\n"
                "            }\n"
                "        }\n"
                "        go_pi_pos = go_pi_pos + 1\n"
                "    }\n"
                "    if go_pi_digits == 0 { go_pi_ok = false }\n"
                "    if go_pi_ok && go_pi_neg { go_pi_value = -go_pi_value }\n"
                "    if go_pi_ok { (go_pi_value, true) } else { (0i64, false) }\n"
                "})\n",
                "tuple<i64, bool>",
            )
        if name == "__go_atoi" and len(node.args) == 1 and not node.keywords:
            s_code, s_type = self.expr(node.args[0])
            if s_type != "str":
                raise UnsupportedDraft("strconv.Atoi needs str argument")
            return (
                "({ \n"
                f"    let go_atoi_s: str = ({s_code}).clone()\n"
                "    let go_atoi_neg: bool = false\n"
                "    let go_atoi_digits: i64 = 0\n"
                "    let go_atoi_value: i64 = 0\n"
                "    let go_atoi_ok: bool = go_atoi_s.len() > 0\n"
                "    let go_atoi_pos: i64 = 0\n"
                "    for go_atoi_ch in go_atoi_s.chars() {\n"
                "        let go_atoi_u: u32 = go_atoi_ch\n"
                "        let go_atoi_c: i64 = go_atoi_u.to_i64()\n"
                "        if go_atoi_ok {\n"
                "            if go_atoi_pos == 0 && (go_atoi_c == 43 || go_atoi_c == 45) {\n"
                "                go_atoi_neg = go_atoi_c == 45\n"
                "            } else if go_atoi_c >= 48 && go_atoi_c <= 57 {\n"
                "                let go_atoi_d: i64 = go_atoi_c - 48\n"
                "                if go_atoi_neg {\n"
                "                    if go_atoi_value < -922337203685477580 || (go_atoi_value == -922337203685477580 && go_atoi_d > 8) { go_atoi_ok = false } else { go_atoi_value = go_atoi_value * 10 - go_atoi_d; go_atoi_digits = go_atoi_digits + 1 }\n"
                "                } else {\n"
                "                    if go_atoi_value > 922337203685477580 || (go_atoi_value == 922337203685477580 && go_atoi_d > 7) { go_atoi_ok = false } else { go_atoi_value = go_atoi_value * 10 + go_atoi_d; go_atoi_digits = go_atoi_digits + 1 }\n"
                "                }\n"
                "            } else {\n"
                "                go_atoi_ok = false\n"
                "            }\n"
                "        }\n"
                "        go_atoi_pos = go_atoi_pos + 1\n"
                "    }\n"
                "    if go_atoi_digits == 0 { go_atoi_ok = false }\n"
                "    (go_atoi_value, go_atoi_ok)\n"
                "})",
                "tuple<i64, bool>",
            )
        if name == "__go_last_index" and len(node.args) == 2 and not node.keywords:
            s_code, s_type = self.expr(node.args[0])
            p_code, p_type = self.expr(node.args[1])
            if s_type != "str" or p_type != "str":
                raise UnsupportedDraft("strings.LastIndex needs str arguments")
            return (
                f"({{ let go_s: str = ({s_code}).clone(); let go_p: str = ({p_code}).clone(); "
                f"let go_i: i64 = go_s.len().to_i64() - go_p.len().to_i64(); let go_res: i64 = -1; "
                f"while go_i >= 0 {{ if go_s.is_char_boundary(go_i.to_u64()) && go_s.is_char_boundary(go_i.to_u64() + go_p.len()) && go_s[go_i.to_u64()..(go_i.to_u64() + go_p.len())].clone() == go_p {{ go_res = go_i; break }}; "
                f"go_i = go_i - 1 }}; go_res }})",
                "i64",
            )
        if name == "__go_builder_init" and not node.args and not node.keywords:
            return "std.bytes.Bytes.new()", "builder"
        if name == "__go_builder_str" and len(node.args) == 1 and not node.keywords:
            b_code, b_type = self.expr(node.args[0])
            if b_type != "builder":
                raise UnsupportedDraft("unsupported Builder value")
            return f"({b_code}.to_str() ?? \"\")", "str"
        if name == "__go_builder_len" and len(node.args) == 1 and not node.keywords:
            b_code, b_type = self.expr(node.args[0])
            if b_type != "builder":
                raise UnsupportedDraft("unsupported Builder value")
            return f"({b_code}.len().to_i64())", "i64"
        if name in ("__go_trim_right", "__go_trim_left") and len(node.args) == 2 and not node.keywords:
            s_code, s_type = self.expr(node.args[0])
            cut_code, cut_type = self.expr(node.args[1])
            if s_type != "str" or cut_type != "str":
                raise UnsupportedDraft("strings.Trim needs str arguments")
            method = "ends_with" if name == "__go_trim_right" else "starts_with"
            strip = "strip_suffix" if name == "__go_trim_right" else "strip_prefix"
            return (
                f"({{ let go_trim: str = {s_code}.clone(); while go_trim.{method}({cut_code}) "
                f"{{ go_trim = std.text.{strip}(go_trim, {cut_code}) ?? go_trim }}; go_trim }})",
                "str",
            )
        if name == "__go_make_vec_len" and len(node.args) == 2 and not node.keywords and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
            btype = node.args[0].value
            if btype != "bytes" and not (btype.startswith("list<") and btype.endswith(">")):
                raise UnsupportedDraft("unsupported Go make type")
            if btype == "bytes":
                inner, zero = "u8", "0u8"
                elem_type = "bytes"
            else:
                inner = btype[5:-1]
                zero = {"i64": "0", "f64": "0.0", "bool": "false", "str": "\"\""}.get(inner)
                if zero is None:
                    raise UnsupportedDraft("unsupported Go make element type")
                elem_type = btype
            n_code, n_type = self.expr(node.args[1])
            if n_type != "i64":
                raise UnsupportedDraft("Go make length must be i64")
            v = self.fresh("go_v")
            iv = self.fresh("go_i")
            nv = self.fresh("go_n")
            guard = ""
            if self.fails:
                msg = blood_interp([("text", "runtime error: makeslice: len out of range")])
                guard = f"    if {nv} < 0i64 {{ fail PortError.Failed {{ kind: {msg} }} }}\n"
            return (
                f"({{\n    let {nv}: i64 = {n_code}\n{guard}    let {v} = Vec.new<{inner}>()\n"
                f"    let {iv}: i64 = 0\n    while {iv} < {nv} {{ {v}.push({zero}); {iv} = {iv} + 1 }}\n    {v}\n}})",
                elem_type,
            )
        if name in ("__go_cut", "__go_cutprefix", "__go_cutsuffix") and len(node.args) == 2 and not node.keywords:
            s_code, s_type = self.expr(node.args[0])
            p_code, p_type = self.expr(node.args[1])
            if s_type != "str" or p_type != "str":
                raise UnsupportedDraft("strings.Cut needs str arguments")
            if name == "__go_cut":
                return (
                    f"(if std.text.contains({s_code}, {p_code}) {{ let go_cut: u64 = std.text.find({s_code}, {p_code}) ?? 0u64; "
                    f"({s_code}[0u64..go_cut].clone(), {s_code}[(go_cut + {p_code}.len())..{s_code}.len()].clone(), true) }} "
                    f"else {{ ({s_code}.clone(), \"\", false) }})",
                    "tuple<str, str, bool>",
                )
            if name == "__go_cutprefix":
                return (
                    f"(if std.text.starts_with({s_code}, {p_code}) {{ (std.text.strip_prefix({s_code}, {p_code}) ?? {s_code}.clone(), true) }} "
                    f"else {{ ({s_code}.clone(), false) }})",
                    "tuple<str, bool>",
                )
            return (
                f"(if std.text.ends_with({s_code}, {p_code}) {{ (std.text.strip_suffix({s_code}, {p_code}) ?? {s_code}.clone(), true) }} "
                f"else {{ ({s_code}.clone(), false) }})",
                "tuple<str, bool>",
            )
        if name in ("__go_make_vec", "__go_make_map") and len(node.args) == 1 and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
            btype = node.args[0].value
            if name == "__go_make_vec" and btype == "bytes":
                return "Vec.new<u8>()", "bytes"
            if name == "__go_make_vec" and btype.startswith("list<") and btype.endswith(">"):
                return f"Vec.new<{blood_type(btype[5:-1])}>()", btype
            if name == "__go_make_map" and btype.startswith("map<str, ") and btype.endswith(">"):
                return f"Map.new<str, {blood_type(btype[9:-1])}>()", btype
        return None

