"""Generated module: languages.js (split from blood_anything.py)."""
import ast
import re
from blood_anything_lib.languages.python import (UnsupportedDraft)


JS_TOKEN_RE = re.compile(
    r"\s*(?:(?P<num>\d+\.\d+|\d+)|(?P<str>\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*')|(?P<tpl>`(?:\\.|[^`\\])*`)|(?P<id>[A-Za-z_$][\w$]*)|(?P<op>===|!==|==|!=|<=|>=|&&|\|\||=>|\+\+|--|\+=|-=|\*=|/=|[+\-*/%<>!?:=(),;.{}&|[\]]))"
)


def parse_js_template(raw, param_map):
    body = raw[1:-1]
    values = []
    text = []
    escapes = {"n": "\n", "r": "\r", "t": "\t", "\\": "\\", "`": "`", "$": "$"}
    index = 0
    while index < len(body):
        ch = body[index]
        if ch == "\\":
            if index + 1 >= len(body) or body[index + 1] not in escapes:
                raise UnsupportedDraft("unsupported template escape")
            text.append(escapes[body[index + 1]])
            index += 2
            continue
        if ch == "$" and index + 1 < len(body) and body[index + 1] == "{":
            if text:
                values.append(ast.Constant(value="".join(text)))
                text = []
            depth = 1
            scan = index + 2
            while scan < len(body) and depth:
                if body[scan] == "{":
                    depth += 1
                elif body[scan] == "}":
                    depth -= 1
                scan += 1
            if depth:
                raise UnsupportedDraft("unterminated template expression")
            parser = JsParser(body[index + 2:scan - 1], param_map)
            expr = parser.expression()
            if parser.i != len(parser.tokens):
                raise UnsupportedDraft("unsupported template expression")
            values.append(ast.FormattedValue(value=expr, conversion=-1, format_spec=None))
            index = scan
            continue
        text.append(ch)
        index += 1
    if text:
        values.append(ast.Constant(value="".join(text)))
    if not values:
        values.append(ast.Constant(value=""))
    return ast.JoinedStr(values=values)


def tokenize_js(source):
    tokens = []
    index = 0
    while index < len(source):
        if source[index].isspace():
            index += 1
            continue
        if source.startswith("//", index):
            newline = source.find("\n", index)
            index = len(source) if newline < 0 else newline + 1
            continue
        match = JS_TOKEN_RE.match(source, index)
        if not match:
            raise UnsupportedDraft(f"unsupported JS token near {source[index:index + 12]!r}")
        kind = match.lastgroup
        tokens.append((kind, match.group(kind)))
        index = match.end()
    return tokens


def unescape_js_string(raw):
    quote = raw[0]
    body = raw[1:-1]
    out = []
    i = 0
    escapes = {"n": "\n", "r": "\r", "t": "\t", "\\": "\\", "'": "'", '"': '"', "0": "\0", "a": "\a", "b": "\b", "f": "\f", "v": "\v"}
    while i < len(body):
        ch = body[i]
        if ch == "\\":
            if i + 1 >= len(body):
                raise UnsupportedDraft("bad string escape")
            nxt = body[i + 1]
            if nxt in escapes:
                out.append(escapes[nxt])
                i += 2
                continue
            if nxt in ("x", "u"):
                width = 2 if nxt == "x" else 4
                digits = body[i + 2:i + 2 + width]
                if len(digits) == width and all(c in "0123456789abcdefABCDEF" for c in digits):
                    out.append(chr(int(digits, 16)))
                    i += 2 + width
                    continue
            raise UnsupportedDraft("unsupported string escape")
        out.append(ch)
        i += 1
    return "".join(out)


