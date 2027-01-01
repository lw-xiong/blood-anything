"""Generated module: languages.rust (split from blood_anything.py)."""
import ast
import re
from blood_anything_lib.languages.js import (unescape_js_string)
from blood_anything_lib.languages.python import (UnsupportedDraft)


RUST_TOKEN_RE = re.compile(
    r"(?:(?P<skip>\s+|//[^\n]*)|(?P<num>\d+\.\d+|\d+)|(?P<str>\"(?:\\.|[^\"\\])*\")|(?P<id>[A-Za-z_]\w*)|(?P<op>==|!=|<=|>=|&&|\|\||\.\.=|\.\.|\+=|-=|\*=|/=|[+\-*/%<>!?:=(),;.{}\[\]]))"
)


def tokenize_rust(source):
    tokens = []
    index = 0
    while index < len(source):
        match = RUST_TOKEN_RE.match(source, index)
        if not match:
            raise UnsupportedDraft(f"unsupported Rust token near {source[index:index + 12]!r}")
        kind = match.lastgroup
        text = match.group(kind)
        if kind != "skip":
            tokens.append((kind, text))
        index = match.end()
    return tokens


def find_rust_function(project, info):
    source = (project / info["file"]).read_text(errors="replace")
    for match in re.finditer(r"(?m)^\s*(?:pub\s+)?(?:async\s+)?fn\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*(?:->\s*([^{]+?))?\s*\{", source):
        if match.group(1) != info["func"] and match.group(1).lower() != str(info["func"]).lower():
            continue
        params = []
        for part in match.group(2).split(","):
            part = part.strip()
            if not part:
                continue
            if part.startswith("&") or part.startswith("self") or "self" == part:
                raise UnsupportedDraft("Rust methods are unsupported")
            part = re.sub(r"^mut\s+", "", part)
            if ":" not in part:
                raise UnsupportedDraft("unsupported Rust parameter list")
            params.append(part.split(":", 1)[0].strip())
        start = match.end() - 1
        depth = 0
        quote = None
        i = start
        while i < len(source):
            ch = source[i]
            if quote:
                if ch == "\\" and quote != "'":
                    i += 2
                    continue
                if ch == quote:
                    quote = None
            elif ch in ('"', "'"):
                quote = ch
            elif ch == "/" and i + 1 < len(source) and source[i + 1] == "/":
                newline = source.find("\n", i)
                i = len(source) if newline < 0 else newline
                continue
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return params, source[start + 1:i]
            i += 1
        raise UnsupportedDraft("unterminated Rust function")
    raise UnsupportedDraft("Rust function not found")


