"""Generated module: languages.python (split from blood_anything.py)."""
import ast
import json
import copy
import types
from blood_anything_lib.languages.go_regex_handlers import (find_pattern, match_pattern, replace_pattern)
from blood_anything_lib.languages.go_regex import (_rx_byte_cond, _rx_parse_class, _rx_tokens, _rx_simple_class_match)
from blood_anything_lib.languages.go_types import (go_blood_type, go_return_blood_type)
from blood_anything_lib.recorders.common import (blood_default_literal, blood_literal, blood_type, normalize_structured, option_inner, safe_str, tuple_parts, type_name)


class UnsupportedDraft(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def blood_interp(chunks):
    parts = ['"']
    for kind, value in chunks:
        if kind == "text":
            parts.append(value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t").replace("$", "$$"))
        else:
            parts.append("${" + value + "}")
    parts.append('"')
    return "".join(parts)


def signed_int_literal(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
        return node.value
    if (
        isinstance(node, ast.UnaryOp)
        and isinstance(node.op, ast.USub)
        and isinstance(node.operand, ast.Constant)
        and isinstance(node.operand.value, int)
        and not isinstance(node.operand.value, bool)
    ):
        return -node.operand.value
    return None







# shortcut: http.ParseTime handles RFC1123 and ANSIC layouts, not RFC850.
def http_parse_time_expr(ac, pfx):
    s_ = pfx + "_s"
    n_ = pfx + "_n"
    ok_ = pfx + "_ok"
    y_, m_, d_, hh_, mm_, ss_ = (pfx + "_y", pfx + "_m", pfx + "_d", pfx + "_hh", pfx + "_mm", pfx + "_ss")
    lines = [
        f"    let {s_}: str = ({ac}).clone()",
        f"    let {n_}: i64 = {s_}.len().to_i64()",
        f"    let {ok_}: bool = false",
        f"    let {y_}: i64 = 0i64",
        f"    let {m_}: i64 = 0i64",
        f"    let {d_}: i64 = 0i64",
        f"    let {hh_}: i64 = 0i64",
        f"    let {mm_}: i64 = 0i64",
        f"    let {ss_}: i64 = 0i64",
    ]
    def dig(pos):
        return f"({s_}.byte({pos}u64).to_i64() - 48i64)"
    def isdig(pos):
        return f"({s_}.byte({pos}u64).to_i64() >= 48i64 && {s_}.byte({pos}u64).to_i64() <= 57i64)"
    def sep(pos, ch):
        return f"{s_}.byte({pos}u64).to_i64() == {ord(ch)}i64"
    def parse_month(pos):
        out = []
        months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        for idx, name in enumerate(months, 1):
            cond = " && ".join(f"{s_}.byte({pos + k}u64).to_i64() == {ord(ch)}i64" for k, ch in enumerate(name))
            out.append(f"            if {cond} {{ {m_} = {idx}i64 }}")
        return out
    def parse_common():
        out = [
            f"            {hh_} = {dig('pos_h')} * 10i64 + {dig('pos_h1')}",
        ]
        return out
    def time_checks(hi, mi, si, c1, c2):
        return (f"{isdig(hi)} && {isdig(hi+1)} && {sep(c1, ':')} && {isdig(mi)} && {isdig(mi+1)} && "
                f"{sep(c2, ':')} && {isdig(si)} && {isdig(si+1)}")
    # RFC1123: Mon, 02 Jan 2006 15:04:05 GMT
    rfc_cond = (f"{n_} == 29i64 && {sep(3, ',')} && {sep(7, ' ')} && {isdig(5)} && {isdig(6)} && "
                f"{sep(11, ' ')} && {sep(16, ' ')} && {time_checks(17, 20, 23, 19, 22)} && "
                f"{sep(25, ' ')} && {sep(26, 'G')} && {sep(27, 'M')} && {sep(28, 'T')}")
    lines += [
        f"    if {rfc_cond} {{",
    ]
    # rfc month at 8,9,10
    for line in parse_month(8):
        lines.append(line.replace("            if", "        if"))
    lines += [
        f"        {d_} = {dig(5)} * 10i64 + {dig(6)}",
        f"        {y_} = {dig(12)} * 1000i64 + {dig(13)} * 100i64 + {dig(14)} * 10i64 + {dig(15)}",
        f"        {hh_} = {dig(17)} * 10i64 + {dig(18)}",
        f"        {mm_} = {dig(20)} * 10i64 + {dig(21)}",
        f"        {ss_} = {dig(23)} * 10i64 + {dig(24)}",
        f"        if {m_} > 0i64 && {d_} > 0i64 && {hh_} < 24i64 && {mm_} < 60i64 && {ss_} < 60i64 {{ {ok_} = true }}",
        f"    }}",
    ]
    # ANSIC: Mon Jan _2 15:04:05 2006
    ansic_cond = (f"{n_} == 24i64 && {sep(3, ' ')} && {sep(7, ' ')} && ({sep(8, ' ') } || {isdig(8)}) && "
                  f"{isdig(9)} && {sep(10, ' ')} && {time_checks(11, 14, 17, 13, 16)} && {sep(19, ' ')} && "
                  f"{isdig(20)} && {isdig(21)} && {isdig(22)} && {isdig(23)}")
    lines += [
        f"    if !{ok_} && {ansic_cond} {{",
    ]
    for line in parse_month(4):
        lines.append(line.replace("            if", "        if"))
    lines += [
        f"        if {sep(8, ' ')} {{ {d_} = {dig(9)} }} else {{ {d_} = {dig(8)} * 10i64 + {dig(9)} }}",
        f"        {hh_} = {dig(11)} * 10i64 + {dig(12)}",
        f"        {mm_} = {dig(14)} * 10i64 + {dig(15)}",
        f"        {ss_} = {dig(17)} * 10i64 + {dig(18)}",
        f"        {y_} = {dig(20)} * 1000i64 + {dig(21)} * 100i64 + {dig(22)} * 10i64 + {dig(23)}",
        f"        if {m_} > 0i64 && {d_} > 0i64 && {hh_} < 24i64 && {mm_} < 60i64 && {ss_} < 60i64 {{ {ok_} = true }}",
        f"    }}",
    ]
    # civil days from y/m/d, then ns
    lines += [
        f"    let {pfx}_days: i64 = 0i64",
        f"    if {ok_} {{",
        f"        let {pfx}_yy: i64 = {y_}",
        f"        if {m_} <= 2i64 {{ {pfx}_yy = {pfx}_yy - 1i64 }}",
        f"        let {pfx}_era: i64 = if {pfx}_yy >= 0i64 {{ {pfx}_yy / 400i64 }} else {{ ({pfx}_yy - 399i64) / 400i64 }}",
        f"        let {pfx}_yoe: i64 = {pfx}_yy - {pfx}_era * 400i64",
        f"        let {pfx}_mp: i64 = {m_} + if {m_} > 2i64 {{ -3i64 }} else {{ 9i64 }}",
        f"        let {pfx}_doy: i64 = (153i64 * {pfx}_mp + 2i64) / 5i64 + {d_} - 1i64",
        f"        {pfx}_days = {pfx}_era * 146097i64 + ({pfx}_yoe * 365i64 + {pfx}_yoe / 4i64 - {pfx}_yoe / 100i64 + {pfx}_doy) - 719468i64",
        f"    }}",
        f"    let {pfx}_ns: i64 = 0i64",
        f"    if {ok_} {{ {pfx}_ns = ({pfx}_days * 86400i64 + {hh_} * 3600i64 + {mm_} * 60i64 + {ss_}) * 1000000000i64 }}",
        f"    ({pfx}_ns, {ok_})",
    ]
    return "({\n" + "\n".join(lines) + "\n})"


def time_ns_from_civil_expr(pfx, y, mo, d, hh, mi, ss, ns="0i64"):
    return (
        "({\n"
        f"    let {pfx}_yy: i64 = ({y})\n"
        f"    let {pfx}_mm: i64 = ({mo})\n"
        f"    if {pfx}_mm <= 2i64 {{ {pfx}_yy = {pfx}_yy - 1i64 }}\n"
        f"    let {pfx}_era: i64 = (if {pfx}_yy >= 0i64 {{ {pfx}_yy / 400i64 }} else {{ ({pfx}_yy - 399i64) / 400i64 }})\n"
        f"    let {pfx}_yoe: i64 = {pfx}_yy - {pfx}_era * 400i64\n"
        f"    let {pfx}_mp: i64 = {pfx}_mm + (if {pfx}_mm > 2i64 {{ -3i64 }} else {{ 9i64 }})\n"
        f"    let {pfx}_doy: i64 = (153i64 * {pfx}_mp + 2i64) / 5i64 + ({d}) - 1i64\n"
        f"    let {pfx}_days: i64 = {pfx}_era * 146097i64 + ({pfx}_yoe * 365i64 + {pfx}_yoe / 4i64 - {pfx}_yoe / 100i64 + {pfx}_doy) - 719468i64\n"
        f"    ({pfx}_days * 86400i64 + ({hh}) * 3600i64 + ({mi}) * 60i64 + ({ss})) * 1000000000i64 + ({ns})\n"
        "})"
    )


def time_civil_from_ns_expr(base, field, pfx):
    if field not in ("y", "m", "d"):
        raise ValueError(field)
    chosen = {"y": f"{pfx}_y", "m": f"{pfx}_m", "d": f"{pfx}_d"}[field]
    return (
        "({\n"
        f"    let {pfx}_ns: i64 = ({base})\n"
        f"    let {pfx}_days: i64 = (if {pfx}_ns >= 0i64 {{ {pfx}_ns / 86400000000000i64 }} else {{ ({pfx}_ns - 86399999999999i64) / 86400000000000i64 }})\n"
        f"    let {pfx}_z: i64 = {pfx}_days + 719468i64\n"
        f"    let {pfx}_era: i64 = (if {pfx}_z >= 0i64 {{ {pfx}_z / 146097i64 }} else {{ ({pfx}_z - 146096i64) / 146097i64 }})\n"
        f"    let {pfx}_doe: i64 = {pfx}_z - {pfx}_era * 146097i64\n"
        f"    let {pfx}_yoe: i64 = ({pfx}_doe - {pfx}_doe / 1460i64 + {pfx}_doe / 36524i64 - {pfx}_doe / 146096i64) / 365i64\n"
        f"    let {pfx}_y: i64 = {pfx}_yoe + {pfx}_era * 400i64\n"
        f"    let {pfx}_doy: i64 = {pfx}_doe - (365i64 * {pfx}_yoe + {pfx}_yoe / 4i64 - {pfx}_yoe / 100i64)\n"
        f"    let {pfx}_mp: i64 = (5i64 * {pfx}_doy + 2i64) / 153i64\n"
        f"    let {pfx}_d: i64 = {pfx}_doy - (153i64 * {pfx}_mp + 2i64) / 5i64 + 1i64\n"
        f"    let {pfx}_m: i64 = {pfx}_mp + (if {pfx}_mp < 10i64 {{ 3i64 }} else {{ -9i64 }})\n"
        f"    if {pfx}_m <= 2i64 {{ {pfx}_y = {pfx}_y + 1i64 }}\n"
        f"    {chosen}\n"
        "})"
    )


class PyTranslator:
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
        # Generic fallback through Blood's regex package.
        m_, s_, r_, o_, pos_, done_, pref_ = pfx+"_m", pfx+"_s", pfx+"_r", pfx+"_o", pfx+"_p", pfx+"_d", pfx+"_rest"
        lines = [
            f"({{ let {s_}: str = ({sc}).clone()",
            f"    let {r_}: str = ({rc}).clone()",
            f"    let {m_}: regex.PcreMatcher = try {{ regex.compile_pcre({blood_literal(pattern)})? }} catch {{ regex.Refused {{ .. }} => fail PortError.Failed {{ kind: \"regexp: Compile failed\" }} }}",
            f"    let {o_}: str = \"\"",
            f"    let {pos_}: u64 = 0u64",
            f"    let {done_}: bool = false",
            f"    while {pos_} <= {s_}.len() && !{done_} {{",
            f"        match {m_}.captures_at({s_}.clone(), {pos_}) {{",
            f"            .Some(rx_groups) => {{",
            f"                if rx_groups.len() > 0u64 {{ match rx_groups[0u64] {{",
            f"                    .Some(sp) => {{ if sp.lo < {pos_} {{ {done_} = true }} else {{",
            f"                        {o_}.push({s_}[{pos_}..sp.lo].clone())",
            f"                        {o_}.push({r_}.clone())",
            f"                        {pos_} = sp.hi",
            f"                        if sp.lo == sp.hi {{ if {pos_} < {s_}.len() {{ {pos_} = {pos_} + 1u64 }} else {{ {pos_} = {s_}.len() + 1u64 }} }}",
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

    def call(self, node):
        if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and not node.keywords:
            pat = self.constants.get(node.func.value.id)
            if isinstance(pat, str) and node.func.attr == "MatchString" and len(node.args) == 1:
                return self.regex_match_code(pat, node.args[0])
            if isinstance(pat, str) and node.func.attr == "ReplaceAllString" and len(node.args) == 2:
                return self.regex_replace_code(pat, node.args[0], node.args[1])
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
            if name == "__go_regexp_compile" and len(node.args) == 1 and not node.keywords:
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
                    f"    (1i64, {v}_ok)",
                    f"}})",
                ]
                return "\n".join(lines), "tuple<i64, bool>"
            if name == "__go_regexp_quote_meta" and len(node.args) == 1 and not node.keywords:
                ac, at = self.expr(node.args[0])
                if at != "str":
                    raise UnsupportedDraft("regexp.QuoteMeta needs str")
                return f"({ac}).clone()", "str"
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
            args = [self.expr(arg) for arg in node.args]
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
                    f"if {tmp} >= 9223372036854775808.0 || {tmp} < -9223372036854775808.0 || {tmp} != {tmp} "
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

    def struct_field(self, stype, attr, code):
        fields = [part for part in stype[7:-1].split(",") if part]
        for idx, entry in enumerate(fields):
            fname, kind = entry.split(":", 1)
            if fname == attr:
                return f"({code}).{idx}", kind
        raise UnsupportedDraft("unknown Go struct field")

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

    def assign_text(self, stmt):
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            name = stmt.targets[0].id
            if (isinstance(stmt.value, ast.Call) and isinstance(stmt.value.func, ast.Name)
                    and stmt.value.func.id == "__go_hash_init" and stmt.value.args):
                kind = stmt.value.args[0].value if isinstance(stmt.value.args[0], ast.Constant) else None
                lines = [f"let {name} = std.bytes.Bytes.new()"]
                self.declared.add(name)
                self.types[name] = "builder"
                if kind == "hmac_sha256" and len(stmt.value.args) == 2:
                    key_code, key_type = self.expr(stmt.value.args[1])
                    if key_type == "str":
                        key_code = f"std.bytes.of_str({key_code})"
                    elif key_type == "bytes":
                        key_code = f"({key_code}).clone()"
                    else:
                        raise UnsupportedDraft("hmac key must be bytes")
                    key_name = f"{name}_key"
                    self.declared.add(key_name)
                    self.types[key_name] = "bytes"
                    lines.append(f"let {key_name}: Vec<u8> = {key_code}")
                return "\n".join(lines)
            if name == "_":
                code, btype = self.expr(stmt.value)
                return f"let _: {blood_type(btype)} = {code}"
            if isinstance(stmt.value, ast.BinOp) and isinstance(stmt.value.op, ast.Add):
                left_code, left_type = self.expr(stmt.value.left)
                right_code, right_type = self.expr(stmt.value.right)
                if isinstance(left_type, str) and left_type.startswith("list<") and left_type.endswith(">") and left_type == right_type:
                    inner = left_type[5:-1]
                    if name in self.declared and self.types.get(name) != left_type:
                        raise UnsupportedDraft("list concat assignment type mismatch")
                    item_var = "concat_item"
                    while item_var in self.types or item_var in self.params:
                        item_var += "_"
                    pushed = f"{item_var}.clone()" if inner == "str" else item_var
                    if name not in self.declared:
                        self.declared.add(name)
                        self.types[name] = left_type
                        return f"let {name} = {left_code}.clone()\nfor {item_var} in {right_code} {{\n    {name}.push({pushed})\n}}"
                    temp = "concat_tmp"
                    while temp in self.types or temp in self.params or temp == item_var:
                        temp += "_"
                    return f"let {temp} = {left_code}.clone()\nfor {item_var} in {right_code} {{\n    {temp}.push({pushed})\n}}\n{name} = {temp}"
            if (
                isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Name)
                and stmt.value.func.id == "list"
                and len(stmt.value.args) == 1
                and not stmt.value.keywords
                and isinstance(stmt.value.args[0], ast.Call)
                and isinstance(stmt.value.args[0].func, ast.Name)
                and stmt.value.args[0].func.id == "reversed"
                and len(stmt.value.args[0].args) == 1
                and not stmt.value.args[0].keywords
            ):
                seq_code, seq_type = self.expr(stmt.value.args[0].args[0])
                if isinstance(seq_type, str) and seq_type in ("list<i64>", "list<str>"):
                    if name in self.declared and self.types.get(name) != seq_type:
                        raise UnsupportedDraft("reversed assignment type mismatch")
                    if name not in self.declared:
                        self.declared.add(name)
                        self.types[name] = seq_type
                        return f"let {name} = {seq_code}.clone()\n{name}.reverse()"
                    temp = "reversed_tmp"
                    while temp in self.types or temp in self.params:
                        temp += "_"
                    return f"let {temp} = {seq_code}.clone()\n{temp}.reverse()\n{name} = {temp}"
            if (
                isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Name)
                and stmt.value.func.id in ("min", "max")
                and len(stmt.value.args) == 1
                and not stmt.value.keywords
            ):
                seq_code, seq_type = self.expr(stmt.value.args[0])
                if isinstance(seq_type, str) and seq_type.startswith("list<") and seq_type.endswith(">") and seq_type[5:-1] in ("i64", "f64", "str"):
                    inner = seq_type[5:-1]
                    if name in self.declared and self.types.get(name) != inner:
                        raise UnsupportedDraft("min/max assignment type mismatch")
                    op = ">" if stmt.value.func.id == "max" else "<"
                    first = f"{seq_code}[0u64].clone()" if inner == "str" else f"{seq_code}[0u64]"
                    item_var = "best_item"
                    while item_var in self.types or item_var in self.params:
                        item_var += "_"
                    item_value = f"{item_var}.clone()" if inner == "str" else item_var
                    if name not in self.declared:
                        self.declared.add(name)
                        self.types[name] = inner
                        return (
                            f"let {name} = {first}\n"
                            f"for {item_var} in {seq_code} {{\n"
                            f"    if {item_var} {op} {name} {{\n"
                            f"        {name} = {item_value}\n"
                            f"    }}\n"
                            f"}}"
                        )
                    temp = "best_tmp"
                    while temp in self.types or temp in self.params or temp == item_var:
                        temp += "_"
                    return (
                        f"let {temp} = {first}\n"
                        f"for {item_var} in {seq_code} {{\n"
                        f"    if {item_var} {op} {temp} {{\n"
                        f"        {temp} = {item_value}\n"
                        f"    }}\n"
                        f"}}\n"
                        f"{name} = {temp}"
                    )
            if (
                isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Name)
                and stmt.value.func.id == "sorted"
                and len(stmt.value.args) == 1
            ):
                reverse = False
                valid_keywords = True
                for keyword in stmt.value.keywords:
                    if keyword.arg == "reverse" and isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, bool):
                        reverse = keyword.value.value
                    else:
                        valid_keywords = False
                if not valid_keywords:
                    raise UnsupportedDraft("unsupported sorted keyword")
                seq_code, seq_type = self.expr(stmt.value.args[0])
                if isinstance(seq_type, str) and seq_type in ("list<i64>", "list<str>"):
                    if name in self.declared and self.types.get(name) != seq_type:
                        raise UnsupportedDraft("sorted assignment type mismatch")
                    if name not in self.declared:
                        self.declared.add(name)
                        self.types[name] = seq_type
                        suffix = f"\n{name}.reverse()" if reverse else ""
                        return f"let {name} = {seq_code}.clone()\n{name}.sort(){suffix}"
                    temp = "sorted_tmp"
                    while temp in self.types or temp in self.params:
                        temp += "_"
                    suffix = f"\n{temp}.reverse()" if reverse else ""
                    return f"let {temp} = {seq_code}.clone()\n{temp}.sort(){suffix}\n{name} = {temp}"
            if (
                isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Name)
                and stmt.value.func.id == "sum"
                and len(stmt.value.args) in (1, 2)
                and not stmt.value.keywords
            ):
                seq_code, seq_type = self.expr(stmt.value.args[0])
                if isinstance(seq_type, str) and seq_type.startswith("list<") and seq_type.endswith(">") and seq_type[5:-1] in ("i64", "f64"):
                    inner = seq_type[5:-1]
                    if name in self.declared and self.types.get(name) != inner:
                        raise UnsupportedDraft("sum assignment type mismatch")
                    item_var = "sum_item"
                    while item_var in self.types or item_var in self.params:
                        item_var += "_"
                    zero = "0" if inner == "i64" else "0.0"
                    if len(stmt.value.args) == 2:
                        zero, start_type = self.expr(stmt.value.args[1])
                        if start_type != inner:
                            raise UnsupportedDraft("sum start type mismatch")
                    if name in self.declared:
                        acc = "sum_tmp"
                        while acc in self.types or acc in self.params:
                            acc += "_"
                        lines = [f"let {acc}: {blood_type(inner)} = {zero}"]
                        lines.append(f"for {item_var} in {seq_code} {{\n    {acc} = {acc} + {item_var}\n}}")
                        lines.append(f"{name} = {acc}")
                        return "\n".join(lines)
                    self.declared.add(name)
                    self.types[name] = inner
                    lines = [f"let {name}: {blood_type(inner)} = {zero}"]
                    lines.append(f"for {item_var} in {seq_code} {{\n    {name} = {name} + {item_var}\n}}")
                    return "\n".join(lines)
            if isinstance(stmt.value, ast.List) and not stmt.value.elts and isinstance(self.ret, str) and self.ret.startswith("list<") and name not in self.declared:
                self.declared.add(name)
                self.types[name] = self.ret
                return f"let {name} = Vec.new<{blood_type(self.ret[5:-1])}>()"
            if isinstance(stmt.value, ast.Dict) and not stmt.value.keys and name not in self.declared:
                explicit_map = getattr(stmt.value, "_go_map_type", None)
                if explicit_map:
                    self.declared.add(name)
                    self.types[name] = explicit_map
                    return f"let {name} = Map.new<str, {blood_type(explicit_map[9:-1])}>()"
                if isinstance(self.ret, str) and self.ret.startswith("map<str, ") and self.ret.endswith(">"):
                    self.declared.add(name)
                    self.types[name] = self.ret
                    return f"let {name} = Map.new<str, {blood_type(self.ret[9:-1])}>()"
                raise UnsupportedDraft("empty map literal")
            if isinstance(stmt.value, ast.Dict) and name not in self.declared and getattr(stmt.value, "_go_map_type", None) == "map<f64, str>":
                fentries = []
                for key_node, value_node in zip(stmt.value.keys, stmt.value.values):
                    if key_node is None:
                        raise UnsupportedDraft("dict unpacking is unsupported")
                    kc, kt = self.expr(key_node)
                    if kt not in ("f64", "i64"):
                        raise UnsupportedDraft("float map key must be numeric")
                    fk = self.as_f64(key_node, kc) if kt == "i64" else kc
                    vc, vt = self.expr(value_node)
                    if vt != "str":
                        raise UnsupportedDraft("float map value must be str")
                    fentries.append((fk, vc, value_node))
                if not fentries:
                    raise UnsupportedDraft("empty float map")
                self.float_maps[name] = fentries
                self.declared.add(name)
                self.types[name] = "floatmap"
                return f"let {name}: i64 = 0i64"
            if isinstance(stmt.value, ast.Dict) and name not in self.declared and getattr(stmt.value, "_go_map_type", None) == "map<str, json_raw>":
                code, btype = self.expr(stmt.value)
                self.declared.add(name)
                self.types[name] = btype
                return f"let {name}: str = {code}"
            if (
                isinstance(stmt.value, ast.Dict)
                and name not in self.declared
                and stmt.value.keys
                and all(isinstance(key_node, ast.Constant) and isinstance(key_node.value, str)
                        for key_node in stmt.value.keys)
            ):
                hetero = []
                for key_node, value_node in zip(stmt.value.keys, stmt.value.values):
                    vc, vt = self.expr(value_node)
                    hetero.append((key_node.value, vc, vt))
                vtypes = {vt for _, _, vt in hetero}
                if len(vtypes) > 1 and vtypes <= {"str", "bool", "i64", "f64"}:
                    builder = self.fresh("go_jo")
                    lines = [f"let {builder} = std.json.object()"]
                    for key, vc, vt in sorted(hetero, key=lambda item: item[0]):
                        if vt in ("str", "bool"):
                            val = (f"try {{ std.json.Value.parse(std.json.encode({vc}))? }} "
                                   f"catch {{ std.json.Bad {{ .. }} => std.json.Value.Null }}")
                        elif vt == "i64":
                            lit = f"{vc}i64" if vc.isdigit() or (vc.startswith("-") and vc[1:].isdigit()) else vc
                            val = f"std.json.Value.from_i64({lit})"
                        else:
                            val = f"std.json.Value.from_f64({vc})"
                        lines.append(f"{builder}.push({blood_literal(key)}.clone(), {val})")
                    lines.append(f"{builder}.finish()")
                    self.declared.add(name)
                    self.types[name] = "json"
                    return "let " + name + ": std.json.Value = ({\n" + "\n".join(lines) + "\n})"
            if isinstance(stmt.value, ast.Dict) and name not in self.declared:
                entries = []
                inner = None
                for key_node, value_node in zip(stmt.value.keys, stmt.value.values):
                    if key_node is None:
                        raise UnsupportedDraft("dict unpacking is unsupported")
                    key_code, key_type = self.expr(key_node)
                    if key_type != "str":
                        raise UnsupportedDraft("map key must be str")
                    val_code, val_type = self.expr(value_node)
                    if val_type not in ("i64", "f64", "bool", "str"):
                        raise UnsupportedDraft("unsupported map value type in draft")
                    if inner is None:
                        inner = val_type
                    elif inner != val_type:
                        raise UnsupportedDraft("map value type mismatch")
                    key_value = f"{key_code}.clone()" if key_type == "str" and not isinstance(key_node, ast.Constant) else key_code
                    item_value = f"{val_code}.clone()" if val_type == "str" and not isinstance(value_node, ast.Constant) else val_code
                    entries.append((key_value, item_value))
                if inner is None:
                    raise UnsupportedDraft("empty map literal")
                code_lines = [f"let {name} = Map.new<str, {blood_type(inner)}>()"]
                for key_value, item_value in entries:
                    code_lines.append(f"{name}.insert({key_value}, {item_value})")
                self.declared.add(name)
                self.types[name] = f"map<str, {inner}>"
                return "\n".join(code_lines)
            if isinstance(stmt.value, ast.Constant) and stmt.value.value is None:
                known = self.types.get(name) if name in self.declared else self.ret
                if isinstance(known, str) and known.startswith("list<") and known.endswith(">"):
                    code, btype = f"Vec.new<{blood_type(known[5:-1])}>()", known
                elif isinstance(known, str) and known.startswith("map<str, ") and known.endswith(">"):
                    code, btype = f"Map.new<str, {blood_type(known[9:-1])}>()", known
                else:
                    raise UnsupportedDraft("unsupported nil value")
            else:
                code, btype = self.expr(stmt.value)
            if name in self.declared:
                if self.types.get(name) != btype and not ({self.types.get(name), btype} <= {"i64", "f64"}):
                    raise UnsupportedDraft("assignment type mismatch")
                if isinstance(stmt.value, ast.Name) and (btype == "str" or (isinstance(btype, str) and btype.startswith(("list<", "map<")))):
                    code = f"{code}.clone()"
                return f"{name} = {code}"
            if isinstance(stmt.value, ast.Name) and (btype == "str" or (isinstance(btype, str) and btype.startswith(("list<", "map<")))):
                code = f"{code}.clone()"
            self.declared.add(name)
            self.types[name] = btype
            decl_type = "i64" if btype == "fnv32" else blood_type(btype)
            return f"let {name}: {decl_type} = {code}"
        if (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Subscript)
            and isinstance(stmt.targets[0].value, ast.Name)
            and not isinstance(stmt.targets[0].slice, ast.Slice)
        ):
            name = stmt.targets[0].value.id
            map_type = self.types.get(name)
            if map_type == "json":
                key_code, key_type = self.expr(stmt.targets[0].slice)
                if key_type != "str":
                    raise UnsupportedDraft("map key must be str")
                value_code, value_type = self.expr(stmt.value)
                return f"{name} = {self.json_set_expr(name, key_code, value_code, value_type)}"
            if isinstance(map_type, str) and map_type.startswith("map<str, ") and map_type.endswith(">"):
                inner = map_type[9:-1]
                key_code, key_type = self.expr(stmt.targets[0].slice)
                if key_type != "str":
                    raise UnsupportedDraft("map key must be str")
                value_code, value_type = self.expr(stmt.value)
                if value_type != inner:
                    raise UnsupportedDraft("map item type mismatch")
                if not isinstance(stmt.targets[0].slice, ast.Constant):
                    key_code = f"{key_code}.clone()"
                if inner == "str" and not isinstance(stmt.value, ast.Constant):
                    value_code = f"{value_code}.clone()"
                return f"{name}.insert({key_code}, {value_code})"
            if map_type == "bytes":
                index_code, index_type = self.expr(stmt.targets[0].slice)
                if index_type != "i64":
                    raise UnsupportedDraft("bytes index must be i64")
                slice_node = stmt.targets[0].slice
                if isinstance(slice_node, ast.Constant) and isinstance(slice_node.value, int) and not isinstance(slice_node.value, bool) and slice_node.value >= 0:
                    index_code = f"{slice_node.value}u64"
                else:
                    index_code = f"{index_code}.to_u64()"
                value_code, value_type = self.expr(stmt.value)
                if value_type != "i64":
                    raise UnsupportedDraft("bytes item type mismatch")
                return f"{name}[{index_code}] = ({value_code}).to_u8()"
            if isinstance(map_type, str) and map_type.startswith("list<") and map_type.endswith(">"):
                inner = map_type[5:-1]
                if inner in ("i64", "f64", "bool", "str"):
                    index_code, index_type = self.expr(stmt.targets[0].slice)
                    if index_type != "i64":
                        raise UnsupportedDraft("list index must be i64")
                    slice_node = stmt.targets[0].slice
                    if isinstance(slice_node, ast.Constant) and isinstance(slice_node.value, int) and not isinstance(slice_node.value, bool) and slice_node.value >= 0:
                        index_code = f"{slice_node.value}u64"
                    else:
                        index_code = f"{index_code}.to_u64()"
                    value_code, value_type = self.expr(stmt.value)
                    if value_type != inner:
                        raise UnsupportedDraft("list item type mismatch")
                    if inner == "str" and not isinstance(stmt.value, ast.Constant):
                        value_code = f"{value_code}.clone()"
                    return f"{name}[{index_code}] = {value_code}"
        if isinstance(stmt, ast.AugAssign) and isinstance(stmt.target, ast.Name):
            name = stmt.target.id
            if name not in self.types or not isinstance(stmt.op, (ast.Add, ast.Sub, ast.Mult, ast.Mod, ast.Div, ast.BitAnd, ast.BitOr, ast.BitXor, ast.LShift, ast.RShift)):
                raise UnsupportedDraft("unsupported augmented assignment")
            code, btype = self.expr(stmt.value)
            left_type = self.types[name]
            if isinstance(left_type, str) and left_type.startswith("list<") and left_type.endswith(">") and isinstance(stmt.op, ast.Add):
                if btype != left_type:
                    raise UnsupportedDraft("list += element type mismatch")
                inner = left_type[5:-1]
                if isinstance(stmt.value, ast.List):
                    if not stmt.value.elts:
                        raise UnsupportedDraft("empty list += is unsupported")
                    pushes = []
                    for element in stmt.value.elts:
                        element_code, element_type = self.expr(element)
                        if element_type != inner:
                            raise UnsupportedDraft("list += element type mismatch")
                        if inner == "str" and not isinstance(element, ast.Constant):
                            element_code = f"{element_code}.clone()"
                        pushes.append(f"{name}.push({element_code})")
                    return "\n".join(pushes)
                item_var = "concat_item"
                while item_var in self.types or item_var in self.params:
                    item_var += "_"
                pushed = f"{item_var}.clone()" if inner == "str" else item_var
                return f"for {item_var} in {code} {{\n    {name}.push({pushed})\n}}"
            if left_type == "str" and btype == "str" and isinstance(stmt.op, ast.Add):
                chunks = [("expr", name)]
                if isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str) and safe_str(stmt.value.value):
                    chunks.append(("text", stmt.value.value))
                else:
                    self.string_chunks(stmt.value, chunks)
                return f"{name} = {blood_interp(chunks)}"
            sym = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Mod: "%", ast.Div: "/", ast.BitAnd: "&",
                   ast.BitOr: "|", ast.BitXor: "^", ast.LShift: "<<", ast.RShift: ">>"}[type(stmt.op)]
            if isinstance(stmt.op, (ast.BitAnd, ast.BitOr, ast.BitXor, ast.LShift, ast.RShift)):
                if left_type != "i64" or btype != "i64":
                    raise UnsupportedDraft("bitwise operands must be i64")
                return f"{name} = {name} {sym} {code}"
            if isinstance(stmt.op, ast.Mod):
                if left_type != "i64" or btype != "i64":
                    raise UnsupportedDraft("modulo operands must be i64")
                return f"{name} = {name} % {code}"
            if isinstance(stmt.op, ast.Div):
                if left_type not in ("i64", "f64") or btype not in ("i64", "f64"):
                    raise UnsupportedDraft("division operands must be numeric")
                return f"{name} = {name} / {code}"
            if left_type == btype and left_type in ("i64", "f64"):
                return f"{name} = {name} {sym} {code}"
            if left_type in ("i64", "f64") and btype in ("i64", "f64") and sym != "*":
                return f"{name} = {name} {sym} {code}"
            if left_type == "f64" and btype == "i64" and isinstance(stmt.op, (ast.Add, ast.Sub, ast.Mult)):
                return f"{name} = {name} {sym} {self.as_f64(stmt.value, code)}"
            raise UnsupportedDraft("augmented assignment type mismatch")
        return None

    def tuple_assign_lines(self, stmt):
        if not (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], (ast.Tuple, ast.List))):
            return None
        targets = stmt.targets[0].elts
        if len(targets) < 2:
            return None
        if isinstance(stmt.value, (ast.Tuple, ast.List)) and len(targets) == len(stmt.value.elts):
            if not all(isinstance(target, (ast.Name, ast.Subscript)) for target in targets):
                raise UnsupportedDraft("unsupported multiple assignment target")
            evaluated = []
            value_types = []
            for target, value in zip(targets, stmt.value.elts):
                value_code, value_type = self.expr(value)
                if not (value_type in ("i64", "f64", "bool", "str", "bytes") or (isinstance(value_type, str) and value_type.startswith(("list<", "map<")))):
                    raise UnsupportedDraft("unsupported multiple assignment target")
                if isinstance(target, ast.Name):
                    if target.id != "_" and target.id in self.declared and self.types.get(target.id) != value_type:
                        raise UnsupportedDraft("multiple assignment type mismatch")
                    if target.id != "_" and target.id in self.params and self.types.get(target.id) != value_type:
                        raise UnsupportedDraft("multiple assignment type mismatch")
                elif isinstance(target, ast.Subscript):
                    if not isinstance(target.value, ast.Name):
                        raise UnsupportedDraft("unsupported multiple assignment target")
                    base_type = self.types.get(target.value.id)
                    if not (isinstance(base_type, str) and base_type.startswith("list<") and base_type.endswith(">")) or base_type[5:-1] != value_type:
                        raise UnsupportedDraft("multiple assignment type mismatch")
                if value_type == "str" or (isinstance(value_type, str) and value_type.startswith(("list<", "map<"))):
                    value_code = f"{value_code}.clone()"
                evaluated.append(value_code)
                value_types.append(value_type)
            lines = []
            temps = []
            for index, value_code in enumerate(evaluated):
                tmp = f"tmp_{index}"
                while tmp in self.types or tmp in self.params or tmp in temps:
                    tmp += "_"
                temps.append(tmp)
                lines.append(f"let {tmp} = {value_code}")
            for target, tmp, value_type in zip(targets, temps, value_types):
                keep = f"{tmp}.clone()" if value_type == "str" else tmp
                if isinstance(target, ast.Subscript):
                    key_code, key_type = self.expr(target.slice)
                    if key_type != "i64":
                        raise UnsupportedDraft("index target must be i64")
                    lines.append(f"{target.value.id}[({key_code}).to_u64()] = {keep}")
                    continue
                if target.id == "_":
                    continue
                if target.id in self.declared or target.id in self.types:
                    lines.append(f"{target.id} = {keep}")
                else:
                    self.declared.add(target.id)
                    self.types[target.id] = value_type
                    lines.append(f"let {target.id}: {blood_type(value_type)} = {keep}")
            return lines
        if all(isinstance(target, ast.Name) for target in targets):
            value_code, value_type = self.expr(stmt.value)
            parts = tuple_parts(value_type)
            if parts is not None and len(parts) == len(targets) and all(part in ("i64", "f64", "bool", "str", "bytes", "url", "fileinfo", "time", "json", "urlvalues") or (isinstance(part, str) and part.startswith(("list<", "map<", "row:"))) for part in parts):
                lines = []
                tmp = "tuple_tmp"
                while tmp in self.types or tmp in self.params:
                    tmp += "_"
                lines.append(f"let {tmp} = {value_code}")
                for index, (target, part) in enumerate(zip(targets, parts)):
                    name = target.id
                    if name == "_":
                        continue
                    need_clone = part in ("str", "bytes", "urlvalues") or (isinstance(part, str) and part.startswith(("list<", "map<", "row:")))
                    field = f"{tmp}.{index}.clone()" if need_clone else f"{tmp}.{index}"
                    decl_type = "str" if part.startswith("row:") else blood_type(part)
                    if name in self.declared or name in self.types:
                        if self.types.get(name) != part:
                            raise UnsupportedDraft("multiple assignment type mismatch")
                        lines.append(f"{name} = {field}")
                    else:
                        self.declared.add(name)
                        self.types[name] = part
                        lines.append(f"let {name}: {decl_type} = {field}")
                return lines
        return None

    def stmt_lines(self, stmts):
        saved_declared = set(self.declared)
        saved_types = dict(self.types)
        try:
            return self._stmt_lines(stmts)
        finally:
            self.declared = saved_declared
            self.types = saved_types

    def _stmt_lines(self, stmts):
        lines = []
        for stmt in stmts:
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                continue
            if isinstance(stmt, ast.Pass):
                continue
            if (
                isinstance(stmt, ast.Expr)
                and isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Attribute)
                and isinstance(stmt.value.func.value, ast.Name)
                and stmt.value.func.value.id == "log"
                and stmt.value.func.attr in ("Info", "Warn", "Error", "Debug", "Print", "Println", "Printf")
            ):
                lines.append(f"// shortcut: log.{stmt.value.func.attr} statement skipped")
                continue
            tuple_lines = self.tuple_assign_lines(stmt)
            if tuple_lines is not None:
                lines.extend(tuple_lines)
                continue
            assign = self.assign_text(stmt)
            if assign is not None:
                lines.append(assign)
                continue
            if isinstance(stmt, ast.For):
                lines.append(self.for_text(stmt))
                continue
            if isinstance(stmt, ast.While):
                lines.append(self.while_text(stmt))
                continue
            if isinstance(stmt, ast.If):
                cond_code, cond_type = self.expr(stmt.test)
                if cond_type != "bool":
                    raise UnsupportedDraft("if condition is not bool")
                body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
                text = f"if {cond_code} {{\n{body}\n}}"
                if stmt.orelse:
                    other = "\n".join("    " + line for line in self.stmt_lines(stmt.orelse))
                    text = f"if {cond_code} {{\n{body}\n}} else {{\n{other}\n}}"
                lines.append(text)
                continue
            append = self.append_text(stmt)
            if append is not None:
                lines.append(append)
                continue
            if isinstance(stmt, ast.Return) and stmt.value is not None:
                if isinstance(stmt.value, ast.Constant) and stmt.value.value is None:
                    if isinstance(self.ret, str) and self.ret.startswith("option<") and self.ret.endswith(">"):
                        lines.append("return .None")
                        continue
                    if isinstance(self.ret, str) and self.ret.startswith("list<") and self.ret.endswith(">"):
                        lines.append(f"return Vec.new<{blood_type(self.ret[5:-1])}>()")
                        continue
                    if isinstance(self.ret, str) and self.ret.startswith("map<str, ") and self.ret.endswith(">"):
                        lines.append(f"return Map.new<str, {blood_type(self.ret[9:-1])}>()")
                        continue
                if isinstance(stmt.value, ast.Tuple) and isinstance(self.ret, str) and self.ret.startswith("tuple<"):
                    expected = tuple_parts(self.ret)
                    if expected and len(expected) == len(stmt.value.elts):
                        pieces = []
                        types = []
                        saved_ret = self.ret
                        for elt, target_part in zip(stmt.value.elts, expected):
                            self.ret = target_part
                            try:
                                part_code, part_type = self.expr(elt)
                            finally:
                                self.ret = saved_ret
                            part_code, part_type = self.coerce_return_constant(elt, part_code, part_type, target_part)
                            if part_type == "str" and isinstance(elt, ast.Name):
                                part_code = f"{part_code}.clone()"
                            pieces.append(part_code)
                            types.append(part_type)
                        code, btype = "(" + ", ".join(pieces) + ")", "tuple<" + ", ".join(types) + ">"
                    else:
                        code, btype = self.expr(stmt.value)
                        code, btype = self.coerce_return_constant(stmt.value, code, btype)
                else:
                    code, btype = self.expr(stmt.value)
                    code, btype = self.coerce_return_constant(stmt.value, code, btype)
                if btype != self.ret:
                    raise UnsupportedDraft(f"return type mismatch: {btype} != {self.ret}")
                lines.append(f"return {self.return_value(stmt.value, code, btype)}")
                continue
            if isinstance(stmt, ast.Break):
                lines.append("break")
                continue
            if isinstance(stmt, ast.Continue):
                lines.append("continue")
                continue
            if isinstance(stmt, ast.Raise):
                lines.append(self.raise_text(stmt))
                continue
            raise UnsupportedDraft("unsupported loop statement")
        return lines

    def while_text(self, stmt):
        if stmt.orelse:
            raise UnsupportedDraft("while else is unsupported")
        saved_types = dict(self.types)
        saved_declared = set(self.declared)
        try:
            body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
            if isinstance(stmt.test, ast.Constant) and stmt.test.value is True:
                return f"loop {{\n{body}\n}}"
            cond_code, cond_type = self.expr(stmt.test)
            if cond_type != "bool":
                raise UnsupportedDraft("while condition is not bool")
            return f"while {cond_code} {{\n{body}\n}}"
        finally:
            self.types = saved_types
            self.declared = saved_declared

    def iter_expr(self, node):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "__go_values" and len(node.args) == 1 and not node.keywords:
            code, typ = self.expr(node.args[0])
            if isinstance(typ, str) and typ.startswith("map<str, ") and typ.endswith(">"):
                return f"{code}.values()", typ[9:-1]
            if isinstance(typ, str) and typ.startswith("list<") and typ.endswith(">"):
                return code, typ[5:-1]
            raise UnsupportedDraft("unsupported Go range value source")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "range":
            args = node.args
            if len(args) == 1:
                start_code = "0i64"
                stop_code, stop_type = self.expr(args[0])
                if isinstance(args[0], ast.Constant) and isinstance(args[0].value, int):
                    stop_code = f"{stop_code}i64"
            elif len(args) in (2, 3):
                start_code, start_type = self.expr(args[0])
                stop_code, stop_type = self.expr(args[1])
                if start_type != "i64":
                    raise UnsupportedDraft("range start must be i64")
                if isinstance(args[0], ast.Constant) and isinstance(args[0].value, int):
                    start_code = f"{start_code}i64"
                if isinstance(args[1], ast.Constant) and isinstance(args[1].value, int):
                    stop_code = f"{stop_code}i64"
                if len(args) == 3:
                    if not (isinstance(args[2], ast.Constant) and args[2].value == 1):
                        raise UnsupportedDraft("only range step 1 is supported")
            else:
                raise UnsupportedDraft("unsupported range call")
            if stop_type != "i64":
                raise UnsupportedDraft("range bound must be i64")
            return f"{start_code}..{stop_code}", "i64"
        iter_code, iter_type = self.expr(node)
        if isinstance(iter_type, str) and iter_type.startswith("map<str, ") and iter_type.endswith(">"):
            return f"{iter_code}.keys()", "str"
        if not (isinstance(iter_type, str) and iter_type.startswith("list<") and iter_type.endswith(">")):
            raise UnsupportedDraft("unsupported for iterable")
        return iter_code, iter_type[5:-1]

    def enumerate_for(self, stmt):
        if not (
            isinstance(stmt.target, ast.Tuple)
            and len(stmt.target.elts) == 2
            and all(isinstance(element, ast.Name) for element in stmt.target.elts)
        ):
            raise UnsupportedDraft("unsupported for target")
        call = stmt.iter
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "enumerate"):
            raise UnsupportedDraft("unsupported for target")
        start_node = None
        if len(call.args) == 1 and not call.keywords:
            pass
        elif len(call.args) == 2 and not call.keywords:
            start_node = call.args[1]
        elif len(call.args) == 1 and len(call.keywords) == 1 and call.keywords[0].arg == "start":
            start_node = call.keywords[0].value
        else:
            raise UnsupportedDraft("unsupported for target")
        index_name = stmt.target.elts[0].id
        value_name = stmt.target.elts[1].id
        seq_code, seq_type = self.expr(call.args[0])
        if not (isinstance(seq_type, str) and seq_type.startswith("list<") and seq_type.endswith(">")):
            raise UnsupportedDraft("unsupported for iterable")
        value_type = seq_type[5:-1]
        start_code = None
        if start_node is not None:
            start_code, start_type = self.expr(start_node)
            if start_type != "i64":
                raise UnsupportedDraft("enumerate start must be i64")
        saved_types = dict(self.types)
        saved_declared = set(self.declared)
        try:
            self.types[index_name] = "i64"
            self.types[value_name] = value_type
            self.declared.add(index_name)
            self.declared.add(value_name)
            body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
        finally:
            self.types = saved_types
            self.declared = saved_declared
        index_var = f"{index_name}_index"
        while index_var in self.types or index_var in self.params:
            index_var += "_"
        access = f"{seq_code}[{index_var}.to_u64()]"
        if value_type == "str":
            access += ".clone()"
        start_lines = ""
        index_expr = index_var
        if start_code is not None:
            start_var = f"{index_name}_start"
            while start_var in self.types or start_var in self.params or start_var == index_var:
                start_var += "_"
            start_lines = f"let {start_var} = {start_code}\n"
            index_expr = f"{index_var} + {start_var}"
        return (
            f"{start_lines}for {index_var} in 0..({seq_code}.len().to_i64()) {{\n"
            f"    let {index_name} = {index_expr}\n"
            f"    let {value_name} = {access}\n"
            f"{body}\n}}"
        )

    def for_text(self, stmt):
        if isinstance(stmt.target, ast.Tuple):
            items_source = None
            if (
                len(stmt.target.elts) == 2
                and all(isinstance(element, ast.Name) for element in stmt.target.elts)
                and isinstance(stmt.iter, ast.Call)
                and isinstance(stmt.iter.func, ast.Attribute)
                and stmt.iter.func.attr == "items"
                and not stmt.iter.args
                and not stmt.iter.keywords
            ):
                items_source = stmt.iter.func.value
            elif (
                len(stmt.target.elts) == 2
                and all(isinstance(element, ast.Name) for element in stmt.target.elts)
                and isinstance(stmt.iter, ast.Call)
                and isinstance(stmt.iter.func, ast.Name)
                and stmt.iter.func.id == "__go_pairs"
                and len(stmt.iter.args) == 1
                and not stmt.iter.keywords
            ):
                items_source = stmt.iter.args[0]
            if items_source is not None:
                map_code, map_type = self.expr(items_source)
                if isinstance(map_type, str) and map_type.startswith("list<") and map_type.endswith(">"):
                    synthetic = ast.For(target=stmt.target, iter=ast.Call(func=ast.Name(id="enumerate", ctx=ast.Load()), args=[items_source], keywords=[]), body=stmt.body)
                    return self.enumerate_for(synthetic)
                if isinstance(map_type, str) and map_type.startswith("map<str, ") and map_type.endswith(">"):
                    key_name = stmt.target.elts[0].id
                    value_name = stmt.target.elts[1].id
                    value_type = map_type[9:-1]
                    entry_var = f"{key_name}_entry"
                    while entry_var in self.types or entry_var in self.params:
                        entry_var += "_"
                    saved_types = dict(self.types)
                    saved_declared = set(self.declared)
                    try:
                        self.types[key_name] = "str"
                        self.types[value_name] = value_type
                        self.declared.add(key_name)
                        self.declared.add(value_name)
                        body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
                    finally:
                        self.types = saved_types
                        self.declared = saved_declared
                    return (
                        f"for {entry_var} in {map_code}.entries() {{\n"
                        f"    let {key_name} = {entry_var}.0\n"
                        f"    let {value_name} = {entry_var}.1\n"
                        f"{body}\n}}"
                    )
                if map_type == "str":
                    index_name = stmt.target.elts[0].id
                    rune_name = stmt.target.elts[1].id
                    saved_types = dict(self.types)
                    saved_declared = set(self.declared)
                    try:
                        if index_name != "_":
                            self.types[index_name] = "i64"
                            self.declared.add(index_name)
                        if rune_name != "_":
                            self.types[rune_name] = "i64"
                            self.declared.add(rune_name)
                        body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
                    finally:
                        self.types = saved_types
                        self.declared = saved_declared
                    pair_var = "go_str_pair"
                    while pair_var in self.types or pair_var in self.params:
                        pair_var += "_"
                    index_decl = "" if index_name == "_" else f"    let {index_name}: i64 = {pair_var}_ix.to_i64()\n"
                    rune_decl = "" if rune_name == "_" else f"    let {rune_name}: i64 = {pair_var}_ch.to_i64()\n"
                    return (
                        f"for {pair_var} in {map_code}.char_indices() {{\n"
                        f"    let {pair_var}_ix: u64 = {pair_var}.0\n"
                        f"    let {pair_var}_ch: u32 = {pair_var}.1\n"
                        f"{index_decl}{rune_decl}"
                        f"{body}\n}}\n"
                    )
                if map_type == "bytes":
                    index_name = stmt.target.elts[0].id
                    byte_name = stmt.target.elts[1].id
                    saved_types = dict(self.types)
                    saved_declared = set(self.declared)
                    try:
                        if index_name != "_":
                            self.types[index_name] = "i64"
                            self.declared.add(index_name)
                        if byte_name != "_":
                            self.types[byte_name] = "i64"
                            self.declared.add(byte_name)
                        body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
                    finally:
                        self.types = saved_types
                        self.declared = saved_declared
                    loop_var = "go_bp_ix"
                    while loop_var in self.types or loop_var in self.params:
                        loop_var += "_"
                    src_var = "go_bp_src"
                    while src_var in self.types or src_var in self.params:
                        src_var += "_"
                    index_decl = "" if index_name == "_" else f"    let {index_name}: i64 = {loop_var}\n"
                    byte_decl = "" if byte_name == "_" else f"    let {byte_name}: i64 = {src_var}[{loop_var}.to_u64()].to_i64()\n"
                    return (
                        f"let {src_var}: Vec<u8> = ({map_code}).clone()\n"
                        f"for {loop_var} in 0..{src_var}.len().to_i64() {{\n"
                        f"{index_decl}{byte_decl}{body}\n}}\n"
                    )
            return self.enumerate_for(stmt)
        if (
            isinstance(stmt.target, ast.Name)
            and isinstance(stmt.iter, ast.Call)
            and isinstance(stmt.iter.func, ast.Name)
            and stmt.iter.func.id == "range"
            and len(stmt.iter.args) == 3
            and not stmt.iter.keywords
            and signed_int_literal(stmt.iter.args[2]) is not None
            and signed_int_literal(stmt.iter.args[2]) not in (0, 1)
        ):
            start_code, start_type = self.expr(stmt.iter.args[0])
            stop_code, stop_type = self.expr(stmt.iter.args[1])
            if start_type != "i64" or stop_type != "i64":
                raise UnsupportedDraft("range bounds must be i64")
            target = stmt.target.id
            step = signed_int_literal(stmt.iter.args[2])
            comparison = "<" if step > 0 else ">"
            already_declared = target in self.declared
            saved_types = dict(self.types)
            saved_declared = set(self.declared)
            try:
                self.types[target] = "i64"
                self.declared.add(target)
                body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
            finally:
                self.types = saved_types
                self.declared = saved_declared
            stop_var = "range_stop"
            while stop_var in self.types or stop_var in self.params or stop_var == target:
                stop_var += "_"
            decl = f"{target} = {start_code}" if already_declared else f"let {target} = {start_code}"
            return (
                f"{decl}\n"
                f"let {stop_var} = {stop_code}\n"
                f"while {target} {comparison} {stop_var} {{\n"
                f"{body}\n"
                f"    {target} = {target} + {step}i64\n"
                f"}}"
            )
        if (
            isinstance(stmt.target, ast.Name)
            and isinstance(stmt.iter, ast.Call)
            and isinstance(stmt.iter.func, ast.Name)
            and stmt.iter.func.id == "__go_keys"
            and len(stmt.iter.args) == 1
            and not stmt.iter.keywords
        ):
            source = stmt.iter.args[0]
            map_code, map_type = self.expr(source)
            if isinstance(map_type, str) and map_type.startswith("map<str, ") and map_type.endswith(">"):
                target = stmt.target.id
                saved_types = dict(self.types)
                saved_declared = set(self.declared)
                try:
                    self.types[target] = "str"
                    body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
                finally:
                    self.types = saved_types
                    self.declared = saved_declared
                return f"for {target} in {map_code}.keys() {{\n{body}\n}}"
            if map_type == "i64":
                synthetic = ast.For(target=stmt.target, iter=ast.Call(func=ast.Name(id="range", ctx=ast.Load()), args=[ast.Constant(value=0), source], keywords=[]), body=stmt.body)
                return self.for_text(synthetic)
            if map_type == "json":
                target = stmt.target.id
                saved_types = dict(self.types)
                saved_declared = set(self.declared)
                try:
                    self.types[target] = "str"
                    body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
                finally:
                    self.types = saved_types
                    self.declared = saved_declared
                pfx = self.fresh("go_jk")
                v, arr, n, i = pfx + "_v", pfx + "_ks", pfx + "_n", pfx + "_i"
                return (
                    f"let {v}: std.json.Value = {map_code}\n"
                    f"let {arr}: Vec<str> = Vec.new<str>()\n"
                    f"match {v} {{\n"
                    f"    std.json.Value.Object {{ keys, values }} => {{\n"
                    f"        let {n}: u64 = keys.len()\n"
                    f"        let {i}: u64 = 0u64\n"
                    f"        while {i} < {n} {{\n"
                    f"            {arr}.push(keys.get({i}).clone())\n"
                    f"            {i} = {i} + 1u64\n"
                    f"        }}\n"
                    f"    }},\n"
                    f"    _ => {{}},\n"
                    f"}}\n"
                    f"for {target} in {arr} {{\n{body}\n}}"
                )
            synthetic = ast.For(target=stmt.target, iter=ast.Call(func=ast.Name(id="range", ctx=ast.Load()), args=[ast.Call(func=ast.Name(id="len", ctx=ast.Load()), args=[source], keywords=[])], keywords=[]), body=stmt.body)
            return self.for_text(synthetic)
        if (
            isinstance(stmt.target, ast.Name)
            and isinstance(stmt.iter, ast.Call)
            and isinstance(stmt.iter.func, ast.Name)
            and stmt.iter.func.id == "__go_values"
            and len(stmt.iter.args) == 1
            and not stmt.iter.keywords
        ):
            source = stmt.iter.args[0]
            source_code, source_type = self.expr(source)
            if source_type == "json":
                target = stmt.target.id
                saved_types = dict(self.types)
                saved_declared = set(self.declared)
                try:
                    self.types[target] = "json"
                    body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
                finally:
                    self.types = saved_types
                    self.declared = saved_declared
                pfx = self.fresh("go_jv")
                v, arr, i, n = pfx + "_v", pfx + "_a", pfx + "_i", pfx + "_n"
                return (
                    f"let {v}: std.json.Value = {source_code}\n"
                    f"let {arr}: Vec<std.json.Value> = Vec.new<std.json.Value>()\n"
                    f"match {v} {{\n"
                    f"    std.json.Value.List {{ items }} => {{\n"
                    f"        let {i}: u64 = 0u64\n"
                    f"        let {n}: u64 = items.len()\n"
                    f"        while {i} < {n} {{\n"
                    f"            {arr}.push(items.get({i}).clone())\n"
                    f"            {i} = {i} + 1u64\n"
                    f"        }}\n"
                    f"    }},\n"
                    f"    _ => {{}},\n"
                    f"}}\n"
                    f"for {target} in {arr} {{\n{body}\n}}"
                )
            if source_type == "bytes":
                target = stmt.target.id
                ch_var = "go_byte_ch"
                while ch_var in self.types or ch_var in self.params:
                    ch_var += "_"
                saved_types = dict(self.types)
                saved_declared = set(self.declared)
                try:
                    self.types[target] = "i64"
                    self.declared.add(target)
                    body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
                finally:
                    self.types = saved_types
                    self.declared = saved_declared
                return (
                    f"for {ch_var} in {source_code} {{\n"
                    f"    let {target}: i64 = {ch_var}.to_i64()\n"
                    f"{body}\n"
                    f"}}"
                )
            if source_type == "str":
                target = stmt.target.id
                ch_var = "go_char"
                u_var = "go_u32"
                while ch_var in self.types or ch_var in self.params:
                    ch_var += "_"
                while u_var in self.types or u_var in self.params or u_var == ch_var:
                    u_var += "_"
                saved_types = dict(self.types)
                saved_declared = set(self.declared)
                try:
                    self.types[target] = "i64"
                    self.declared.add(target)
                    body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
                finally:
                    self.types = saved_types
                    self.declared = saved_declared
                return (
                    f"for {ch_var} in {source_code}.chars() {{\n"
                    f"    let {u_var}: u32 = {ch_var}\n"
                    f"    let {target}: i64 = {u_var}.to_i64()\n"
                    f"{body}\n"
                    f"}}"
                )
        if not isinstance(stmt.target, ast.Name):
            raise UnsupportedDraft("unsupported for target")
        target = stmt.target.id
        saved_types = dict(self.types)
        saved_declared = set(self.declared)
        try:
            bounds, target_type = self.iter_expr(stmt.iter)
            self.types[target] = target_type
            body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
            return f"for {target} in {bounds} {{\n{body}\n}}"
        finally:
            self.types = saved_types
            self.declared = saved_declared

    def listcomp_return(self, node):
        if len(node.generators) != 1:
            raise UnsupportedDraft("only single-generator comprehensions are supported")
        gen = node.generators[0]
        if gen.is_async or not isinstance(gen.target, ast.Name):
            raise UnsupportedDraft("unsupported comprehension target")
        saved_types = dict(self.types)
        saved_declared = set(self.declared)
        try:
            bounds, target_type = self.iter_expr(gen.iter)
            self.types[gen.target.id] = target_type
            conditions = []
            for condition in gen.ifs:
                cond_code, cond_type = self.expr(condition)
                if cond_type != "bool":
                    raise UnsupportedDraft("comprehension condition is not bool")
                conditions.append(f"({cond_code})")
            code, btype = self.expr(node.elt)
            if btype.startswith("map<"):
                raise UnsupportedDraft("map comprehension is unsupported")
            result_type = f"list<{btype}>"
            if result_type != self.ret:
                raise UnsupportedDraft(f"return type mismatch: {btype} != {self.ret}")
            pushed = f"{code}.clone()" if isinstance(node.elt, ast.Name) and (btype == "str" or btype.startswith("list<")) else code
            body = f"out.push({pushed})"
            if conditions:
                body = f"if {' && '.join(conditions)} {{\n    {body}\n}}"
            return [
                ("stmt", f"let out = Vec.new<{blood_type(btype)}>()"),
                ("stmt", f"for {gen.target.id} in {bounds} {{\n    {body}\n}}"),
                ("expr", "out"),
            ]
        finally:
            self.types = saved_types
            self.declared = saved_declared

    def dictcomp_return(self, node):
        if len(node.generators) != 1:
            raise UnsupportedDraft("only single-generator comprehensions are supported")
        gen = node.generators[0]
        if gen.is_async or not isinstance(gen.target, ast.Name):
            raise UnsupportedDraft("unsupported comprehension target")
        expected_inner = self.ret[9:-1]
        saved_types = dict(self.types)
        saved_declared = set(self.declared)
        try:
            bounds, target_type = self.iter_expr(gen.iter)
            self.types[gen.target.id] = target_type
            conditions = []
            for condition in gen.ifs:
                cond_code, cond_type = self.expr(condition)
                if cond_type != "bool":
                    raise UnsupportedDraft("comprehension condition is not bool")
                conditions.append(f"({cond_code})")
            key_code, key_type = self.expr(node.key)
            if key_type != "str":
                raise UnsupportedDraft("map key must be str")
            value_code, value_type = self.expr(node.value)
            if value_type != expected_inner:
                raise UnsupportedDraft("comprehension value type mismatch")
            if isinstance(node.key, ast.Name) and key_type == "str":
                key_code = f"{key_code}.clone()"
            if expected_inner == "str" and isinstance(node.value, ast.Name):
                value_code = f"{value_code}.clone()"
            body = (
                f"let comp_key = {key_code}\n"
                f"    let comp_value = {value_code}\n"
                f"    out.insert(comp_key, comp_value)"
            )
            if conditions:
                body = f"if {' && '.join(conditions)} {{\n        {body}\n    }}"
            return [
                ("stmt", f"let out = Map.new<str, {blood_type(expected_inner)}>()"),
                ("stmt", f"for {gen.target.id} in {bounds} {{\n    {body}\n}}"),
                ("expr", "out"),
            ]
        finally:
            self.types = saved_types
            self.declared = saved_declared

    def block(self, stmts, final=True):
        lines = []
        for index, stmt in enumerate(stmts):
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                continue
            if isinstance(stmt, ast.Pass):
                continue
            if isinstance(stmt, ast.Return):
                if index != len(stmts) - 1 or stmt.value is None:
                    raise UnsupportedDraft("unsupported return placement")
                if isinstance(stmt.value, ast.Constant) and stmt.value.value is None:
                    if isinstance(self.ret, str) and self.ret.startswith("list<") and self.ret.endswith(">"):
                        lines.append(("expr", f"Vec.new<{blood_type(self.ret[5:-1])}>()"))
                        return lines
                    if isinstance(self.ret, str) and self.ret.startswith("map<str, ") and self.ret.endswith(">"):
                        lines.append(("expr", f"Map.new<str, {blood_type(self.ret[9:-1])}>()"))
                        return lines
                    raise UnsupportedDraft("unsupported nil return")
                if isinstance(stmt.value, ast.ListComp):
                    lines.extend(self.listcomp_return(stmt.value))
                    return lines
                if isinstance(stmt.value, ast.DictComp):
                    if not (isinstance(self.ret, str) and self.ret.startswith("map<str, ") and self.ret.endswith(">")):
                        raise UnsupportedDraft(f"return type mismatch: {btype} != {self.ret}")
                    lines.extend(self.dictcomp_return(stmt.value))
                    return lines
                if (
                    isinstance(stmt.value, ast.BinOp)
                    and isinstance(stmt.value.op, ast.Add)
                    and isinstance(self.ret, str)
                    and self.ret.startswith("list<")
                    and self.ret.endswith(">")
                    and not isinstance(stmt.value.left, ast.List)
                    and not isinstance(stmt.value.right, ast.List)
                ):
                    left_code, left_type = self.expr(stmt.value.left)
                    right_code, right_type = self.expr(stmt.value.right)
                    if left_type != self.ret or right_type != self.ret:
                        raise UnsupportedDraft("list concatenation type mismatch")
                    inner = self.ret[5:-1]
                    out_var = "concat_out"
                    while out_var in self.types or out_var in self.params:
                        out_var += "_"
                    item_var = "concat_item"
                    while item_var in self.types or item_var in self.params or item_var == out_var:
                        item_var += "_"
                    pushed = f"{item_var}.clone()" if inner == "str" else item_var
                    lines.append(("stmt", f"let {out_var} = {left_code}.clone()"))
                    lines.append(("stmt", f"for {item_var} in {right_code} {{\n    {out_var}.push({pushed})\n}}"))
                    lines.append(("expr", out_var))
                    return lines
                if (
                    isinstance(stmt.value, ast.BinOp)
                    and isinstance(stmt.value.op, ast.Add)
                    and isinstance(self.ret, str)
                    and self.ret.startswith("list<")
                    and self.ret.endswith(">")
                    and isinstance(stmt.value.left, ast.List)
                    and not isinstance(stmt.value.right, ast.List)
                ):
                    right_code, right_type = self.expr(stmt.value.right)
                    if right_type != self.ret:
                        raise UnsupportedDraft("list concatenation type mismatch")
                    inner = self.ret[5:-1]
                    lines.append(("stmt", f"let out = Vec.new<{blood_type(inner)}>()"))
                    for element in stmt.value.left.elts:
                        element_code, element_type = self.expr(element)
                        if element_type != inner:
                            raise UnsupportedDraft("list concatenation element type mismatch")
                        if inner == "str" and not isinstance(element, ast.Constant):
                            element_code = f"{element_code}.clone()"
                        lines.append(("stmt", f"out.push({element_code})"))
                    item_var = "concat_item"
                    while item_var in self.types or item_var in self.params:
                        item_var += "_"
                    pushed = f"{item_var}.clone()" if inner == "str" else item_var
                    lines.append(("stmt", f"for {item_var} in {right_code} {{\n    out.push({pushed})\n}}"))
                    lines.append(("expr", "out"))
                    return lines
                if (
                    isinstance(stmt.value, ast.BinOp)
                    and isinstance(stmt.value.op, ast.Add)
                    and isinstance(self.ret, str)
                    and self.ret.startswith("list<")
                    and self.ret.endswith(">")
                    and isinstance(stmt.value.right, ast.List)
                ):
                    left_code, left_type = self.expr(stmt.value.left)
                    if left_type != self.ret:
                        raise UnsupportedDraft("list concatenation type mismatch")
                    inner = self.ret[5:-1]
                    lines.append(("stmt", f"let out = {left_code}.clone()"))
                    for element in stmt.value.right.elts:
                        element_code, element_type = self.expr(element)
                        if element_type != inner:
                            raise UnsupportedDraft("list concatenation element type mismatch")
                        if inner == "str":
                            element_code = f"{element_code}.clone()"
                        lines.append(("stmt", f"out.push({element_code})"))
                    lines.append(("expr", "out"))
                    return lines
                if isinstance(stmt.value, ast.Dict):
                    if not (isinstance(self.ret, str) and self.ret.startswith("map<str, ") and self.ret.endswith(">")):
                        raise UnsupportedDraft(f"return type mismatch: {btype} != {self.ret}")
                    expected_inner = self.ret[9:-1]
                    entries = []
                    inner = None
                    for key_node, value_node in zip(stmt.value.keys, stmt.value.values):
                        if key_node is None:
                            raise UnsupportedDraft("dict unpacking is unsupported")
                        key_code, key_type = self.expr(key_node)
                        if key_type != "str":
                            raise UnsupportedDraft("map key must be str")
                        val_code, val_type = self.expr(value_node)
                        if val_type not in ("i64", "f64", "bool", "str"):
                            raise UnsupportedDraft("unsupported map value type in draft")
                        if inner is None:
                            inner = val_type
                        elif inner != val_type:
                            raise UnsupportedDraft("map value type mismatch")
                        key_value = f"{key_code}.clone()" if key_type == "str" and not isinstance(key_node, ast.Constant) else key_code
                        item_value = f"{val_code}.clone()" if val_type == "str" and not isinstance(value_node, ast.Constant) else val_code
                        entries.append((key_value, item_value))
                    if inner is not None and inner != expected_inner:
                        raise UnsupportedDraft(f"return type mismatch: {btype} != {self.ret}")
                    if not entries:
                        lines.append(("expr", f"Map.new<str, {blood_type(expected_inner)}>()"))
                        return lines
                    lines.append(("stmt", f"let out = Map.new<str, {blood_type(expected_inner)}>()"))
                    for key_code, val_code in entries:
                        lines.append(("stmt", f"out.insert({key_code}, {val_code})"))
                    lines.append(("expr", "out"))
                    return lines
                if (
                    isinstance(stmt.value, ast.Call)
                    and isinstance(stmt.value.func, ast.Name)
                    and stmt.value.func.id in ("min", "max")
                    and len(stmt.value.args) == 1
                    and not stmt.value.keywords
                    and self.ret in ("i64", "f64", "str")
                ):
                    seq_code, seq_type = self.expr(stmt.value.args[0])
                    if isinstance(seq_type, str) and seq_type.startswith("list<") and seq_type.endswith(">") and seq_type[5:-1] == self.ret:
                        best_var = "best_value"
                        while best_var in self.types or best_var in self.params:
                            best_var += "_"
                        item_var = "best_item"
                        while item_var in self.types or item_var in self.params or item_var == best_var:
                            item_var += "_"
                        op = ">" if stmt.value.func.id == "max" else "<"
                        first = f"{seq_code}[0u64].clone()" if self.ret == "str" else f"{seq_code}[0u64]"
                        item_value = f"{item_var}.clone()" if self.ret == "str" else item_var
                        lines.append(("stmt", f"let {best_var} = {first}"))
                        lines.append(("stmt", f"for {item_var} in {seq_code} {{\n    if {item_var} {op} {best_var} {{\n        {best_var} = {item_value}\n    }}\n}}"))
                        lines.append(("expr", best_var))
                        return lines
                if (
                    isinstance(stmt.value, ast.Call)
                    and isinstance(stmt.value.func, ast.Name)
                    and stmt.value.func.id == "list"
                    and len(stmt.value.args) == 1
                    and not stmt.value.keywords
                    and isinstance(self.ret, str)
                    and self.ret in ("list<i64>", "list<str>")
                    and isinstance(stmt.value.args[0], ast.Call)
                    and isinstance(stmt.value.args[0].func, ast.Name)
                    and stmt.value.args[0].func.id == "reversed"
                    and len(stmt.value.args[0].args) == 1
                    and not stmt.value.args[0].keywords
                ):
                    seq_code, seq_type = self.expr(stmt.value.args[0].args[0])
                    if seq_type == self.ret:
                        out_var = "reversed_out"
                        while out_var in self.types or out_var in self.params:
                            out_var += "_"
                        lines.append(("stmt", f"let {out_var} = {seq_code}.clone()"))
                        lines.append(("stmt", f"{out_var}.reverse()"))
                        lines.append(("expr", out_var))
                        return lines
                if (
                    isinstance(stmt.value, ast.Call)
                    and isinstance(stmt.value.func, ast.Name)
                    and stmt.value.func.id == "sorted"
                    and len(stmt.value.args) == 1
                    and isinstance(self.ret, str)
                    and self.ret in ("list<i64>", "list<str>")
                ):
                    reverse = False
                    valid_keywords = True
                    for keyword in stmt.value.keywords:
                        if keyword.arg == "reverse" and isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, bool):
                            reverse = keyword.value.value
                        else:
                            valid_keywords = False
                    if valid_keywords:
                        seq_code, seq_type = self.expr(stmt.value.args[0])
                        if seq_type == self.ret:
                            out_var = "sorted_out"
                            while out_var in self.types or out_var in self.params:
                                out_var += "_"
                            lines.append(("stmt", f"let {out_var} = {seq_code}.clone()"))
                            lines.append(("stmt", f"{out_var}.sort()"))
                            if reverse:
                                lines.append(("stmt", f"{out_var}.reverse()"))
                            lines.append(("expr", out_var))
                            return lines
                if (
                    isinstance(stmt.value, ast.Call)
                    and isinstance(stmt.value.func, ast.Name)
                    and stmt.value.func.id == "sum"
                    and len(stmt.value.args) in (1, 2)
                    and self.ret in ("i64", "f64")
                ):
                    start_node = stmt.value.args[1] if len(stmt.value.args) == 2 else None
                    valid_keywords = True
                    for keyword in stmt.value.keywords:
                        if keyword.arg == "start" and start_node is None:
                            start_node = keyword.value
                        else:
                            valid_keywords = False
                    if valid_keywords:
                        seq_code, seq_type = self.expr(stmt.value.args[0])
                        if isinstance(seq_type, str) and seq_type.startswith("list<") and seq_type.endswith(">") and seq_type[5:-1] == self.ret:
                            initial = "0" if self.ret == "i64" else "0.0"
                            if start_node is not None:
                                start_code, start_type = self.expr(start_node)
                                if start_type != self.ret:
                                    raise UnsupportedDraft("sum start type mismatch")
                                initial = start_code
                            total_var = "sum_total"
                            while total_var in self.types or total_var in self.params:
                                total_var += "_"
                            item_var = "sum_item"
                            while item_var in self.types or item_var in self.params or item_var == total_var:
                                item_var += "_"
                            lines.append(("stmt", f"let {total_var} = {initial}"))
                            lines.append(("stmt", f"for {item_var} in {seq_code} {{\n    {total_var} = {total_var} + {item_var}\n}}"))
                            lines.append(("expr", total_var))
                            return lines
                if isinstance(stmt.value, ast.Tuple) and isinstance(self.ret, str) and self.ret.startswith("tuple<"):
                    expected = tuple_parts(self.ret)
                    if expected and len(expected) == len(stmt.value.elts):
                        pieces = []
                        types = []
                        for elt, target_part in zip(stmt.value.elts, expected):
                            part_code, part_type = self.expr(elt)
                            part_code, part_type = self.coerce_return_constant(elt, part_code, part_type, target_part)
                            if part_type == "str" and isinstance(elt, ast.Name):
                                part_code = f"{part_code}.clone()"
                            pieces.append(part_code)
                            types.append(part_type)
                        code, btype = "(" + ", ".join(pieces) + ")", "tuple<" + ", ".join(types) + ">"
                    else:
                        code, btype = self.expr(stmt.value)
                        code, btype = self.coerce_return_constant(stmt.value, code, btype)
                else:
                    code, btype = self.expr(stmt.value)
                    code, btype = self.coerce_return_constant(stmt.value, code, btype)
                if btype != self.ret:
                    raise UnsupportedDraft(f"return type mismatch: {btype} != {self.ret}")
                lines.append(("expr", self.return_value(stmt.value, code, btype)))
                return lines
            tuple_lines = self.tuple_assign_lines(stmt)
            if tuple_lines is not None:
                lines.extend(("stmt", text) for text in tuple_lines)
                continue
            assign = self.assign_text(stmt)
            if assign is not None:
                lines.append(("stmt", assign))
                continue
            if isinstance(stmt, ast.For):
                lines.append(("stmt", self.for_text(stmt)))
                continue
            if isinstance(stmt, ast.While):
                lines.append(("stmt", self.while_text(stmt)))
                continue
            if isinstance(stmt, ast.If) and index == len(stmts) - 1 and not (not stmt.orelse and self.terminates(stmt.body)):
                cond_code, cond_type = self.expr(stmt.test)
                if cond_type != "bool":
                    raise UnsupportedDraft("if condition is not bool")
                body_lines = self.branch(stmt.body)
                else_lines = self.branch(stmt.orelse)
                lines.append(("expr", f"if {cond_code} {{\n        {body_lines}\n    }} else {{\n        {else_lines}\n    }}"))
                return lines
            if isinstance(stmt, ast.If) and not stmt.orelse and not self.terminates(stmt.body):
                cond_code, cond_type = self.expr(stmt.test)
                if cond_type != "bool":
                    raise UnsupportedDraft("if condition is not bool")
                body_lines = self.branch(stmt.body)
                lines.append(("stmt", f"if {cond_code} {{\n    {body_lines}\n}}"))
                continue
            if (
                isinstance(stmt, ast.If)
                and stmts[index + 1:]
                and self.terminates(stmt.body)
                and all(isinstance(s, (ast.If, ast.Return, ast.Raise)) for s in stmts[index + 1:])
                and all(
                    not isinstance(s, ast.If) or (self.terminates(s.body) and (not s.orelse or self.terminates(s.orelse)))
                    for s in stmts[index + 1:]
                )
                and not (stmt.orelse and self.terminates(stmt.orelse))
            ):
                combined = ast.If(test=stmt.test, body=stmt.body, orelse=stmt.orelse + stmts[index + 1:])
                lines.extend(self.block([combined]))
                return lines
            if isinstance(stmt, ast.If):
                lines.append(("stmt", self.stmt_lines([stmt])[0]))
                continue
            append = self.append_text(stmt)
            if append is not None:
                lines.append(("stmt", append))
                continue
            if isinstance(stmt, ast.Raise):
                lines.append(("stmt", self.raise_text(stmt)))
                continue
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                code, ctype = self.expr(stmt.value)
                lines.append(("stmt", code))
                continue
            raise UnsupportedDraft(f"unsupported statement {type(stmt).__name__}")
        return lines

    def raise_text(self, stmt):
        exc = stmt.exc
        if isinstance(exc, ast.Call):
            exc = exc.func
        if not isinstance(exc, ast.Name) or not safe_str(exc.id):
            raise UnsupportedDraft("unsupported raise target")
        return f"fail PortError.Failed {{ kind: {blood_literal(exc.id)} }}"

    def terminates(self, stmts):
        if not stmts:
            return False
        last = stmts[-1]
        if isinstance(last, (ast.Return, ast.Raise)):
            return True
        if isinstance(last, ast.If) and last.orelse:
            return self.terminates(last.body) and self.terminates(last.orelse)
        return False

    def branch(self, stmts):
        saved_declared = set(self.declared)
        saved_types = dict(self.types)
        try:
            return self._branch(stmts)
        finally:
            self.declared = saved_declared
            self.types = saved_types

    def _branch(self, stmts):
        if not stmts:
            return "let _: bool = true"
        if len(stmts) == 1 and isinstance(stmts[0], ast.Raise):
            return self.raise_text(stmts[0])
        if (len(stmts) > 1 and isinstance(stmts[0], ast.If) and not stmts[0].orelse
                and self.terminates(stmts[0].body)):
            return self.branch([ast.If(test=stmts[0].test, body=stmts[0].body, orelse=stmts[1:])])
        if len(stmts) == 1 and isinstance(stmts[0], ast.Return) and stmts[0].value is not None:
            lines = self.block(stmts)
            if len(lines) == 1:
                return lines[0][1]
            return "\n        ".join(text for _kind, text in lines)
        if len(stmts) == 1 and isinstance(stmts[0], ast.If):
            inner = self.block(stmts)
            return inner[0][1]
        lines = self.block(stmts)
        if lines and lines[-1][0] == "expr":
            return "\n        ".join(text for _kind, text in lines)
        if lines and all(kind == "stmt" for kind, _text in lines):
            return "\n        ".join(text for _kind, text in lines)
        if lines and all(kind == "stmt" for kind, _text in lines[:-1]) and lines[-1][0] == "expr":
            return "\n        ".join(text for _kind, text in lines)
        raise UnsupportedDraft("unsupported branch body")

    def translate(self, node):
        args = []
        source_args = list(node.args.args) + list(node.args.kwonlyargs)
        if self.drop_first:
            source_args = source_args[self.drop_first:]
        for param in source_args:
            name = param.arg
            if name not in self.types:
                raise UnsupportedDraft("parameter type missing")
            arg_text = f"{name}: {blood_type(self.types[name])}"
            if name in self.defaults:
                arg_text += f" = {blood_default_literal(self.types[name], self.defaults[name])}"
            args.append(arg_text)
        assigned = set()
        for sub in ast.walk(node):
            if isinstance(sub, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
                targets = sub.targets if isinstance(sub, ast.Assign) else [sub.target]
                expanded = []
                for target in targets:
                    if isinstance(target, (ast.Tuple, ast.List)):
                        expanded.extend(target.elts)
                    else:
                        expanded.append(target)
                for target in expanded:
                    if isinstance(target, ast.Name) and target.id in self.params:
                        assigned.add(target.id)
                    if isinstance(target, (ast.Subscript, ast.Attribute)) and isinstance(target.value, ast.Name) and target.value.id in self.params:
                        assigned.add(target.value.id)
            if (isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and isinstance(sub.func.value, ast.Name)
                    and sub.func.value.id in self.params
                    and sub.func.attr in ("insert", "push", "remove", "clear", "sort", "reverse", "extend", "update", "take_or")):
                assigned.add(sub.func.value.id)
        shadows = []
        for param in source_args:
            name = param.arg
            if name not in assigned:
                continue
            btype = self.types[name]
            if btype in ("i64", "f64", "bool"):
                shadows.append(f"    let {name} = {name}")
            elif btype == "str" or (isinstance(btype, str) and (btype.startswith("list<") or btype.startswith("map<"))):
                shadows.append(f"    let {name} = {name}.clone()")
            else:
                raise UnsupportedDraft("reassigns a parameter")
        self.declared.update(arg.arg for arg in source_args)
        body = self.block(node.body)
        lines = list(shadows)
        for kind, text in body:
            if kind == "stmt":
                lines.append("    " + text)
            else:
                lines.append("    " + text)
        needs = " needs { " + ", ".join(sorted(self.needs)) + " }" if self.needs else ""
        fails = " fails { PortError }" if self.fails else ""
        header = f"pub fn {self.types['__fn_name__']}({', '.join(args)}) -> {blood_type(self.ret)}{needs}{fails} {{"
        return header + "\n" + "\n".join(lines) + "\n}"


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
