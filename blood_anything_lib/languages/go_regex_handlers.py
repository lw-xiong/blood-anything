"""Table-driven regex lowering handlers for the Go translator."""
from blood_anything_lib.languages.go_regex import (
    _rx_byte_cond,
    _rx_parse_class,
    _rx_tokens,
    _rx_simple_class_match,
    _hermes_block_match_blood,
    _hermes_scalar_match_blood,
    _hermes_block_replace_blood,
    _hermes_scalar_replace_blood,
)

def _builder_code(self, sc, rc, pfx, mode):
    pfx = self.fresh("go_rr")
    s_, r_, out_, i_, b_ = pfx+"_s", pfx+"_r", pfx+"_o", pfx+"_i", pfx+"_b"
    lines = [
        f"({{ let {s_}: str = ({sc}).clone()",
        f"    let {r_}: str = ({rc}).clone()",
        f"    let {out_} = std.bytes.Bytes.new()",
    ]
    if mode == "ws":
        lines += [
            f"    let {pfx}_inws: bool = false",
            f"    let {i_}: i64 = 0i64",
            f"    while {i_} < {s_}.len().to_i64() {{",
            f"        let {b_}: i64 = {s_}.byte({i_}.to_u64()).to_i64()",
            f"        if {b_} == 32i64 || {b_} == 9i64 || {b_} == 10i64 || {b_} == 13i64 || {b_} == 11i64 || {b_} == 12i64 {{",
            f"            if !{pfx}_inws {{ {out_}.push_str({r_}.clone()); {pfx}_inws = true }}",
            f"        }} else {{ {out_}.push_byte({s_}.byte({i_}.to_u64())); {pfx}_inws = false }}",
            f"        {i_} = {i_} + 1i64",
            f"    }}",
        ]
    elif mode == "tags":
        lines += [
            f"    let {i_}: i64 = 0i64",
            f"    while {i_} < {s_}.len().to_i64() {{",
            f"        let {b_}: i64 = {s_}.byte({i_}.to_u64()).to_i64()",
            f"        if {b_} == 60i64 {{",
            f"            let {pfx}_j: i64 = {i_} + 1i64",
            f"            let {pfx}_found: bool = false",
            f"            while {pfx}_j < {s_}.len().to_i64() {{",
            f"                if {s_}.byte({pfx}_j.to_u64()).to_i64() == 62i64 {{ {pfx}_found = true; {pfx}_j = {pfx}_j + 1i64; break }}",
            f"                {pfx}_j = {pfx}_j + 1i64",
            f"            }}",
            f"            if {pfx}_found {{ {out_}.push_str({r_}.clone()); {i_} = {pfx}_j }}",
            f"            else {{ {out_}.push_byte({s_}.byte({i_}.to_u64())); {i_} = {i_} + 1i64 }}",
            f"        }} else {{ {out_}.push_byte({s_}.byte({i_}.to_u64())); {i_} = {i_} + 1i64 }}",
            f"    }}",
        ]
    elif mode == "bracket_suffix":
        lines += [
            f"    let {pfx}_open: i64 = -1i64",
            f"    let {i_}: i64 = 0i64",
            f"    while {i_} < {s_}.len().to_i64() {{",
            f"        if {s_}.byte({i_}.to_u64()).to_i64() == 91i64 {{ {pfx}_open = {i_} }}",
            f"        {i_} = {i_} + 1i64",
            f"    }}",
            f"    if {pfx}_open >= 0i64 && {s_}.len() > 0u64 && {s_}.byte({s_}.len() - 1u64).to_i64() == 93i64 {{",
            f"        let {pfx}_k: i64 = 0i64",
            f"        while {pfx}_k < {pfx}_open {{ {out_}.push_byte({s_}.byte({pfx}_k.to_u64())); {pfx}_k = {pfx}_k + 1i64 }}",
            f"        {out_}.push_str({r_}.clone())",
            f"    }} else {{ {out_}.push_str({s_}.clone()) }}",
        ]
    elif mode == "date_suffix":
        lines += [
            f"    let {pfx}_ok: bool = {s_}.len() >= 9u64 && {s_}.byte({s_}.len() - 9u64).to_i64() == 45i64",
            f"    if {pfx}_ok {{",
            f"        let {pfx}_k: i64 = {s_}.len().to_i64() - 8i64",
            f"        while {pfx}_k < {s_}.len().to_i64() {{",
            f"            let {b_}: i64 = {s_}.byte({pfx}_k.to_u64()).to_i64()",
            f"            if {b_} < 48i64 || {b_} > 57i64 {{ {pfx}_ok = false }}",
            f"            {pfx}_k = {pfx}_k + 1i64",
            f"        }}",
            f"    }}",
            f"    if {pfx}_ok {{",
            f"        let {pfx}_k: i64 = 0i64",
            f"        while {pfx}_k < {s_}.len().to_i64() - 9i64 {{ {out_}.push_byte({s_}.byte({pfx}_k.to_u64())); {pfx}_k = {pfx}_k + 1i64 }}",
            f"        {out_}.push_str({r_}.clone())",
            f"    }} else {{ {out_}.push_str({s_}.clone()) }}",
        ]
    else:
        lines += [
            f"    let {pfx}_mlen: i64 = {len(pattern)}i64",
            f"    let {i_}: i64 = 0i64",
            f"    while {i_} < {s_}.len().to_i64() {{",
            f"        if {i_} + {pfx}_mlen <= {s_}.len().to_i64() && {s_}[{i_}.to_u64()..({i_} + {pfx}_mlen).to_u64()].clone() == {blood_literal(pattern)} {{",
            f"            {out_}.push_str({r_}.clone()); {i_} = {i_} + {pfx}_mlen",
            f"        }} else {{ {out_}.push_byte({s_}.byte({i_}.to_u64())); {i_} = {i_} + 1i64 }}",
            f"    }}",
        ]
    lines.append(f"    ({out_}.to_str() ?? \"\")\n}})")
    return "\n".join(lines), "str"

def match_0(self, ac, pfx):
    s_ = pfx + "_s"
    return (
        f"({{ let {s_}: str = ({ac}).clone().trim()\n"
        f"    let {pfx}_ok: bool = {s_}.len() >= 2u64\n"
        f"    if {pfx}_ok {{ let b0: i64 = {s_}.byte(0u64).to_i64(); let b1: i64 = {s_}.byte(({s_}.len() - 1u64)).to_i64(); if !(b0 == 123i64 || b0 == 91i64) {{ {pfx}_ok = false }}; if !(b1 == 125i64 || b1 == 93i64) {{ {pfx}_ok = false }} }}\n"
        f"    {pfx}_ok\n}})",
        "bool",
    )

def match_1(self, ac, pfx):
    s_ = pfx + "_s"
    return (
        f"({{ let {s_}: str = ({ac}).clone()\n"
        f"    let {pfx}_ok: bool = std.text.contains({s_}, \"\\n\\n\") || std.text.contains({s_}, \"\\r\\n\\r\\n\") || std.text.contains({s_}, \"\\n\\r\\n\") || std.text.contains({s_}, \"\\r\\n\\n\")\n"
        f"    {pfx}_ok\n}})",
        "bool",
    )

def match_2(self, ac, pfx):
    s_ = pfx + "_s"
    return (f"({{ std.text.starts_with(({ac}).clone(), \"@@\") }})", "bool")

def match_3(self, ac, pfx):
    s_ = pfx + "_s"
    return (f"({{ let {s_}: str = ({ac}).clone(); std.text.starts_with({s_}, \"go: downloading \") || std.text.starts_with({s_}, \"go: finding module \") }})", "bool")

def match_4(self, ac, pfx):
    s_ = pfx + "_s"
    return (
        f"({{ let {s_}: str = ({ac}).clone(); let {pfx}_ok: bool = false; let {pfx}_i: i64 = 0i64; while {pfx}_i + 6i64 <= {s_}.len().to_i64() {{ if {s_}[{pfx}_i.to_u64()..({pfx}_i + 6i64).to_u64()].clone() == \"\\\"code\\\"\" {{ let {pfx}_j: i64 = {pfx}_i + 6i64; while {pfx}_j < {s_}.len().to_i64() && ({s_}.byte({pfx}_j.to_u64()).to_i64() == 32i64 || {s_}.byte({pfx}_j.to_u64()).to_i64() == 9i64) {{ {pfx}_j = {pfx}_j + 1i64 }}; if {pfx}_j < {s_}.len().to_i64() && {s_}.byte({pfx}_j.to_u64()).to_i64() == 58i64 {{ {pfx}_j = {pfx}_j + 1i64; while {pfx}_j < {s_}.len().to_i64() && ({s_}.byte({pfx}_j.to_u64()).to_i64() == 32i64 || {s_}.byte({pfx}_j.to_u64()).to_i64() == 9i64) {{ {pfx}_j = {pfx}_j + 1i64 }}; if {pfx}_j + 5i64 <= {s_}.len().to_i64() && {s_}[{pfx}_j.to_u64()..({pfx}_j + 5i64).to_u64()].clone() == \"\\\"112\\\"\" {{ {pfx}_ok = true }} }} }}; {pfx}_i = {pfx}_i + 1i64 }}; {pfx}_ok }})",
        "bool",
    )

def match_5(self, ac, pfx):
    s_ = pfx + "_s"
    return (
        f"({{ let {s_}: str = ({ac}).clone(); let {pfx}_ok: bool = false; let {pfx}_i: i64 = 0i64; while {pfx}_i < {s_}.len().to_i64() {{ let b: i64 = {s_}.byte({pfx}_i.to_u64()).to_i64(); if b == 13i64 || b == 10i64 || b == 34i64 {{ {pfx}_ok = true }}; {pfx}_i = {pfx}_i + 1i64 }}; {pfx}_ok }})",
        "bool",
    )

def match_6(self, ac, pfx):
    s_ = pfx + "_s"
    return (
        f"({{ let {s_}: str = ({ac}).clone(); let {pfx}_ok: bool = false; let {pfx}_run: i64 = 0i64; let {pfx}_i: i64 = 0i64; while {pfx}_i < {s_}.len().to_i64() {{ let b: i64 = {s_}.byte({pfx}_i.to_u64()).to_i64(); if (b >= 48i64 && b <= 57i64) || (b >= 65i64 && b <= 90i64) || (b >= 97i64 && b <= 122i64) || b == 95i64 || b == 45i64 {{ {pfx}_run = {pfx}_run + 1i64; if {pfx}_run >= 32i64 {{ {pfx}_ok = true }} }} else {{ {pfx}_run = 0i64 }}; {pfx}_i = {pfx}_i + 1i64 }}; {pfx}_ok }})",
        "bool",
    )

def match_7(self, ac, pfx):
    s_ = pfx + "_s"
    return (
        f"({{ let {s_}: str = ({ac}).clone().lower(); std.text.contains({s_}, \"unmet dependency\") || std.text.contains({s_}, \"invalid\") || std.text.contains({s_}, \"extraneous\") || std.text.contains({s_}, \"missing\") || std.text.contains({s_}, \"deduped\") }})",
        "bool",
    )

def match_8(self, ac, pfx):
    s_ = pfx + "_s"
    return (
        f"({{ let {s_}: str = ({ac}).clone(); let {pfx}_ok: bool = false; let {pfx}_i: i64 = 0i64; while {pfx}_i < {s_}.len().to_i64() && ({s_}.byte({pfx}_i.to_u64()).to_i64() == 32i64 || {s_}.byte({pfx}_i.to_u64()).to_i64() == 9i64) {{ {pfx}_i = {pfx}_i + 1i64 }}; let {pfx}_st: i64 = {pfx}_i; while {pfx}_i < {s_}.len().to_i64() && {s_}.byte({pfx}_i.to_u64()).to_i64() >= 48i64 && {s_}.byte({pfx}_i.to_u64()).to_i64() <= 57i64 {{ {pfx}_i = {pfx}_i + 1i64 }}; if {pfx}_i > {pfx}_st && {pfx}_i < {s_}.len().to_i64() && {s_}.byte({pfx}_i.to_u64()).to_i64() == 124i64 {{ {pfx}_ok = true }}; {pfx}_ok }})",
        "bool",
    )

def match_9(self, ac, pfx):
    s_ = pfx + "_s"
    return (
        f"({{ let {s_}: str = ({ac}).clone(); let {pfx}_ok: bool = false; let {pfx}_i: i64 = 0i64; while {pfx}_i + 10i64 <= {s_}.len().to_i64() {{ if ({pfx}_i == 0i64 || {s_}.byte(({pfx}_i - 1i64).to_u64()).to_i64() == 10i64) && {s_}[{pfx}_i.to_u64()..({pfx}_i + 5i64).to_u64()].clone() == \"HTTP/\" {{ let b5: i64 = {s_}.byte(({pfx}_i + 5i64).to_u64()).to_i64(); if b5 >= 48i64 && b5 <= 57i64 {{ let mut_j: i64 = {pfx}_i + 6i64; if mut_j < {s_}.len().to_i64() && {s_}.byte(mut_j.to_u64()).to_i64() == 46i64 {{ if mut_j + 1i64 < {s_}.len().to_i64() {{ let bd: i64 = {s_}.byte((mut_j + 1i64).to_u64()).to_i64(); if bd >= 48i64 && bd <= 57i64 {{ mut_j = mut_j + 2i64 }} else {{ mut_j = mut_j + 2i64 }} }} }}; if mut_j < {s_}.len().to_i64() && {s_}.byte(mut_j.to_u64()).to_i64() == 32i64 {{ let mut_k: i64 = mut_j + 1i64; let mut_n: i64 = 0i64; while mut_k < {s_}.len().to_i64() && mut_n < 3i64 {{ let bd2: i64 = {s_}.byte(mut_k.to_u64()).to_i64(); if bd2 >= 48i64 && bd2 <= 57i64 {{ mut_n = mut_n + 1i64; mut_k = mut_k + 1i64 }} else {{ mut_n = -1i64; break }} }}; if mut_n == 3i64 {{ {pfx}_ok = true }} }} }} }}; {pfx}_i = {pfx}_i + 1i64 }}; {pfx}_ok }})",
        "bool",
    )

