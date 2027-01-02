"""Generated module: languages.go_const (split from blood_anything.py)."""
import ast
import re
from blood_anything_lib.languages.go import (tokenize_go)
from blood_anything_lib.languages.go_types import (strip_go_line_comment)


def go_const_literal(raw):
    raw = raw.strip().rstrip(",")
    if raw in ("true", "false"):
        return raw == "true"
    if raw.startswith("`") and raw.endswith("`") and len(raw) >= 2:
        return raw[1:-1]
    if raw.startswith('"') and raw.endswith('"') and len(raw) >= 2:
        try:
            return ast.literal_eval(raw)
        except (SyntaxError, ValueError):
            return None
    try:
        return int(raw, 0)
    except ValueError:
        pass
    try:
        return float(raw)
    except ValueError:
        return None


def go_balance_state(text):
    depth = 0
    quote = None
    in_escape = False
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            if quote == "`":
                if ch == "`":
                    quote = None
            elif in_escape:
                in_escape = False
            elif ch == "\\":
                in_escape = True
            elif ch == quote:
                quote = None
        else:
            if ch in ('"', "`"):
                quote = ch
            elif ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
        i += 1
    return depth, quote


def go_balance_delta(text):
    return go_balance_state(text)[0]


def go_gather_expr(lines, index, first):
    joined = first
    while True:
        depth, quote = go_balance_state(joined)
        if depth <= 0 and quote is None and not joined.endswith(("+", "-", "*", "/")):
            return joined, index + 1
        index += 1
        if index >= len(lines):
            return joined, index
        if quote == "`":
            joined = joined + "\n" + lines[index]
            continue
        nxt = strip_go_line_comment(lines[index]).strip()
        if not nxt:
            continue
        joined = joined + " " + nxt


def go_decl_candidates(text):
    lines = text.splitlines()
    out = []
    i = 0
    while i < len(lines):
        raw = strip_go_line_comment(lines[i]).strip()
        if not raw:
            i += 1
            continue
        if re.match(r"^(?:const|var)\s*\($", raw):
            is_const = raw.startswith("const")
            prev_raw = None
            iota_val = 0
            i += 1
            while i < len(lines):
                s = strip_go_line_comment(lines[i]).strip()
                if not s:
                    i += 1
                    continue
                if s.startswith(")"):
                    i += 1
                    break
                match = re.match(r"^([A-Za-z_]\w*)\s*(?:[^=]*?)\s*=\s*(.*)$", s)
                if match:
                    expr, i = go_gather_expr(lines, i, match.group(2))
                    if is_const:
                        prev_raw = expr
                        expr = re.sub(r"\biota\b", str(iota_val), expr)
                    out.append((match.group(1), expr))
                elif is_const and prev_raw is not None:
                    implicit = re.match(r"^([A-Za-z_]\w*)\b", s)
                    if implicit:
                        out.append((implicit.group(1), re.sub(r"\biota\b", str(iota_val), prev_raw)))
                    i += 1
                else:
                    i += 1
                    continue
                iota_val += 1
            continue
        match = re.match(r"^(?:const|var)\s+([A-Za-z_]\w*)\s*(?:[^=]*?)\s*=\s*(.*)$", raw)
        if match:
            expr, i = go_gather_expr(lines, i, match.group(2))
            out.append((match.group(1), expr))
            continue
        i += 1
    return out


