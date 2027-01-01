"""Small regex-subset compilers shared by Go regex lowering."""
from functools import lru_cache


def _rx_byte_cond(bs, var):
    return _rx_byte_cond_cached(tuple(sorted(bs)), var)


@lru_cache(maxsize=None)
def _rx_byte_cond_cached(bs, var):
    ranges = []
    for b in sorted(bs):
        if ranges and b == ranges[-1][1] + 1:
            ranges[-1] = (ranges[-1][0], b)
        else:
            ranges.append((b, b))
    parts = []
    for lo, hi in ranges:
        if lo == hi:
            parts.append(f"{var} == {lo}i64")
        else:
            parts.append(f"({var} >= {lo}i64 && {var} <= {hi}i64)")
    return "(" + " || ".join(parts) + ")"


@lru_cache(maxsize=None)
def _rx_parse_class(body):
    out = set()
    i = 0
    while i < len(body):
        if body[i] == "\\" and i + 1 < len(body):
            c = body[i + 1]
            i += 2
            if c == "d":
                out.update(range(48, 58))
            elif c == "s":
                out.update((9, 10, 12, 13, 32))
            elif c == "w":
                out.update(range(48, 58)); out.update(range(65, 91)); out.update((95,)); out.update(range(97, 123))
            elif c == "n":
                out.add(10)
            elif c == "r":
                out.add(13)
            elif c == "t":
                out.add(9)
            else:
                out.add(ord(c))
        elif i + 2 < len(body) and body[i + 1] == "-":
            for b in range(ord(body[i]), ord(body[i + 2]) + 1):
                out.add(b)
            i += 3
        else:
            out.add(ord(body[i])); i += 1
    return out


@lru_cache(maxsize=None)
def _rx_tokens(pattern):
    if not pattern.startswith("^") or not pattern.endswith("$"):
        return None
    body = pattern[1:-1]
    tokens = []
    i = 0
    while i < len(body):
        ch = body[i]
        if ch in "()|.*+?":
            return None
        if ch == "[":
            j = body.find("]", i + 1)
            if j < 0 or body[i + 1:i + 2] == "^":
                return None
            bs = _rx_parse_class(body[i + 1:j])
            i = j + 1
        elif ch == "\\" and i + 1 < len(body):
            c = body[i + 1]
            i += 2
            if c == "d":
                bs = set(range(48, 58))
            elif c == "s":
                bs = set((9, 10, 12, 13, 32))
            elif c == "w":
                bs = set(range(48, 58)) | set(range(65, 91)) | {95} | set(range(97, 123))
            elif c == "n":
                bs = {10}
            elif c == "r":
                bs = {13}
            elif c == "t":
                bs = {9}
            else:
                bs = {ord(c)}
        else:
            if ch == ".":
                return None
            bs = {ord(ch)}
            i += 1
        lo = hi = 1
        if i < len(body):
            q = body[i]
            if q == "+":
                lo, hi = 1, None; i += 1
            elif q == "*":
                lo, hi = 0, None; i += 1
            elif q == "?":
                lo, hi = 0, 1; i += 1
            elif q == "{":
                j = body.find("}", i)
                if j < 0:
                    return None
                spec = body[i + 1:j]
                if "," in spec:
                    a, b = spec.split(",", 1)
                    if not a.isdigit() or (b and not b.isdigit()):
                        return None
                    lo = int(a); hi = int(b) if b else None
                else:
                    if not spec.isdigit():
                        return None
                    lo = hi = int(spec)
                i = j + 1
        tokens.append((frozenset(bs), lo, hi))
    return tokens