def match_10(self, ac, pfx):
    s_ = pfx + "_s"
    return (
        f"({{ let {s_}: str = ({ac}).clone(); let {pfx}_ok: bool = true; let {pfx}_i: i64 = 0i64; if {s_}.len() > 0u64 && {s_}.byte(0u64).to_i64() == 118i64 {{ {pfx}_i = 1i64 }}; let {pfx}_st: i64 = {pfx}_i; while {pfx}_i < {s_}.len().to_i64() && {s_}.byte({pfx}_i.to_u64()).to_i64() >= 48i64 && {s_}.byte({pfx}_i.to_u64()).to_i64() <= 57i64 {{ {pfx}_i = {pfx}_i + 1i64 }}; if {pfx}_i == {pfx}_st {{ {pfx}_ok = false }}; while {pfx}_ok && {pfx}_i < {s_}.len().to_i64() {{ if {s_}.byte({pfx}_i.to_u64()).to_i64() != 46i64 {{ {pfx}_ok = false; break }}; {pfx}_i = {pfx}_i + 1i64; let st2: i64 = {pfx}_i; while {pfx}_i < {s_}.len().to_i64() && {s_}.byte({pfx}_i.to_u64()).to_i64() >= 48i64 && {s_}.byte({pfx}_i.to_u64()).to_i64() <= 57i64 {{ {pfx}_i = {pfx}_i + 1i64 }}; if {pfx}_i == st2 {{ {pfx}_ok = false }} }}; {pfx}_ok }})",
        "bool",
    )

def match_11(self, ac, pfx):
    s_ = pfx + "_s"
    return (
        f"({{ let {s_}: str = ({ac}).clone(); let {pfx}_ok: bool = {s_}.len() >= 2u64; let {pfx}_i: i64 = 1i64; if {pfx}_ok {{ let b0: i64 = {s_}.byte(0u64).to_i64(); if b0 < 97i64 || b0 > 122i64 {{ {pfx}_ok = false }} }}; let {pfx}_st: i64 = {pfx}_i; while {pfx}_i < {s_}.len().to_i64() && {s_}.byte({pfx}_i.to_u64()).to_i64() >= 48i64 && {s_}.byte({pfx}_i.to_u64()).to_i64() <= 57i64 {{ {pfx}_i = {pfx}_i + 1i64 }}; if {pfx}_i == {pfx}_st {{ {pfx}_ok = false }}; while {pfx}_ok && {pfx}_i < {s_}.len().to_i64() {{ if {s_}.byte({pfx}_i.to_u64()).to_i64() != 46i64 {{ {pfx}_ok = false; break }}; {pfx}_i = {pfx}_i + 1i64; let st2: i64 = {pfx}_i; while {pfx}_i < {s_}.len().to_i64() && {s_}.byte({pfx}_i.to_u64()).to_i64() >= 48i64 && {s_}.byte({pfx}_i.to_u64()).to_i64() <= 57i64 {{ {pfx}_i = {pfx}_i + 1i64 }}; if {pfx}_i == st2 {{ {pfx}_ok = false }} }}; {pfx}_ok }})",
        "bool",
    )

def match_12(self, ac, pfx):
    s_ = pfx + "_s"
    return (
        f"({{ let {s_}: str = ({ac}).clone(); let {pfx}_ok: bool = false; if {s_}.len() > 0u64 {{ let b: i64 = {s_}.byte(({s_}.len() - 1u64)).to_i64(); {pfx}_ok = (b >= 48i64 && b <= 57i64) || (b >= 65i64 && b <= 90i64) || (b >= 97i64 && b <= 122i64) || b == 95i64 }}; {pfx}_ok }})",
        "bool",
    )

def match_13(self, ac, pfx):
    s_ = pfx + "_s"
    return (
        f"({{ let {s_}: str = ({ac}).clone().lower(); let {pfx}_ok: bool = false; let {pfx}_i: i64 = 0i64; while {pfx}_i + 7i64 <= {s_}.len().to_i64() {{ if {s_}[{pfx}_i.to_u64()..({pfx}_i + 7i64).to_u64()].clone() == \"gemini-\" && ({pfx}_i == 0i64 || {s_}.byte(({pfx}_i - 1i64).to_u64()).to_i64() == 47i64) {{ let {pfx}_j: i64 = {pfx}_i + 7i64; if {pfx}_j < {s_}.len().to_i64() {{ let b: i64 = {s_}.byte({pfx}_j.to_u64()).to_i64(); if b == 51i64 || b == 52i64 {{ {pfx}_j = {pfx}_j + 1i64 }} else {{ if {pfx}_j + 6i64 <= {s_}.len().to_i64() && {s_}[{pfx}_j.to_u64()..({pfx}_j + 6i64).to_u64()].clone() == \"helium\" {{ {pfx}_j = {pfx}_j + 6i64 }} }}; if b == 51i64 || b == 52i64 || {pfx}_j > {pfx}_i + 7i64 {{ if {pfx}_j == {s_}.len().to_i64() {{ {pfx}_ok = true }} else {{ let be: i64 = {s_}.byte({pfx}_j.to_u64()).to_i64(); if be == 45i64 || be == 46i64 || be == 40i64 {{ {pfx}_ok = true }} }} }} }} }}; {pfx}_i = {pfx}_i + 1i64 }}; {pfx}_ok }})",
        "bool",
    )

def match_14(self, ac, pfx):
    s_ = pfx + "_s"
    return (
        f"({{ let {s_}: str = ({ac}).clone(); let {pfx}_ok: bool = false; let {pfx}_i: i64 = 1i64; while {pfx}_i + 1i64 < {s_}.len().to_i64() {{ let b: i64 = {s_}.byte({pfx}_i.to_u64()).to_i64(); if (b == 112i64 || b == 80i64) && {s_}.byte(({pfx}_i + 1i64).to_u64()).to_i64() == 123i64 {{ let {pfx}_n: i64 = 0i64; let {pfx}_k: i64 = {pfx}_i - 1i64; while {pfx}_k >= 0i64 && {s_}.byte({pfx}_k.to_u64()).to_i64() == 92i64 {{ {pfx}_n = {pfx}_n + 1i64; {pfx}_k = {pfx}_k - 1i64 }}; if {pfx}_n % 2i64 == 1i64 {{ {pfx}_ok = true; break }} }}; {pfx}_i = {pfx}_i + 1i64 }}; {pfx}_ok }})",
        "bool",
    )

def match_15(self, ac, pfx):
    s_ = pfx + "_s"
    return (
        f"({{ let {s_}: str = ({ac}).clone(); let {pfx}_ok: bool = false; if std.text.ends_with({s_}, \"<tool\") || std.text.ends_with({s_}, \"<tool_call\") {{ {pfx}_ok = true }} else {{ let {pfx}_i: i64 = 0i64; while {pfx}_i + 10i64 <= {s_}.len().to_i64() {{ if {s_}[{pfx}_i.to_u64()..({pfx}_i + 10i64).to_u64()].clone() == \"<tool_call\" {{ let {pfx}_seen: bool = false; let {pfx}_k: i64 = {pfx}_i + 10i64; while {pfx}_k < {s_}.len().to_i64() {{ if {s_}.byte({pfx}_k.to_u64()).to_i64() == 62i64 {{ {pfx}_seen = true }}; {pfx}_k = {pfx}_k + 1i64 }}; if !{pfx}_seen {{ {pfx}_ok = true }} }}; {pfx}_i = {pfx}_i + 1i64 }} }}; {pfx}_ok }})",
        "bool",
    )

def match_16(self, ac, pfx):
    s_ = pfx + "_s"
    labels = ["Compiling", "Downloading", "Fetching", "Collecting", "Using cached", "Requirement already satisfied"]
    conds = []
    for lab in labels:
        # boundary: next byte absent or not word char
        conds.append(f'(std.text.starts_with({s_}, "{lab}") && ({s_}.len() == {len(lab)}u64 || !(({s_}.byte({len(lab)}u64).to_i64() >= 48i64 && {s_}.byte({len(lab)}u64).to_i64() <= 57i64) || ({s_}.byte({len(lab)}u64).to_i64() >= 65i64 && {s_}.byte({len(lab)}u64).to_i64() <= 90i64) || ({s_}.byte({len(lab)}u64).to_i64() >= 97i64 && {s_}.byte({len(lab)}u64).to_i64() <= 122i64) || {s_}.byte({len(lab)}u64).to_i64() == 95i64)))')
    return (f"({{ let {s_}: str = ({ac}).clone(); std.text.contains({s_}, \"npm warn\") || " + " || ".join(conds) + " })", "bool")

def match_17(self, ac, pfx):
    s_ = pfx + "_s"
    prefixes = ["On branch ", "Your branch ", "Changes ", "Untracked files:", "nothing to commit"]
    cond = " || ".join(f'std.text.starts_with({s_}, "{x}")' for x in prefixes)
    status = "MADRCU?!"
    set_cond = " || ".join(f"b == {ord(c)}i64" for c in status)
    return (
        f"({{ let {s_}: str = ({ac}).clone(); let {pfx}_ok: bool = {cond}; if !{pfx}_ok {{ let {pfx}_i: i64 = 0i64; while {pfx}_i < {s_}.len().to_i64() && ({s_}.byte({pfx}_i.to_u64()).to_i64() == 32i64 || {s_}.byte({pfx}_i.to_u64()).to_i64() == 9i64) {{ {pfx}_i = {pfx}_i + 1i64 }}; let {pfx}_n: i64 = 0i64; while {pfx}_i < {s_}.len().to_i64() && {pfx}_n < 2i64 {{ let b: i64 = {s_}.byte({pfx}_i.to_u64()).to_i64(); if {set_cond} {{ {pfx}_n = {pfx}_n + 1i64; {pfx}_i = {pfx}_i + 1i64 }} else {{ break }} }}; if {pfx}_n >= 1i64 && {pfx}_n <= 2i64 && {pfx}_i < {s_}.len().to_i64() && ({s_}.byte({pfx}_i.to_u64()).to_i64() == 32i64 || {s_}.byte({pfx}_i.to_u64()).to_i64() == 9i64) {{ {pfx}_i = {pfx}_i + 1i64; if {pfx}_i < {s_}.len().to_i64() && {s_}.byte({pfx}_i.to_u64()).to_i64() != 32i64 && {s_}.byte({pfx}_i.to_u64()).to_i64() != 9i64 {{ {pfx}_ok = true }} }} }}; {pfx}_ok }})",
        "bool",
    )

def match_18(self, ac, pfx):
    return _hermes_block_match_blood("delegation", ac, pfx), "bool"

def match_19(self, ac, pfx):
    return _hermes_block_match_blood("model", ac, pfx), "bool"

def match_20(self, ac, pfx):
    return _hermes_scalar_match_blood("model", ac, pfx), "bool"

def match_21(self, ac, pfx):
    s_ = pfx + "_s"
    return (
        f"({{ let {s_}: str = ({ac}).clone(); let {pfx}_ok: bool = false; if {s_}.len() >= 5u64 && {s_}.byte(0u64).to_i64() == 91i64 {{ let {pfx}_i: i64 = 1i64; let {pfx}_d: i64 = 0i64; while {pfx}_i < {s_}.len().to_i64() && {s_}.byte({pfx}_i.to_u64()).to_i64() >= 48i64 && {s_}.byte({pfx}_i.to_u64()).to_i64() <= 57i64 {{ {pfx}_d = {pfx}_d + 1i64; {pfx}_i = {pfx}_i + 1i64 }}; if {pfx}_d > 0i64 && {pfx}_i < {s_}.len().to_i64() && {s_}.byte({pfx}_i.to_u64()).to_i64() == 47i64 {{ {pfx}_i = {pfx}_i + 1i64; let {pfx}_d2: i64 = 0i64; while {pfx}_i < {s_}.len().to_i64() && {s_}.byte({pfx}_i.to_u64()).to_i64() >= 48i64 && {s_}.byte({pfx}_i.to_u64()).to_i64() <= 57i64 {{ {pfx}_d2 = {pfx}_d2 + 1i64; {pfx}_i = {pfx}_i + 1i64 }}; if {pfx}_d2 > 0i64 && {pfx}_i < {s_}.len().to_i64() && {s_}.byte({pfx}_i.to_u64()).to_i64() == 93i64 {{ {pfx}_i = {pfx}_i + 1i64; if {pfx}_i < {s_}.len().to_i64() && ({s_}.byte({pfx}_i.to_u64()).to_i64() == 32i64 || {s_}.byte({pfx}_i.to_u64()).to_i64() == 9i64) {{ {pfx}_i = {pfx}_i + 1i64; if {pfx}_i < {s_}.len().to_i64() && {s_}.byte({pfx}_i.to_u64()).to_i64() != 32i64 && {s_}.byte({pfx}_i.to_u64()).to_i64() != 9i64 {{ {pfx}_ok = true }} }} }} }} }}; {pfx}_ok }})",
        "bool",
    )

def match_22(self, ac, pfx):
    s_ = pfx + "_s"
    return (
        f"({{ let {s_}: str = ({ac}).clone(); let {pfx}_ok: bool = false; let {pfx}_c: i64 = 0i64; while {pfx}_c < {s_}.len().to_i64() {{ if {s_}.byte({pfx}_c.to_u64()).to_i64() == 58i64 && {pfx}_c > 0i64 {{ let {pfx}_j: i64 = {pfx}_c + 1i64; let {pfx}_d: i64 = 0i64; while {pfx}_j < {s_}.len().to_i64() && {s_}.byte({pfx}_j.to_u64()).to_i64() >= 48i64 && {s_}.byte({pfx}_j.to_u64()).to_i64() <= 57i64 {{ {pfx}_d = {pfx}_d + 1i64; {pfx}_j = {pfx}_j + 1i64 }}; if {pfx}_d > 0i64 && {pfx}_j < {s_}.len().to_i64() && {s_}.byte({pfx}_j.to_u64()).to_i64() == 58i64 {{ {pfx}_j = {pfx}_j + 1i64; let {pfx}_d2: i64 = 0i64; while {pfx}_j < {s_}.len().to_i64() && {s_}.byte({pfx}_j.to_u64()).to_i64() >= 48i64 && {s_}.byte({pfx}_j.to_u64()).to_i64() <= 57i64 {{ {pfx}_d2 = {pfx}_d2 + 1i64; {pfx}_j = {pfx}_j + 1i64 }}; if {pfx}_d2 > 0i64 && {pfx}_j < {s_}.len().to_i64() && {s_}.byte({pfx}_j.to_u64()).to_i64() == 58i64 {{ {pfx}_j = {pfx}_j + 1i64; while {pfx}_j < {s_}.len().to_i64() && ({s_}.byte({pfx}_j.to_u64()).to_i64() == 32i64 || {s_}.byte({pfx}_j.to_u64()).to_i64() == 9i64) {{ {pfx}_j = {pfx}_j + 1i64 }}; if {pfx}_j + 8i64 <= {s_}.len().to_i64() && {s_}[{pfx}_j.to_u64()..({pfx}_j + 8i64).to_u64()].clone() == \"warning:\" {{ {pfx}_j = {pfx}_j + 8i64; while {pfx}_j < {s_}.len().to_i64() && ({s_}.byte({pfx}_j.to_u64()).to_i64() == 32i64 || {s_}.byte({pfx}_j.to_u64()).to_i64() == 9i64) {{ {pfx}_j = {pfx}_j + 1i64 }}; if {pfx}_j < {s_}.len().to_i64() {{ {pfx}_ok = true; break }} }} }} }} }}; {pfx}_c = {pfx}_c + 1i64 }}; {pfx}_ok }})",
        "bool",
    )

