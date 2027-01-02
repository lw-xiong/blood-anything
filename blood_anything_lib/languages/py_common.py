"""Shared helpers for Python-family AST translators."""
import ast
from blood_anything_lib.recorders.common import (blood_literal)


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