class JsParser:
    def __init__(self, source, param_map):
        self.tokens = tokenize_js(source)
        self.i = 0
        self.param_map = param_map

    def peek(self):
        return self.tokens[self.i] if self.i < len(self.tokens) else (None, None)

    def next(self):
        tok = self.peek()
        self.i += 1
        return tok

    def accept(self, value):
        kind, tok = self.peek()
        if tok == value and kind in ("op", "id"):
            self.i += 1
            return True
        return False

    def expect(self, value):
        if not self.accept(value):
            raise UnsupportedDraft(f"expected {value} in JS body")

    def statement(self):
        if self.accept(";"):
            return ast.Pass()
        if self.accept("return"):
            if self.accept(";"):
                return ast.Return(value=None)
            expr = self.expression()
            self.accept(";")
            return ast.Return(value=expr)
        if self.accept("let") or self.accept("const") or self.accept("var"):
            kind, name = self.next()
            if kind != "id":
                raise UnsupportedDraft("bad JS declaration")
            self.expect("=")
            expr = self.expression()
            self.accept(";")
            return ast.Assign(targets=[ast.Name(id=self.param_map.get(name, name), ctx=ast.Store())], value=expr)
        if self.accept("if"):
            return self.if_statement()
        if self.accept("for"):
            return self.for_statement()
        if self.accept("while"):
            self.expect("(")
            cond = self.expression()
            self.expect(")")
            body = self.branch()
            return ast.While(test=cond, body=body, orelse=[])
        if self.accept("break"):
            self.accept(";")
            return ast.Break()
        if self.accept("continue"):
            self.accept(";")
            return ast.Continue()
        kind, name = self.peek()
        if kind == "id":
            self.next()
            if self.accept("="):
                expr = self.expression()
                self.accept(";")
                return ast.Assign(targets=[ast.Name(id=self.param_map.get(name, name), ctx=ast.Store())], value=expr)
            aug = {"+=": ast.Add, "-=": ast.Sub, "*=": ast.Mult, "/=": ast.Div}
            for token, op in aug.items():
                if self.accept(token):
                    expr = self.expression()
                    self.accept(";")
                    if token == "/=":
                        raise UnsupportedDraft("unsupported JS augmented division")
                    return ast.AugAssign(target=ast.Name(id=self.param_map.get(name, name), ctx=ast.Store()), op=op(), value=expr)
            if self.accept("++"):
                self.accept(";")
                return ast.AugAssign(target=ast.Name(id=self.param_map.get(name, name), ctx=ast.Store()), op=ast.Add(), value=ast.Constant(value=1))
            if self.accept("--"):
                self.accept(";")
                return ast.AugAssign(target=ast.Name(id=self.param_map.get(name, name), ctx=ast.Store()), op=ast.Sub(), value=ast.Constant(value=1))
            if self.accept("."):
                kind2, method = self.next()
                if kind2 != "id" or method != "push":
                    raise UnsupportedDraft("unsupported JS method statement")
                self.expect("(")
                value = self.expression()
                self.expect(")")
                self.accept(";")
                return ast.Expr(value=ast.Call(func=ast.Attribute(value=ast.Name(id=self.param_map.get(name, name), ctx=ast.Load()), attr="append", ctx=ast.Load()), args=[value], keywords=[]))
            raise UnsupportedDraft("unsupported JS statement")
        raise UnsupportedDraft("unsupported JS statement")

    def if_statement(self):
        self.expect("(")
        cond = self.expression()
        self.expect(")")
        body = self.branch()
        orelse = []
        if self.accept("else"):
            if self.accept("if"):
                orelse = [self.if_statement()]
            else:
                orelse = self.branch()
        return ast.If(test=cond, body=body, orelse=orelse)

    def for_statement(self):
        self.expect("(")
        if self.accept("let") or self.accept("const") or self.accept("var"):
            kind, name = self.next()
            if kind != "id":
                raise UnsupportedDraft("bad JS loop variable")
            if self.accept("of"):
                iter_expr = self.expression()
                self.expect(")")
                body = self.branch()
                target = self.param_map.get(name, name)
                return ast.For(target=ast.Name(id=target, ctx=ast.Store()), iter=iter_expr, body=body)
            if not self.accept("="):
                raise UnsupportedDraft("unsupported JS for loop")
            start = self.expression()
            self.expect(";")
            cond = self.expression()
            self.expect(";")
            pkind, post = self.next()
            if pkind != "id" or post != name or not self.accept("++"):
                raise UnsupportedDraft("unsupported JS for post statement")
            self.expect(")")
            target = self.param_map.get(name, name)
            if not (isinstance(cond, ast.Compare) and len(cond.ops) == 1 and isinstance(cond.ops[0], (ast.Lt, ast.LtE)) and isinstance(cond.left, ast.Name) and cond.left.id == target):
                raise UnsupportedDraft("unsupported JS for condition")
            stop = cond.comparators[0]
            if isinstance(cond.ops[0], ast.LtE):
                stop = ast.BinOp(left=stop, op=ast.Add(), right=ast.Constant(value=1))
            body = self.branch()
            return ast.For(target=ast.Name(id=target, ctx=ast.Store()), iter=ast.Call(func=ast.Name(id="range", ctx=ast.Load()), args=[start, stop], keywords=[]), body=body)
        raise UnsupportedDraft("unsupported JS for loop")

    def branch(self):
        if self.accept("{"):
            stmts = []
            while not self.accept("}"):
                if self.i >= len(self.tokens):
                    raise UnsupportedDraft("unterminated JS block")
                stmts.append(self.statement())
            return stmts
        return [self.statement()]

    def program(self):
        stmts = []
        while self.i < len(self.tokens):
            if self.accept(";"):
                continue
            stmts.append(self.statement())
        return stmts

    def expression(self):
        return self.conditional()

    def conditional(self):
        cond = self.logical_or()
        if self.accept("?"):
            a = self.expression()
            self.expect(":")
            b = self.expression()
            return ast.IfExp(test=cond, body=a, orelse=b)
        return cond

    def logical_or(self):
        left = self.logical_and()
        while self.accept("||"):
            right = self.logical_and()
            left = ast.BoolOp(op=ast.Or(), values=[left, right])
        return left

    def logical_and(self):
        left = self.equality()
        while self.accept("&&"):
            right = self.equality()
            left = ast.BoolOp(op=ast.And(), values=[left, right])
        return left

    def equality(self):
        left = self.comparison()
        while True:
            if self.accept("==") or self.accept("==="):
                left = ast.Compare(left=left, ops=[ast.Eq()], comparators=[self.comparison()])
            elif self.accept("!=") or self.accept("!=="):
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

    def postfix(self):
        node = self.primary()
        while True:
            if self.accept("."):
                kind, name = self.next()
                if kind != "id":
                    raise UnsupportedDraft("bad JS member access")
                if name == "length":
                    node = ast.Call(func=ast.Name(id="len", ctx=ast.Load()), args=[node], keywords=[])
                    continue
                if name in ("trim", "trimStart", "trimEnd", "startsWith", "endsWith", "replace", "removeprefix", "removesuffix", "toUpperCase", "toLowerCase", "split"):
                    mapped = {"trim": "strip", "trimStart": "lstrip", "trimEnd": "rstrip", "startsWith": "startswith", "endsWith": "endswith", "replace": "replace", "removeprefix": "removeprefix", "removesuffix": "removesuffix", "toUpperCase": "upper", "toLowerCase": "lower", "split": "split"}[name]
                    values = self.args()
                    node = ast.Call(func=ast.Attribute(value=node, attr=mapped, ctx=ast.Load()), args=values, keywords=[])
                    continue
                if name == "push":
                    values = self.args()
                    node = ast.Call(func=ast.Attribute(value=node, attr="append", ctx=ast.Load()), args=values, keywords=[])
                    continue
                if name == "includes":
                    values = self.args()
                    node = ast.Call(func=ast.Attribute(value=node, attr="contains", ctx=ast.Load()), args=values, keywords=[])
                    continue
                if name == "join":
                    values = self.args()
                    if len(values) != 1:
                        raise UnsupportedDraft("unsupported JS join")
                    node = ast.Call(func=ast.Attribute(value=values[0], attr="join", ctx=ast.Load()), args=[node], keywords=[])
                    continue
                if name == "reverse" and self.peek()[1] == "(":
                    values = self.args()
                    if values:
                        raise UnsupportedDraft("unsupported JS reverse arguments")
                    reversed_call = ast.Call(func=ast.Name(id="reversed", ctx=ast.Load()), args=[node], keywords=[])
                    node = ast.Call(func=ast.Name(id="list", ctx=ast.Load()), args=[reversed_call], keywords=[])
                    continue
                if name == "find":
                    values = self.args()
                    if len(values) != 1:
                        raise UnsupportedDraft("unsupported JS find")
                    node = ast.Call(func=ast.Attribute(value=node, attr="find", ctx=ast.Load()), args=values, keywords=[])
                    continue
                raise UnsupportedDraft(f"unsupported JS method {name}")
            if self.accept("["):
                index = self.expression()
                self.expect("]")
                node = ast.Subscript(value=node, slice=index, ctx=ast.Load())
                continue
            break
        if self.accept("("):
            values = []
            if not self.accept(")"):
                while True:
                    values.append(self.expression())
                    if self.accept(")"):
                        break
                    self.expect(",")
            if isinstance(node, ast.Name) and node.id in ("abs", "min", "max", "__lua_len", "__cpp_len", "float"):
                node = ast.Call(func=ast.Name(id=node.id, ctx=ast.Load()), args=values, keywords=[])
            else:
                raise UnsupportedDraft("unsupported JS call")
        return node

    def primary(self):
        kind, tok = self.next()
        if kind == "num":
            if "." in tok:
                return ast.Constant(value=float(tok))
            return ast.Constant(value=int(tok))
        if kind == "str":
            return ast.Constant(value=unescape_js_string(tok))
        if kind == "tpl":
            return parse_js_template(tok, self.param_map)
        if kind == "id":
            if tok == "true":
                return ast.Constant(value=True)
            if tok == "false":
                return ast.Constant(value=False)
            if tok == "String":
                self.expect("(")
                value = self.expression()
                self.expect(")")
                return ast.Call(func=ast.Name(id="str", ctx=ast.Load()), args=[value], keywords=[])
            if tok == "Number":
                self.expect("(")
                value = self.expression()
                self.expect(")")
                return value
            if tok == "Math":
                self.expect(".")
                kind2, op = self.next()
                if kind2 != "id" or op not in ("abs", "min", "max", "floor", "ceil", "sqrt", "trunc", "pow", "signum", "hypot", "sin", "cos", "tan", "exp", "log", "log2", "atan2"):
                    raise UnsupportedDraft(f"unsupported Math.{op}")
                values = self.args()
                if op == "log":
                    op = "ln"
                if op == "pow":
                    if len(values) != 2:
                        raise UnsupportedDraft("unsupported Math.pow")
                    return ast.BinOp(left=values[0], op=ast.Pow(), right=values[1])
                if op == "signum":
                    if len(values) != 1:
                        raise UnsupportedDraft("unsupported Math.signum")
                    x = values[0]
                    gt = ast.Compare(left=x, ops=[ast.Gt()], comparators=[ast.Constant(value=0.0)])
                    lt = ast.Compare(left=x, ops=[ast.Lt()], comparators=[ast.Constant(value=0.0)])
                    return ast.IfExp(test=gt, body=ast.Constant(value=1.0), orelse=ast.IfExp(test=lt, body=ast.Constant(value=-1.0), orelse=ast.Constant(value=0.0)))
                if op == "hypot":
                    if len(values) != 2:
                        raise UnsupportedDraft("unsupported Math.hypot")
                    x, y = values
                    sqx = ast.BinOp(left=x, op=ast.Mult(), right=x)
                    sqy = ast.BinOp(left=y, op=ast.Mult(), right=y)
                    return ast.Call(func=ast.Name(id="sqrt", ctx=ast.Load()), args=[ast.BinOp(left=sqx, op=ast.Add(), right=sqy)], keywords=[])
                return ast.Call(func=ast.Name(id=op, ctx=ast.Load()), args=values, keywords=[])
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
        if tok == "{":
            keys = []
            values = []
            if not self.accept("}"):
                while True:
                    key_kind, key_tok = self.next()
                    if key_kind == "str":
                        key_name = unescape_js_string(key_tok)
                    elif key_kind == "id":
                        key_name = key_tok
                    else:
                        raise UnsupportedDraft("unsupported JS object key")
                    self.expect(":")
                    keys.append(ast.Constant(value=key_name))
                    values.append(self.expression())
                    if self.accept("}"):
                        break
                    self.expect(",")
            return ast.Dict(keys=keys, values=values)
        raise UnsupportedDraft("unsupported JS expression")