def match_23(self, ac, pfx):
    s_ = pfx + "_s"
    return (
        f"({{ let {s_}: str = ({ac}).clone(); let {pfx}_ok: bool = false; if {s_}.len() >= 5u64 && {s_}.byte(0u64).to_i64() == 91i64 {{ let {pfx}_i: i64 = 1i64; let {pfx}_d: i64 = 0i64; while {pfx}_i < {s_}.len().to_i64() && {s_}.byte({pfx}_i.to_u64()).to_i64() >= 48i64 && {s_}.byte({pfx}_i.to_u64()).to_i64() <= 57i64 {{ {pfx}_d = {pfx}_d + 1i64; {pfx}_i = {pfx}_i + 1i64 }}; if {pfx}_d > 0i64 && {pfx}_i < {s_}.len().to_i64() && {s_}.byte({pfx}_i.to_u64()).to_i64() == 47i64 {{ {pfx}_i = {pfx}_i + 1i64; let {pfx}_d2: i64 = 0i64; while {pfx}_i < {s_}.len().to_i64() && {s_}.byte({pfx}_i.to_u64()).to_i64() >= 48i64 && {s_}.byte({pfx}_i.to_u64()).to_i64() <= 57i64 {{ {pfx}_d2 = {pfx}_d2 + 1i64; {pfx}_i = {pfx}_i + 1i64 }}; if {pfx}_d2 > 0i64 && {pfx}_i < {s_}.len().to_i64() && {s_}.byte({pfx}_i.to_u64()).to_i64() == 93i64 {{ {pfx}_i = {pfx}_i + 1i64; if {pfx}_i < {s_}.len().to_i64() && ({s_}.byte({pfx}_i.to_u64()).to_i64() == 32i64 || {s_}.byte({pfx}_i.to_u64()).to_i64() == 9i64) {{ {pfx}_i = {pfx}_i + 1i64; if {pfx}_i < {s_}.len().to_i64() && {s_}.byte({pfx}_i.to_u64()).to_i64() != 32i64 && {s_}.byte({pfx}_i.to_u64()).to_i64() != 9i64 && {s_}.byte({pfx}_i.to_u64()).to_i64() != 10i64 {{ {pfx}_ok = true }} }} }} }} }}; {pfx}_ok }})",
        "bool",
    )

def match_24(self, ac, pfx):
    s_ = pfx + "_s"
    return (
        f'({{ let {s_}: str = ({ac}).clone(); let {pfx}_ok: bool = false; let {pfx}_i: i64 = 0i64; while {pfx}_i + 7i64 <= {s_}.len().to_i64() {{ if {s_}[{pfx}_i.to_u64()..({pfx}_i + 3i64).to_u64()].clone() == "gpt" && ({pfx}_i == 0i64 || {s_}.byte(({pfx}_i - 1i64).to_u64()).to_i64() == 47i64 || {s_}.byte(({pfx}_i - 1i64).to_u64()).to_i64() == 46i64) {{ let {pfx}_j: i64 = {pfx}_i + 3i64; let {pfx}_b1: i64 = {s_}.byte({pfx}_j.to_u64()).to_i64(); let {pfx}_b2: i64 = {s_}.byte(({pfx}_j + 1i64).to_u64()).to_i64(); let {pfx}_b3: i64 = {s_}.byte(({pfx}_j + 2i64).to_u64()).to_i64(); let {pfx}_b4: i64 = {s_}.byte(({pfx}_j + 3i64).to_u64()).to_i64(); if ({pfx}_b1 == 47i64 || {pfx}_b1 == 46i64) && {pfx}_b2 == 53i64 && ({pfx}_b3 == 47i64 || {pfx}_b3 == 46i64) && {pfx}_b4 == 54i64 {{ let {pfx}_k: i64 = {pfx}_j + 4i64; if {pfx}_k == {s_}.len().to_i64() || {s_}.byte({pfx}_k.to_u64()).to_i64() == 47i64 || {s_}.byte({pfx}_k.to_u64()).to_i64() == 46i64 {{ {pfx}_ok = true; break }} }} }}; {pfx}_i = {pfx}_i + 1i64 }}; {pfx}_ok }})',
        "bool",
    )

def match_25(self, ac, pfx):
    s_, parts_, i_, part_, j_, b_ = pfx+"_s", pfx+"_p", pfx+"_i", pfx+"_x", pfx+"_j", pfx+"_b"
    return (
        f"({{ let {s_}: str = ({ac}).clone()\n"
        f"    let {parts_} = std.text.split({s_}, \".\")\n"
        f"    let {i_}: i64 = {parts_}.len().to_i64()\n"
        f"    let {pfx}_ok: bool = {i_} == 3i64\n"
        f"    let {pfx}_k: i64 = 0i64\n"
        f"    while {pfx}_ok && {pfx}_k < {i_} {{\n"
        f"        let {part_}: str = {parts_}[{pfx}_k.to_u64()].clone()\n"
        f"        if {part_}.len() == 0u64 {{ {pfx}_ok = false }}\n"
        f"        let {j_}: i64 = 0i64\n"
        f"        while {pfx}_ok && {j_} < {part_}.len().to_i64() {{\n"
        f"            let {b_}: i64 = {part_}.byte({j_}.to_u64()).to_i64()\n"
        f"            if {b_} < 48i64 || {b_} > 57i64 {{ {pfx}_ok = false }}\n"
        f"            {j_} = {j_} + 1i64\n"
        f"        }}\n"
        f"        {pfx}_k = {pfx}_k + 1i64\n"
        f"    }}\n"
        f"    {pfx}_ok\n"
        f"}})",
        "bool",
    )

def match_26(self, ac, pfx):
    s_, i_, b_ = pfx+"_s", pfx+"_i", pfx+"_b"
    return (
        f"({{ let {s_}: str = ({ac}).clone()\n"
        f"    let {pfx}_ok: bool = {s_}.len() > 0u64\n"
        f"    let {pfx}_dash: bool = false\n"
        f"    let {pfx}_idash: i64 = -1i64\n"
        f"    let {i_}: i64 = 0i64\n"
        f"    while {pfx}_ok && {i_} < {s_}.len().to_i64() {{\n"
        f"        let {b_}: i64 = {s_}.byte({i_}.to_u64()).to_i64()\n"
        f"        if ({b_} >= 48i64 && {b_} <= 57i64) {{\n"
        f"        }} else {{ if {b_} == 45i64 && !{pfx}_dash && {i_} > 0i64 && {i_} + 1i64 < {s_}.len().to_i64() {{ {pfx}_dash = true; {pfx}_idash = {i_} }} else {{ {pfx}_ok = false }} }}\n"
        f"        {i_} = {i_} + 1i64\n"
        f"    }}\n"
        f"    {pfx}_ok\n"
        f"}})",
        "bool",
    )

def match_27(self, ac, pfx):
    s_, i_, b_ = pfx+"_s", pfx+"_i", pfx+"_b"
    return (
        f"({{ let {s_}: str = ({ac}).clone()\n"
        f"    let {pfx}_ok: bool = {s_}.len() > 0u64\n"
        f"    let {i_}: i64 = 0i64\n"
        f"    while {pfx}_ok && {i_} < {s_}.len().to_i64() {{\n"
        f"        let {b_}: i64 = {s_}.byte({i_}.to_u64()).to_i64()\n"
        f"        if !({b_} == 32i64 || {b_} == 9i64 || {b_} == 10i64 || {b_} == 13i64 || {b_} == 11i64 || {b_} == 12i64 || {b_} == 124i64 || {b_} == 58i64 || {b_} == 45i64) {{ {pfx}_ok = false }}\n"
        f"        {i_} = {i_} + 1i64\n"
        f"    }}\n"
        f"    {pfx}_ok\n"
        f"}})",
        "bool",
    )

def match_28(self, ac, pfx):
    s_, i_, b_ = pfx+"_s", pfx+"_i", pfx+"_b"
    return (
        f"({{ let {s_}: str = ({ac}).clone()\n"
        f"    let {pfx}_ok: bool = {s_}.len() > 0u64\n"
        f"    let {i_}: i64 = 0i64\n"
        f"    while {pfx}_ok && {i_} < {s_}.len().to_i64() {{\n"
        f"        let {b_}: i64 = {s_}.byte({i_}.to_u64()).to_i64()\n"
        f"        if !(({b_} >= 48i64 && {b_} <= 57i64) || ({b_} >= 65i64 && {b_} <= 90i64) || ({b_} >= 97i64 && {b_} <= 122i64) || {b_} == 95i64 || {b_} == 46i64 || {b_} == 45i64) {{ {pfx}_ok = false }}\n"
        f"        {i_} = {i_} + 1i64\n"
        f"    }}\n"
        f"    {pfx}_ok\n"
        f"}})",
        "bool",
    )

def replace_0(self, sc, rc, pfx):
    return _builder_code(self, sc, rc, pfx, "ws")

def replace_1(self, sc, rc, pfx):
    return _builder_code(self, sc, rc, pfx, "tags")

def replace_2(self, sc, rc, pfx):
    return _builder_code(self, sc, rc, pfx, "bracket_suffix")

def replace_3(self, sc, rc, pfx):
    return _builder_code(self, sc, rc, pfx, "date_suffix")

def replace_4(self, sc, rc, pfx):
    pfx = self.fresh("go_rr")
    s_, r_, out_, i_, b_ = pfx+"_s", pfx+"_r", pfx+"_o", pfx+"_i", pfx+"_b"
    lines = [
        f"({{ let {s_}: str = ({sc}).clone()",
        f"    let {r_}: str = ({rc}).clone()",
        f"    let {out_} = std.bytes.Bytes.new()",
        f"    let {i_}: i64 = 0i64",
        f"    while {i_} < {s_}.len().to_i64() {{",
        f"        let {b_}: i64 = {s_}.byte({i_}.to_u64()).to_i64()",
        f"        if ({b_} >= 48i64 && {b_} <= 57i64) || ({b_} >= 65i64 && {b_} <= 90i64) || ({b_} >= 97i64 && {b_} <= 122i64) || {b_} == 95i64 || {b_} == 45i64 {{",
        f"            {out_}.push_byte({s_}.byte({i_}.to_u64()))",
        f"        }} else {{",
        f"            if {b_} < 128i64 {{ {out_}.push_str({r_}.clone()) }} else {{ if {b_} >= 192i64 {{ {out_}.push_str({r_}.clone()) }} }}",
        f"        }}",
        f"        {i_} = {i_} + 1i64",
        f"    }}",
        f"    ({out_}.to_str() ?? \"\")\n}})",
    ]
    return "\n".join(lines), "str"

def replace_5(self, sc, rc, pfx):
    pfx = self.fresh("go_rr")
    s_, r_, out_, i_, b_ = pfx+"_s", pfx+"_r", pfx+"_o", pfx+"_i", pfx+"_b"
    return "\n".join([
        f"({{ let {s_}: str = ({sc}).clone()",
        f"    let {r_}: str = ({rc}).clone()",
        f"    let {out_} = std.bytes.Bytes.new()",
        f"    let {i_}: i64 = 0i64",
        f"    while {i_} < {s_}.len().to_i64() {{",
        f"        let {b_}: i64 = {s_}.byte({i_}.to_u64()).to_i64()",
        f"        if ({b_} >= 48i64 && {b_} <= 57i64) || ({b_} >= 97i64 && {b_} <= 122i64) || {b_} == 45i64 {{ {out_}.push_byte({s_}.byte({i_}.to_u64())) }} else {{ {out_}.push_str({r_}.clone()) }}",
        f"        {i_} = {i_} + 1i64",
        f"    }}",
        f"    ({out_}.to_str() ?? \"\")",
        f"}})",
    ]), "str"

def replace_6(self, sc, rc, pfx):
    pfx = self.fresh("go_rr")
    s_, r_, out_, i_, b_ = pfx+"_s", pfx+"_r", pfx+"_o", pfx+"_i", pfx+"_b"
    return "\n".join([
        f"({{ let {s_}: str = ({sc}).clone()",
        f"    let {r_}: str = ({rc}).clone()",
        f"    let {out_} = std.bytes.Bytes.new()",
        f"    let {i_}: i64 = 0i64",
        f"    while {i_} < {s_}.len().to_i64() {{",
        f"        let {b_}: i64 = {s_}.byte({i_}.to_u64()).to_i64()",
        f"        if {b_} == 45i64 {{ {out_}.push_str({r_}.clone()); while {i_} < {s_}.len().to_i64() && {s_}.byte({i_}.to_u64()).to_i64() == 45i64 {{ {i_} = {i_} + 1i64 }} }} else {{ {out_}.push_byte({s_}.byte({i_}.to_u64())); {i_} = {i_} + 1i64 }}",
        f"    }}",
        f"    ({out_}.to_str() ?? \"\")",
        f"}})",
    ]), "str"

def replace_7(self, sc, rc, pfx):
    pfx = self.fresh("go_rr")
    s_, out_, i_ = pfx+"_s", pfx+"_o", pfx+"_i"
    return "\n".join([
        f"({{ let {s_}: str = ({sc}).clone()",
        f"    let {out_} = std.bytes.Bytes.new()",
        f"    let {i_}: i64 = 0i64",
        f"    while {i_} < {s_}.len().to_i64() {{",
        f"        if {s_}.byte({i_}.to_u64()).to_i64() == 27i64 && {i_} + 1i64 < {s_}.len().to_i64() && {s_}.byte(({i_} + 1i64).to_u64()).to_i64() == 91i64 {{",
        f"            let {pfx}_j: i64 = {i_} + 2i64; let {pfx}_ok: bool = true",
        f"            while {pfx}_j < {s_}.len().to_i64() {{ let b: i64 = {s_}.byte({pfx}_j.to_u64()).to_i64(); if b == 109i64 {{ break }}; if b < 48i64 || b > 57i64 {{ if b != 59i64 {{ {pfx}_ok = false; break }} }}; {pfx}_j = {pfx}_j + 1i64 }}",
        f"            if {pfx}_ok && {pfx}_j < {s_}.len().to_i64() && {s_}.byte({pfx}_j.to_u64()).to_i64() == 109i64 {{ {i_} = {pfx}_j + 1i64 }} else {{ {out_}.push_byte({s_}.byte({i_}.to_u64())); {i_} = {i_} + 1i64 }}",
        f"        }} else {{ {out_}.push_byte({s_}.byte({i_}.to_u64())); {i_} = {i_} + 1i64 }}",
        f"    }}",
        f"    ({out_}.to_str() ?? \"\")",
        f"}})",
    ]), "str"