def _rx_simple_class_match(pattern, ac, pfx):
    toks = _rx_tokens(pattern)
    if not toks:
        return None
    lines = [f"({{ let {pfx}_s: str = ({ac}).clone()"]
    s_, b_, i_, ok_ = pfx + "_s", pfx + "_b", pfx + "_i", pfx + "_ok"
    sets = [t[0] for t in toks]
    if all(st == sets[0] for st in sets):
        lo = sum(t[1] for t in toks)
        hi = None if any(t[2] is None for t in toks) else sum(t[2] for t in toks)
        cond = (f"{s_}.len() >= {lo}u64" if hi is None else f"{s_}.len() >= {lo}u64 && {s_}.len() <= {hi}u64")
        lines.append(f"    let {ok_}: bool = {cond}")
        lines.append(f"    let {i_}: i64 = 0i64")
        lines.append(f"    while {ok_} && {i_} < {s_}.len().to_i64() {{")
        lines.append(f"        let {b_}: i64 = {s_}.byte({i_}.to_u64()).to_i64()")
        lines.append(f"        if !{_rx_byte_cond(sets[0], b_)} {{ {ok_} = false }}")
        lines.append(f"        {i_} = {i_} + 1i64")
        lines.append("    }")
        lines.append(f"    {ok_}\n}})")
        return "\n".join(lines)
    if len(toks) >= 2 and toks[0][1] == 1 and toks[0][2] == 1 and all(t[0] == toks[1][0] for t in toks[1:]):
        rest = toks[1:]
        lo = 1 + sum(t[1] for t in rest)
        hi = None if any(t[2] is None for t in rest) else 1 + sum(t[2] for t in rest)
        cond = (f"{s_}.len() >= {lo}u64" if hi is None else f"{s_}.len() >= {lo}u64 && {s_}.len() <= {hi}u64")
        lines.append(f"    let {ok_}: bool = {cond}")
        lines.append(f"    if {ok_} {{ let {pfx}_b0: i64 = {s_}.byte(0u64).to_i64(); if !{_rx_byte_cond(sets[0], pfx + '_b0')} {{ {ok_} = false }} }}")
        lines.append(f"    let {i_}: i64 = 1i64")
        lines.append(f"    while {ok_} && {i_} < {s_}.len().to_i64() {{")
        lines.append(f"        let {b_}: i64 = {s_}.byte({i_}.to_u64()).to_i64()")
        lines.append(f"        if !{_rx_byte_cond(sets[1], b_)} {{ {ok_} = false }}")
        lines.append(f"        {i_} = {i_} + 1i64")
        lines.append("    }")
        lines.append(f"    {ok_}\n}})")
        return "\n".join(lines)
    if len(toks) >= 2 and toks[0][1] == 0 and toks[0][2] == 1 and toks[0][0].isdisjoint(toks[1][0]) and all(t[0] == toks[1][0] for t in toks[1:]):
        rest = toks[1:]
        rlo = sum(t[1] for t in rest)
        rhi = None if any(t[2] is None for t in rest) else sum(t[2] for t in rest)
        lines.append(f"    let {ok_}: bool = {s_}.len() >= {rlo}u64")
        lines.append(f"    let {i_}: i64 = 0i64")
        lines.append(f"    let {pfx}_b0: i64 = -1i64")
        lines.append(f"    if {ok_} && {s_}.len() > 0u64 {{ {pfx}_b0 = {s_}.byte(0u64).to_i64(); if {_rx_byte_cond(toks[0][0], pfx + '_b0')} {{ {i_} = 1i64 }} }}")
        lines.append(f"    if {s_}.len().to_i64() - {i_} < {rlo}i64 {{ {ok_} = false }}")
        if rhi is not None:
            lines.append(f"    if {s_}.len().to_i64() - {i_} > {rhi}i64 {{ {ok_} = false }}")
        lines.append(f"    while {ok_} && {i_} < {s_}.len().to_i64() {{")
        lines.append(f"        let {b_}: i64 = {s_}.byte({i_}.to_u64()).to_i64()")
        lines.append(f"        if !{_rx_byte_cond(toks[1][0], b_)} {{ {ok_} = false }}")
        lines.append(f"        {i_} = {i_} + 1i64")
        lines.append("    }")
        lines.append(f"    {ok_}\n}})")
        return "\n".join(lines)
    if all(t[1] == t[2] and t[1] is not None for t in toks):
        total = sum(t[1] for t in toks)
        lines.append(f"    let {ok_}: bool = {s_}.len() == {total}u64")
        offset = 0
        for t in toks:
            for k in range(t[1]):
                idx = offset + k
                lines.append(f"    if {ok_} {{ let {b_}: i64 = {s_}.byte({idx}u64).to_i64(); if !{_rx_byte_cond(t[0], b_)} {{ {ok_} = false }} }}")
            offset += t[1]
        lines.append(f"    {ok_}\n}})")
        return "\n".join(lines)
    return None