def find_js_function(project, info):
    source = (project / info["file"]).read_text(errors="replace")
    name = re.escape(info["func"])
    func_match = re.search(rf"export\s+(?:async\s+)?function\s+{name}\s*\(([^)]*)\)\s*(?::\s*[^{{]+)?\s*\{{", source)
    if func_match:
        params = [p.strip().split("=")[0].split(":")[0].strip() for p in func_match.group(1).split(",") if p.strip()]
        start = func_match.end() - 1
        depth = 0
        for index in range(start, len(source)):
            ch = source[index]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return params, source[start + 1:index]
        raise UnsupportedDraft("unterminated JS function")
    arrow_match = re.search(rf"export\s+(?:const|let|var)\s+{name}\s*=\s*(?:async\s*)?\(([^)]*)\)\s*(?::\s*[^=]+?)?=>\s*", source)
    if arrow_match:
        params = [p.strip().split("=")[0].split(":")[0].strip() for p in arrow_match.group(1).split(",") if p.strip()]
        rest = source[arrow_match.end():].lstrip()
        if rest.startswith("{"):
            start = source.find("{", arrow_match.end())
            depth = 0
            for index in range(start, len(source)):
                ch = source[index]
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        return params, source[start + 1:index]
            raise UnsupportedDraft("unterminated JS arrow body")
        end = source.find(";", arrow_match.end())
        if end < 0:
            end = len(source)
        return params, "return " + source[arrow_match.end():end].strip()
    raise UnsupportedDraft("JS function not found")