def replace_8(self, sc, rc, pfx):
    pfx = self.fresh("go_rr")
    s_, out_, i_ = pfx+"_s", pfx+"_o", pfx+"_i"
    return "\n".join([
        f"({{ let {s_}: str = ({sc}).clone()",
        f"    let {out_} = std.bytes.Bytes.new()",
        f"    let {i_}: i64 = 0i64",
        f"    while {i_} < {s_}.len().to_i64() {{",
        f"        if {s_}.byte({i_}.to_u64()).to_i64() == 33i64 && {i_} + 2i64 < {s_}.len().to_i64() && {s_}.byte(({i_} + 1i64).to_u64()).to_i64() == 91i64 {{",
        f"            let {pfx}_j: i64 = {i_} + 2i64; while {pfx}_j < {s_}.len().to_i64() && {s_}.byte({pfx}_j.to_u64()).to_i64() != 93i64 {{ {pfx}_j = {pfx}_j + 1i64 }};",
        f"            if {pfx}_j + 1i64 < {s_}.len().to_i64() && {s_}.byte(({pfx}_j + 1i64).to_u64()).to_i64() == 40i64 {{ {pfx}_j = {pfx}_j + 2i64; while {pfx}_j < {s_}.len().to_i64() && {s_}.byte({pfx}_j.to_u64()).to_i64() != 41i64 {{ {pfx}_j = {pfx}_j + 1i64 }}; if {pfx}_j < {s_}.len().to_i64() {{ {i_} = {pfx}_j + 1i64 }} else {{ {out_}.push_byte({s_}.byte({i_}.to_u64())); {i_} = {i_} + 1i64 }} }} else {{ {out_}.push_byte({s_}.byte({i_}.to_u64())); {i_} = {i_} + 1i64 }}",
        f"        }} else {{ {out_}.push_byte({s_}.byte({i_}.to_u64())); {i_} = {i_} + 1i64 }}",
        f"    }}",
        f"    ({out_}.to_str() ?? \"\")",
        f"}})",
    ]), "str"

def replace_9(self, sc, rc, pfx):
    pfx = self.fresh("go_rr")
    s_, out_, i_ = pfx+"_s", pfx+"_o", pfx+"_i"
    return "\n".join([
        f"({{ let {s_}: str = ({sc}).clone()",
        f"    let {out_} = std.bytes.Bytes.new()",
        f"    let {pfx}_low: str = {s_}.lower()",
        f"    let {i_}: i64 = 0i64",
        f"    if std.text.starts_with({pfx}_low, \"search\") {{ {i_} = 6i64 }} else {{ if std.text.starts_with({pfx}_low, \"web_search\") {{ {i_} = 10i64 }} else {{ if std.text.starts_with({pfx}_low, \"searching\") {{ {i_} = 9i64 }} }} }}",
        f"    while {i_} < {s_}.len().to_i64() && ({s_}.byte({i_}.to_u64()).to_i64() == 32i64 || {s_}.byte({i_}.to_u64()).to_i64() == 9i64 || {s_}.byte({i_}.to_u64()).to_i64() == 10i64 || {s_}.byte({i_}.to_u64()).to_i64() == 13i64) {{ {i_} = {i_} + 1i64 }}",
        f"    while {i_} < {s_}.len().to_i64() {{ {out_}.push_byte({s_}.byte({i_}.to_u64())); {i_} = {i_} + 1i64 }}",
        f"    ({out_}.to_str() ?? \"\")",
        f"}})",
    ]), "str"

def replace_10(self, sc, rc, pfx):
    pfx = self.fresh("go_rr")
    s_, r_, out_, i_ = pfx+"_s", pfx+"_r", pfx+"_o", pfx+"_i"
    return "\n".join([
        f"({{ let {s_}: str = ({sc}).clone()",
        f"    let {r_}: str = ({rc}).clone()",
        f"    let {out_} = std.bytes.Bytes.new()",
        f"    let {i_}: i64 = 0i64",
        f"    while {i_} < {s_}.len().to_i64() {{",
        f"        if {i_} + 10i64 <= {s_}.len().to_i64() && {s_}[{i_}.to_u64()..({i_} + 10i64).to_u64()].clone() == \"[citation:\" {{",
        f"            let {pfx}_j: i64 = {i_} + 10i64; let {pfx}_st: i64 = {pfx}_j",
        f"            while {pfx}_j < {s_}.len().to_i64() && {s_}.byte({pfx}_j.to_u64()).to_i64() >= 48i64 && {s_}.byte({pfx}_j.to_u64()).to_i64() <= 57i64 {{ {pfx}_j = {pfx}_j + 1i64 }}",
        f"            if {pfx}_j > {pfx}_st && {pfx}_j < {s_}.len().to_i64() && {s_}.byte({pfx}_j.to_u64()).to_i64() == 93i64 {{",
        f"                let {pfx}_dig: str = {s_}[{pfx}_st.to_u64()..{pfx}_j.to_u64()].clone()",
        f"                let {pfx}_k: i64 = 0i64",
        f"                while {pfx}_k < {r_}.len().to_i64() {{ if {r_}.byte({pfx}_k.to_u64()).to_i64() == 36i64 && {pfx}_k + 1i64 < {r_}.len().to_i64() && {r_}.byte(({pfx}_k + 1i64).to_u64()).to_i64() == 49i64 {{ {out_}.push_str({pfx}_dig.clone()); {pfx}_k = {pfx}_k + 2i64 }} else {{ {out_}.push_byte({r_}.byte({pfx}_k.to_u64())); {pfx}_k = {pfx}_k + 1i64 }} }}",
        f"                {i_} = {pfx}_j + 1i64",
        f"            }} else {{ {out_}.push_byte({s_}.byte({i_}.to_u64())); {i_} = {i_} + 1i64 }}",
        f"        }} else {{ {out_}.push_byte({s_}.byte({i_}.to_u64())); {i_} = {i_} + 1i64 }}",
        f"    }}",
        f"    ({out_}.to_str() ?? \"\")",
        f"}})",
    ]), "str"

def replace_11(self, sc, rc, pfx):
    pfx = self.fresh("go_rr")
    s_, res_ = pfx+"_s", pfx+"_res"
    return "\n".join([
        f"({{ let {s_}: str = ({sc}).clone()",
        f"    let {res_}: str = {s_}.clone()",
        f"    let {pfx}_e: i64 = {s_}.len().to_i64()",
        f"    while {pfx}_e > 0i64 && ({s_}.byte(({pfx}_e - 1i64).to_u64()).to_i64() == 32i64 || {s_}.byte(({pfx}_e - 1i64).to_u64()).to_i64() == 9i64 || {s_}.byte(({pfx}_e - 1i64).to_u64()).to_i64() == 10i64 || {s_}.byte(({pfx}_e - 1i64).to_u64()).to_i64() == 13i64) {{ {pfx}_e = {pfx}_e - 1i64 }}",
        f"    if {pfx}_e > 0i64 {{ let last: i64 = {s_}.byte(({pfx}_e - 1i64).to_u64()).to_i64(); if last == 41i64 || last == 93i64 {{ let want: i64 = if last == 41i64 {{ 40i64 }} else {{ 91i64 }}; let {pfx}_k: i64 = {pfx}_e - 2i64; let {pfx}_found: i64 = -1i64; while {pfx}_k >= 0i64 {{ let b: i64 = {s_}.byte({pfx}_k.to_u64()).to_i64(); if b == want {{ {pfx}_found = {pfx}_k; break }}; if b == 40i64 || b == 41i64 || b == 91i64 || b == 93i64 {{ break }}; {pfx}_k = {pfx}_k - 1i64 }}; if {pfx}_found >= 0i64 {{ {pfx}_e = {pfx}_found }} }} }}",
        f"    while {pfx}_e > 0i64 && ({s_}.byte(({pfx}_e - 1i64).to_u64()).to_i64() == 32i64 || {s_}.byte(({pfx}_e - 1i64).to_u64()).to_i64() == 9i64 || {s_}.byte(({pfx}_e - 1i64).to_u64()).to_i64() == 10i64 || {s_}.byte(({pfx}_e - 1i64).to_u64()).to_i64() == 13i64) {{ {pfx}_e = {pfx}_e - 1i64 }}",
        f"    {res_}[0u64..{pfx}_e.to_u64()].clone()",
        f"}})",
    ]), "str"

def replace_12(self, sc, rc, pfx):
    pfx = self.fresh("go_rr")
    s_, res_ = pfx+"_s", pfx+"_res"
    return "\n".join([
        f"({{ let {s_}: str = ({sc}).clone()",
        f"    let {res_}: str = {s_}.clone()",
        f"    let {pfx}_e: i64 = {s_}.len().to_i64()",
        f"    while {pfx}_e > 0i64 && ({s_}.byte(({pfx}_e - 1i64).to_u64()).to_i64() == 32i64 || {s_}.byte(({pfx}_e - 1i64).to_u64()).to_i64() == 9i64 || {s_}.byte(({pfx}_e - 1i64).to_u64()).to_i64() == 10i64 || {s_}.byte(({pfx}_e - 1i64).to_u64()).to_i64() == 13i64) {{ {pfx}_e = {pfx}_e - 1i64 }}",
        f"    if {pfx}_e > 2i64 && {s_}.byte(({pfx}_e - 1i64).to_u64()).to_i64() == 41i64 {{ let {pfx}_k: i64 = {pfx}_e - 2i64; let {pfx}_bad: bool = false; let {pfx}_open: i64 = -1i64; while {pfx}_k >= 0i64 {{ let b: i64 = {s_}.byte({pfx}_k.to_u64()).to_i64(); if b == 40i64 {{ {pfx}_open = {pfx}_k; break }}; if b == 41i64 {{ {pfx}_bad = true; break }}; {pfx}_k = {pfx}_k - 1i64 }}; if !{pfx}_bad && {pfx}_open >= 0i64 && ({pfx}_e - 2i64) > {pfx}_open {{ {res_} = {s_}[0u64..{pfx}_open.to_u64()].clone() }} }}",
        f"    {res_}",
        f"}})",
    ]), "str"

def replace_13(self, sc, rc, pfx):
    pfx = self.fresh("go_rr")
    s_, r_, out_, i_ = pfx+"_s", pfx+"_r", pfx+"_o", pfx+"_i"
    return "\n".join([
        f"({{ let {s_}: str = ({sc}).clone()",
        f"    let {r_}: str = ({rc}).clone()",
        f"    let {out_} = std.bytes.Bytes.new()",
        f"    let {i_}: i64 = 0i64",
        f"    while {i_} < {s_}.len().to_i64() {{",
        f"        if {i_} + 11i64 <= {s_}.len().to_i64() && {s_}[{i_}.to_u64()..({i_} + 11i64).to_u64()].clone() == \"claude-cli/\" {{",
        f"            let {pfx}_j: i64 = {i_} + 11i64; let {pfx}_ok: bool = true;",
        f"            let {pfx}_seg: i64 = 0i64; while {pfx}_seg < 3i64 {{ let {pfx}_st: i64 = {pfx}_j; while {pfx}_j < {s_}.len().to_i64() && {s_}.byte({pfx}_j.to_u64()).to_i64() >= 48i64 && {s_}.byte({pfx}_j.to_u64()).to_i64() <= 57i64 {{ {pfx}_j = {pfx}_j + 1i64 }}; if {pfx}_j == {pfx}_st {{ {pfx}_ok = false; break }}; if {pfx}_seg < 2i64 {{ if {pfx}_j < {s_}.len().to_i64() && {s_}.byte({pfx}_j.to_u64()).to_i64() == 46i64 {{ {pfx}_j = {pfx}_j + 1i64 }} else {{ {pfx}_ok = false; break }} }}; {pfx}_seg = {pfx}_seg + 1i64 }};",
        f"            if {pfx}_ok {{ {out_}.push_str({r_}.clone()); {i_} = {pfx}_j }} else {{ {out_}.push_byte({s_}.byte({i_}.to_u64())); {i_} = {i_} + 1i64 }}",
        f"        }} else {{ {out_}.push_byte({s_}.byte({i_}.to_u64())); {i_} = {i_} + 1i64 }}",
        f"    }}",
        f"    ({out_}.to_str() ?? \"\")",
        f"}})",
    ]), "str"

def replace_14(self, sc, rc, pfx):
    pfx = self.fresh("go_rr")
    return _hermes_block_replace_blood("delegation", sc, rc, pfx), "str"

def replace_15(self, sc, rc, pfx):
    pfx = self.fresh("go_rr")
    return _hermes_block_replace_blood("model", sc, rc, pfx), "str"

def replace_16(self, sc, rc, pfx):
    pfx = self.fresh("go_rr")
    return _hermes_scalar_replace_blood("model", sc, rc, pfx), "str"