def _hermes_block_match_blood(key, ac, pfx):
    s_, ok_, i_ = pfx + "_s", pfx + "_ok", pfx + "_i"
    K = len(key)
    return "\n".join([
        f"({{ let {s_}: str = ({ac}).clone()",
        f"    let {ok_}: bool = false",
        f"    let {i_}: i64 = 0i64",
        f"    while {i_} + {K + 1}i64 <= {s_}.len().to_i64() {{",
        f"        if ({i_} == 0i64 || {s_}.byte(({i_} - 1i64).to_u64()).to_i64() == 10i64) && {s_}[{i_}.to_u64()..({i_} + {K}i64).to_u64()].clone() == \"{key}\" && {s_}.byte(({i_} + {K}i64).to_u64()).to_i64() == 58i64 {{",
        f"            let {pfx}_j: i64 = {i_} + {K + 1}i64",
        f"            while {pfx}_j < {s_}.len().to_i64() && ({s_}.byte({pfx}_j.to_u64()).to_i64() == 32i64 || {s_}.byte({pfx}_j.to_u64()).to_i64() == 9i64) {{ {pfx}_j = {pfx}_j + 1i64 }}",
        f"            if {pfx}_j < {s_}.len().to_i64() && {s_}.byte({pfx}_j.to_u64()).to_i64() == 13i64 {{ {pfx}_j = {pfx}_j + 1i64 }}",
        f"            if {pfx}_j < {s_}.len().to_i64() && {s_}.byte({pfx}_j.to_u64()).to_i64() == 10i64 {{ {ok_} = true; break }}",
        f"        }}",
        f"        {i_} = {i_} + 1i64",
        f"    }}",
        f"    {ok_}\n}})",
    ])


def _hermes_scalar_match_blood(key, ac, pfx):
    s_, ok_, i_ = pfx + "_s", pfx + "_ok", pfx + "_i"
    K = len(key)
    return "\n".join([
        f"({{ let {s_}: str = ({ac}).clone()",
        f"    let {ok_}: bool = false",
        f"    let {i_}: i64 = 0i64",
        f"    while {i_} + {K + 1}i64 <= {s_}.len().to_i64() {{",
        f"        if ({i_} == 0i64 || {s_}.byte(({i_} - 1i64).to_u64()).to_i64() == 10i64) && {s_}[{i_}.to_u64()..({i_} + {K}i64).to_u64()].clone() == \"{key}\" && {s_}.byte(({i_} + {K}i64).to_u64()).to_i64() == 58i64 {{ {ok_} = true; break }}",
        f"        {i_} = {i_} + 1i64",
        f"    }}",
        f"    {ok_}\n}})",
    ])


