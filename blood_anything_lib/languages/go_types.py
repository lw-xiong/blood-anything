"""Generated module: languages.go_types (split from blood_anything.py)."""
import re


def go_snake(name):
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def parse_go_params(raw):
    parts = [part.strip() for part in raw.split(",") if part.strip()]
    out = []
    pending = None
    for part in reversed(parts):
        bits = part.split(None, 1)
        if len(bits) == 2:
            name, pending = bits[0].strip(), bits[1].strip()
            out.append((name, pending))
        else:
            name = bits[0]
            if pending is None:
                raise ValueError("unsupported Go parameter list")
            out.append((name, pending))
    out.reverse()
    return out


def go_blood_type(gotype, named=None):
    gotype = gotype.strip()
    if gotype.startswith("*"):
        inner = go_blood_type(gotype[1:], named)
        if isinstance(inner, str) and (inner in ("i64", "f64", "bool", "str", "time", "json") or inner.startswith(("struct{", "list<", "map<", "option<", "tuple<"))):
            return f"option<{inner}>"
        return None
    scalars = {"int": "i64", "int8": "i64", "int16": "i64", "int32": "i64", "int64": "i64",
               "uint": "i64", "uint8": "i64", "uint16": "i64", "uint32": "i64", "uint64": "i64",
               "uintptr": "i64", "float32": "f64", "float64": "f64", "string": "str", "bool": "bool",
               "byte": "i64", "rune": "i64"}
    if gotype in scalars:
        return scalars[gotype]
    if gotype in ("[]byte", "[]uint8") or re.match(r"^\[\d+\](byte|uint8)$", gotype):
        return "bytes"
    if gotype.startswith("[]"):
        inner = go_blood_type(gotype[2:], named)
        if isinstance(inner, str) and (inner in ("i64", "f64", "str", "bool") or inner.startswith(("list<", "map<"))):
            return f"list<{inner}>"
        return None
    array_match = re.fullmatch(r"\[(\d+)\](.+)", gotype)
    if array_match:
        inner = go_blood_type(array_match.group(2), named)
        if isinstance(inner, str) and (inner in ("i64", "f64", "str", "bool") or inner.startswith(("list<", "map<"))):
            return f"list<{inner}>"
        return None
    if gotype.startswith("map[string]"):
        inner = go_blood_type(gotype[len("map[string]"):], named)
        if isinstance(inner, str) and (inner in ("i64", "f64", "str", "bool") or inner.startswith(("list<", "map<"))):
            return f"map<str, {inner}>"
        return None
    if named and gotype in named:
        return named[gotype]
    return None


def go_split_types(raw):
    parts, depth, start = [], 0, 0
    for index, ch in enumerate(raw):
        if ch in "<([":
            depth += 1
        elif ch in ">)]":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(raw[start:index].strip())
            start = index + 1
    tail = raw[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def go_return_blood_type(returns, named=None):
    returns = returns.strip()
    if not returns:
        return None
    if returns.startswith("(") and returns.endswith(")"):
        inner = returns[1:-1]
        candidates = []
        try:
            params = parse_go_params(inner)
            if params:
                candidates = [(gotype, False) for _, gotype in params]
        except ValueError:
            pass
        if not candidates:
            for part in go_split_types(inner):
                bits = part.split()
                if len(bits) == 2:
                    part = bits[1]
                candidates.append((part, True))
        parts = []
        for gotype, _ in candidates:
            mapped = go_blood_type(gotype, named)
            if mapped is None:
                return None
            parts.append(mapped)
        if len(parts) < 2 or any("tuple<" in part for part in parts):
            return None
        return "tuple<" + ", ".join(parts) + ">"
    return go_blood_type(returns, named)


def go_named_types(project, rel_file):
    base = (project / rel_file).parent
    named = {}
    try:
        paths = sorted(base.glob("*.go"))
    except OSError:
        return named
    decls = []
    for path in paths:
        if path.name.endswith("_test.go"):
            continue
        try:
            text = path.read_text(errors="replace")
        except OSError:
            continue
        for match in re.finditer(r"(?m)^\s*type\s+([A-Za-z_]\w*)\s*(=)?\s*([^\n{]+)\s*$", text):
            decls.append((match.group(1), match.group(3).strip()))
        for block in re.finditer(r"(?m)^\s*type\s*\((.*?)^\s*\)", text, re.S):
            for line in block.group(1).splitlines():
                line = strip_go_line_comment(line).strip()
                match = re.match(r"^([A-Za-z_]\w*)\s*(=)?\s*([^\n]+)$", line)
                if match:
                    decls.append((match.group(1), match.group(3).strip()))
    for _pass in range(3):
        changed = False
        for name, underlying in decls:
            if name in named:
                continue
            mapped = go_blood_type(underlying, named)
            if mapped is not None:
                named[name] = mapped
                changed = True
        if not changed:
            break
    return named


def strip_go_line_comment(line):
    out = []
    quote = None
    i = 0
    while i < len(line):
        ch = line[i]
        if quote:
            out.append(ch)
            if quote == "`":
                if ch == "`":
                    quote = None
            elif ch == "\\" and i + 1 < len(line):
                out.append(line[i + 1])
                i += 2
                continue
            elif ch == quote:
                quote = None
        else:
            if ch in ('"', "`"):
                quote = ch
                out.append(ch)
            elif ch == "/" and i + 1 < len(line) and line[i + 1] == "/":
                break
            else:
                out.append(ch)
        i += 1
    return "".join(out)