def replace_17(self, sc, rc, pfx):
    pfx = self.fresh("go_rr")
    s_, r_, out_, i_ = pfx+"_s", pfx+"_r", pfx+"_o", pfx+"_i"
    opts = ["transformations/feed", "stats-history", "health", "stats"]
    opt_lines = []
    for opt in opts:
        opt_lines.append(f'if {pfx}_m < 0i64 && {i_} + {8 + len(opt)}i64 <= {s_}.len().to_i64() && {s_}[({i_} + 8i64).to_u64()..({i_} + {8 + len(opt)}i64).to_u64()].clone() == "{opt}" {{ {pfx}_m = {8 + len(opt)}i64 }}')
    return "\n".join([
        f"({{ let {s_}: str = ({sc}).clone()",
        f"    let {r_}: str = ({rc}).clone()",
        f"    let {out_} = std.bytes.Bytes.new()",
        f"    let {i_}: i64 = 0i64",
        f"    while {i_} < {s_}.len().to_i64() {{",
        f"        if {i_} + 8i64 <= {s_}.len().to_i64() && {s_}[{i_}.to_u64()..({i_} + 7i64).to_u64()].clone() == {chr(34)}fetch('{chr(34)} && {s_}.byte(({i_} + 7i64).to_u64()).to_i64() == 47i64 {{",
        f"            let {pfx}_m: i64 = -1i64",
        "            " + "\n            ".join(opt_lines),
        f"            if {pfx}_m >= 0i64 {{",
        f"                let {pfx}_cap: str = {s_}[({i_} + 7i64).to_u64()..({i_} + {pfx}_m).to_u64()].clone()",
        f"                let {pfx}_k: i64 = 0i64",
        f"                while {pfx}_k < {r_}.len().to_i64() {{ if {r_}.byte({pfx}_k.to_u64()).to_i64() == 36i64 && {pfx}_k + 1i64 < {r_}.len().to_i64() && {r_}.byte(({pfx}_k + 1i64).to_u64()).to_i64() == 49i64 {{ {out_}.push_str({pfx}_cap.clone()); {pfx}_k = {pfx}_k + 2i64 }} else {{ {out_}.push_byte({r_}.byte({pfx}_k.to_u64())); {pfx}_k = {pfx}_k + 1i64 }} }}",
        f"                {i_} = {i_} + {pfx}_m",
        f"            }} else {{ {out_}.push_byte({s_}.byte({i_}.to_u64())); {i_} = {i_} + 1i64 }}",
        f"        }} else {{ {out_}.push_byte({s_}.byte({i_}.to_u64())); {i_} = {i_} + 1i64 }}",
        f"    }}",
        f"    ({out_}.to_str() ?? {chr(34)}{chr(34)})",
        f"}})",
    ]), "str"

def replace_18(self, sc, rc, pfx):
    pfx = self.fresh("go_rr")
    s_, r_, out_, i_, low_ = pfx+"_s", pfx+"_r", pfx+"_o", pfx+"_i", pfx+"_l"
    labels = ["api_key", "api-key", "apikey", "access_token", "access-token", "refresh_token", "refresh-token", "authorization", "password", "secret", "token"]
    lab_lines = []
    first = True
    for lab in labels:
        kw = "if" if first else "else if"
        first = False
        lab_lines.append(f'{kw} {i_} + {len(lab)}i64 <= {pfx}_n && {low_}[{i_}.to_u64()..({i_} + {len(lab)}i64).to_u64()].clone() == "{lab}" {{ {pfx}_li = {len(lab)}i64 }}')
    lab_chain = "\n            ".join(lab_lines)
    lines = [
        f"({{\n    let {s_}: str = ({sc}).clone()",
        f"    let {r_}: str = ({rc}).clone()",
        f"    let {low_}: str = {s_}.lower()",
        f"    let {out_} = std.bytes.Bytes.new()",
        f"    let {pfx}_n: i64 = {s_}.len().to_i64()",
        f"    let {i_}: i64 = 0i64",
        f"    while {i_} < {pfx}_n {{",
        f"        let {pfx}_m: bool = false",
        f"        let {pfx}_li: i64 = -1i64",
        f"        {lab_chain}",
        f"        if {pfx}_li >= 0i64 {{",
        f"            let {pfx}_p: i64 = {i_} + {pfx}_li",
        f"            if {pfx}_p < {pfx}_n && ({s_}.byte({pfx}_p.to_u64()).to_i64() == 34i64 || {s_}.byte({pfx}_p.to_u64()).to_i64() == 39i64) {{ {pfx}_p = {pfx}_p + 1i64 }}",
        f"            while {pfx}_p < {pfx}_n && ({s_}.byte({pfx}_p.to_u64()).to_i64() == 32i64 || {s_}.byte({pfx}_p.to_u64()).to_i64() == 9i64 || {s_}.byte({pfx}_p.to_u64()).to_i64() == 10i64 || {s_}.byte({pfx}_p.to_u64()).to_i64() == 13i64) {{ {pfx}_p = {pfx}_p + 1i64 }}",
        f"            if {pfx}_p < {pfx}_n && ({s_}.byte({pfx}_p.to_u64()).to_i64() == 58i64 || {s_}.byte({pfx}_p.to_u64()).to_i64() == 61i64) {{",
        f"                {pfx}_p = {pfx}_p + 1i64",
        f"                while {pfx}_p < {pfx}_n && ({s_}.byte({pfx}_p.to_u64()).to_i64() == 32i64 || {s_}.byte({pfx}_p.to_u64()).to_i64() == 9i64 || {s_}.byte({pfx}_p.to_u64()).to_i64() == 10i64 || {s_}.byte({pfx}_p.to_u64()).to_i64() == 13i64) {{ {pfx}_p = {pfx}_p + 1i64 }}",
        f"                if {pfx}_p < {pfx}_n && {s_}.byte({pfx}_p.to_u64()).to_i64() == 34i64 {{ {pfx}_p = {pfx}_p + 1i64 }}",
        f"                if {pfx}_p + 6i64 < {pfx}_n && {low_}[{pfx}_p.to_u64()..({pfx}_p + 6i64).to_u64()].clone() == \"bearer\" {{",
        f"                    let {pfx}_b: i64 = {s_}.byte(({pfx}_p + 6i64).to_u64()).to_i64()",
        f"                    if {pfx}_b == 32i64 || {pfx}_b == 9i64 || {pfx}_b == 10i64 || {pfx}_b == 13i64 {{ {pfx}_p = {pfx}_p + 6i64; while {pfx}_p < {pfx}_n && ({s_}.byte({pfx}_p.to_u64()).to_i64() == 32i64 || {s_}.byte({pfx}_p.to_u64()).to_i64() == 9i64 || {s_}.byte({pfx}_p.to_u64()).to_i64() == 10i64 || {s_}.byte({pfx}_p.to_u64()).to_i64() == 13i64) {{ {pfx}_p = {pfx}_p + 1i64 }} }}",
        f"                }}",
        f"                let {pfx}_vs: i64 = {pfx}_p",
        f"                let {pfx}_cnt: i64 = 0i64",
        f"                while {pfx}_p < {pfx}_n {{ let b: i64 = {s_}.byte({pfx}_p.to_u64()).to_i64(); if (b >= 48i64 && b <= 57i64) || (b >= 65i64 && b <= 90i64) || (b >= 97i64 && b <= 122i64) || b == 46i64 || b == 95i64 || b == 126i64 || b == 43i64 || b == 47i64 || b == 61i64 || b == 45i64 {{ {pfx}_cnt = {pfx}_cnt + 1i64; {pfx}_p = {pfx}_p + 1i64 }} else {{ break }} }}",
        f"                if {pfx}_cnt >= 8i64 {{",
        f"                    let {pfx}_cap: str = {s_}[{i_}.to_u64()..{pfx}_vs.to_u64()].clone()",
        f"                    let {pfx}_k: i64 = 0i64",
        f"                    while {pfx}_k < {r_}.len().to_i64() {{",
        f"                        if {r_}.byte({pfx}_k.to_u64()).to_i64() == 36i64 && {pfx}_k + 3i64 < {r_}.len().to_i64() && {r_}.byte(({pfx}_k + 1i64).to_u64()).to_i64() == 123i64 && {r_}.byte(({pfx}_k + 2i64).to_u64()).to_i64() == 49i64 && {r_}.byte(({pfx}_k + 3i64).to_u64()).to_i64() == 125i64 {{ {out_}.push_str({pfx}_cap.clone()); {pfx}_k = {pfx}_k + 4i64 }}",
        f"                        else if {r_}.byte({pfx}_k.to_u64()).to_i64() == 36i64 && {pfx}_k + 1i64 < {r_}.len().to_i64() && {r_}.byte(({pfx}_k + 1i64).to_u64()).to_i64() == 49i64 {{ {out_}.push_str({pfx}_cap.clone()); {pfx}_k = {pfx}_k + 2i64 }}",
        f"                        else {{ {out_}.push_byte({r_}.byte({pfx}_k.to_u64())); {pfx}_k = {pfx}_k + 1i64 }}",
        f"                    }}",
        f"                    {i_} = {pfx}_p; {pfx}_m = true",
        f"                }}",
        f"            }}",
        f"        }}",
        f"        if !{pfx}_m {{ {out_}.push_byte({s_}.byte({i_}.to_u64())); {i_} = {i_} + 1i64 }}",
        f"    }}",
        f"    ({out_}.to_str() ?? \"\")",
        "})",
    ]
    return "\n".join(lines), "str"

MATCH_HANDLERS = {
    '\\A\\s*[[{][\\s\\S]*[\\]}]\\s*\\z': match_0,
    '\\r?\\n\\r?\\n': match_1,
    '^@@': match_2,
    '^go: (?:downloading|finding module) ': match_3,
    '"code"\\s*:\\s*"112"': match_4,
    '[\\r\\n"]': match_5,
    '[A-Za-z0-9_-]{32,}': match_6,
    '(?i)unmet dependency|\\binvalid\\b|\\bextraneous\\b|\\bmissing\\b|\\bdeduped\\b': match_7,
    '^\\s*\\d+\\|': match_8,
    '(?m)^HTTP/\\d(?:\\.\\d)? \\d{3}': match_9,
    '^v?\\d+(\\.\\d+)*$': match_10,
    '^[a-z]\\d+(\\.\\d+)*$': match_11,
    '[A-Za-z0-9_]$': match_12,
    '(?i)(?:^|/)gemini-(?:3|4|helium)(?:$|[-.(])': match_13,
    '(^|[^\\\\])(\\\\\\\\)*\\\\[pP]\\{': match_14,
    '<tool(?:_call)?$|<tool_call[^>]*$': match_15,
    '^(?:Compiling|Downloading|Fetching|Collecting|Using cached|Requirement already satisfied)\\b|npm warn': match_16,
    '^(?:On branch |Your branch |Changes |Untracked files:|nothing to commit|\\s*[MADRCU?!]{1,2}\\s+\\S)': match_17,
    '(?m)^delegation:[ \\t]*\\r?\\n((?:[ \\t]+.*\\r?\\n?|[ \\t]*\\r?\\n)*)': match_18,
    '(?m)^model:[ \\t]*\\r?\\n((?:[ \\t]+.*\\r?\\n?|[ \\t]*\\r?\\n)*)': match_19,
    '(?m)^model:[ \\t]*[^\\r\\n]*\\r?\\n?': match_20,
    '^\\[\\d+/\\d+\\]\\s+\\S': match_21,
    '^(.+?):\\d+:\\d+:\\s+warning:\\s+(.+)$': match_22,
    '(^|[/.])gpt[/.]5[/.]6([/.]|$)': match_24,
    '^\\d+\\.\\d+\\.\\d+$': match_25,
    '^\\d+(-\\d+)?$': match_26,
    '^[\\s|:-]+$': match_27,
    '^[a-zA-Z0-9_.\\-]+$': match_28,
}

REPLACE_HANDLERS = {
    '\\s+': replace_0,
    '<[^>]*>': replace_1,
    '\\[[^\\]]*\\]$': replace_2,
    '-\\d{8}$': replace_3,
    '[^a-zA-Z0-9_-]': replace_4,
    '[^a-z0-9-]': replace_5,
    '-+': replace_6,
    '\\x1b\\[[0-9;]*m': replace_7,
    '!\\[[^\\]]*\\]\\([^)]*\\)': replace_8,
    '(?i)^(SEARCH|WEB_SEARCH|SEARCHING)\\s*': replace_9,
    '\\[citation:(\\d+)\\]': replace_10,
    '\\s*(\\([^()]*\\)|\\[[^\\[\\]]*\\])\\s*$': replace_11,
    '\\([^()]+\\)\\s*$': replace_12,
    'claude-cli/\\d+\\.\\d+\\.\\d+': replace_13,
    '(?m)^delegation:[ \\t]*\\r?\\n((?:[ \\t]+.*\\r?\\n?|[ \\t]*\\r?\\n)*)': replace_14,
    '(?m)^model:[ \\t]*\\r?\\n((?:[ \\t]+.*\\r?\\n?|[ \\t]*\\r?\\n)*)': replace_15,
    '(?m)^model:[ \\t]*[^\\r\\n]*\\r?\\n?': replace_16,
    "fetch\\('(/(?:stats|health|stats-history|transformations/feed))": replace_17,
    '(?i)((?:api[_-]?key|access[_-]?token|refresh[_-]?token|token|secret|password|authorization)["\']?\\s*[:=]\\s*"?(?:bearer\\s+)?)([A-Za-z0-9._~+/=-]{8,})': replace_18,
}


def match_pattern(pattern, self, ac, pfx):
    handler = MATCH_HANDLERS.get(pattern)
    if handler is None:
        return None
    return handler(self, ac, pfx)


def replace_pattern(pattern, self, sc, rc, pfx):
    handler = REPLACE_HANDLERS.get(pattern)
    if handler is None:
        return None
    return handler(self, sc, rc, pfx)

# --- FindString* handlers ---
def find_0(self, node):
    ac, at = self.expr(node.args[0])
    if at != "str":
        raise UnsupportedDraft("regex find needs str")
    v = self.fresh("go_ov")
    s_, low_ = v+"_s", v+"_low"
    lines = [
        f"({{ let {s_}: str = ({ac}).clone()",
        f"    let {low_}: str = {s_}.lower()",
        f"    let {v}_m: i64 = -1i64",
        f"    let {v}_i: i64 = 0i64",
        f"    while {v}_i + 9i64 <= {low_}.len().to_i64() && {v}_m < 0i64 {{",
        f"        if {low_}[{v}_i.to_u64()..({v}_i + 9i64).to_u64()].clone() == \"opencode/\" {{ {v}_m = {v}_i }}",
        f"        {v}_i = {v}_i + 1i64",
        f"    }}",
        f"    let {v}_out: Vec<str> = Vec.new<str>()",
        f"    if {v}_m >= 0i64 {{",
        f"        let {v}_p: i64 = {v}_m + 9i64",
        f"        let {v}_a: i64 = {v}_p",
        f"        while {v}_p < {s_}.len().to_i64() && {s_}.byte({v}_p.to_u64()).to_i64() >= 48i64 && {s_}.byte({v}_p.to_u64()).to_i64() <= 57i64 {{ {v}_p = {v}_p + 1i64 }}",
        f"        if {v}_p > {v}_a && {v}_p < {s_}.len().to_i64() && {s_}.byte({v}_p.to_u64()).to_i64() == 46i64 {{",
        f"            let {v}_g1: str = {s_}[{v}_a.to_u64()..{v}_p.to_u64()].clone()",
        f"            {v}_p = {v}_p + 1i64",
        f"            let {v}_b: i64 = {v}_p",
        f"            while {v}_p < {s_}.len().to_i64() && {s_}.byte({v}_p.to_u64()).to_i64() >= 48i64 && {s_}.byte({v}_p.to_u64()).to_i64() <= 57i64 {{ {v}_p = {v}_p + 1i64 }}",
        f"            if {v}_p > {v}_b {{",
        f"                let {v}_g2: str = {s_}[{v}_b.to_u64()..{v}_p.to_u64()].clone()",
        f"                let {v}_g3: str = \"\"",
        f"                if {v}_p < {s_}.len().to_i64() && {s_}.byte({v}_p.to_u64()).to_i64() == 46i64 {{",
        f"                    {v}_p = {v}_p + 1i64",
        f"                    let {v}_c: i64 = {v}_p",
        f"                    while {v}_p < {s_}.len().to_i64() && {s_}.byte({v}_p.to_u64()).to_i64() >= 48i64 && {s_}.byte({v}_p.to_u64()).to_i64() <= 57i64 {{ {v}_p = {v}_p + 1i64 }}",
        f"                    if {v}_p > {v}_c {{ {v}_g3 = {s_}[{v}_c.to_u64()..{v}_p.to_u64()].clone() }} else {{ {v}_p = {v}_c - 1i64 }}",
        f"                }}",
        f"                {v}_out.push({s_}[{v}_m.to_u64()..{v}_p.to_u64()].clone())",
        f"                {v}_out.push({v}_g1)",
        f"                {v}_out.push({v}_g2)",
        f"                {v}_out.push({v}_g3)",
        f"            }}",
        f"        }}",
        f"    }}",
        f"    {v}_out",
        f"}})",
    ]
    return "\n".join(lines), "list<str>"