def _hermes_block_replace_blood(key, sc, rc, pfx):
    s_, r_, out_, i_, j_, K = pfx + "_s", pfx + "_r", pfx + "_o", pfx + "_i", pfx + "_j", len(key)
    return "\n".join([
        f"({{ let {s_}: str = ({sc}).clone()",
        f"    let {r_}: str = ({rc}).clone()",
        f"    let {out_} = std.bytes.Bytes.new()",
        f"    let {i_}: i64 = 0i64",
        f"    while {i_} < {s_}.len().to_i64() {{",
        f"        let {pfx}_m: bool = false",
        f"        if {i_} + {K + 2}i64 <= {s_}.len().to_i64() && ({i_} == 0i64 || {s_}.byte(({i_} - 1i64).to_u64()).to_i64() == 10i64) && {s_}[{i_}.to_u64()..({i_} + {K}i64).to_u64()].clone() == \"{key}\" && {s_}.byte(({i_} + {K}i64).to_u64()).to_i64() == 58i64 {{",
        f"            let {j_}: i64 = {i_} + {K + 1}i64",
        f"            while {j_} < {s_}.len().to_i64() && ({s_}.byte({j_}.to_u64()).to_i64() == 32i64 || {s_}.byte({j_}.to_u64()).to_i64() == 9i64) {{ {j_} = {j_} + 1i64 }}",
        f"            let {pfx}_cr: bool = false",
        f"            if {j_} < {s_}.len().to_i64() && {s_}.byte({j_}.to_u64()).to_i64() == 13i64 {{ {j_} = {j_} + 1i64; {pfx}_cr = true }}",
        f"            if {j_} < {s_}.len().to_i64() && {s_}.byte({j_}.to_u64()).to_i64() == 10i64 {{",
        f"                {j_} = {j_} + 1i64",
        f"                while {j_} < {s_}.len().to_i64() {{",
        f"                    let {pfx}_b: i64 = {s_}.byte({j_}.to_u64()).to_i64()",
        f"                    if {pfx}_b == 32i64 || {pfx}_b == 9i64 {{ while {j_} < {s_}.len().to_i64() && {s_}.byte({j_}.to_u64()).to_i64() != 10i64 {{ {j_} = {j_} + 1i64 }}; if {j_} < {s_}.len().to_i64() {{ {j_} = {j_} + 1i64 }}; continue }}",
        f"                    if {pfx}_b == 10i64 {{ {j_} = {j_} + 1i64; continue }}",
        f"                    if {pfx}_b == 13i64 && {j_} + 1i64 < {s_}.len().to_i64() && {s_}.byte(({j_} + 1i64).to_u64()).to_i64() == 10i64 {{ {j_} = {j_} + 2i64; continue }}",
        f"                    break",
        f"                }}",
        f"                {out_}.push_str({r_}.clone()); {i_} = {j_}; {pfx}_m = true",
        f"            }}",
        f"        }}",
        f"        if !{pfx}_m {{ {out_}.push_byte({s_}.byte({i_}.to_u64())); {i_} = {i_} + 1i64 }}",
        f"    }}",
        f"    ({out_}.to_str() ?? \"\")",
        f"}})",
    ])


def _hermes_scalar_replace_blood(key, sc, rc, pfx):
    s_, r_, out_, i_, j_, K = pfx + "_s", pfx + "_r", pfx + "_o", pfx + "_i", pfx + "_j", len(key)
    return "\n".join([
        f"({{ let {s_}: str = ({sc}).clone()",
        f"    let {r_}: str = ({rc}).clone()",
        f"    let {out_} = std.bytes.Bytes.new()",
        f"    let {i_}: i64 = 0i64",
        f"    while {i_} < {s_}.len().to_i64() {{",
        f"        if {i_} + {K + 1}i64 <= {s_}.len().to_i64() && ({i_} == 0i64 || {s_}.byte(({i_} - 1i64).to_u64()).to_i64() == 10i64) && {s_}[{i_}.to_u64()..({i_} + {K}i64).to_u64()].clone() == \"{key}\" && {s_}.byte(({i_} + {K}i64).to_u64()).to_i64() == 58i64 {{",
        f"            let {j_}: i64 = {i_}",
        f"            while {j_} < {s_}.len().to_i64() && {s_}.byte({j_}.to_u64()).to_i64() != 10i64 {{ {j_} = {j_} + 1i64 }}",
        f"            if {j_} < {s_}.len().to_i64() {{ {j_} = {j_} + 1i64 }}",
        f"            {out_}.push_str({r_}.clone()); {i_} = {j_}",
        f"        }} else {{ {out_}.push_byte({s_}.byte({i_}.to_u64())); {i_} = {i_} + 1i64 }}",
        f"    }}",
        f"    ({out_}.to_str() ?? \"\")",
        f"}})",
    ])