class RustParser:
    def __init__(self, source, param_map):
        self.tokens = tokenize_rust(source)
        self.i = 0
        self.param_map = param_map

    def peek(self):
        return self.tokens[self.i] if self.i < len(self.tokens) else (None, None)

    def next(self):
        token = self.peek()
        self.i += 1
        return token

    def accept(self, value):
        kind, text = self.peek()
        if text == value and kind in ("op", "id"):
            self.i += 1
            return True
        return False

    def expect(self, value):
        if not self.accept(value):
            raise UnsupportedDraft(f"expected {value} in Rust body")

    def skip_seps(self):
        while self.accept(";"):
            pass

    def program(self):
        stmts = []
        while True:
            self.skip_seps()
            if self.i >= len(self.tokens):
                return stmts
            stmt = self.statement()
            if stmt is not None:
                stmts.append(stmt)

    def block_items(self):
        stmts = []
        while True:
            self.skip_seps()
            if self.accept("}"):
                if not stmts:
                    raise UnsupportedDraft("empty Rust block")
                return stmts
            if self.i >= len(self.tokens):
                raise UnsupportedDraft("unterminated Rust block")
            stmt = self.statement()
            if stmt is not None:
                stmts.append(stmt)

    def if_statement(self):
        cond = self.expression()
        self.expect("{")
        body = self.block_items()
        orelse = []
        if self.accept("else"):
            if self.accept("if"):
                orelse = [self.if_statement()]
            else:
                self.expect("{")
                orelse = self.block_items()
        return ast.If(test=cond, body=body, orelse=orelse)

    def statement(self):
        if self.accept("return"):
            expr = self.expression()
            self.accept(";")
            return ast.Return(value=expr)
        if self.accept("let"):
            self.accept("mut")
            kind, name = self.next()
            if kind != "id":
                raise UnsupportedDraft("bad Rust let declaration")
            if self.accept(":"):
                while self.peek()[1] not in ("=", ";", None):
                    self.next()
            self.expect("=")
            expr = self.expression()
            self.accept(";")
            target = self.param_map.get(name, name)
            return ast.Assign(targets=[ast.Name(id=target, ctx=ast.Store())], value=expr)
        if self.accept("for"):
            return self.for_statement()
        if self.accept("break"):
            self.accept(";")
            return ast.Break()
        if self.accept("continue"):
            self.accept(";")
            return ast.Continue()
        if self.accept("while"):
            cond = self.expression()
            self.expect("{")
            body = self.block_items()
            return ast.While(test=cond, body=body, orelse=[])
        if self.accept("if"):
            return self.if_statement()
        kind, first = self.peek()
        if kind == "id" and first in ("loop", "match", "struct", "enum", "impl"):
            raise UnsupportedDraft("unsupported Rust statement")
        expr = self.expression()
        if isinstance(expr, ast.Name):
            if self.accept("="):
                rhs = self.expression()
                self.accept(";")
                return ast.Assign(targets=[ast.Name(id=expr.id, ctx=ast.Store())], value=rhs)
            for token, op in (("+=", ast.Add), ("-=", ast.Sub), ("*=", ast.Mult)):
                if self.accept(token):
                    rhs = self.expression()
                    self.accept(";")
                    return ast.AugAssign(target=ast.Name(id=expr.id, ctx=ast.Store()), op=op(), value=rhs)
        if self.accept(";"):
            return ast.Expr(value=expr)
        return ast.Return(value=expr)

    def for_statement(self):
        kind, var = self.next()
        if kind != "id":
            raise UnsupportedDraft("bad Rust loop variable")
        self.expect("in")
        start = self.expression()
        target = self.param_map.get(var, var)
        if self.accept("..="):
            stop = self.expression()
            stop = ast.BinOp(left=stop, op=ast.Add(), right=ast.Constant(value=1))
            self.expect("{")
            body = self.block_items()
            return ast.For(target=ast.Name(id=target, ctx=ast.Store()), iter=ast.Call(func=ast.Name(id="range", ctx=ast.Load()), args=[start, stop], keywords=[]), body=body)
        if self.accept(".."):
            stop = self.expression()
            self.expect("{")
            body = self.block_items()
            return ast.For(target=ast.Name(id=target, ctx=ast.Store()), iter=ast.Call(func=ast.Name(id="range", ctx=ast.Load()), args=[start, stop], keywords=[]), body=body)
        self.expect("{")
        body = self.block_items()
        return ast.For(target=ast.Name(id=target, ctx=ast.Store()), iter=start, body=body)

    def expression(self):
        return self.logical_or()

    def logical_or(self):
        left = self.logical_and()
        while self.accept("||"):
            left = ast.BoolOp(op=ast.Or(), values=[left, self.logical_and()])
        return left

    def logical_and(self):
        left = self.equality()
        while self.accept("&&"):
            left = ast.BoolOp(op=ast.And(), values=[left, self.equality()])
        return left

    def equality(self):
        left = self.comparison()
        while True:
            if self.accept("=="):
                left = ast.Compare(left=left, ops=[ast.Eq()], comparators=[self.comparison()])
            elif self.accept("!="):
                left = ast.Compare(left=left, ops=[ast.NotEq()], comparators=[self.comparison()])
            else:
                return left

    def comparison(self):
        left = self.additive()
        while True:
            if self.accept("<"):
                left = ast.Compare(left=left, ops=[ast.Lt()], comparators=[self.additive()])
            elif self.accept("<="):
                left = ast.Compare(left=left, ops=[ast.LtE()], comparators=[self.additive()])
            elif self.accept(">"):
                left = ast.Compare(left=left, ops=[ast.Gt()], comparators=[self.additive()])
            elif self.accept(">="):
                left = ast.Compare(left=left, ops=[ast.GtE()], comparators=[self.additive()])
            else:
                return left

    def additive(self):
        left = self.multiplicative()
        while True:
            if self.accept("+"):
                left = ast.BinOp(left=left, op=ast.Add(), right=self.multiplicative())
            elif self.accept("-"):
                left = ast.BinOp(left=left, op=ast.Sub(), right=self.multiplicative())
            else:
                return left

    def multiplicative(self):
        left = self.unary()
        while True:
            if self.accept("*"):
                left = ast.BinOp(left=left, op=ast.Mult(), right=self.unary())
            elif self.accept("/"):
                left = ast.BinOp(left=left, op=ast.Div(), right=self.unary())
            elif self.accept("%"):
                left = ast.BinOp(left=left, op=ast.Mod(), right=self.unary())
            else:
                return left

    def unary(self):
        if self.accept("!"):
            return ast.UnaryOp(op=ast.Not(), operand=self.unary())
        if self.accept("-"):
            return ast.UnaryOp(op=ast.USub(), operand=self.unary())
        if self.accept("+"):
            return ast.UnaryOp(op=ast.UAdd(), operand=self.unary())
        return self.postfix()

    def postfix(self):
        node = self.primary()
        while True:
            if self.accept("."):
                kind, name = self.next()
                if kind != "id":
                    raise UnsupportedDraft("bad Rust method")
                if name == "len" and self.accept("(") and self.accept(")"):
                    node = ast.Call(func=ast.Name(id="__rust_len", ctx=ast.Load()), args=[node], keywords=[])
                    continue
                if name == "sqrt" and self.accept("(") and self.accept(")"):
                    node = ast.Call(func=ast.Name(id="sqrt", ctx=ast.Load()), args=[node], keywords=[])
                    continue
                if name == "powf" and self.peek()[1] == "(":
                    values = self.args()
                    if len(values) != 1:
                        raise UnsupportedDraft("unsupported Rust powf")
                    node = ast.BinOp(left=node, op=ast.Pow(), right=values[0])
                    continue
                if name == "powi" and self.peek()[1] == "(":
                    values = self.args()
                    if len(values) != 1 or not (isinstance(values[0], ast.Constant) and isinstance(values[0].value, int)):
                        raise UnsupportedDraft("unsupported Rust powi")
                    node = ast.BinOp(left=node, op=ast.Pow(), right=ast.Constant(value=float(values[0].value)))
                    continue
                if name in ("sin", "cos", "tan", "exp", "ln", "log2") and self.accept("(") and self.accept(")"):
                    node = ast.Call(func=ast.Name(id=name, ctx=ast.Load()), args=[node], keywords=[])
                    continue
                if name == "atan2" and self.peek()[1] == "(":
                    values = self.args()
                    if len(values) != 1:
                        raise UnsupportedDraft("unsupported Rust atan2")
                    node = ast.Call(func=ast.Name(id="atan2", ctx=ast.Load()), args=[node, values[0]], keywords=[])
                    continue
                if name == "recip" and self.accept("(") and self.accept(")"):
                    node = ast.BinOp(left=ast.Constant(value=1.0), op=ast.Div(), right=node)
                    continue
                if name == "trunc" and self.accept("(") and self.accept(")"):
                    inner = ast.Call(func=ast.Name(id="trunc", ctx=ast.Load()), args=[node], keywords=[])
                    node = ast.Call(func=ast.Name(id="float", ctx=ast.Load()), args=[inner], keywords=[])
                    continue
                if name == "fract" and self.accept("(") and self.accept(")"):
                    inner = ast.Call(func=ast.Name(id="trunc", ctx=ast.Load()), args=[node], keywords=[])
                    truncated = ast.Call(func=ast.Name(id="float", ctx=ast.Load()), args=[inner], keywords=[])
                    node = ast.BinOp(left=node, op=ast.Sub(), right=truncated)
                    continue
                if name in ("abs", "floor", "ceil") and self.accept("(") and self.accept(")"):
                    call = ast.Call(func=ast.Name(id=name, ctx=ast.Load()), args=[node], keywords=[])
                    if name in ("floor", "ceil"):
                        node = ast.Call(func=ast.Name(id="float", ctx=ast.Load()), args=[call], keywords=[])
                    else:
                        node = call
                    continue
                if name in ("max", "min") and self.peek()[1] == "(":
                    values = self.args()
                    if len(values) != 1:
                        raise UnsupportedDraft("unsupported Rust max/min")
                    node = ast.Call(func=ast.Name(id=name, ctx=ast.Load()), args=[node, values[0]], keywords=[])
                    continue
                if name == "clamp" and self.peek()[1] == "(":
                    values = self.args()
                    if len(values) != 2:
                        raise UnsupportedDraft("unsupported Rust clamp")
                    inner = ast.Call(func=ast.Name(id="min", ctx=ast.Load()), args=[node, values[1]], keywords=[])
                    node = ast.Call(func=ast.Name(id="max", ctx=ast.Load()), args=[values[0], inner], keywords=[])
                    continue
                if name == "repeat" and self.peek()[1] == "(":
                    values = self.args()
                    if len(values) != 1:
                        raise UnsupportedDraft("unsupported Rust repeat")
                    node = ast.BinOp(left=node, op=ast.Mult(), right=values[0])
                    continue
                if name == "chars" and self.accept("(") and self.accept(")"):
                    self.expect(".")
                    kind, method = self.next()
                    self.expect("(")
                    self.expect(")")
                    if kind != "id" or method != "count":
                        raise UnsupportedDraft("unsupported Rust chars method")
                    node = ast.Call(func=ast.Name(id="len", ctx=ast.Load()), args=[node], keywords=[])
                    continue
                if name in ("trim", "trim_start", "trim_end", "to_uppercase", "to_lowercase", "to_ascii_uppercase", "to_ascii_lowercase", "to_string", "clone", "as_str", "to_owned") and self.accept("(") and self.accept(")"):
                    if name in ("to_string", "clone", "as_str", "to_owned"):
                        continue
                    mapped = {"trim": "strip", "trim_start": "lstrip", "trim_end": "rstrip", "to_uppercase": "upper", "to_lowercase": "lower", "to_ascii_uppercase": "upper", "to_ascii_lowercase": "lower"}[name]
                    node = ast.Call(func=ast.Attribute(value=node, attr=mapped, ctx=ast.Load()), args=[], keywords=[])
                    continue
                if name == "is_empty" and self.peek()[1] == "(":
                    values = self.args()
                    if values:
                        raise UnsupportedDraft("unsupported Rust is_empty arguments")
                    node = ast.Call(func=ast.Name(id="__rust_is_empty", ctx=ast.Load()), args=[node], keywords=[])
                    continue
                if name in ("starts_with", "ends_with", "contains", "replace") and self.peek()[1] == "(":
                    values = self.args()
                    mapped = {"starts_with": "startswith", "ends_with": "endswith", "contains": "contains", "replace": "replace"}[name]
                    node = ast.Call(func=ast.Attribute(value=node, attr=mapped, ctx=ast.Load()), args=values, keywords=[])
                    continue
                if name in ("iter", "into_iter") and self.peek()[1] == "(":
                    values = self.args()
                    if values:
                        raise UnsupportedDraft("unsupported Rust iter arguments")
                    continue
                if name == "join" and self.peek()[1] == "(":
                    values = self.args()
                    if len(values) != 1:
                        raise UnsupportedDraft("unsupported Rust join")
                    node = ast.Call(func=ast.Attribute(value=values[0], attr="join", ctx=ast.Load()), args=[node], keywords=[])
                    continue
                if name == "push" and self.peek()[1] == "(":
                    values = self.args()
                    if len(values) != 1:
                        raise UnsupportedDraft("unsupported Rust push arguments")
                    node = ast.Call(func=ast.Attribute(value=node, attr="append", ctx=ast.Load()), args=values, keywords=[])
                    continue
                if name == "split_whitespace" and self.peek()[1] == "(":
                    values = self.args()
                    if values:
                        raise UnsupportedDraft("unsupported Rust split_whitespace arguments")
                    node = ast.Call(func=ast.Name(id="__rust_words", ctx=ast.Load()), args=[node], keywords=[])
                    continue
                if name == "count" and self.peek()[1] == "(":
                    values = self.args()
                    if values:
                        raise UnsupportedDraft("unsupported Rust count arguments")
                    node = ast.Call(func=ast.Name(id="len", ctx=ast.Load()), args=[node], keywords=[])
                    continue
                raise UnsupportedDraft("unsupported Rust method")
            if self.accept("as"):
                kind, _type = self.next()
                if kind != "id":
                    raise UnsupportedDraft("bad Rust cast")
                continue
            break
        return node

    def args(self):
        self.expect("(")
        values = []
        if not self.accept(")"):
            while True:
                values.append(self.expression())
                if self.accept(")"):
                    break
                self.expect(",")
        return values

    def primary(self):
        kind, tok = self.next()
        if kind == "num":
            if "." in tok:
                return ast.Constant(value=float(tok))
            return ast.Constant(value=int(tok))
        if kind == "str":
            return ast.Constant(value=unescape_js_string(tok))
        if kind == "id":
            if tok == "true":
                return ast.Constant(value=True)
            if tok == "false":
                return ast.Constant(value=False)
            if tok == "vec" and self.accept("!"):
                self.expect("[")
                values = []
                if not self.accept("]"):
                    while True:
                        values.append(self.expression())
                        if self.accept("]"):
                            break
                        self.expect(",")
                return ast.List(elts=values, ctx=ast.Load())
            if tok in ("Vec", "String") and self.i + 1 < len(self.tokens) and self.tokens[self.i][1] == ":" and self.tokens[self.i + 1][1] == ":":
                self.i += 2
                _, member = self.next()
                if tok == "Vec" and member in ("new", "default"):
                    self.expect("(")
                    self.expect(")")
                    return ast.List(elts=[], ctx=ast.Load())
                if tok == "Vec" and member == "from":
                    self.expect("(")
                    value = self.expression()
                    self.expect(")")
                    return value
                if tok == "Vec" and member == "with_capacity":
                    self.expect("(")
                    self.expression()
                    self.expect(")")
                    return ast.List(elts=[], ctx=ast.Load())
                if tok == "String" and member == "from":
                    self.expect("(")
                    value = self.expression()
                    self.expect(")")
                    return value
                if tok == "String" and member in ("new", "default"):
                    self.expect("(")
                    self.expect(")")
                    return ast.Constant(value="")
                if tok == "String" and member == "with_capacity":
                    self.expect("(")
                    self.expression()
                    self.expect(")")
                    return ast.Constant(value="")
                raise UnsupportedDraft(f"unsupported Rust {tok}::{member}")
            if tok in ("min", "max") and self.peek()[1] == "(":
                return ast.Call(func=ast.Name(id=tok, ctx=ast.Load()), args=self.args(), keywords=[])
            return ast.Name(id=self.param_map.get(tok, tok), ctx=ast.Load())
        if tok == "(":
            expr = self.expression()
            self.expect(")")
            return expr
        if tok == "[":
            values = []
            if not self.accept("]"):
                while True:
                    values.append(self.expression())
                    if self.accept("]"):
                        break
                    self.expect(",")
            return ast.List(elts=values, ctx=ast.Load())
        raise UnsupportedDraft("unsupported Rust expression")