def find_1(self, node):
    ac, at = self.expr(node.args[0])
    if at != "str":
        raise UnsupportedDraft("regex find needs str")
    v = self.fresh("go_of")
    s_, low_ = v+"_s", v+"_low"
    lines = [
        f"({{ let {s_}: str = ({ac}).clone()",
        f"    let {low_}: str = {s_}.lower()",
        f"    let {v}_out: Vec<str> = Vec.new<str>()",
        f"    if std.text.starts_with({low_}, \"opencode/\") {{",
        f"        let {v}_p: i64 = 9i64",
        f"        let {v}_a: i64 = {v}_p",
        f"        while {v}_p < {s_}.len().to_i64() {{ let {v}_b: i64 = {low_}.byte({v}_p.to_u64()).to_i64(); if ({v}_b >= 97i64 && {v}_b <= 122i64) || ({v}_b >= 48i64 && {v}_b <= 57i64) || {v}_b == 45i64 {{ {v}_p = {v}_p + 1i64 }} else {{ break }} }}",
        f"        if {v}_p > {v}_a && {v}_p < {s_}.len().to_i64() && {low_}.byte({v}_p.to_u64()).to_i64() == 47i64 {{",
        f"            let {v}_g1: str = {low_}[{v}_a.to_u64()..{v}_p.to_u64()].clone()",
        f"            {v}_p = {v}_p + 1i64",
        f"            let {v}_p0: i64 = {v}_p",
        f"            let {v}_g2: str = \"\"",
        f"            let {v}_g3: str = \"\"",
        f"            let {v}_g4: str = \"\"",
        f"            let {v}_r: i64 = 0i64",
        f"            while {v}_r < 3i64 {{",
        f"                let {v}_st: i64 = {v}_p",
        f"                while {v}_p < {s_}.len().to_i64() && {low_}.byte({v}_p.to_u64()).to_i64() >= 48i64 && {low_}.byte({v}_p.to_u64()).to_i64() <= 57i64 {{ {v}_p = {v}_p + 1i64 }}",
        f"                if {v}_p == {v}_st {{ {v}_p = -1i64; break }}",
        f"                let {v}_seg: str = {low_}[{v}_st.to_u64()..{v}_p.to_u64()].clone()",
        f"                if {v}_r == 0i64 {{ {v}_g2 = {v}_seg }} else {{ if {v}_r == 1i64 {{ {v}_g3 = {v}_seg }} else {{ {v}_g4 = {v}_seg }} }}",
        f"                if {v}_r < 2i64 {{",
        f"                    if {v}_p < {s_}.len().to_i64() && {low_}.byte({v}_p.to_u64()).to_i64() == 46i64 {{ {v}_p = {v}_p + 1i64 }} else {{ {v}_p = -1i64; break }}",
        f"                }}",
        f"                {v}_r = {v}_r + 1i64",
        f"            }}",
        f"            if {v}_p > 0i64 && {v}_p < {s_}.len().to_i64() && {low_}.byte({v}_p.to_u64()).to_i64() == 47i64 {{",
        f"                {v}_p = {v}_p + 1i64",
        f"                let {v}_e: i64 = {v}_p",
        f"                while {v}_p < {s_}.len().to_i64() {{ let {v}_b: i64 = {low_}.byte({v}_p.to_u64()).to_i64(); if ({v}_b >= 97i64 && {v}_b <= 122i64) || ({v}_b >= 48i64 && {v}_b <= 57i64) || {v}_b == 45i64 {{ {v}_p = {v}_p + 1i64 }} else {{ break }} }}",
        f"                if {v}_p > {v}_e && {v}_p == {s_}.len().to_i64() {{",
        f"                    {v}_out.push({s_}.clone())",
        f"                    {v}_out.push({v}_g1)",
        f"                    {v}_out.push({v}_g2)",
        f"                    {v}_out.push({v}_g3)",
        f"                    {v}_out.push({v}_g4)",
        f"                    {v}_out.push({low_}[{v}_e.to_u64()..{v}_p.to_u64()].clone())",
        f"                }}",
        f"            }}",
        f"        }}",
        f"    }}",
        f"    {v}_out",
        f"}})",
    ]
    return "\n".join(lines), "list<str>"

def find_2(self, node):
    ac, at = self.expr(node.args[0])
    if at != "str":
        raise UnsupportedDraft("regex find needs str")
    v = self.fresh("go_scp")
    s_, out = v+"_s", v+"_out"
    lines = [
        f"({{ let {s_}: str = ({ac}).clone()",
        f"    let {out}: Vec<str> = Vec.new<str>()",
        f"    let {v}_colon: i64 = -1i64",
        f"    let {v}_i: i64 = 0i64",
        f"    while {v}_i < {s_}.len().to_i64() {{",
        f"        if {s_}.byte({v}_i.to_u64()).to_i64() == 58i64 {{ {v}_colon = {v}_i; break }}",
        f"        {v}_i = {v}_i + 1i64",
        f"    }}",
        f"    if {v}_colon > 0i64 && {v}_colon + 1i64 < {s_}.len().to_i64() {{",
        f"        let {v}_left: str = {s_}[0u64..{v}_colon.to_u64()].clone()",
        f"        let {v}_ok: bool = !std.text.contains({v}_left, \"/\")",
        f"        let {v}_at: i64 = -1i64",
        f"        let {v}_j: i64 = 0i64",
        f"        while {v}_j < {v}_left.len().to_i64() {{",
        f"            if {v}_left.byte({v}_j.to_u64()).to_i64() == 64i64 {{",
        f"                if {v}_at >= 0i64 {{ {v}_ok = false }}",
        f"                {v}_at = {v}_j",
        f"            }}",
        f"            {v}_j = {v}_j + 1i64",
        f"        }}",
        f"        let {v}_g1: str = \"\"",
        f"        let {v}_host: str = {v}_left.clone()",
        f"        if {v}_at > 0i64 && {v}_at + 1i64 < {v}_left.len().to_i64() {{",
        f"            {v}_g1 = {v}_left[0u64..({v}_at + 1i64).to_u64()].clone()",
        f"            {v}_host = {v}_left[({v}_at + 1i64).to_u64()..{v}_left.len()].clone()",
        f"        }} else {{ if {v}_at >= 0i64 {{ {v}_ok = false }} }}",
        f"        if {v}_ok {{ {out}.push({s_}.clone()); {out}.push({v}_g1); {out}.push({v}_host); {out}.push({s_}[({v}_colon + 1i64).to_u64()..{s_}.len()].clone()) }}",
        f"    }}",
        f"    {out}",
        f"}})",
    ]
    return "\n".join(lines), "list<str>"

def find_3(self, node):
    ac, at = self.expr(node.args[0])
    if at != "str":
        raise UnsupportedDraft("regex find needs str")
    v = self.fresh("go_ro")
    s_, out = v+"_s", v+"_out"
    lines = [
        f"({{ let {s_}: str = ({ac}).clone()",
        f"    let {out}: Vec<str> = Vec.new<str>()",
        f"    let {v}_lines = std.text.split({s_}, \"\\n\")",
        f"    let {v}_in: bool = false",
        f"    for {v}_line in {v}_lines {{",
        f"        if {v}_line == \"[remote \\\"origin\\\"]\" || std.text.starts_with({v}_line, \"[remote \\\"origin\\\"]\") {{ {v}_in = true; continue }}",
        f"        if {v}_in && std.text.starts_with({v}_line, \"[\") {{ {v}_in = false; break }}",
        f"        if {v}_in {{",
        f"            let {v}_t: str = {v}_line.trim()",
        f"            if std.text.starts_with({v}_t, \"url\") {{",
        f"                let {v}_eq: i64 = -1i64",
        f"                let {v}_j: i64 = 3i64",
        f"                while {v}_j < {v}_t.len().to_i64() {{",
        f"                    if {v}_t.byte({v}_j.to_u64()).to_i64() == 61i64 {{ {v}_eq = {v}_j; break }}",
        f"                    {v}_j = {v}_j + 1i64",
        f"                }}",
        f"                if {v}_eq >= 0i64 {{",
        f"                    let {v}_val: str = {v}_t[({v}_eq + 1i64).to_u64()..{v}_t.len()].clone().trim()",
        f"                    {out}.push({v}_t.clone()); {out}.push({v}_val)",
        f"                    break",
        f"                }}",
        f"            }}",
        f"        }}",
        f"    }}",
        f"    {out}",
        f"}})",
    ]
    return "\n".join(lines), "list<str>"

def find_4(self, node):
    ac, at = self.expr(node.args[0])
    if at != "str":
        raise UnsupportedDraft("regex find needs str")
    v = self.fresh("go_pct")
    s_, out = v+"_s", v+"_out"
    lines = [
        f"({{ let {s_}: str = ({ac}).clone()",
        f"    let {out}: Vec<str> = Vec.new<str>()",
        f"    let {v}_n: i64 = {s_}.len().to_i64()",
        f"    let {v}_ok: bool = {v}_n >= 2i64 && {s_}.byte(({v}_n - 1i64).to_u64()).to_i64() == 37i64",
        f"    let {v}_i: i64 = 0i64",
        f"    let {v}_pre: i64 = 0i64",
        f"    let {v}_post: i64 = 0i64",
        f"    let {v}_dot: bool = false",
        f"    while {v}_ok && {v}_i < {v}_n - 1i64 {{",
        f"        let {v}_b: i64 = {s_}.byte({v}_i.to_u64()).to_i64()",
        f"        if {v}_b >= 48i64 && {v}_b <= 57i64 {{",
        f"            if {v}_dot {{ {v}_post = {v}_post + 1i64 }} else {{ {v}_pre = {v}_pre + 1i64; if {v}_pre > 3i64 {{ {v}_ok = false }} }}",
        f"        }} else {{",
        f"            if {v}_b == 46i64 && !{v}_dot && {v}_pre > 0i64 && {v}_i + 1i64 < {v}_n - 1i64 {{ {v}_dot = true }} else {{ {v}_ok = false }}",
        f"        }}",
        f"        {v}_i = {v}_i + 1i64",
        f"    }}",
        f"    if {v}_pre < 1i64 || ({v}_dot && {v}_post < 1i64) {{ {v}_ok = false }}",
        f"    if {v}_ok {{ {out}.push({s_}.clone()); {out}.push({s_}[0u64..({v}_n - 1i64).to_u64()].clone()) }}",
        f"    {out}",
        f"}})",
    ]
    return "\n".join(lines), "list<str>"

def find_5(self, node):
    ac, at = self.expr(node.args[0])
    if at != "str":
        raise UnsupportedDraft("regex find needs str")
    v = self.fresh("go_hex")
    s_, i_, b_ = v+"_s", v+"_i", v+"_b"
    lines = [
        f"({{ let {s_}: str = ({ac}).clone()",
        f"    let {i_}: i64 = 0i64",
        f"    while {i_} < {s_}.len().to_i64() && {i_} < 17i64 {{",
        f"        let {b_}: i64 = {s_}.byte({i_}.to_u64()).to_i64()",
        f"        if !(({b_} >= 48i64 && {b_} <= 57i64) || ({b_} >= 65i64 && {b_} <= 70i64) || ({b_} >= 97i64 && {b_} <= 102i64)) {{ break }}",
        f"        {i_} = {i_} + 1i64",
        f"    }}",
        f"    let {v}_g1: i64 = {i_}",
        f"    let {v}_ok: bool = {v}_g1 >= 4i64 && {v}_g1 <= 16i64",
        f"    if {v}_ok && {i_} < {s_}.len().to_i64() && {s_}.byte({i_}.to_u64()).to_i64() == 58i64 {{ {i_} = {i_} + 1i64 }}",
        f"    let {v}_ws: i64 = {i_}",
        f"    while {i_} < {s_}.len().to_i64() {{",
        f"        let {b_}: i64 = {s_}.byte({i_}.to_u64()).to_i64()",
        f"        if {b_} != 32i64 && {b_} != 9i64 {{ break }}",
        f"        {i_} = {i_} + 1i64",
        f"    }}",
        f"    if {i_} <= {v}_ws {{ {v}_ok = false }}",
        f"    if {i_} >= {s_}.len().to_i64() {{ {v}_ok = false }}",
        f"    if {v}_ok && {s_}.byte({i_}.to_u64()).to_i64() <= 32i64 {{ {v}_ok = false }}",
        f"    if {v}_ok {{ [{s_}.clone(), {s_}[0u64..{v}_g1.to_u64()].clone(), {s_}[{i_}.to_u64()..{s_}.len()].clone()] }} else {{ Vec.new<str>() }}",
        f"}})",
    ]
    return "\n".join(lines), "list<str>"