class GoConstEval:
    def __init__(self, tokens, env, struct_fields=None):
        self.tokens = tokens
        self.i = 0
        self.env = env
        self.struct_fields = struct_fields or {}

    def peek(self):
        return self.tokens[self.i] if self.i < len(self.tokens) else (None, None)

    def next(self):
        token = self.peek()
        if token[0] is None:
            raise ValueError("unexpected end")
        self.i += 1
        return token

    def accept(self, kind, text):
        token = self.peek()
        if token == (kind, text):
            self.i += 1
            return True
        return False

    def expect(self, kind, text):
        if not self.accept(kind, text):
            raise ValueError("expected " + text)

    def add(self):
        left = self.term()
        while True:
            token = self.peek()
            if token not in (("op", "+"), ("op", "-"), ("op", "|"), ("op", "^")):
                return left
            self.i += 1
            right = self.term()
            if token[1] == "+" and isinstance(left, str) and isinstance(right, str):
                left = left + right
                continue
            if (isinstance(left, (int, float)) and isinstance(right, (int, float))
                    and not isinstance(left, bool) and not isinstance(right, bool)):
                if token[1] == "+":
                    left = left + right
                elif token[1] == "-":
                    left = left - right
                else:
                    if not (isinstance(left, int) and isinstance(right, int)):
                        raise ValueError("bitwise needs ints")
                    left = (left | right) if token[1] == "|" else (left ^ right)
                continue
            raise ValueError("bad concat")

    def term(self):
        left = self.unary()
        while True:
            token = self.peek()
            if token not in (("op", "*"), ("op", "/"), ("op", "%"), ("op", "<<"), ("op", ">>"), ("op", "&")):
                return left
            self.i += 1
            right = self.unary()
            if not (isinstance(left, (int, float)) and isinstance(right, (int, float))
                    and not isinstance(left, bool) and not isinstance(right, bool)):
                raise ValueError("bad arithmetic")
            if token[1] == "*":
                left = left * right
            elif token[1] == "/":
                if right == 0:
                    raise ValueError("divide by zero")
                if isinstance(left, int) and isinstance(right, int):
                    left = (abs(left) // abs(right)) * (1 if (left >= 0) == (right >= 0) else -1)
                else:
                    left = left / right
            elif token[1] == "%":
                if not (isinstance(left, int) and isinstance(right, int)) or right == 0:
                    raise ValueError("bad modulo")
                left = left - (abs(left) // abs(right)) * abs(right) * (1 if (left >= 0) == (right >= 0) else -1)
            else:
                if not (isinstance(left, int) and isinstance(right, int)) or right < 0:
                    raise ValueError("bad shift/bitand")
                if token[1] == "<<":
                    left = left << right
                elif token[1] == ">>":
                    left = left >> right
                else:
                    left = left & right

    def unary(self):
        if self.accept("op", "-"):
            value = self.unary()
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return -value
            raise ValueError("bad negation")
        if self.accept("op", "+"):
            return self.unary()
        return self.atom()

    def atom(self):
        kind, text = self.next()
        if kind == "str":
            if text.startswith("`"):
                return text[1:-1]
            return ast.literal_eval(text)
        if kind == "num":
            cleaned = text.replace("_", "")
            low = cleaned.lower()
            if low.startswith("0x"):
                if "." in low or "p" in low:
                    return float.fromhex(cleaned)
                return int(cleaned, 16)
            if low.startswith(("0b", "0o")):
                return int(cleaned, 0)
            try:
                if re.search(r"[.eE]", cleaned):
                    return float(cleaned)
                return int(cleaned, 10)
            except ValueError:
                return float(cleaned)
        if kind == "id" and text == "struct" and self.accept("op", "{"):
            depth = 1
            while depth > 0:
                tk, tt = self.next()
                if tk is None:
                    raise ValueError("unterminated struct type")
                if tt == "{":
                    depth += 1
                elif tt == "}":
                    depth -= 1
            self.expect("op", "{")
            out = {}
            while not self.accept("op", "}"):
                fk, fname = self.next()
                if fk != "id":
                    raise ValueError("struct literal field")
                self.expect("op", ":")
                out[fname] = self.add()
                if self.accept("op", ","):
                    continue
                self.expect("op", "}")
                break
            return out
        if kind == "id" and text == "append" and self.accept("op", "("):
            base = self.add()
            if not isinstance(base, list):
                raise ValueError("append base")
            out = list(base)
            while self.accept("op", ","):
                item = self.add()
                if self.accept("op", "..."):
                    if not isinstance(item, list):
                        raise ValueError("append spread")
                    out.extend(item)
                else:
                    out.append(item)
            self.expect("op", ")")
            return out
        if kind == "id" and text != "map":
            if text == "true":
                return True
            if text == "false":
                return False
            if self.peek() == ("op", "."):
                parts = [text]
                while self.accept("op", "."):
                    k, member = self.next()
                    if k != "id":
                        raise ValueError("qualified name")
                    parts.append(member)
                qualified = ".".join(parts)
                if qualified in self.env:
                    return self.env[qualified]
                if text == "http":
                    from blood_anything_lib.languages.go import GO_HTTP_CONSTANTS
                    if parts[-1] in GO_HTTP_CONSTANTS:
                        return GO_HTTP_CONSTANTS[parts[-1]]
                raise ValueError("unknown " + qualified)
            if text in self.env:
                return self.env[text]
            raise ValueError("unknown " + text)
        if kind == "op" and text == "[":
            if self.accept("op", "]"):
                pass
            elif self.accept("op", "..."):
                self.expect("op", "]")
            elif self.accept("op", "."):
                self.expect("op", ".")
                self.expect("op", ".")
                self.expect("op", "]")
            else:
                while self.peek()[0] == "num":
                    self.next()
                self.expect("op", "]")
            while self.peek() == ("op", "["):
                self.next()
                while self.peek()[0] is not None and self.peek() != ("op", "]"):
                    self.next()
                self.expect("op", "]")
            tkind, tname = self.next()
            named_fields = self.struct_fields.get(tname) if tkind == "id" else None
            if tkind != "id" or (tname not in ("string", "bool", "int", "int64", "float64", "byte", "uint8", "rune") and named_fields is None):
                raise ValueError("bad slice type")
            if self.peek() == ("op", "("):
                self.next()
                value = self.add()
                self.expect("op", ")")
                if tname in ("byte", "uint8") and isinstance(value, str):
                    return value.encode("utf-8")
                if tname in ("byte", "uint8", "int", "int64", "rune") and isinstance(value, int):
                    return value
                raise ValueError("bad slice conversion")
            self.expect("op", "{")
            items = []
            while not self.accept("op", "}"):
                item = self.add()
                if tname in ("byte", "uint8"):
                    if not isinstance(item, int) or isinstance(item, bool):
                        raise ValueError("bad byte element")
                if named_fields is not None:
                    if isinstance(item, list) and len(item) == len(named_fields):
                        item = dict(zip(named_fields, item))
                    elif not isinstance(item, dict):
                        raise ValueError("bad struct slice element")
                items.append(item)
                if self.accept("op", ","):
                    continue
                self.expect("op", "}")
                break
            return items
        if kind == "id" and text == "map":
            self.expect("op", "[")
            kkind, kname = self.next()
            if kkind != "id":
                raise ValueError("map key type")
            self.expect("op", "]")
            vkind, vname = self.next()
            nested_map = False
            if vkind == "op" and vname == "[":
                self.expect("op", "]")
                ek, en = self.next()
                if ek != "id":
                    raise ValueError("map slice value type")
                vname = "[]" + en
            elif vkind != "id":
                raise ValueError("map value type")
            elif vname == "map" and self.accept("op", "["):
                depth = 1
                while True:
                    nk, nt = self.peek()
                    if nt is None:
                        raise ValueError("map nested type")
                    if nt == "[":
                        depth += 1
                        self.next()
                        continue
                    if nt == "]":
                        depth -= 1
                        self.next()
                        continue
                    if nt == "{" and depth == 0:
                        break
                    self.next()
                nested_map = True
            self.expect("op", "{")
            out = {}
            while not self.accept("op", "}"):
                key = self.atom()
                if not isinstance(key, str) and not (isinstance(key, int) and not isinstance(key, bool)):
                    raise ValueError("map key")
                self.expect("op", ":")
                if nested_map and self.accept("op", "{"):
                    inner = {}
                    while not self.accept("op", "}"):
                        ikey = self.atom()
                        if not isinstance(ikey, str):
                            raise ValueError("nested map key")
                        self.expect("op", ":")
                        inner[ikey] = self.add()
                        if self.accept("op", ","):
                            continue
                        self.expect("op", "}")
                        break
                    value = inner
                else:
                    value = self.add()
                out[key] = value
                if self.accept("op", ","):
                    continue
                self.expect("op", "}")
                break
            return out
        if kind == "op" and text == "{":
            fielded = self.peek()[0] == "id" and self.i + 1 < len(self.tokens) and self.tokens[self.i + 1] == ("op", ":")
            if fielded:
                out = {}
                while True:
                    if self.accept("op", "}"):
                        break
                    fk, fname = self.next()
                    if fk != "id":
                        raise ValueError("struct field name")
                    self.expect("op", ":")
                    start = self.i
                    try:
                        value = self.add()
                        if fname not in out:
                            out[fname] = value
                    except Exception:
                        self.i = start
                        depth = 0
                        while self.i < len(self.tokens):
                            tk, tt = self.peek()
                            if depth == 0 and tt in (",", "}"):
                                break
                            if tt in ("(", "[", "{"):
                                depth += 1
                            elif tt in (")", "]", "}"):
                                depth -= 1
                            self.next()
                    if self.accept("op", ","):
                        continue
                    self.expect("op", "}")
                    break
                return out
            items = []
            while not self.accept("op", "}"):
                items.append(self.add())
                if self.accept("op", ","):
                    continue
                self.expect("op", "}")
                break
            return items
        raise ValueError("bad atom")


def go_const_eval(expr, env, struct_fields=None):
    expr = re.sub(r'envOr\(\s*"(?:\\.|[^"\\])*"\s*,\s*("(?:\\.|[^"\\])*")\s*\)', r'\1', expr)
    must_compile = re.fullmatch(r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*\.MustCompile\(\s*(`[^`]*`|"(?:\\.|[^"\\])*")\s*\)', expr.strip())
    if must_compile:
        raw = must_compile.group(1)
        if raw.startswith("`"):
            return raw[1:-1]
        try:
            return ast.literal_eval(raw)
        except (SyntaxError, ValueError):
            return None
    iife_set = re.fullmatch(
        r'func\(\)\s+map\[string\]bool\s*\{\s*\w+\s*:=\s*make\(.*?\)\s*'
        r'for\s+_,\s*(\w+)\s*:=\s*range\s+([A-Za-z_]\w*)\s*\{\s*\w+\[\1\]\s*=\s*true\s*\}\s*'
        r'return\s+\w+\s*\}\(\)',
        expr.strip(), re.S,
    )
    if iife_set:
        source = env.get(iife_set.group(2))
        if isinstance(source, list) and all(isinstance(x, str) for x in source):
            return {x: True for x in source}
        return None
    must_parse = re.fullmatch(r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*\.MustParse\(\s*("(?:\\.|[^"\\])*")\s*\)', expr.strip())
    if must_parse:
        try:
            return ast.literal_eval(must_parse.group(1))
        except (SyntaxError, ValueError):
            return None
    try:
        tokens = tokenize_go(expr)
    except Exception:
        return None
    if not tokens:
        return None
    parser = GoConstEval(tokens, env, struct_fields=struct_fields)
    try:
        value = parser.add()
        if parser.i != len(tokens):
            return None
        if isinstance(value, list) and not value:
            return None
        if isinstance(value, dict) and not value:
            return None
        return value
    except Exception:
        return None


def go_struct_fields(text):
    struct_fields = {}
    for m in re.finditer(r"(?:^|\n)\s*type\s+([A-Za-z_]\w*)\s+struct\s*\{([^}]*)\}", text):
        fields = []
        for line in m.group(2).splitlines():
            fm = re.match(r"\s*([A-Za-z_]\w*)\s+", line)
            if fm:
                fields.append(fm.group(1))
        if fields:
            struct_fields[m.group(1)] = fields
    return struct_fields


def go_source_constants(text, base=None):
    env = dict(base or {})
    struct_fields = go_struct_fields(text)
    decls = go_decl_candidates(text)
    for _pass in range(4):
        changed = False
        for name, expr in decls:
            if name in env:
                continue
            value = go_const_eval(expr, env, struct_fields=struct_fields)
            if value is not None:
                env[name] = value
                changed = True
        if not changed:
            break
    return env