def find_6(self, node):
    ac, at = self.expr(node.args[0])
    if at != "str":
        raise UnsupportedDraft("regex find needs str")
    v = self.fresh("go_nj")
    s_, out = v+"_s", v+"_out"
    lines = [
        f"({{ let {s_}: str = ({ac}).clone()",
        f"    let {out}: Vec<str> = Vec.new<str>()",
        f"    if {s_}.len() >= 5u64 && {s_}.byte(0u64).to_i64() == 91i64 {{",
        f"        let {v}_i: i64 = 1i64; let {v}_a: i64 = 1i64",
        f"        while {v}_i < {s_}.len().to_i64() && {s_}.byte({v}_i.to_u64()).to_i64() >= 48i64 && {s_}.byte({v}_i.to_u64()).to_i64() <= 57i64 {{ {v}_i = {v}_i + 1i64 }}",
        f"        if {v}_i > {v}_a && {v}_i < {s_}.len().to_i64() && {s_}.byte({v}_i.to_u64()).to_i64() == 47i64 {{",
        f"            let {v}_g1: str = {s_}[{v}_a.to_u64()..{v}_i.to_u64()].clone()",
        f"            {v}_i = {v}_i + 1i64; let {v}_b: i64 = {v}_i",
        f"            while {v}_i < {s_}.len().to_i64() && {s_}.byte({v}_i.to_u64()).to_i64() >= 48i64 && {s_}.byte({v}_i.to_u64()).to_i64() <= 57i64 {{ {v}_i = {v}_i + 1i64 }}",
        f"            if {v}_i > {v}_b && {v}_i < {s_}.len().to_i64() && {s_}.byte({v}_i.to_u64()).to_i64() == 93i64 {{",
        f"                let {v}_g2: str = {s_}[{v}_b.to_u64()..{v}_i.to_u64()].clone()",
        f"                {out}.push({s_}[0u64..({v}_i + 1i64).to_u64()].clone()); {out}.push({v}_g1); {out}.push({v}_g2)",
        f"            }}",
        f"        }}",
        f"    }}",
        f"    {out}",
        f"}})",
    ]
    return "\n".join(lines), "list<str>"

def find_7(self, node):
    ac, at = self.expr(node.args[0])
    if at != "str":
        raise UnsupportedDraft("regex find needs str")
    v = self.fresh("go_cw")
    s_, out = v+"_s", v+"_out"
    lines = [
        f"({{ let {s_}: str = ({ac}).clone()",
        f"    let {out}: Vec<str> = Vec.new<str>()",
        f"    let {v}_c: i64 = 0i64",
        f"    while {v}_c < {s_}.len().to_i64() {{",
        f"        if {s_}.byte({v}_c.to_u64()).to_i64() == 58i64 && {v}_c > 0i64 {{",
        f"            let {v}_j: i64 = {v}_c + 1i64; let {v}_d: i64 = 0i64",
        f"            while {v}_j < {s_}.len().to_i64() && {s_}.byte({v}_j.to_u64()).to_i64() >= 48i64 && {s_}.byte({v}_j.to_u64()).to_i64() <= 57i64 {{ {v}_d = {v}_d + 1i64; {v}_j = {v}_j + 1i64 }}",
        f"            if {v}_d > 0i64 && {v}_j < {s_}.len().to_i64() && {s_}.byte({v}_j.to_u64()).to_i64() == 58i64 {{",
        f"                {v}_j = {v}_j + 1i64; let {v}_d2: i64 = 0i64",
        f"                while {v}_j < {s_}.len().to_i64() && {s_}.byte({v}_j.to_u64()).to_i64() >= 48i64 && {s_}.byte({v}_j.to_u64()).to_i64() <= 57i64 {{ {v}_d2 = {v}_d2 + 1i64; {v}_j = {v}_j + 1i64 }}",
        f"                if {v}_d2 > 0i64 && {v}_j < {s_}.len().to_i64() && {s_}.byte({v}_j.to_u64()).to_i64() == 58i64 {{",
        f"                    {v}_j = {v}_j + 1i64",
        f"                    while {v}_j < {s_}.len().to_i64() && ({s_}.byte({v}_j.to_u64()).to_i64() == 32i64 || {s_}.byte({v}_j.to_u64()).to_i64() == 9i64) {{ {v}_j = {v}_j + 1i64 }}",
        f"                    if {v}_j + 8i64 <= {s_}.len().to_i64() && {s_}[{v}_j.to_u64()..({v}_j + 8i64).to_u64()].clone() == \"warning:\" {{",
        f"                        {v}_j = {v}_j + 8i64",
        f"                        while {v}_j < {s_}.len().to_i64() && ({s_}.byte({v}_j.to_u64()).to_i64() == 32i64 || {s_}.byte({v}_j.to_u64()).to_i64() == 9i64) {{ {v}_j = {v}_j + 1i64 }}",
        f"                        if {v}_j < {s_}.len().to_i64() {{ {out}.push({s_}.clone()); {out}.push({s_}[0u64..{v}_c.to_u64()].clone()); {out}.push({s_}[{v}_j.to_u64()..{s_}.len()].clone()); break }}",
        f"                    }}",
        f"                }}",
        f"            }}",
        f"        }}",
        f"        {v}_c = {v}_c + 1i64",
        f"    }}",
        f"    {out}",
        f"}})",
    ]
    return "\n".join(lines), "list<str>"

def find_8(self, node):
    ac, at = self.expr(node.args[0])
    if at != "str":
        raise UnsupportedDraft("regex find needs str")
    v = self.fresh("go_kc")
    s_, out_, i_ = v+"_s", v+"_o", v+"_i"
    lines = [
        f"({{ let {s_}: str = ({ac}).clone()",
        f"    let {out_}: Vec<str> = Vec.new<str>()",
        f"    let {v}_n: i64 = {s_}.len().to_i64()",
        f"    let {i_}: i64 = 0i64",
        f"    while {i_} + 6i64 <= {v}_n {{",
        f"        if {s_}[{i_}.to_u64()..({i_} + 6i64).to_u64()].clone() == \"claude\" && ({i_} == 0i64 || {s_}.byte(({i_} - 1i64).to_u64()).to_i64() == 47i64 || {s_}.byte(({i_} - 1i64).to_u64()).to_i64() == 46i64) {{",
        f"            let {v}_g1: str = if {i_} == 0i64 {{ \"\" }} else {{ {s_}[({i_} - 1i64).to_u64()..{i_}.to_u64()].clone() }}",
        f"            let {v}_pos: i64 = {i_} + 6i64",
        f"            let {v}_ws: i64 = {v}_pos",
        f"            let {v}_last: str = \"\"",
        f"            while {v}_pos < {v}_n && ({s_}.byte({v}_pos.to_u64()).to_i64() == 47i64 || {s_}.byte({v}_pos.to_u64()).to_i64() == 46i64) {{",
        f"                if {v}_pos + 1i64 < {v}_n {{ let b: i64 = {s_}.byte(({v}_pos + 1i64).to_u64()).to_i64(); if b >= 97i64 && b <= 122i64 {{ let e: i64 = {v}_pos + 1i64; while e < {v}_n && {s_}.byte(e.to_u64()).to_i64() >= 97i64 && {s_}.byte(e.to_u64()).to_i64() <= 122i64 {{ e = e + 1i64 }}; {v}_last = {s_}[{v}_pos.to_u64()..e.to_u64()].clone(); {v}_pos = e; continue }} }}; break",
        f"            }}",
        f"            let {v}_g2: str = {s_}[{v}_ws.to_u64()..{v}_pos.to_u64()].clone()",
        f"            if {v}_pos < {v}_n && ({s_}.byte({v}_pos.to_u64()).to_i64() == 47i64 || {s_}.byte({v}_pos.to_u64()).to_i64() == 46i64) {{",
        f"                let {v}_g4: str = {s_}[{v}_pos.to_u64()..({v}_pos + 1i64).to_u64()].clone()",
        f"                {v}_pos = {v}_pos + 1i64",
        f"                if {v}_pos < {v}_n && {s_}.byte({v}_pos.to_u64()).to_i64() >= 48i64 && {s_}.byte({v}_pos.to_u64()).to_i64() <= 57i64 {{",
        f"                    let {v}_m0: i64 = {v}_pos",
        f"                    while {v}_pos < {v}_n && {s_}.byte({v}_pos.to_u64()).to_i64() >= 48i64 && {s_}.byte({v}_pos.to_u64()).to_i64() <= 57i64 {{ {v}_pos = {v}_pos + 1i64 }}",
        f"                    let {v}_g5: str = {s_}[{v}_m0.to_u64()..{v}_pos.to_u64()].clone()",
        f"                    let {v}_g6: str = \"\"",
        f"                    let {v}_g7: str = \"\"",
        f"                    if {v}_pos + 1i64 < {v}_n && ({s_}.byte({v}_pos.to_u64()).to_i64() == 47i64 || {s_}.byte({v}_pos.to_u64()).to_i64() == 46i64) && {s_}.byte(({v}_pos + 1i64).to_u64()).to_i64() >= 48i64 && {s_}.byte(({v}_pos + 1i64).to_u64()).to_i64() <= 57i64 {{",
        f"                        let {v}_n0: i64 = {v}_pos + 1i64; {v}_pos = {v}_n0; while {v}_pos < {v}_n && {s_}.byte({v}_pos.to_u64()).to_i64() >= 48i64 && {s_}.byte({v}_pos.to_u64()).to_i64() <= 57i64 {{ {v}_pos = {v}_pos + 1i64 }}; {v}_g6 = {s_}[{v}_n0.to_u64()..{v}_pos.to_u64()].clone(); {v}_g7 = {v}_g6.clone()",
        f"                    }}",
        f"                    if {v}_pos == {v}_n || {s_}.byte({v}_pos.to_u64()).to_i64() == 47i64 || {s_}.byte({v}_pos.to_u64()).to_i64() == 46i64 {{",
        f"                        let {v}_g8: str = if {v}_pos == {v}_n {{ \"$\" }} else {{ {s_}[{v}_pos.to_u64()..({v}_pos + 1i64).to_u64()].clone() }}",
        f"                        let {v}_end: i64 = if {v}_pos == {v}_n {{ {v}_pos }} else {{ {v}_pos + 1i64 }}",
        f"                        {out_}.push({s_}[{i_}.to_u64()..{v}_end.to_u64()].clone()); {out_}.push({v}_g1); {out_}.push({v}_g2); {out_}.push({v}_last); {out_}.push({v}_g4); {out_}.push({v}_g5); {out_}.push({v}_g6); {out_}.push({v}_g7); {out_}.push({v}_g8); break",
        f"                    }}",
        f"                }}",
        f"            }}",
        f"        }}",
        f"        {i_} = {i_} + 1i64",
        f"    }}",
        f"    {out_}",
        f"}})",
    ]
    return "\n".join(lines), "list<str>"

def find_9(self, node):
    ac, at = self.expr(node.args[0])
    if at != "str":
        raise UnsupportedDraft("regex find needs str")
    v = self.fresh("go_rk")
    s_, low_, out_, i_ = v+"_s", v+"_l", v+"_o", v+"_i"
    labels = ["secret_key", "secret-key", "secretkey", "access_token", "access-token", "accesstoken", "access_key", "access-key", "accesskey", "refresh_token", "refresh-token", "refreshtoken", "auth_token", "auth-token", "authtoken", "client_secret", "client-secret", "clientsecret", "private_token", "private-token", "privatetoken", "password", "passwd", "api_key", "api-key", "apikey"]
    lab_chain_lines = []
    first = True
    for lab in labels:
        kw = "if" if first else "else if"
        first = False
        lab_chain_lines.append(f'{kw} {i_} + {len(lab)}i64 <= {v}_n && {low_}[{i_}.to_u64()..({i_} + {len(lab)}i64).to_u64()].clone() == "{lab}" {{ {v}_li = {len(lab)}i64 }}')
    lines = [
        f"({{ let {s_}: str = ({ac}).clone()",
        f"    let {low_}: str = {s_}.lower()",
        f"    let {v}_n: i64 = {s_}.len().to_i64()",
        f"    let {out_}: Vec<i64> = Vec.new<i64>()",
        f"    let {i_}: i64 = 0i64",
        f"    while {i_} < {v}_n {{",
        f"        let {v}_prevw: bool = {i_} > 0i64 && (({low_}.byte(({i_} - 1i64).to_u64()).to_i64() >= 97i64 && {low_}.byte(({i_} - 1i64).to_u64()).to_i64() <= 122i64) || ({low_}.byte(({i_} - 1i64).to_u64()).to_i64() >= 48i64 && {low_}.byte(({i_} - 1i64).to_u64()).to_i64() <= 57i64) || {low_}.byte(({i_} - 1i64).to_u64()).to_i64() == 95i64)",
        f"        if !{v}_prevw {{",
        f"            let {v}_li: i64 = -1i64",
        "            " + "\n            ".join(lab_chain_lines),
        f"            if {v}_li >= 0i64 {{",
        f"                let {v}_p: i64 = {i_} + {v}_li",
        f"                while {v}_p < {v}_n && ({s_}.byte({v}_p.to_u64()).to_i64() == 32i64 || {s_}.byte({v}_p.to_u64()).to_i64() == 9i64 || {s_}.byte({v}_p.to_u64()).to_i64() == 10i64 || {s_}.byte({v}_p.to_u64()).to_i64() == 13i64) {{ {v}_p = {v}_p + 1i64 }}",
        f"                if {v}_p < {v}_n && ({s_}.byte({v}_p.to_u64()).to_i64() == 34i64 || {s_}.byte({v}_p.to_u64()).to_i64() == 39i64) {{ {v}_p = {v}_p + 1i64 }}",
        f"                while {v}_p < {v}_n && ({s_}.byte({v}_p.to_u64()).to_i64() == 32i64 || {s_}.byte({v}_p.to_u64()).to_i64() == 9i64 || {s_}.byte({v}_p.to_u64()).to_i64() == 10i64 || {s_}.byte({v}_p.to_u64()).to_i64() == 13i64) {{ {v}_p = {v}_p + 1i64 }}",
        f"                if {v}_p < {v}_n && ({s_}.byte({v}_p.to_u64()).to_i64() == 58i64 || {s_}.byte({v}_p.to_u64()).to_i64() == 61i64) {{",
        f"                    {v}_p = {v}_p + 1i64",
        f"                    while {v}_p < {v}_n && ({s_}.byte({v}_p.to_u64()).to_i64() == 32i64 || {s_}.byte({v}_p.to_u64()).to_i64() == 9i64 || {s_}.byte({v}_p.to_u64()).to_i64() == 10i64 || {s_}.byte({v}_p.to_u64()).to_i64() == 13i64) {{ {v}_p = {v}_p + 1i64 }}",
        f"                    if {v}_p < {v}_n && ({s_}.byte({v}_p.to_u64()).to_i64() == 34i64 || {s_}.byte({v}_p.to_u64()).to_i64() == 39i64) {{ {v}_p = {v}_p + 1i64 }}",
        f"                    let {v}_g1: i64 = {v}_p",
        f"                    let {v}_q: i64 = {v}_p; let {v}_cnt: i64 = 0i64",
        f"                    while {v}_q < {v}_n {{ let b: i64 = {s_}.byte({v}_q.to_u64()).to_i64(); if (b >= 48i64 && b <= 57i64) || (b >= 65i64 && b <= 90i64) || (b >= 97i64 && b <= 122i64) || b == 43i64 || b == 47i64 || b == 46i64 || b == 95i64 || b == 45i64 {{ {v}_cnt = {v}_cnt + 1i64; {v}_q = {v}_q + 1i64 }} else {{ break }} }}",
        f"                    if {v}_cnt >= 12i64 {{ let {v}_eq: i64 = 0i64; while {v}_q < {v}_n && {s_}.byte({v}_q.to_u64()).to_i64() == 61i64 && {v}_eq < 2i64 {{ {v}_q = {v}_q + 1i64; {v}_eq = {v}_eq + 1i64 }}; {out_}.push({i_}); {out_}.push({v}_q); {out_}.push({i_}); {out_}.push({v}_g1); {out_}.push({v}_p); {out_}.push({v}_q); break }}",
        f"                }}",
        f"            }}",
        f"        }}",
        f"        {i_} = {i_} + 1i64",
        f"    }}",
        f"    {out_}",
        f"}})",
    ]
    return "\n".join(lines), "list<i64>"

def find_10(self, node):
    ac, at = self.expr(node.args[0])
    if at != "str":
        raise UnsupportedDraft("regex find needs str")
    v = self.fresh("go_rb")
    s_, low_, out_, i_ = v+"_s", v+"_l", v+"_o", v+"_i"
    lines = [
        f"({{ let {s_}: str = ({ac}).clone()",
        f"    let {low_}: str = {s_}.lower()",
        f"    let {v}_n: i64 = {s_}.len().to_i64()",
        f"    let {out_}: Vec<i64> = Vec.new<i64>()",
        f"    let {i_}: i64 = 0i64",
        f"    while {i_} + 7i64 <= {v}_n {{",
        f"        let {v}_prevw: bool = {i_} > 0i64 && (({low_}.byte(({i_} - 1i64).to_u64()).to_i64() >= 97i64 && {low_}.byte(({i_} - 1i64).to_u64()).to_i64() <= 122i64) || ({low_}.byte(({i_} - 1i64).to_u64()).to_i64() >= 48i64 && {low_}.byte(({i_} - 1i64).to_u64()).to_i64() <= 57i64) || {low_}.byte(({i_} - 1i64).to_u64()).to_i64() == 95i64)",
        f"        if !{v}_prevw && {low_}[{i_}.to_u64()..({i_} + 6i64).to_u64()].clone() == \"bearer\" && ({s_}.byte(({i_} + 6i64).to_u64()).to_i64() == 32i64 || {s_}.byte(({i_} + 6i64).to_u64()).to_i64() == 9i64 || {s_}.byte(({i_} + 6i64).to_u64()).to_i64() == 10i64 || {s_}.byte(({i_} + 6i64).to_u64()).to_i64() == 13i64) {{",
        f"            let {v}_p: i64 = {i_} + 6i64",
        f"            while {v}_p < {v}_n && ({s_}.byte({v}_p.to_u64()).to_i64() == 32i64 || {s_}.byte({v}_p.to_u64()).to_i64() == 9i64 || {s_}.byte({v}_p.to_u64()).to_i64() == 10i64 || {s_}.byte({v}_p.to_u64()).to_i64() == 13i64) {{ {v}_p = {v}_p + 1i64 }}",
        f"            let {v}_g1: i64 = {v}_p",
        f"            let {v}_q: i64 = {v}_p; let {v}_cnt: i64 = 0i64",
        f"            while {v}_q < {v}_n {{ let b: i64 = {s_}.byte({v}_q.to_u64()).to_i64(); if (b >= 48i64 && b <= 57i64) || (b >= 65i64 && b <= 90i64) || (b >= 97i64 && b <= 122i64) || b == 46i64 || b == 95i64 || b == 126i64 || b == 43i64 || b == 47i64 || b == 45i64 {{ {v}_cnt = {v}_cnt + 1i64; {v}_q = {v}_q + 1i64 }} else {{ break }} }}",
        f"            if {v}_cnt >= 1i64 {{ let {v}_eq: i64 = 0i64; while {v}_q < {v}_n && {s_}.byte({v}_q.to_u64()).to_i64() == 61i64 && {v}_eq < 2i64 {{ {v}_q = {v}_q + 1i64; {v}_eq = {v}_eq + 1i64 }}; {out_}.push({i_}); {out_}.push({v}_q); {out_}.push({i_}); {out_}.push({v}_g1); break }}",
        f"        }}",
        f"        {i_} = {i_} + 1i64",
        f"    }}",
        f"    {out_}",
        f"}})",
    ]
    return "\n".join(lines), "list<i64>"

FIND_HANDLERS = {
    ('FindStringSubmatch', '(?i)opencode/(\\d+)\\.(\\d+)(?:\\.(\\d+))?'): find_0,
    ('FindStringSubmatch', '(?i)^opencode/([a-z0-9-]+)/(\\d+)\\.(\\d+)\\.(\\d+)/([a-z0-9-]+)$'): find_1,
    ('FindStringSubmatch', '^([^@/:]+@)?([^/:]+):(.+)$'): find_2,
    ('FindStringSubmatch', '(?m)^\\[remote "origin"\\][^\\[]*?^\\s*url\\s*=\\s*(.+)$'): find_3,
    ('FindStringSubmatch', '^(\\d{1,3}(?:\\.\\d+)?)%$'): find_4,
    ('FindStringSubmatch', '^([0-9a-fA-F]{4,16}):?[ \\t]+(\\S.*)$'): find_5,
    ('FindStringSubmatch', '^\\[(\\d+)/(\\d+)\\]'): find_6,
    ('FindStringSubmatch', '^(.+?):\\d+:\\d+:\\s+warning:\\s+(.+)$'): find_7,
    ('FindStringSubmatch', '(^|[/.])claude(([/.][a-z]+)*)([/.])(\\d+)([/.](\\d+))?([/.]|$)'): find_8,
    ('FindStringSubmatchIndex', '(?i)\\b((?:api[_-]?key|apikey|secret[_-]?key|access[_-]?key|access[_-]?token|auth[_-]?token|refresh[_-]?token|client[_-]?secret|private[_-]?token|password|passwd)\\s*["\']?\\s*[:=]\\s*["\']?)([A-Za-z0-9+/._-]{12,}={0,2})'): find_9,
    ('FindStringSubmatchIndex', '(?i)(\\bbearer\\s+)[A-Za-z0-9._~+/-]{1,}={0,2}'): find_10,
}


def find_pattern(attr, pattern, self, node):
    handler = FIND_HANDLERS.get((attr, pattern))
    if handler is None:
        return None
    return handler(self, node)


def _ascii_ci_cond(s_, pos, lit):
    conds = []
    for idx, ch in enumerate(lit):
        b = f"{s_}.byte(({pos} + {idx}i64).to_u64()).to_i64()"
        conds.append(f"(if {b} >= 65i64 && {b} <= 90i64 {{ {b} + 32i64 }} else {{ {b} }}) == {ord(ch.lower())}i64")
    return "(" + " && ".join(conds) + ")"


def _tag_block_replace_blood(sc, rc, pfx, tag):
    s_, r_, out_, i_, n_ = pfx+"_s", pfx+"_r", pfx+"_o", pfx+"_i", pfx+"_n"
    open_lit = "<" + tag
    close_lit = "</" + tag + ">"
    olen, clen = len(open_lit), len(close_lit)
    lines = [
        f"({{ let {s_}: str = ({sc}).clone()",
        f"    let {r_}: str = ({rc}).clone()",
        f"    let {out_} = std.bytes.Bytes.new()",
        f"    let {n_}: i64 = {s_}.len().to_i64()",
        f"    let {i_}: i64 = 0i64",
        f"    while {i_} < {n_} {{",
        f"        if {i_} + {olen}i64 <= {n_} && {_ascii_ci_cond(s_, i_, open_lit)} {{",
        f"            let {pfx}_j: i64 = {i_} + {olen}i64",
        f"            while {pfx}_j < {n_} && {s_}.byte({pfx}_j.to_u64()).to_i64() != 62i64 {{ {pfx}_j = {pfx}_j + 1i64 }}",
        f"            if {pfx}_j < {n_} {{",
        f"                let {pfx}_k: i64 = {pfx}_j + 1i64",
        f"                while {pfx}_k + {clen}i64 <= {n_} && !{_ascii_ci_cond(s_, pfx+'_k', close_lit)} {{ {pfx}_k = {pfx}_k + 1i64 }}",
        f"                if {pfx}_k + {clen}i64 <= {n_} {{ {out_}.push_str({r_}.clone()); {i_} = {pfx}_k + {clen}i64 }} else {{ {out_}.push_byte({s_}.byte({i_}.to_u64())); {i_} = {i_} + 1i64 }}",
        f"            }} else {{ {out_}.push_byte({s_}.byte({i_}.to_u64())); {i_} = {i_} + 1i64 }}",
        f"        }} else {{ {out_}.push_byte({s_}.byte({i_}.to_u64())); {i_} = {i_} + 1i64 }}",
        f"    }}",
        f"    ({out_}.to_str() ?? \"\")",
        f"}})",
    ]
    return "\n".join(lines)


def replace_script_block(self, sc, rc, pfx):
    return _tag_block_replace_blood(sc, rc, pfx, "script"), "str"


def replace_style_block(self, sc, rc, pfx):
    return _tag_block_replace_blood(sc, rc, pfx, "style"), "str"


REPLACE_HANDLERS[r"(?is)<script[^>]*>.*?</script>"] = replace_script_block
REPLACE_HANDLERS[r"(?is)<style[^>]*>.*?</style>"] = replace_style_block


def _cov_ws_cond(var):
    return f"({var} == 32i64 || {var} == 9i64 || {var} == 10i64 || {var} == 12i64 || {var} == 13i64)"

def _cov_word_cond(var):
    return f"(({var} >= 48i64 && {var} <= 57i64) || ({var} >= 65i64 && {var} <= 90i64) || {var} == 95i64 || ({var} >= 97i64 && {var} <= 122i64))"


def _cov_lit_cond(s_, base_expr, lit):
    return " && ".join(
        f"{s_}.byte(({base_expr} + {idx}i64).to_u64()).to_i64() == {ord(ch)}i64"
        for idx, ch in enumerate(lit)
    )


def match_pytest_cov_header(self, ac, pfx):
    s_ = pfx + "_s"
    i_, n_, ok_, j_ = pfx + "_i", pfx + "_n", pfx + "_ok", pfx + "_j"
    ws = lambda name: _cov_ws_cond(f"{s_}.byte({name}.to_u64()).to_i64()")
    wcond = lambda name: _cov_word_cond(f"{s_}.byte({name}.to_u64()).to_i64()")
    lines = [
        f"({{ let {s_}: str = ({ac}).clone()",
        f"    let {n_}: i64 = {s_}.len().to_i64()",
        f"    let {i_}: i64 = 0i64",
        f"    while {i_} < {n_} && {ws(i_)} {{ {i_} = {i_} + 1i64 }}",
        f"    let {ok_}: bool = false",
        f"    if {i_} + 4i64 <= {n_} && {_cov_lit_cond(s_, i_, 'Name')} {{",
        f"        {i_} = {i_} + 4i64",
        f"        let {j_}: i64 = {i_}",
        f"        while {j_} < {n_} && {ws(j_)} {{ {j_} = {j_} + 1i64 }}",
        f"        if {j_} > {i_} && {j_} + 5i64 <= {n_} && {_cov_lit_cond(s_, j_, 'Stmts')} {{",
        f"            {i_} = {j_} + 5i64",
        f"            {j_} = {i_}",
        f"            while {j_} < {n_} && {ws(j_)} {{ {j_} = {j_} + 1i64 }}",
        f"            if {j_} > {i_} && {j_} + 4i64 <= {n_} && {_cov_lit_cond(s_, j_, 'Miss')} {{",
        f"                {i_} = {j_} + 4i64",
        f"                {j_} = {i_}",
        f"                while {j_} < {n_} && {ws(j_)} {{ {j_} = {j_} + 1i64 }}",
        f"                if {j_} > {i_} && {j_} + 5i64 <= {n_} && {_cov_lit_cond(s_, j_, 'Cover')} {{",
        f"                    let {pfx}_e: i64 = {j_} + 5i64",
        f"                    if {pfx}_e == {n_} || !{wcond(f'{pfx}_e')} {{ {ok_} = true }}",
        f"                }}",
        f"            }}",
        f"        }}",
        f"    }}",
        f"    {ok_}\n}})",
    ]
    return "\n".join(lines), "bool"


def match_jest_cov_header(self, ac, pfx):
    s_ = pfx + "_s"
    i_, n_, ok_, k_ = pfx + "_i", pfx + "_n", pfx + "_ok", pfx + "_k"
    ws = lambda name: _cov_ws_cond(f"{s_}.byte({name}.to_u64()).to_i64()")
    lines = [
        f"({{ let {s_}: str = ({ac}).clone()",
        f"    let {n_}: i64 = {s_}.len().to_i64()",
        f"    let {i_}: i64 = 0i64",
        f"    while {i_} < {n_} && {ws(i_)} {{ {i_} = {i_} + 1i64 }}",
        f"    let {ok_}: bool = false",
        f"    if {i_} + 4i64 <= {n_} && {_cov_lit_cond(s_, i_, 'File')} {{",
        f"        {i_} = {i_} + 4i64",
        f"        while {i_} < {n_} && {ws(i_)} {{ {i_} = {i_} + 1i64 }}",
        f"        if {i_} < {n_} && {s_}.byte({i_}.to_u64()).to_i64() == 124i64 {{",
        f"            let {k_}: i64 = {i_} + 1i64",
        f"            while {k_} + 7i64 <= {n_} {{",
        f"                if {s_}.byte({k_}.to_u64()).to_i64() == 10i64 {{ break }}",
        f"                if {_cov_lit_cond(s_, k_, '% Stmts')} {{ {ok_} = true; break }}",
        f"                {k_} = {k_} + 1i64",
        f"            }}",
        f"        }}",
        f"    }}",
        f"    {ok_}\n}})",
    ]
    return "\n".join(lines), "bool"


MATCH_HANDLERS[r"^\s*Name\s+Stmts\s+Miss\s+Cover\b"] = match_pytest_cov_header
MATCH_HANDLERS[r"^\s*File\s*\|.*% Stmts"] = match_jest_cov_header
