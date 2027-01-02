"""Generated module: languages.go (split from blood_anything.py)."""
import ast
import copy
import re
import subprocess
from pathlib import Path
from blood_anything_lib.languages.go_types import (go_blood_type, parse_go_params)
from blood_anything_lib.languages.js import (unescape_js_string)
from blood_anything_lib.languages.python import (UnsupportedDraft, signed_int_literal)


_GO_TOOLCHAIN_VERSION = None


# shortcut: runtime.Version bakes the host Go toolchain string; regenerate after Go upgrades
def go_toolchain_version():
    global _GO_TOOLCHAIN_VERSION
    if _GO_TOOLCHAIN_VERSION is None:
        try:
            proc = subprocess.run(["go", "env", "GOVERSION"], capture_output=True, text=True, timeout=10)
            _GO_TOOLCHAIN_VERSION = proc.stdout.strip() if proc.returncode == 0 else ""
        except (OSError, subprocess.SubprocessError):
            _GO_TOOLCHAIN_VERSION = ""
    if not _GO_TOOLCHAIN_VERSION:
        raise UnsupportedDraft("unsupported runtime.Version")
    return _GO_TOOLCHAIN_VERSION


def parse_go_param_names(raw):
    parts = [part.strip() for part in raw.split(",") if part.strip()]
    names = []
    pending = None
    for part in reversed(parts):
        bits = part.split(None, 1)
        if len(bits) == 2:
            name, pending = bits[0].strip(), bits[1].strip()
            names.append(name)
        else:
            name = bits[0]
            if pending is None:
                raise UnsupportedDraft("unsupported Go parameter list")
            names.append(name)
    names.reverse()
    return names


def go_named_result_decls(returns):
    text = returns.strip()
    if not (text.startswith("(") and text.endswith(")")):
        return []
    inner = text[1:-1].strip()
    if not inner:
        return []
    parts = []
    depth = 0
    start = 0
    for idx, ch in enumerate(inner):
        if ch in "[({\"":
            depth += 1
        elif ch in "])}":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(inner[start:idx].strip())
            start = idx + 1
    parts.append(inner[start:].strip())
    if not any(" " in part for part in parts):
        return []
    pending = []
    decls = []
    simple_types = {"string", "bool", "int", "int8", "int16", "int32", "int64", "uint", "uint8", "uint16",
                    "uint32", "uint64", "byte", "rune", "float32", "float64", "uintptr"}
    for part in parts:
        bits = part.split(None, 1)
        if len(bits) == 1:
            pending.append(bits[0])
            continue
        names = pending + [bits[0]]
        type_text = bits[1].strip()
        pending = []
        if type_text in simple_types or type_text.startswith(("[]", "map[", "[")):
            for name in names:
                decls.append((name, type_text))
    return decls


def find_go_function(project, info):
    source = (project / info["file"]).read_text(errors="replace")
    for match in re.finditer(r"(?m)^\s*func\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*([^{]*)\{", source):
        normalize = lambda text: re.sub(r"[^a-z0-9]", "", str(text).lower())
        if normalize(match.group(1)) != normalize(info["func"]):
            continue
        returns = match.group(3).strip()
        params = parse_go_param_names(match.group(2))
        start = match.end() - 1
        depth = 0
        quote = None
        i = start
        while i < len(source):
            ch = source[i]
            if quote:
                if ch == "\\" and quote != "`":
                    i += 2
                    continue
                if ch == quote:
                    quote = None
            elif ch in ('"', "`", "'"):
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
                    body = source[start + 1:i]
                    named = go_named_result_decls(returns)
                    bare_return = bool(re.search(r"\breturn\s*(?:;|\n|\}|$)", body, re.M))
                    decls = [name for name, type_text in named
                             if bare_return or re.search(r"\b" + re.escape(name) + r"\b", body)]
                    if decls:
                        prefix = "".join(f"var {name} {type_text};\n" for name, type_text in named
                                         if name in decls)
                        body = prefix + body
                    return params, body, [name for name, _ in named]
            i += 1
        raise UnsupportedDraft("unterminated Go function")
    raise UnsupportedDraft("Go function not found")


GO_TOKEN_RE = re.compile(
    r"(?:(?P<nl>\n)|(?P<skip>[ \t\r]+|//[^\n]*)|(?P<num>0[xX][0-9a-fA-F_]+|\d[\d_]*\.\d[\d_]*(?:[eE][+-]?\d+)?|\d[\d_]*[eE][+-]?\d+|\d[\d_]*)|(?P<str>\"(?:\\.|[^\"\\])*\"|`[^`]*`)|(?P<rune>'(?:\\.|[^'\\])*')|(?P<id>[A-Za-z_]\w*)|(?P<op>\.\.\.|\+\+|--|:=|==|!=|<=|>=|&&|\|\||<<|>>|\+=|-=|\*=|/=|[+\-*/%<>!?:=(),;.\[\]{}&|^]))"
)


GO_KEYWORDS = {
    "break", "case", "chan", "const", "continue", "default", "defer", "else", "fallthrough",
    "for", "func", "go", "goto", "if", "import", "interface", "map", "package", "range",
    "return", "select", "struct", "switch", "type", "var",
}


def tokenize_go(source):
    tokens = []
    index = 0
    depth = 0
    while index < len(source):
        match = GO_TOKEN_RE.match(source, index)
        if not match:
            raise UnsupportedDraft(f"unsupported Go token near {source[index:index + 12]!r}")
        kind = match.lastgroup
        text = match.group(kind)
        if kind == "skip":
            pass
        elif kind == "nl":
            if depth == 0 and tokens and tokens[-1][1] != ";":
                prev_kind, prev_text = tokens[-1]
                if (
                    prev_kind in ("num", "str")
                    or (prev_kind == "id" and prev_text not in GO_KEYWORDS)
                    or prev_text in (")", "]", "}", "++", "--", "break", "continue", "fallthrough", "return")
                ):
                    tokens.append(("op", ";"))
        elif kind == "rune":
            inner = text[1:-1]
            if inner.startswith("\\"):
                esc = inner[1:]
                if len(esc) == 1 and esc in "nrt\\'\"abfv":
                    inner = {"n": "\n", "r": "\r", "t": "\t", "\\": "\\", "'": "'", "\"": "\"",
                             "a": "\a", "b": "\b", "f": "\f", "v": "\v"}[esc]
                elif esc.startswith("x") and len(esc) == 3:
                    inner = chr(int(esc[1:], 16))
                elif esc.startswith("u") and len(esc) == 5:
                    inner = chr(int(esc[1:], 16))
                elif esc.startswith("U") and len(esc) == 9:
                    inner = chr(int(esc[1:], 16))
                elif len(esc) == 3 and all(ch in "01234567" for ch in esc):
                    inner = chr(int(esc, 8))
            if len(inner) != 1:
                raise UnsupportedDraft("unsupported Go rune literal")
            tokens.append(("num", str(ord(inner))))
        else:
            tokens.append((kind, text))
            if kind == "op" and text in "([":
                depth += 1
            elif kind == "op" and text in ")]":
                depth = max(0, depth - 1)
        index = match.end()
    return tokens


GO_HTTP_CONSTANTS = {
    'MethodGet': 'GET', 'MethodHead': 'HEAD', 'MethodPost': 'POST', 'MethodPut': 'PUT',
    'MethodPatch': 'PATCH', 'MethodDelete': 'DELETE', 'MethodConnect': 'CONNECT', 'MethodOptions': 'OPTIONS',
    'MethodTrace': 'TRACE', 'StatusContinue': 100, 'StatusSwitchingProtocols': 101, 'StatusProcessing': 102,
    'StatusEarlyHints': 103, 'StatusOK': 200, 'StatusCreated': 201, 'StatusAccepted': 202,
    'StatusNonAuthoritativeInfo': 203, 'StatusNoContent': 204, 'StatusResetContent': 205, 'StatusPartialContent': 206,
    'StatusMultiStatus': 207, 'StatusAlreadyReported': 208, 'StatusIMUsed': 226, 'StatusMultipleChoices': 300,
    'StatusMovedPermanently': 301, 'StatusFound': 302, 'StatusSeeOther': 303, 'StatusNotModified': 304,
    'StatusUseProxy': 305, 'StatusTemporaryRedirect': 307, 'StatusPermanentRedirect': 308, 'StatusBadRequest': 400,
    'StatusUnauthorized': 401, 'StatusPaymentRequired': 402, 'StatusForbidden': 403, 'StatusNotFound': 404,
    'StatusMethodNotAllowed': 405, 'StatusNotAcceptable': 406, 'StatusProxyAuthRequired': 407, 'StatusRequestTimeout': 408,
    'StatusConflict': 409, 'StatusGone': 410, 'StatusLengthRequired': 411, 'StatusPreconditionFailed': 412,
    'StatusRequestEntityTooLarge': 413, 'StatusRequestURITooLong': 414, 'StatusUnsupportedMediaType': 415, 'StatusRequestedRangeNotSatisfiable': 416,
    'StatusExpectationFailed': 417, 'StatusTeapot': 418, 'StatusMisdirectedRequest': 421, 'StatusUnprocessableEntity': 422,
    'StatusLocked': 423, 'StatusFailedDependency': 424, 'StatusTooEarly': 425, 'StatusUpgradeRequired': 426,
    'StatusPreconditionRequired': 428, 'StatusTooManyRequests': 429, 'StatusRequestHeaderFieldsTooLarge': 431, 'StatusUnavailableForLegalReasons': 451,
    'StatusInternalServerError': 500, 'StatusNotImplemented': 501, 'StatusBadGateway': 502, 'StatusServiceUnavailable': 503,
    'StatusGatewayTimeout': 504, 'StatusHTTPVersionNotSupported': 505, 'StatusVariantAlsoNegotiates': 506, 'StatusInsufficientStorage': 507,
    'StatusLoopDetected': 508, 'StatusNotExtended': 510, 'StatusNetworkAuthenticationRequired': 511,
}


_GO_STRUCT_DEF_CACHE = {}


def go_project_struct_defs(project):
    key = str(Path(project).resolve()) if "Path" in globals() else str(project)
    cached = _GO_STRUCT_DEF_CACHE.get(key)
    if cached is not None:
        return cached
    result = {}
    try:
        paths = sorted(Path(project).rglob("*.go"))
    except OSError:
        paths = []
    for path in paths:
        if path.name.endswith("_test.go"):
            continue
        try:
            text = path.read_text(errors="replace")
        except OSError:
            continue
        if "struct" not in text or "type " not in text:
            continue
        try:
            tokens = tokenize_go(text)
        except UnsupportedDraft:
            continue
        for idx in range(len(tokens) - 3):
            if tokens[idx][1] != "type" or tokens[idx + 1][0] != "id":
                continue
            name = tokens[idx + 1][1]
            if tokens[idx + 2][1] == "struct":
                parser = GoParser.__new__(GoParser)
                parser.tokens = tokens
                parser.i = idx + 2
                try:
                    fields = parser.parse_struct_fields()
                except UnsupportedDraft:
                    continue
                result[name] = fields
            elif tokens[idx + 2][1] == "=" and tokens[idx + 3][1] == "struct":
                parser = GoParser.__new__(GoParser)
                parser.tokens = tokens
                parser.i = idx + 3
                try:
                    fields = parser.parse_struct_fields()
                except UnsupportedDraft:
                    continue
                result[name] = fields
    _GO_STRUCT_DEF_CACHE[key] = result
    return result


_GO_FUNC_ALIAS_CACHE = {}


def go_project_func_aliases(project):
    key = str(Path(project).resolve())
    cached = _GO_FUNC_ALIAS_CACHE.get(key)
    if cached is not None:
        return cached
    aliases = {}
    direct = {
        "os.UserHomeDir": "__go_user_home_dir",
        "os.Getenv": "__go_getenv",
        "os.LookupEnv": "__go_lookup_env",
        "os.Geteuid": "__go_geteuid",
        "exec.LookPath": "__go_look_path",
    }
    try:
        paths = sorted(Path(project).rglob("*.go"))
    except OSError:
        paths = []
    for path in paths:
        if path.name.endswith("_test.go"):
            continue
        try:
            text = path.read_text(errors="replace")
        except OSError:
            continue
        for match in re.finditer(r"(?m)^\s*(?:var\s+)?([A-Za-z_]\w*)\s*=\s*([A-Za-z_]\w*)\.([A-Za-z_]\w*)\s*(?://[^\n]*)?$", text):
            target = f"{match.group(2)}.{match.group(3)}"
            if target in direct:
                aliases[match.group(1)] = direct[target]
        for match in re.finditer(r"(?m)^\s*(?:var\s+)?([A-Za-z_]\w*)\s*=\s*func\b", text):
            tail = text[match.end():match.end() + 600]
            if "exec.LookPath" in tail and "return path" in tail:
                aliases[match.group(1)] = "__go_look_path_str"
            elif "os.Stat" in tail and "IsDir" in tail:
                aliases[match.group(1)] = "__go_is_dir"
    _GO_FUNC_ALIAS_CACHE[key] = aliases
    return aliases


class GoParser:
    def __init__(self, source, param_map, struct_defs=None, func_aliases=None, named_maps=None, named_results=None):
        self.tokens = tokenize_go(source)
        self.i = 0
        self.param_map = param_map
        self.builder_vars = set()
        self.replacers = {}
        self.hashers = {}
        self.closures = {}
        self.json_vars = {}
        self.json_list_vars = {}
        self.ptr_vars = {}
        self.named_structs = dict(struct_defs or {})
        self.func_aliases = dict(func_aliases or {})
        self.named_maps = dict(named_maps or {})
        self.named_results = list(named_results or [])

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
            raise UnsupportedDraft(f"expected {value} in Go body")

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
            if isinstance(stmt, list):
                stmts.extend(stmt)
            else:
                stmts.append(stmt)

    def block(self):
        self.expect("{")
        stmts = []
        while True:
            self.skip_seps()
            if self.accept("}"):
                return stmts
            if self.i >= len(self.tokens):
                raise UnsupportedDraft("unterminated Go block")
            stmt = self.statement()
            if isinstance(stmt, list):
                stmts.extend(stmt)
            else:
                stmts.append(stmt)

    def has_if_init(self):
        depth = 0
        for kind, text in self.tokens[self.i:]:
            if text in ("(", "["):
                depth += 1
            elif text in (")", "]"):
                depth -= 1
            elif depth == 0 and text == "{":
                return False
            elif depth == 0 and text == ";":
                return True
        return False

    def if_statement(self):
        init = None
        if self.has_if_init():
            init = self.statement()
        cond = self.expression()
        body = self.block()
        orelse = []
        self.skip_seps()
        if self.accept("else"):
            self.skip_seps()
            if self.accept("if"):
                nested = self.if_statement()
                orelse = nested if isinstance(nested, list) else [nested]
            else:
                orelse = self.block()
        node = ast.If(test=cond, body=body, orelse=orelse)
        if init is None:
            return node
        prelude = init if isinstance(init, list) else [init]
        return prelude + [node]

    def for_statement(self):
        kind, first = self.peek()
        if kind == "id" and first == "range" and self.tokens[self.i + 1][1] != ":=" and self.tokens[self.i + 1][1] != "=":
            self.next()
            iter_expr = self.expression()
            body = self.block()
            return ast.For(target=ast.Name(id="_", ctx=ast.Store()), iter=ast.Call(func=ast.Name(id="range", ctx=ast.Load()), args=[ast.Constant(value=0), iter_expr], keywords=[]), body=body)
        if kind == "id" and first == "_":
            self.next()
            self.expect(",")
            kind, var = self.next()
            if kind != "id":
                raise UnsupportedDraft("bad Go range loop")
            self.expect(":=")
            self.expect("range")
            iter_expr = self.expression()
            target = self.param_map.get(var, var)
            json_list_fields = None
            if isinstance(iter_expr, ast.Name) and iter_expr.id in getattr(self, "json_list_vars", {}):
                json_list_fields = self.json_list_vars[iter_expr.id]
                self.json_vars[target] = json_list_fields
            ptr_elem = getattr(iter_expr, "_ptr_elem", None)
            if ptr_elem is not None:
                self.ptr_vars[target] = ptr_elem
            body = self.block()
            if json_list_fields is not None:
                self.json_vars.pop(target, None)
            if ptr_elem is not None:
                self.ptr_vars.pop(target, None)
            return ast.For(target=ast.Name(id=target, ctx=ast.Store()), iter=ast.Call(func=ast.Name(id="__go_values", ctx=ast.Load()), args=[iter_expr], keywords=[]), body=body)
        if kind == "id" and first != "_":
            save = self.i
            self.next()
            if self.accept(","):
                kind2, var = self.next()
                if kind2 == "id" and self.accept(":=") and self.accept("range"):
                    iter_expr = self.expression()
                    body = self.block()
                    target = ast.Tuple(elts=[
                        ast.Name(id=self.param_map.get(first, first), ctx=ast.Store()),
                        ast.Name(id=self.param_map.get(var, var), ctx=ast.Store()),
                    ], ctx=ast.Store())
                    return ast.For(target=target, iter=ast.Call(func=ast.Name(id="__go_pairs", ctx=ast.Load()), args=[iter_expr], keywords=[]), body=body)
                self.i = save
            elif self.accept(":="):
                if self.accept("range"):
                    iter_expr = self.expression()
                    body = self.block()
                    target = self.param_map.get(first, first)
                    return ast.For(target=ast.Name(id=target, ctx=ast.Store()), iter=ast.Call(func=ast.Name(id="__go_keys", ctx=ast.Load()), args=[iter_expr], keywords=[]), body=body)
                self.i = save
            else:
                self.i = save
        if first == "{":
            body = self.block()
            return ast.While(test=ast.Constant(value=True), body=body, orelse=[])
        kind, name = self.next()
        if kind != "id":
            raise UnsupportedDraft("unsupported Go for loop")
        if not self.accept(":="):
            self.i -= 1
            cond = self.expression()
            body = self.block()
            return ast.While(test=cond, body=body, orelse=[])
        start = self.expression()
        self.expect(";")
        cond = self.expression()
        self.expect(";")
        expected_var = self.param_map.get(name, name)
        if self.peek() == ("op", "{"):
            body = self.block()
            init = ast.Assign(targets=[ast.Name(id=expected_var, ctx=ast.Store())], value=start)
            node = ast.Call(func=ast.Name(id="__go_for_init_while", ctx=ast.Load()), args=[], keywords=[])
            node.go_init = init
            node.go_while = ast.While(test=cond, body=body, orelse=[])
            return ast.Expr(value=node)
        pkind, post = self.next()
        if pkind != "id" or post != name:
            raise UnsupportedDraft("unsupported Go for post statement")
        if self.accept("++"):
            step = 1
        elif self.accept("--"):
            step = -1
        else:
            raise UnsupportedDraft("unsupported Go for post statement")
        body = self.block()
        simple = (
            isinstance(cond, ast.Compare)
            and len(cond.ops) == 1
            and isinstance(cond.left, ast.Name)
            and cond.left.id == expected_var
            and ((step > 0 and isinstance(cond.ops[0], (ast.Lt, ast.LtE))) or (step < 0 and isinstance(cond.ops[0], (ast.Gt, ast.GtE))))
        )
        if simple and any(
            isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == expected_var for t in node.targets)
            for node in ast.walk(ast.Module(body=body, type_ignores=[]))
        ):
            simple = False
        if not simple:
            if any(isinstance(node, ast.Continue) for node in ast.walk(ast.Module(body=body, type_ignores=[]))):
                raise UnsupportedDraft("unsupported Go for condition")
            delta = ast.Constant(value=1) if step > 0 else ast.Constant(value=-1)
            post_stmt = ast.Assign(
                targets=[ast.Name(id=expected_var, ctx=ast.Store())],
                value=ast.BinOp(left=ast.Name(id=expected_var, ctx=ast.Load()), op=ast.Add(), right=delta),
            )
            init = ast.Assign(targets=[ast.Name(id=expected_var, ctx=ast.Store())], value=start)
            node = ast.Call(func=ast.Name(id="__go_for_init_while", ctx=ast.Load()), args=[], keywords=[])
            node.go_init = init
            node.go_while = ast.While(test=cond, body=body + [post_stmt], orelse=[])
            return ast.Expr(value=node)
        if step > 0:
            stop = cond.comparators[0]
            if isinstance(cond.ops[0], ast.LtE):
                stop = ast.BinOp(left=stop, op=ast.Add(), right=ast.Constant(value=1))
            return ast.For(target=ast.Name(id=expected_var, ctx=ast.Store()), iter=ast.Call(func=ast.Name(id="range", ctx=ast.Load()), args=[start, stop], keywords=[]), body=body)
        stop = cond.comparators[0]
        if isinstance(cond.ops[0], ast.GtE):
            stop = ast.BinOp(left=stop, op=ast.Sub(), right=ast.Constant(value=1))
        return ast.For(target=ast.Name(id=expected_var, ctx=ast.Store()), iter=ast.Call(func=ast.Name(id="range", ctx=ast.Load()), args=[start, stop, ast.Constant(value=-1)], keywords=[]), body=body)

    def assignment_targets(self):
        targets = []
        while True:
            kind, name = self.peek()
            if kind != "id":
                return None
            self.next()
            node = ast.Name(id=self.param_map.get(name, name), ctx=ast.Store())
            while True:
                if self.accept("."):
                    k, attr = self.next()
                    if k != "id":
                        return None
                    node = ast.Attribute(value=node, attr=attr, ctx=ast.Store())
                elif self.accept("["):
                    index = self.expression()
                    self.expect("]")
                    node = ast.Subscript(value=node, slice=index, ctx=ast.Store())
                else:
                    break
            targets.append(node)
            if self.accept(","):
                continue
            break
        if self.accept(":=") or self.accept("="):
            return targets
        return None

    def case_body(self):
        stmts = []
        while True:
            self.skip_seps()
            if self.peek()[1] in ("case", "default", "}", None):
                return stmts
            stmt = self.statement()
            if isinstance(stmt, list):
                stmts.extend(stmt)
            else:
                stmts.append(stmt)

    def switch_statement(self):
        if (self.i + 1 < len(self.tokens) and self.peek()[0] == "id"
                and self.tokens[self.i + 1][1] == ":="):
            save = self.i
            _, var_name = self.next()
            self.next()
            try:
                scrutinee = self.expression()
            except UnsupportedDraft:
                self.i = save
                scrutinee = None
            if isinstance(scrutinee, ast.Call) and isinstance(scrutinee.func, ast.Name) and scrutinee.func.id == "__go_type_switch":
                self.expect("{")
                var = self.param_map.get(var_name, var_name)
                branches = []
                default_body = None
                while True:
                    self.skip_seps()
                    if self.accept("}"):
                        break
                    if self.accept("case"):
                        types = []
                        while True:
                            parts = []
                            depth = 0
                            while True:
                                k, tok = self.peek()
                                if tok is None:
                                    raise UnsupportedDraft("unterminated Go type switch case")
                                if depth == 0 and tok in (",", ":"):
                                    break
                                if tok in ("[", "("):
                                    depth += 1
                                elif tok in ("]", ")"):
                                    depth -= 1
                                parts.append(self.next()[1])
                            types.append("".join(parts))
                            if self.accept(","):
                                continue
                            self.expect(":")
                            break
                        branches.append((types, self.case_body()))
                    elif self.accept("default"):
                        self.expect(":")
                        default_body = self.case_body()
                    else:
                        raise UnsupportedDraft("unsupported Go switch")
                base = scrutinee.args[0]
                kind_map = {"string": "__go_string", "bool": "bool", "float64": "f64", "float32": "f64",
                            "int": "i64", "int64": "i64", "int32": "i64",
                            "map[string]any": "object", "map[string]interface{}": "object",
                            "[]any": "array", "[]interface{}": "array"}
                def replace_var(nodes, replacement):
                    class Replacer(ast.NodeTransformer):
                        def visit_Name(self, node):
                            if node.id == var and isinstance(node.ctx, ast.Load):
                                return copy.deepcopy(replacement)
                            return node
                    repl = Replacer()
                    out = []
                    for item in nodes:
                        out.append(ast.fix_missing_locations(repl.visit(copy.deepcopy(item))))
                    return out
                result = default_body or []
                for types, body in reversed(branches):
                    if len(types) != 1 or types[0] not in kind_map:
                        raise UnsupportedDraft("unsupported Go type switch case")
                    kind = kind_map[types[0]]
                    getter = ast.Call(func=ast.Name(id="__go_type_get", ctx=ast.Load()),
                                      args=[copy.deepcopy(base), ast.Constant(value=kind)], keywords=[])
                    test = ast.Call(func=ast.Name(id="__go_type_ok", ctx=ast.Load()),
                                    args=[copy.deepcopy(base), ast.Constant(value=kind)], keywords=[])
                    new_body = replace_var(body, getter)
                    result = [ast.If(test=test, body=new_body, orelse=result)]
                return result
            self.i = save
        init = None
        if self.has_if_init():
            init = self.statement()
        if self.accept("{"):
            tag = None
        else:
            tag = self.expression()
            self.expect("{")
        branches = []
        default_body = None
        while True:
            self.skip_seps()
            if self.accept("}"):
                break
            if self.accept("case"):
                cases = [self.expression()]
                while self.accept(","):
                    cases.append(self.expression())
                self.expect(":")
                branches.append((cases, self.case_body()))
            elif self.accept("default"):
                self.expect(":")
                default_body = self.case_body()
            else:
                raise UnsupportedDraft("unsupported Go switch")
        result = default_body
        for cases, body in reversed(branches):
            if tag is None:
                test = cases[0]
            else:
                test = ast.Compare(left=tag, ops=[ast.Eq()], comparators=[cases[0]])
            for case in cases[1:]:
                op = ast.Compare(left=tag, ops=[ast.Eq()], comparators=[case]) if tag is not None else case
                test = ast.BoolOp(op=ast.Or(), values=[test, op])
            result = [ast.If(test=test, body=body, orelse=result or [])]
        if result is None:
            node = ast.Pass()
        else:
            node = result[0] if len(result) == 1 else ast.If(test=ast.Constant(value=True), body=result, orelse=[])
        if init is None:
            return node
        prelude = init if isinstance(init, list) else [init]
        return prelude + [node]

    def statement(self):
        if self.accept("if"):
            return self.if_statement()
        if self.accept("for"):
            return self.for_statement()
        if self.accept("switch"):
            return self.switch_statement()
        if self.accept("return"):
            if self.peek()[1] in (";", "}", None):
                self.accept(";")
                if self.named_results:
                    values = [ast.Name(id=self.param_map.get(name, name), ctx=ast.Load())
                              for name in self.named_results]
                    return ast.Return(value=ast.Tuple(elts=values, ctx=ast.Load()))
                return ast.Return(value=None)
            expr = self.expression()
            if self.peek()[1] == ",":
                values = [expr]
                while self.accept(","):
                    values.append(self.expression())
                expr = ast.Tuple(elts=values, ctx=ast.Load())
            self.accept(";")
            return ast.Return(value=expr)
        if self.accept("break"):
            self.accept(";")
            return ast.Break()
        if self.accept("continue"):
            self.accept(";")
            return ast.Continue()
        if self.accept("defer"):
            depth = 0
            while True:
                kind, text = self.peek()
                if text is None:
                    break
                if depth == 0 and text in (";", "}"):
                    break
                if text in ("(", "[", "{"):
                    depth += 1
                elif text in (")", "]", "}"):
                    depth -= 1
                self.next()
            self.accept(";")
            return ast.Pass()
        if self.accept("const"):
            if self.accept("("):
                consts = []
                while not self.accept(")"):
                    kind, name = self.next()
                    if kind != "id":
                        raise UnsupportedDraft("bad Go const declaration")
                    self.type_string_until({"=", ";", "}"})
                    if not self.accept("="):
                        raise UnsupportedDraft("unsupported Go const declaration")
                    expr = self.expression()
                    self.accept(";")
                    consts.append(ast.Assign(targets=[ast.Name(id=self.param_map.get(name, name), ctx=ast.Store())], value=expr))
                self.accept(";")
                return consts
            kind, name = self.next()
            if kind != "id":
                raise UnsupportedDraft("bad Go const declaration")
            self.type_string_until({"=", ";", "}"})
            if not self.accept("="):
                raise UnsupportedDraft("unsupported Go const declaration")
            expr = self.expression()
            self.accept(";")
            return ast.Assign(targets=[ast.Name(id=self.param_map.get(name, name), ctx=ast.Store())], value=expr)
        if self.accept("var"):
            kind, first = self.next()
            if kind != "id":
                raise UnsupportedDraft("bad Go var declaration")
            names = [first]
            while self.accept(","):
                extra_kind, extra_name = self.next()
                if extra_kind != "id":
                    raise UnsupportedDraft("bad Go var declaration")
                names.append(extra_name)
            struct_fields = None
            list_fields = None
            if self.peek()[1] == "struct":
                struct_fields = self.parse_struct_fields()
                type_text = "struct"
            elif (self.tokens[self.i][1] == "[" and self.i + 2 < len(self.tokens)
                    and self.tokens[self.i + 1][1] == "]" and self.tokens[self.i + 2][1] == "struct"):
                self.next()
                self.next()
                list_fields = self.parse_struct_fields()
                type_text = "[]struct"
            else:
                type_text = self.type_string_until({"=", ";", "}"})
                resolved_name = type_text.replace(" ", "").split(".")[-1]
                if resolved_name in getattr(self, "named_structs", {}):
                    struct_fields = self.named_structs[resolved_name]
            init_exprs = []
            if self.accept("="):
                init_exprs.append(self.expression())
                while self.accept(","):
                    init_exprs.append(self.expression())
            if len(names) > 1 and init_exprs and len(init_exprs) != len(names):
                raise UnsupportedDraft("unsupported Go var declaration")
            if len(init_exprs) == len(names) and len(names) > 1:
                self.accept(";")
                return [ast.Assign(targets=[ast.Name(id=self.param_map.get(nm, nm), ctx=ast.Store())], value=val) for nm, val in zip(names, init_exprs)]
            expr = init_exprs[0] if init_exprs else None
            compact_type = type_text.replace(" ", "")
            ptr_kind = None
            if expr is None and type_text.startswith("*"):
                base = type_text[1:].strip()
                ptr_kind = {"string": "str", "bool": "bool", "float64": "f64", "float32": "f64",
                            "int": "i64", "int64": "i64", "int32": "i64", "uint32": "i64", "uint64": "i64"}.get(base)
                if ptr_kind is not None:
                    for nm in names:
                        self.ptr_vars[self.param_map.get(nm, nm)] = ptr_kind
                    expr = ast.Call(func=ast.Name(id="__go_json_new", ctx=ast.Load()), args=[], keywords=[])
            if expr is None and struct_fields is not None:
                self.json_vars[names[0]] = struct_fields
                expr = ast.Call(func=ast.Name(id="__go_json_new", ctx=ast.Load()), args=[], keywords=[])
            elif expr is None and list_fields is not None:
                self.json_list_vars[names[0]] = list_fields
                expr = ast.Call(func=ast.Name(id="__go_json_new", ctx=ast.Load()), args=[], keywords=[])
            elif expr is None and (compact_type in ("any", "interface{}", "jsontext.Value") or compact_type in ("map[string]any", "map[string]interface{}")):
                expr = ast.Call(func=ast.Name(id="__go_json_new", ctx=ast.Load()), args=[], keywords=[])
            if (len(names) == 1 and isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name)
                    and expr.func.id == "__go_hash_init"):
                self.hashers[self.param_map.get(names[0], names[0])] = expr.args[0].value if expr.args else True
            if expr is None:
                if type_text == "string":
                    expr = ast.Constant(value="")
                elif type_text == "bool":
                    expr = ast.Constant(value=False)
                elif type_text in ("int", "int8", "int16", "int32", "int64", "uint", "uint8", "uint16", "uint32", "uint64", "uintptr", "byte", "rune"):
                    expr = ast.Constant(value=0)
                elif type_text in ("float32", "float64"):
                    expr = ast.Constant(value=0.0)
                elif type_text == "strings.Builder":
                    for nm in names:
                        self.builder_vars.add(nm)
                    expr = ast.Call(func=ast.Name(id="__go_builder_init", ctx=ast.Load()), args=[], keywords=[])
                elif type_text.startswith("[]") or type_text.startswith("map[") or type_text.startswith("["):
                    btype = go_blood_type(type_text)
                    if not btype:
                        raise UnsupportedDraft("unsupported Go var type")
                    array_len = re.match(r"\[(\d+)\]", type_text)
                    if array_len:
                        expr = ast.Call(func=ast.Name(id="__go_make_vec_len", ctx=ast.Load()),
                                        args=[ast.Constant(value=btype), ast.Constant(value=int(array_len.group(1)))], keywords=[])
                    else:
                        synthetic = "__go_make_map" if btype.startswith("map<str, ") else "__go_make_vec"
                        expr = ast.Call(func=ast.Name(id=synthetic, ctx=ast.Load()), args=[ast.Constant(value=btype)], keywords=[])
                else:
                    raise UnsupportedDraft("unsupported Go var type")
            self.accept(";")
            return [ast.Assign(targets=[ast.Name(id=self.param_map.get(nm, nm), ctx=ast.Store())], value=expr) for nm in names]
        kind, peeked = self.peek()
        if kind == "id" and peeked in self.builder_vars:
            save = self.i
            self.next()
            if self.accept("."):
                k, method = self.next()
                if k == "id" and method in ("Grow", "Reset") and self.peek()[1] == "(":
                    self.args()
                    self.accept(";")
                    if method == "Grow":
                        return ast.Pass()
                    return ast.Assign(targets=[ast.Name(id=self.param_map.get(peeked, peeked), ctx=ast.Store())], value=ast.Call(func=ast.Name(id="__go_builder_init", ctx=ast.Load()), args=[], keywords=[]))
            self.i = save
        save = self.i
        targets = self.assignment_targets()
        if targets is not None:
            expr = self.expression()
            if (len(targets) == 1 and isinstance(targets[0], ast.Name) and isinstance(expr, ast.Call)
                    and isinstance(expr.func, ast.Name) and expr.func.id == "__go_hash_init"):
                self.hashers[targets[0].id] = expr.args[0].value if expr.args else True
            if (len(targets) == 1 and isinstance(targets[0], ast.Name) and isinstance(expr, ast.Call)
                    and isinstance(expr.func, ast.Name) and expr.func.id == "__go_closure"):
                self.closures[targets[0].id] = expr
                self.accept(";")
                return ast.Pass()
            if len(targets) > 1 and self.accept(","):
                values = [expr, self.expression()]
                while self.accept(","):
                    values.append(self.expression())
                expr = ast.Tuple(elts=values, ctx=ast.Load())
            if (len(targets) == 1 and isinstance(targets[0], ast.Name) and isinstance(expr, ast.Call)
                    and isinstance(expr.func, ast.Name) and expr.func.id == "__go_new_replacer"
                    and len(expr.args) >= 2 and len(expr.args) % 2 == 0):
                self.replacers[targets[0].id] = list(expr.args)
                self.accept(";")
                return ast.Pass()
            if (len(targets) == 1 and isinstance(targets[0], ast.Name) and isinstance(expr, ast.Call)
                    and isinstance(expr.func, ast.Name) and expr.func.id == "append"
                    and len(expr.args) == 2 and isinstance(expr.args[0], ast.Name)
                    and not isinstance(expr.args[1], ast.Starred)
                    and expr.args[0].id == targets[0].id and not expr.keywords):
                self.accept(";")
                return ast.Expr(value=ast.Call(func=ast.Attribute(value=targets[0], attr="append", ctx=ast.Load()), args=[expr.args[1]], keywords=[]))
            if len(targets) == 2 and isinstance(expr, ast.Subscript) and not isinstance(expr.slice, ast.Slice) and all(isinstance(target, ast.Name) for target in targets):
                expr = ast.Call(func=ast.Name(id="__go_index2", ctx=ast.Load()), args=[expr.value, expr.slice], keywords=[])
            self.accept(";")
            if len(targets) == 1:
                return ast.Assign(targets=[targets[0]], value=expr)
            return ast.Assign(targets=[ast.Tuple(elts=targets, ctx=ast.Store())], value=expr)
        self.i = save
        kind, name = self.peek()
        if kind == "id":
            self.next()
            aug = {"+=": ast.Add, "-=": ast.Sub, "*=": ast.Mult}
            for token, op in aug.items():
                if self.accept(token):
                    expr = self.expression()
                    self.accept(";")
                    return ast.AugAssign(target=ast.Name(id=self.param_map.get(name, name), ctx=ast.Store()), op=op(), value=expr)
            if self.peek()[1] in ("&", "|", "^", "<<", ">>", "%", "/") and self.i + 1 < len(self.tokens) and self.tokens[self.i + 1][1] == "=":
                op_map = {"&": ast.BitAnd, "|": ast.BitOr, "^": ast.BitXor, "<<": ast.LShift, ">>": ast.RShift,
                          "%": ast.Mod, "/": ast.Div}
                token = self.next()[1]
                self.next()
                expr = self.expression()
                self.accept(";")
                return ast.AugAssign(target=ast.Name(id=self.param_map.get(name, name), ctx=ast.Store()), op=op_map[token](), value=expr)
            for token, op in (("/=", ast.Div), ("%=", ast.Mod)):
                if self.accept(token):
                    expr = self.expression()
                    self.accept(";")
                    return ast.AugAssign(target=ast.Name(id=self.param_map.get(name, name), ctx=ast.Store()), op=op(), value=expr)
            for token, op in (("++", ast.Add), ("--", ast.Sub)):
                if self.accept(token):
                    self.accept(";")
                    return ast.AugAssign(target=ast.Name(id=self.param_map.get(name, name), ctx=ast.Store()), op=op(), value=ast.Constant(value=1))
            self.i = save
        node = self.expression()
        if isinstance(node, (ast.Subscript, ast.Name)) and self.peek()[1] in ("++", "--", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>="):
            op_text = self.next()[1]
            if op_text in ("++", "--"):
                right = ast.Constant(value=1)
                op = ast.Add if op_text == "++" else ast.Sub
            else:
                bin_ops = {"+=": ast.Add, "-=": ast.Sub, "*=": ast.Mult, "/=": ast.Div, "%=": ast.Mod,
                           "&=": ast.BitAnd, "|=": ast.BitOr, "^=": ast.BitXor, "<<=": ast.LShift, ">>=": ast.RShift}
                op = bin_ops[op_text]
                right = self.expression()
            left = copy.deepcopy(node)
            if isinstance(node, ast.Subscript):
                node.ctx = ast.Store()
            self.accept(";")
            return ast.Assign(targets=[node], value=ast.BinOp(left=left, op=op(), right=right))
        self.accept(";")
        if isinstance(node, ast.Call):
            return ast.Expr(value=node)
        raise UnsupportedDraft("unsupported Go statement")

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
            elif self.accept("|"):
                left = ast.BinOp(left=left, op=ast.BitOr(), right=self.multiplicative())
            elif self.accept("^"):
                left = ast.BinOp(left=left, op=ast.BitXor(), right=self.multiplicative())
            else:
                return left

    def multiplicative(self):
        left = self.unary()
        while True:
            if self.accept("*"):
                left = ast.BinOp(left=left, op=ast.Mult(), right=self.unary())
            elif self.accept("/"):
                left = ast.Call(func=ast.Name(id="__go_div", ctx=ast.Load()), args=[left, self.unary()], keywords=[])
            elif self.accept("%"):
                left = ast.BinOp(left=left, op=ast.Mod(), right=self.unary())
            elif self.accept("<<"):
                left = ast.BinOp(left=left, op=ast.LShift(), right=self.unary())
            elif self.accept(">>"):
                left = ast.BinOp(left=left, op=ast.RShift(), right=self.unary())
            elif self.accept("&"):
                left = ast.BinOp(left=left, op=ast.BitAnd(), right=self.unary())
            else:
                return left

    def unary(self):
        if self.accept("*"):
            operand = self.unary()
            ptr_kind = getattr(operand, "_ptr_kind", None)
            if ptr_kind is None and isinstance(operand, ast.Name):
                ptr_kind = getattr(self, "ptr_vars", {}).get(operand.id)
            if ptr_kind is None:
                return ast.Call(func=ast.Name(id="__go_deref", ctx=ast.Load()), args=[operand], keywords=[])
            return ast.Call(func=ast.Name(id="__go_json_deref", ctx=ast.Load()),
                            args=[operand, ast.Constant(value=ptr_kind)], keywords=[])
        if self.accept("&"):
            operand = self.unary()
            return ast.Call(func=ast.Name(id="__go_addr", ctx=ast.Load()), args=[operand], keywords=[])
        if self.accept("!"):
            return ast.UnaryOp(op=ast.Not(), operand=self.unary())
        if self.accept("-"):
            return ast.UnaryOp(op=ast.USub(), operand=self.unary())
        if self.accept("+"):
            return ast.UnaryOp(op=ast.UAdd(), operand=self.unary())
        if self.accept("^"):
            return ast.UnaryOp(op=ast.Invert(), operand=self.unary())
        node = self.primary()
        while self.peek()[1] in ("[", ".", "("):
            node = self.postfix(node)
        return node

    def args(self):
        self.expect("(")
        values = []
        if not self.accept(")"):
            while True:
                value = self.expression()
                if self.accept("..."):
                    value = ast.Starred(value=value, ctx=ast.Load())
                values.append(value)
                if self.accept(")"):
                    break
                self.expect(",")
                if self.accept(")"):
                    break
        return values

    def postfix(self, node):
        while True:
            if self.accept("."):
                if self.accept("("):
                    parts = []
                    depth = 0
                    while True:
                        k, tok = self.peek()
                        if tok is None:
                            raise UnsupportedDraft("unterminated Go type assertion")
                        if depth == 0 and tok == ")":
                            self.next()
                            break
                        if tok in ("[", "(", "{"):
                            depth += 1
                        elif tok in ("]", "}", ")"):
                            depth -= 1
                        parts.append(self.next()[1])
                    asserted = "".join(parts)
                    if asserted == "type":
                        node = ast.Call(func=ast.Name(id="__go_type_switch", ctx=ast.Load()), args=[node], keywords=[])
                        continue
                    kind_map = {"string": "str", "bool": "bool", "float64": "f64", "float32": "f64",
                                "int": "i64", "int64": "i64", "int32": "i64", "uint": "i64", "uint64": "i64"}
                    kind = kind_map.get(asserted)
                    if kind is None and asserted in ("map[string]any", "map[string]interface{}", "any", "interface{}"):
                        kind = "json"
                    if kind is None:
                        raise UnsupportedDraft("unsupported Go type assertion")
                    node = ast.Call(func=ast.Name(id="__go_type_assert", ctx=ast.Load()),
                                    args=[node, ast.Constant(value=kind)], keywords=[])
                    continue
                kind, attr = self.next()
                if kind != "id":
                    raise UnsupportedDraft("bad Go selector")
                fields = None
                if isinstance(node, ast.Name) and node.id in getattr(self, "json_vars", {}):
                    fields = self.json_vars[node.id]
                elif getattr(node, "_json_fields", None) is not None:
                    fields = node._json_fields
                if fields is not None:
                    if attr not in fields:
                        raise UnsupportedDraft("bad Go selector")
                    ftype = fields[attr]["type"]
                    tag = fields[attr]["tag"]
                    if ftype.get("pointer"):
                        inner = ftype.get("kind", "json")
                        if inner == "struct":
                            call = ast.Call(func=ast.Name(id="__go_json_field", ctx=ast.Load()),
                                            args=[node, ast.Constant(value=tag), ast.Constant(value="struct")], keywords=[])
                            call._json_fields = ftype["fields"]
                            call._ptr_kind = "json"
                            node = call
                        elif inner in ("str", "bool", "f64", "i64"):
                            call = ast.Call(func=ast.Name(id="__go_json_field", ctx=ast.Load()),
                                            args=[node, ast.Constant(value=tag), ast.Constant(value="json")], keywords=[])
                            call._ptr_kind = inner
                            node = call
                        else:
                            raise UnsupportedDraft("unsupported Go expression")
                    elif ftype.get("kind") == "struct":
                        call = ast.Call(func=ast.Name(id="__go_json_field", ctx=ast.Load()),
                                        args=[node, ast.Constant(value=tag), ast.Constant(value="struct")], keywords=[])
                        call._json_fields = ftype["fields"]
                        node = call
                    else:
                        node = ast.Call(func=ast.Name(id="__go_json_field", ctx=ast.Load()),
                                        args=[node, ast.Constant(value=tag), ast.Constant(value=ftype.get("kind", "json"))], keywords=[])
                    continue
                node = ast.Attribute(value=node, attr=attr, ctx=ast.Load())
            elif self.accept("["):
                if self.accept(":"):
                    upper = None if self.peek()[1] == "]" else self.expression()
                    self.expect("]")
                    node = ast.Subscript(value=node, slice=ast.Slice(lower=None, upper=upper, step=None), ctx=ast.Load())
                    continue
                lower = self.expression()
                if self.accept(":"):
                    upper = None if self.peek()[1] == "]" else self.expression()
                    self.expect("]")
                    node = ast.Subscript(value=node, slice=ast.Slice(lower=lower, upper=upper, step=None), ctx=ast.Load())
                else:
                    self.expect("]")
                    node = ast.Subscript(value=node, slice=lower, ctx=ast.Load())
            elif self.peek()[1] == "(":
                node = ast.Call(func=node, args=self.args(), keywords=[])
            else:
                return node

    def slice_element(self):
        if self.peek()[1] == "{":
            self.next()
            elts, keys, vals = [], [], []
            is_map = None
            while True:
                self.skip_seps()
                if self.accept("}"):
                    return ast.Dict(keys=keys, values=vals) if is_map else ast.List(elts=elts, ctx=ast.Load())
                first = self.expression()
                if self.accept(":"):
                    is_map = True
                    keys.append(first)
                    vals.append(self.expression())
                else:
                    if is_map:
                        raise UnsupportedDraft("mixed Go composite literal")
                    elts.append(first)
                self.skip_seps()
                if self.accept(","):
                    continue
                self.expect("}")
                return ast.Dict(keys=keys, values=vals) if is_map else ast.List(elts=elts, ctx=ast.Load())
        return self.expression()

    def slice_literal(self):
        self.expect("]")
        while True:
            kind, token = self.peek()
            if token == "{":
                break
            if kind is None:
                raise UnsupportedDraft("unsupported Go slice type")
            if kind == "id" or token in ("*", ".", "[", "]"):
                self.next()
                continue
            raise UnsupportedDraft("unsupported Go slice type")
        self.expect("{")
        elts = []
        while True:
            self.skip_seps()
            if self.accept("}"):
                return ast.List(elts=elts, ctx=ast.Load())
            elts.append(self.slice_element())
            self.skip_seps()
            if self.accept(","):
                continue
            self.expect("}")
            return ast.List(elts=elts, ctx=ast.Load())

    def type_string_until(self, stops):
        parts = []
        depth = 0
        while True:
            kind, token = self.peek()
            if token is None:
                raise UnsupportedDraft("unsupported Go type")
            if depth == 0 and token in stops:
                return "".join(parts)
            if token in ("[", "("):
                depth += 1
            elif token in ("]", ")"):
                depth -= 1
            parts.append(self.next()[1])

    def parse_struct_fields(self):
        if self.accept("*"):
            pass
        self.expect("struct")
        self.expect("{")
        fields = {}
        while True:
            self.skip_seps()
            if self.accept("}"):
                return fields
            kind, fname = self.next()
            if kind != "id":
                raise UnsupportedDraft("bad Go struct field")
            pointer = bool(self.accept("*"))
            if self.peek()[1] == "struct":
                nested = self.parse_struct_fields()
                ftype = {"kind": "struct", "pointer": pointer, "fields": nested}
            else:
                parts = []
                depth = 0
                while True:
                    k, tok = self.peek()
                    if tok is None:
                        raise UnsupportedDraft("unterminated Go struct field")
                    if depth == 0 and (tok in (";", "}") or k == "str"):
                        break
                    if tok in ("[", "("):
                        depth += 1
                    elif tok in ("]", ")"):
                        depth -= 1
                    parts.append(self.next()[1])
                gotype = "".join(parts)
                if gotype == "string":
                    fkind = "str"
                elif gotype == "bool":
                    fkind = "bool"
                elif gotype in ("float64", "float32"):
                    fkind = "f64"
                elif gotype in ("int", "int8", "int16", "int32", "int64", "uint", "uint8", "uint16", "uint32", "uint64", "uintptr", "byte", "rune"):
                    fkind = "i64"
                elif gotype == "time.Time":
                    fkind = "time"
                elif gotype in ("any", "interface{}"):
                    fkind = "json"
                else:
                    fkind = "json"
                ftype = {"kind": fkind, "pointer": pointer, "gotype": gotype}
            tag = fname
            if self.peek()[0] == "str":
                raw = self.next()[1]
                match = re.search(r'json:"([^",]+)', raw)
                if match:
                    tag = match.group(1)
            self.accept(";")
            fields[fname] = {"type": ftype, "tag": tag}

    def struct_field_btype(self, ftype, seen=None):
        kind = ftype.get("kind")
        if kind in ("i64", "f64", "bool", "str", "time"):
            base = kind
        else:
            gotype = ftype.get("gotype", "")
            base = None
            if gotype == "time.Time":
                base = "time"
            elif gotype:
                base = go_blood_type(gotype, getattr(self, "named_btypes", None) or {})
            if base is None:
                return None
        if ftype.get("pointer"):
            return f"option<{base}>"
        return base

    def named_struct_btype(self, name, seen=None):
        fields = self.named_structs.get(name)
        if not fields:
            return None
        seen = set(seen or ())
        if name in seen:
            return None
        seen.add(name)
        parts = []
        for fname, meta in fields.items():
            ftype = meta.get("type", {})
            kind = ftype.get("kind")
            if kind == "struct" and ftype.get("fields"):
                nested = self.named_struct_fields_btype(ftype["fields"], seen)
                if nested is None:
                    return None
                base = nested
            else:
                base = self.struct_field_btype(ftype, seen)
                if base is None:
                    return None
            if ftype.get("pointer") and not base.startswith("option<"):
                base = f"option<{base}>"
            parts.append(f"{fname}:{base}")
        if not parts:
            return None
        return "struct{" + ",".join(parts) + "}"

    def named_struct_fields_btype(self, fields, seen=None):
        parts = []
        for fname, meta in fields.items():
            ftype = meta.get("type", {})
            if ftype.get("kind") == "struct" and ftype.get("fields"):
                base = self.named_struct_fields_btype(ftype["fields"], seen)
                if base is None:
                    return None
            else:
                base = self.struct_field_btype(ftype, seen)
                if base is None:
                    return None
            if ftype.get("pointer") and not base.startswith("option<"):
                base = f"option<{base}>"
            parts.append(f"{fname}:{base}")
        return "struct{" + ",".join(parts) + "}"

    def struct_zero_value(self, kind):
        if kind == "i64" or kind == "time":
            return ast.Constant(value=0)
        if kind == "f64":
            return ast.Constant(value=0.0)
        if kind == "bool":
            return ast.Constant(value=False)
        if kind == "str":
            return ast.Constant(value="")
        if kind.startswith("list<") or kind.startswith("map<"):
            return ast.Call(func=ast.Name(id="__go_zero_btype", ctx=ast.Load()), args=[ast.Constant(value=kind)], keywords=[])
        if kind.startswith("option<"):
            return ast.Call(func=ast.Name(id="__go_zero_btype", ctx=ast.Load()), args=[ast.Constant(value=kind)], keywords=[])
        return None

    def named_struct_literal(self, name):
        stype = self.named_struct_btype(name)
        if not stype:
            raise UnsupportedDraft("unsupported Go struct literal")
        self.expect("{")
        fields = self.named_structs[name]
        vals = {}
        while True:
            self.skip_seps()
            if self.accept("}"):
                break
            kind, fname = self.next()
            if kind != "id" or fname not in fields:
                raise UnsupportedDraft("unsupported Go struct literal")
            self.expect(":")
            vals[fname] = self.expression()
            self.skip_seps()
            if self.accept(","):
                continue
            self.expect("}")
            break
        ordered = []
        kinds = {part.split(":", 1)[0]: part.split(":", 1)[1] for part in stype[7:-1].split(",") if part}
        for fname in fields:
            if fname not in vals:
                zero = self.struct_zero_value(kinds.get(fname, ""))
                if zero is None:
                    raise UnsupportedDraft("unsupported Go struct literal")
                vals[fname] = zero
            ordered.append(vals[fname])
        node = ast.Tuple(elts=ordered, ctx=ast.Load())
        node._go_struct_type = stype
        return node

    def make_call(self):
        self.expect("(")
        if self.accept("map"):
            self.expect("[")
            key_type = self.type_string_until({"]"})
            self.expect("]")
            value_type = self.type_string_until({",", ")"})
            if key_type != "string":
                raise UnsupportedDraft("unsupported Go map key type")
            if self.accept(","):
                self.expression()
            self.expect(")")
            btype = go_blood_type(f"map[{key_type}]{value_type}")
            if not btype:
                raise UnsupportedDraft("unsupported Go make type")
            return ast.Call(func=ast.Name(id="__go_make_map", ctx=ast.Load()), args=[ast.Constant(value=btype)], keywords=[])
        go_type = self.type_string_until({",", ")"})
        if not go_type.startswith("[]"):
            raise UnsupportedDraft("unsupported Go make type")
        self.expect(",")
        length = self.expression()
        if self.accept(","):
            self.expression()
        self.expect(")")
        btype = go_blood_type(go_type)
        if not btype and go_type.startswith("[]"):
            st = self.named_struct_btype(go_type[2:])
            if st:
                btype = f"list<{st}>"
        if not btype:
            raise UnsupportedDraft("unsupported Go make type")
        if isinstance(length, ast.Constant) and isinstance(length.value, int) and not isinstance(length.value, bool) and length.value == 0:
            return ast.Call(func=ast.Name(id="__go_make_vec", ctx=ast.Load()), args=[ast.Constant(value=btype)], keywords=[])
        return ast.Call(func=ast.Name(id="__go_make_vec_len", ctx=ast.Load()), args=[ast.Constant(value=btype), length], keywords=[])

    def strings_map_value_check(self, node):
        if isinstance(node, ast.Name) and node.id == "go_map_r":
            return True
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            value = node.value
            return value < 0 or (0 <= value <= 0x10FFFF and not (0xD800 <= value <= 0xDFFF))
        if (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub)
                and isinstance(node.operand, ast.Constant) and isinstance(node.operand.value, int)
                and not isinstance(node.operand.value, bool)):
            return True
        return False

    def strings_map_block(self):
        self.expect("{")
        cases = []
        default = None
        while True:
            self.skip_seps()
            if self.accept("}"):
                break
            if self.accept("if"):
                cond = self.expression()
                self.expect("{")
                self.skip_seps()
                if not self.accept("return"):
                    raise UnsupportedDraft("unsupported strings.Map callback")
                val = self.expression()
                if not self.strings_map_value_check(val):
                    raise UnsupportedDraft("unsupported strings.Map callback result")
                self.accept(";")
                self.skip_seps()
                self.expect("}")
                self.accept(";")
                cases.append((cond, val))
                continue
            if self.accept("switch"):
                self.expect("{")
                while True:
                    self.skip_seps()
                    if self.accept("}"):
                        break
                    if self.accept("default"):
                        self.expect(":")
                        self.skip_seps()
                        if not self.accept("return"):
                            raise UnsupportedDraft("unsupported strings.Map callback")
                        val = self.expression()
                        if not self.strings_map_value_check(val) or default is not None:
                            raise UnsupportedDraft("unsupported strings.Map callback result")
                        default = val
                        self.accept(";")
                        continue
                    if not self.accept("case"):
                        raise UnsupportedDraft("unsupported strings.Map callback")
                    conds = [self.expression()]
                    while self.accept(","):
                        conds.append(self.expression())
                    self.expect(":")
                    self.skip_seps()
                    if not self.accept("return"):
                        raise UnsupportedDraft("unsupported strings.Map callback")
                    val = self.expression()
                    if not self.strings_map_value_check(val):
                        raise UnsupportedDraft("unsupported strings.Map callback result")
                    self.accept(";")
                    self.skip_seps()
                    for cond in conds:
                        cases.append((cond, val))
                self.accept(";")
                continue
            if self.accept("return"):
                val = self.expression()
                if not self.strings_map_value_check(val) or default is not None:
                    raise UnsupportedDraft("unsupported strings.Map callback result")
                default = val
                self.accept(";")
                continue
            raise UnsupportedDraft("unsupported strings.Map callback")
        if default is None:
            raise UnsupportedDraft("unsupported strings.Map callback")
        return cases, default

    def strings_map(self):
        self.expect("(")
        if not self.accept("func"):
            raise UnsupportedDraft("unsupported strings.Map callback")
        self.expect("(")
        kind, param = self.next()
        if kind != "id":
            raise UnsupportedDraft("unsupported strings.Map callback")
        ptype = self.type_string_until({")"})
        self.expect(")")
        rtype = self.type_string_until({"{"})
        if ptype not in ("rune", "int32") or rtype not in ("rune", "int32"):
            raise UnsupportedDraft("unsupported strings.Map callback type")
        saved = self.param_map.get(param)
        had = param in self.param_map
        self.param_map[param] = "go_map_r"
        try:
            cases, default = self.strings_map_block()
        finally:
            if had:
                self.param_map[param] = saved
            else:
                self.param_map.pop(param, None)
        self.expect(",")
        source = self.expression()
        self.expect(")")
        node = ast.Call(func=ast.Name(id="__go_strings_map", ctx=ast.Load()), args=[source], keywords=[])
        node.go_map_cases = cases
        node.go_map_default = default
        return node

    def raw_until(self, stops):
        parts = []
        depth = 0
        prev_word = False
        while True:
            kind, token = self.peek()
            if token is None:
                raise UnsupportedDraft("unsupported Go type")
            if depth == 0 and token in stops:
                return "".join(parts).strip()
            if token in ("(", "[", "{"):
                depth += 1
            elif token in (")", "]", "}"):
                depth -= 1
            is_word = kind in ("id", "num")
            if parts and is_word and prev_word:
                parts.append(" ")
            parts.append(token)
            prev_word = is_word
            self.next()

    def func_literal(self):
        self.expect("(")
        params_raw = self.raw_until({")"})
        self.expect(")")
        ret_text = ""
        if self.peek()[1] != "{":
            ret_text = self.raw_until({"{"})
        self.expect("{")
        try:
            params_raw = re.sub(r"(?<!map)([A-Za-z_]\w*)(\[)", r"\1 \2", params_raw)
            params = parse_go_params(params_raw)
        except ValueError:
            params = []
            if params_raw.strip():
                raise UnsupportedDraft("unsupported Go func literal parameters")
        saved_map = dict(self.param_map)
        for name, _gotype in params:
            self.param_map.pop(name, None)
        body = []
        try:
            while True:
                self.skip_seps()
                if self.accept("}"):
                    break
                if self.peek()[0] is None:
                    raise UnsupportedDraft("unterminated function literal")
                stmt = self.statement()
                if isinstance(stmt, list):
                    body.extend(stmt)
                else:
                    body.append(stmt)
        finally:
            self.param_map = saved_map
        node = ast.Call(func=ast.Name(id="__go_closure", ctx=ast.Load()), args=[], keywords=[])
        node.go_closure_params = list(params)
        node.go_closure_ret = ret_text
        node.go_closure_body = body
        return node

    def primary(self):
        kind, tok = self.next()
        if kind == "num":
            number = tok.replace("_", "")
            if number[:2].lower() == "0x":
                return ast.Constant(value=int(number, 16))
            if "." in number or "e" in number or "E" in number:
                return ast.Constant(value=float(number))
            return ast.Constant(value=int(number))
        if kind == "str":
            if tok.startswith("`"):
                return ast.Constant(value=tok[1:-1])
            return ast.Constant(value=unescape_js_string(tok))
        if kind == "id":
            if tok == "true":
                return ast.Constant(value=True)
            if tok == "false":
                return ast.Constant(value=False)
            if tok == "nil":
                return ast.Constant(value=None)
            if tok in self.builder_vars and self.peek()[1] == ".":
                self.next()
                k, method = self.next()
                if k != "id" or self.peek()[1] != "(":
                    raise UnsupportedDraft("unsupported Builder field")
                args = self.args()
                builder = ast.Name(id=tok, ctx=ast.Load())
                if method == "String" and len(args) == 0:
                    return ast.Call(func=ast.Name(id="__go_builder_str", ctx=ast.Load()), args=[builder], keywords=[])
                if method == "Len" and len(args) == 0:
                    return ast.Call(func=ast.Name(id="__go_builder_len", ctx=ast.Load()), args=[builder], keywords=[])
                if method == "WriteString" and len(args) == 1:
                    return ast.Call(func=ast.Name(id="__go_builder_str_push", ctx=ast.Load()), args=[builder, args[0]], keywords=[])
                if method == "WriteByte" and len(args) == 1:
                    return ast.Call(func=ast.Name(id="__go_builder_byte", ctx=ast.Load()), args=[builder, args[0]], keywords=[])
                if method == "WriteRune" and len(args) == 1:
                    return ast.Call(func=ast.Name(id="__go_builder_rune", ctx=ast.Load()), args=[builder, args[0]], keywords=[])
                raise UnsupportedDraft(f"unsupported Builder method {method}")
            if tok == "struct" and self.peek()[1] == "{":
                self.next()
                self.expect("}")
                if self.peek()[1] == "{":
                    self.expect("{")
                    self.expect("}")
                    return ast.Constant(value=True)
                raise UnsupportedDraft("unsupported Go struct literal")
            if tok == "map" and self.peek()[1] == "[":
                depth = 1
                key_parts = []
                self.next()
                while self.peek()[1] is not None:
                    _, token = self.next()
                    if token == "[":
                        depth += 1
                    elif token == "]":
                        depth -= 1
                        if depth == 0:
                            break
                    if depth > 0:
                        key_parts.append(token)
                value_parts = []
                value_struct = False
                while True:
                    kind, token = self.peek()
                    if token == "{":
                        break
                    if kind is None:
                        raise UnsupportedDraft("unsupported Go map type")
                    if token == "struct" and self.i + 2 < len(self.tokens) and self.tokens[self.i + 1][1] == "{" and self.tokens[self.i + 2][1] == "}":
                        self.next()
                        self.next()
                        self.next()
                        value_struct = True
                        value_parts.append("struct{}")
                        continue
                    if kind == "id" or token in ("*", ".", "[", "]"):
                        value_parts.append(self.next()[1])
                        continue
                    raise UnsupportedDraft("unsupported Go map type")
                simple_map = {"string": "str", "int": "i64", "int64": "i64", "int32": "i64",
                              "float64": "f64", "bool": "bool", "any": "json_raw"}
                map_key = simple_map.get("".join(key_parts))
                map_val = simple_map.get("".join(value_parts))
                map_attr = f"map<{map_key}, {map_val}>" if map_key and map_val else None
                if value_struct:
                    map_attr = "map<str, bool>"
                self.expect("{")
                keys, values = [], []
                while True:
                    self.skip_seps()
                    if self.accept("}"):
                        node = ast.Dict(keys=keys, values=values)
                        if map_attr:
                            node._go_map_type = map_attr
                        return node
                    keys.append(self.expression())
                    self.expect(":")
                    values.append(self.expression())
                    self.skip_seps()
                    if not self.accept(","):
                        self.skip_seps()
                        self.expect("}")
                        node = ast.Dict(keys=keys, values=values)
                        if map_attr:
                            node._go_map_type = map_attr
                        return node
            if tok == "make" and self.peek()[1] == "(":
                return self.make_call()
            if tok in ("min", "max") and self.peek()[1] == "(":
                return ast.Call(func=ast.Name(id=tok, ctx=ast.Load()), args=self.args(), keywords=[])
            if tok in ("len", "cap") and self.peek()[1] == "(":
                return ast.Call(func=ast.Name(id="__go_len", ctx=ast.Load()), args=self.args(), keywords=[])
            conversions = {"int": "int", "int8": "int", "int16": "int", "int32": "int", "int64": "int", "uint": "int", "uint8": "int", "uint16": "int", "uint32": "int", "uint64": "int", "uintptr": "int", "float32": "float", "float64": "float", "string": "str", "bool": "bool", "byte": "__go_byte", "rune": "__go_rune"}
            if tok in conversions and self.peek()[1] == "(":
                args = self.args()
                if len(args) != 1:
                    raise UnsupportedDraft("unsupported Go conversion")
                return ast.Call(func=ast.Name(id=conversions[tok], ctx=ast.Load()), args=args, keywords=[])
            if tok == "binary" and self.peek()[1] == ".":
                self.next()
                ok1, order = self.next()
                if ok1 != "id" or not self.accept("."):
                    raise UnsupportedDraft("unsupported binary order")
                ok2, method = self.next()
                if (ok2 != "id" or method not in ("Uint8", "Uint16", "Uint32", "Uint64")
                        or order not in ("BigEndian", "LittleEndian") or self.peek()[1] != "("):
                    raise UnsupportedDraft(f"unsupported binary.{order}.{method}")
                bargs = self.args()
                if len(bargs) != 1:
                    raise UnsupportedDraft("unsupported binary read arity")
                return ast.Call(func=ast.Name(id="__go_binary_read", ctx=ast.Load()),
                                args=[ast.Constant(value=(order == "BigEndian")), ast.Constant(value=method), bargs[0]], keywords=[])
            if tok == "fmt" and self.peek()[1] == ".":
                self.next()
                _, name = self.next()
                if name == "Sscanf" and self.peek()[1] == "(":
                    call_args = self.args()
                    if len(call_args) != 4:
                        raise UnsupportedDraft("unsupported fmt.Sscanf arity")
                    if not (isinstance(call_args[1], ast.Constant) and call_args[1].value == "%dx%d"):
                        raise UnsupportedDraft("unsupported fmt.Sscanf format")
                    names = []
                    for target in call_args[2:]:
                        if not (isinstance(target, ast.Call) and isinstance(target.func, ast.Name) and target.func.id == "__go_addr" and len(target.args) == 1 and isinstance(target.args[0], ast.Name)):
                            raise UnsupportedDraft("unsupported fmt.Sscanf target")
                        names.append(target.args[0].id)
                    return ast.Call(func=ast.Name(id="__go_sscanf_ints", ctx=ast.Load()),
                                    args=[call_args[0], ast.Constant(value=names[0]), ast.Constant(value=names[1])], keywords=[])
                if name not in ("Sprintf", "Fprintf") or self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported fmt.{name}")
                builder_node = None
                if name == "Fprintf":
                    self.expect("(")
                    if not self.accept("&"):
                        raise UnsupportedDraft("unsupported fmt.Fprintf writer")
                    builder_node = self.expression()
                    self.expect(",")
                    call_args = [self.expression()]
                    while self.accept(","):
                        call_args.append(self.expression())
                    self.expect(")")
                else:
                    call_args = self.args()
                def fold_str(node):
                    if isinstance(node, ast.Constant) and isinstance(node.value, str):
                        return node.value
                    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
                        left = fold_str(node.left)
                        right = fold_str(node.right)
                        if isinstance(left, str) and isinstance(right, str):
                            return left + right
                    return None
                fmt_text = fold_str(call_args[0]) if call_args else None
                if fmt_text is None:
                    raise UnsupportedDraft("unsupported fmt.Sprintf format")
                text = fmt_text
                values = call_args[1:]
                parts, current, index = [], "", 0
                synthetic = lambda fn, args: ast.Call(func=ast.Name(id=fn, ctx=ast.Load()), args=args, keywords=[])
                while index < len(text):
                    if text[index] != "%":
                        current += text[index]
                        index += 1
                        continue
                    if index + 1 < len(text) and text[index + 1] == "%":
                        current += "%"
                        index += 2
                        continue
                    index += 1
                    flags = ""
                    while index < len(text) and text[index] in "-+#0 ":
                        flags += text[index]
                        index += 1
                    width_text = ""
                    while index < len(text) and text[index].isdigit():
                        width_text += text[index]
                        index += 1
                    prec_text = ""
                    if index < len(text) and text[index] == ".":
                        index += 1
                        while index < len(text) and text[index].isdigit():
                            prec_text += text[index]
                            index += 1
                    if index >= len(text):
                        raise UnsupportedDraft("unsupported fmt.Sprintf verb")
                    verb = text[index]
                    index += 1
                    if verb not in "svdqxfXc":
                        raise UnsupportedDraft("unsupported fmt.Sprintf verb")
                    if flags not in ("", "0") or (verb not in ("d", "x", "X", "f") and (width_text or prec_text)):
                        raise UnsupportedDraft("unsupported fmt.Sprintf verb")
                    if not values:
                        raise UnsupportedDraft("missing fmt.Sprintf value")
                    if current:
                        parts.append(ast.Constant(value=current))
                        current = ""
                    value = values.pop(0)
                    if verb == "s":
                        parts.append(value)
                    elif verb == "v":
                        parts.append(synthetic("__go_fmt_value", [value]))
                    elif verb == "d":
                        parts.append(synthetic("__go_fmt_int", [value, ast.Constant(value=int(width_text or "0"))]))
                    elif verb in ("x", "X"):
                        parts.append(synthetic("__go_fmt_hex", [value, ast.Constant(value=int(width_text or "0")), ast.Constant(value=verb == "X")]))
                    elif verb == "q":
                        parts.append(synthetic("__go_fmt_quote", [value]))
                    elif verb == "f":
                        prec = int(prec_text) if prec_text else 6
                        parts.append(synthetic("__go_fmt_float", [value, ast.Constant(value=prec)]))
                    elif verb == "c":
                        parts.append(synthetic("__go_fmt_char", [value]))
                if current:
                    parts.append(ast.Constant(value=current))
                if values:
                    raise UnsupportedDraft("extra fmt.Sprintf value")
                if not parts:
                    if name == "Fprintf":
                        return ast.Call(func=ast.Name(id="__go_builder_str_push", ctx=ast.Load()), args=[builder_node, ast.Constant(value="")], keywords=[])
                    return ast.Constant(value="")
                result = parts[0]
                for part in parts[1:]:
                    result = ast.BinOp(left=result, op=ast.Add(), right=part)
                if name == "Fprintf":
                    return ast.Call(func=ast.Name(id="__go_builder_str_push", ctx=ast.Load()), args=[builder_node, result], keywords=[])
                return result

            if tok == "bytes" and self.peek()[1] == ".":
                self.next()
                _, bname = self.next()
                if self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported bytes.{bname}")
                bargs = self.args()
                bmap = {"Contains": "__go_bytes_contains", "HasPrefix": "__go_bytes_has_prefix", "HasSuffix": "__go_bytes_has_suffix", "Equal": "__go_bytes_equal", "IndexByte": "__go_bytes_index_byte"}
                if bname not in bmap or len(bargs) != 2:
                    raise UnsupportedDraft(f"unsupported bytes.{bname}")
                return ast.Call(func=ast.Name(id=bmap[bname], ctx=ast.Load()), args=bargs, keywords=[])
            if tok == "math" and self.peek()[1] == ".":
                self.next()
                _, name = self.next()
                math_constants = {
                    "MaxInt64": 9223372036854775807,
                    "MinInt64": -9223372036854775807 - 1,
                    "MaxInt32": 2147483647,
                    "MinInt32": -2147483648,
                    "MaxUint32": 4294967295,
                }
                if name in math_constants and self.peek()[1] != "(":
                    return ast.Constant(value=math_constants[name])
                if self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported math.{name}")
                if name == "Pow":
                    args = self.args()
                    if len(args) != 2:
                        raise UnsupportedDraft("unsupported math.Pow")
                    lhs = ast.Call(func=ast.Name(id="float", ctx=ast.Load()), args=[args[0]], keywords=[])
                    rhs = ast.Call(func=ast.Name(id="float", ctx=ast.Load()), args=[args[1]], keywords=[])
                    return ast.BinOp(left=lhs, op=ast.Pow(), right=rhs)
                mapping = {"Abs": "abs", "Max": "max", "Min": "min", "Floor": "floor", "Ceil": "ceil", "Trunc": "trunc", "Exp": "exp", "Log": "ln", "Log2": "log2", "Round": "round", "IsNaN": "is_nan", "IsInf": "is_inf"}
                if name not in mapping:
                    raise UnsupportedDraft(f"unsupported math.{name}")
                args = self.args()
                call = ast.Call(func=ast.Name(id=mapping[name], ctx=ast.Load()), args=args, keywords=[])
                if name in ("Floor", "Ceil", "Trunc"):
                    return ast.Call(func=ast.Name(id="float", ctx=ast.Load()), args=[call], keywords=[])
                return call
            if tok == "strconv" and self.peek()[1] == ".":
                self.next()
                _, name = self.next()
                if self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported strconv.{name}")
                args = self.args()
                if name == "Itoa" and len(args) == 1:
                    return ast.Call(func=ast.Name(id="str", ctx=ast.Load()), args=args, keywords=[])
                if name == "FormatBool" and len(args) == 1:
                    return ast.Call(func=ast.Name(id="str", ctx=ast.Load()), args=args, keywords=[])
                if name == "FormatInt" and len(args) == 2 and isinstance(args[1], ast.Constant) and args[1].value == 10:
                    return ast.Call(func=ast.Name(id="str", ctx=ast.Load()), args=[args[0]], keywords=[])
                if name == "Atoi" and len(args) == 1:
                    return ast.Call(func=ast.Name(id="__go_atoi", ctx=ast.Load()), args=[args[0]], keywords=[])
                if name == "ParseInt" and len(args) == 3:
                    base, bits = args[1], args[2]
                    base_ok = isinstance(base, ast.Constant) and isinstance(base.value, int) and not isinstance(base.value, bool) and base.value in (0, 2, 8, 10, 16)
                    bits_ok = isinstance(bits, ast.Constant) and isinstance(bits.value, int) and not isinstance(bits.value, bool) and bits.value in (0, 32, 64)
                    if base_ok and bits_ok:
                        if base.value == 10:
                            return ast.Call(func=ast.Name(id="__go_atoi", ctx=ast.Load()), args=[args[0]], keywords=[])
                        return ast.Call(func=ast.Name(id="__go_parse_int", ctx=ast.Load()), args=[args[0], base, bits], keywords=[])
                if name == "ParseUint" and len(args) == 3:
                    base, bits = args[1], args[2]
                    if (isinstance(base, ast.Constant) and base.value == 10 and isinstance(bits, ast.Constant)
                            and bits.value in (0, 64) and not isinstance(bits.value, bool)):
                        return ast.Call(func=ast.Name(id="__go_atoi", ctx=ast.Load()), args=[args[0]], keywords=[])
                if name == "ParseFloat" and len(args) == 2:
                    bits = args[1]
                    if isinstance(bits, ast.Constant) and bits.value in (32, 64) and not isinstance(bits.value, bool):
                        return ast.Call(func=ast.Name(id="__go_parse_f64", ctx=ast.Load()), args=[args[0]], keywords=[])
                if name in ("FormatInt", "FormatUint") and len(args) == 2:
                    base = args[1]
                    if isinstance(base, ast.Constant) and isinstance(base.value, int) and base.value in (2, 8, 10, 16, 36):
                        if base.value == 10:
                            return ast.Call(func=ast.Name(id="str", ctx=ast.Load()), args=[args[0]], keywords=[])
                        return ast.Call(func=ast.Name(id="__go_format_int", ctx=ast.Load()), args=args, keywords=[])
                if name == "ParseBool" and len(args) == 1:
                    return ast.Call(func=ast.Name(id="__go_parse_bool", ctx=ast.Load()), args=args, keywords=[])
                if name == "FormatFloat" and len(args) == 4:
                    fmt_arg, prec, bits = args[1], args[2], args[3]
                    fmt_ok = isinstance(fmt_arg, ast.Constant) and fmt_arg.value in ("f", 102)
                    bits_ok = isinstance(bits, ast.Constant) and bits.value == 64 and not isinstance(bits.value, bool)
                    if fmt_ok and bits_ok:
                        pv = signed_int_literal(prec)
                        if pv == -1:
                            return ast.Call(func=ast.Name(id="__go_format_float_shortest", ctx=ast.Load()), args=[args[0]], keywords=[])
                        if pv is not None and 0 <= pv <= 18:
                            return ast.Call(func=ast.Name(id="__go_format_float_fixed", ctx=ast.Load()), args=[args[0], ast.Constant(pv)], keywords=[])
                if name == "Quote" and len(args) == 1:
                    return ast.Call(func=ast.Name(id="__go_quote", ctx=ast.Load()), args=args, keywords=[])
                raise UnsupportedDraft(f"unsupported strconv.{name}")
            if tok == "strings" and self.peek()[1] == ".":
                self.next()
                _, name = self.next()
                if self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported strings.{name}")
                if name == "Map":
                    return self.strings_map()
                args = self.args()
                if name == "Join" and len(args) == 2:
                    return ast.Call(func=ast.Attribute(value=args[1], attr="join", ctx=ast.Load()), args=[args[0]], keywords=[])
                if name == "Split" and len(args) == 2:
                    return ast.Call(func=ast.Attribute(value=args[0], attr="split", ctx=ast.Load()), args=[args[1]], keywords=[])
                if name == "Repeat" and len(args) == 2:
                    return ast.BinOp(left=args[0], op=ast.Mult(), right=args[1])
                if name == "Fields" and len(args) == 1:
                    return ast.Call(func=ast.Attribute(value=args[0], attr="split", ctx=ast.Load()), args=[], keywords=[])
                if name == "Index" and len(args) == 2:
                    return ast.Call(func=ast.Attribute(value=args[0], attr="find", ctx=ast.Load()), args=[args[1]], keywords=[])
                if name == "SplitN" and len(args) == 3 and isinstance(args[2], ast.Constant) and isinstance(args[2].value, int):
                    n = args[2].value
                    if n == 0:
                        return ast.List(elts=[], ctx=ast.Load())
                    split_args = [args[1]] if n < 0 else [args[1], ast.Constant(value=n - 1)]
                    return ast.Call(func=ast.Attribute(value=args[0], attr="split", ctx=ast.Load()), args=split_args, keywords=[])
                unary = {"TrimSpace": "strip", "ToUpper": "upper", "ToLower": "lower", "ToTitle": "upper"}
                if name in unary and len(args) == 1:
                    return ast.Call(func=ast.Attribute(value=args[0], attr=unary[name], ctx=ast.Load()), args=[], keywords=[])
                if name in ("TrimRight", "TrimLeft") and len(args) == 2 and isinstance(args[1], ast.Constant) and isinstance(args[1].value, str) and set(args[1].value) <= set(" \t\r\n\v\f"):
                    method = "rstrip" if name == "TrimRight" else "lstrip"
                    return ast.Call(func=ast.Attribute(value=args[0], attr=method, ctx=ast.Load()), args=[], keywords=[])
                if name in ("TrimRight", "TrimLeft") and len(args) == 2:
                    synthetic = "__go_trim_cut_right" if name == "TrimRight" else "__go_trim_cut_left"
                    return ast.Call(func=ast.Name(id=synthetic, ctx=ast.Load()), args=args, keywords=[])
                if name == "EqualFold" and len(args) == 2:
                    left = ast.Call(func=ast.Attribute(value=args[0], attr="lower", ctx=ast.Load()), args=[], keywords=[])
                    right = ast.Call(func=ast.Attribute(value=args[1], attr="lower", ctx=ast.Load()), args=[], keywords=[])
                    return ast.Compare(left=left, ops=[ast.Eq()], comparators=[right])
                binary = {"Contains": "contains", "HasPrefix": "startswith", "HasSuffix": "endswith", "TrimPrefix": "removeprefix", "TrimSuffix": "removesuffix", "Trim": "strip", "Count": "count"}
                if name in binary and len(args) == 2:
                    return ast.Call(func=ast.Attribute(value=args[0], attr=binary[name], ctx=ast.Load()), args=[args[1]], keywords=[])
                if name == "ReplaceAll" and len(args) == 3:
                    return ast.Call(func=ast.Attribute(value=args[0], attr="replace", ctx=ast.Load()), args=[args[1], args[2]], keywords=[])
                if name == "IndexByte" and len(args) == 2:
                    return ast.Call(func=ast.Name(id="__go_index_byte", ctx=ast.Load()), args=args, keywords=[])
                if name == "SplitAfter" and len(args) == 2 and isinstance(args[1], ast.Constant) and isinstance(args[1].value, str) and len(args[1].value) > 0:
                    return ast.Call(func=ast.Name(id="__go_split_after", ctx=ast.Load()), args=args, keywords=[])
                if name in ("Cut", "CutPrefix", "CutSuffix", "CutLast") and len(args) == 2:
                    return ast.Call(func=ast.Name(id="__go_" + name.lower(), ctx=ast.Load()), args=args, keywords=[])
                if name == "IndexAny" and len(args) == 2:
                    return ast.Call(func=ast.Name(id="__go_index_any", ctx=ast.Load()), args=args, keywords=[])
                if name == "ContainsRune" and len(args) == 2:
                    return ast.Call(func=ast.Name(id="__go_contains_rune", ctx=ast.Load()), args=args, keywords=[])
                if name == "Replace" and len(args) == 4:
                    count = args[3]
                    negative_one = (
                        (isinstance(count, ast.Constant) and count.value == -1)
                        or (isinstance(count, ast.UnaryOp) and isinstance(count.op, ast.USub) and isinstance(count.operand, ast.Constant) and count.operand.value == 1)
                    )
                    if negative_one:
                        return ast.Call(func=ast.Attribute(value=args[0], attr="replace", ctx=ast.Load()), args=[args[1], args[2]], keywords=[])
                    positive_one = isinstance(count, ast.Constant) and isinstance(count.value, int) and not isinstance(count.value, bool) and count.value == 1
                    if positive_one:
                        return ast.Call(func=ast.Name(id="__go_replace_one", ctx=ast.Load()), args=[args[0], args[1], args[2]], keywords=[])
                if name == "ContainsAny" and len(args) == 2:
                    return ast.Call(func=ast.Name(id="__go_contains_any", ctx=ast.Load()), args=args, keywords=[])
                if name == "ToValidUTF8" and len(args) == 2:
                    return ast.Call(func=ast.Name(id="__go_to_valid_utf8", ctx=ast.Load()), args=args, keywords=[])
                if name == "Compare" and len(args) == 2:
                    return ast.Call(func=ast.Name(id="__go_compare", ctx=ast.Load()), args=args, keywords=[])
                if name in ("FieldsFunc", "ContainsFunc", "IndexFunc") and len(args) == 2 and ((isinstance(args[1], ast.Call) and isinstance(args[1].func, ast.Name) and args[1].func.id == "__go_closure") or isinstance(args[1], ast.Name)):
                    if isinstance(args[1], ast.Name):
                        args[1] = ast.Call(func=args[1], args=[], keywords=[])
                    helper = {"FieldsFunc": "__go_fields_func", "ContainsFunc": "__go_contains_func", "IndexFunc": "__go_index_func"}[name]
                    return ast.Call(func=ast.Name(id=helper, ctx=ast.Load()), args=args, keywords=[])
                if name in ("LastIndex", "LastIndexByte") and len(args) == 2:
                    needle = args[1]
                    if name == "LastIndexByte":
                        if not (isinstance(needle, ast.Constant) and isinstance(needle.value, int) and not isinstance(needle.value, bool) and 0 <= needle.value < 128):
                            raise UnsupportedDraft("unsupported strings.LastIndexByte value")
                        needle = ast.Constant(value=chr(needle.value))
                    return ast.Call(func=ast.Name(id="__go_last_index", ctx=ast.Load()), args=[args[0], needle], keywords=[])
                if name == "NewReplacer" and len(args) >= 2 and len(args) % 2 == 0:
                    if self.peek()[1] == ".":
                        self.next()
                        mk, method = self.next()
                        if mk == "id" and method == "Replace" and self.peek()[1] == "(":
                            xargs = self.args()
                            if len(xargs) == 1:
                                return ast.Call(func=ast.Name(id="__go_replacer", ctx=ast.Load()), args=[xargs[0]] + args, keywords=[])
                    return ast.Call(func=ast.Name(id="__go_new_replacer", ctx=ast.Load()), args=args, keywords=[])
                raise UnsupportedDraft(f"unsupported strings.{name}")
            if tok == "slices" and self.peek()[1] == ".":
                self.next()
                _, name = self.next()
                if name == "Contains" and self.peek()[1] == "(":
                    args = self.args()
                    if len(args) == 2:
                        return ast.Call(func=ast.Attribute(value=args[0], attr="contains", ctx=ast.Load()), args=[args[1]], keywords=[])
                if name == "Index" and self.peek()[1] == "(":
                    args = self.args()
                    if len(args) == 2:
                        return ast.Call(func=ast.Name(id="__go_slices_index", ctx=ast.Load()), args=args, keywords=[])
                if name in ("Sort", "Clone", "Clip") and self.peek()[1] == "(":
                    args = self.args()
                    if len(args) == 1:
                        attr = "sort" if name == "Sort" else "copy"
                        return ast.Call(func=ast.Attribute(value=args[0], attr=attr, ctx=ast.Load()), args=[], keywords=[])
                if name == "Sorted" and self.peek()[1] == "(":
                    args = self.args()
                    if len(args) == 1:
                        return ast.Call(func=ast.Name(id="__go_sorted_list", ctx=ast.Load()), args=args, keywords=[])
                raise UnsupportedDraft(f"unsupported slices.{name}")
            if tok == "sort" and self.peek()[1] == ".":
                self.next()
                _, method = self.next()
                if self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported sort.{method}")
                sort_args = self.args()
                if method in ("Strings", "Ints") and len(sort_args) == 1:
                    return ast.Call(func=ast.Attribute(value=sort_args[0], attr="sort", ctx=ast.Load()), args=[], keywords=[])
                if method in ("Slice", "SliceStable") and len(sort_args) == 2 and isinstance(sort_args[1], ast.Call) and isinstance(sort_args[1].func, ast.Name) and sort_args[1].func.id == "__go_closure":
                    node = ast.Call(func=ast.Name(id="__go_sort_slice", ctx=ast.Load()), args=sort_args, keywords=[])
                    return node
                raise UnsupportedDraft(f"unsupported sort.{method}")
            if tok in getattr(self, "func_aliases", {}) and self.peek()[1] == "(":
                aargs = self.args()
                return ast.Call(func=ast.Name(id=self.func_aliases[tok], ctx=ast.Load()), args=aargs, keywords=[])
            if mapped_name := self.param_map.get(tok, tok):
                if mapped_name in self.hashers and self.peek()[1] == ".":
                    self.next()
                    mk, method = self.next()
                    if mk != "id" or self.peek()[1] != "(":
                        raise UnsupportedDraft("unsupported hash method")
                    margs = self.args()
                    kind = self.hashers[mapped_name]
                    hasher_node = ast.Name(id=mapped_name, ctx=ast.Load())
                    if method == "Write" and len(margs) == 1:
                        return ast.Call(func=ast.Name(id="__go_hash_write", ctx=ast.Load()), args=[hasher_node, margs[0]], keywords=[])
                    if method == "Sum" and len(margs) == 1 and isinstance(margs[0], ast.Constant) and margs[0].value is None:
                        return ast.Call(func=ast.Name(id="__go_hash_sum", ctx=ast.Load()), args=[hasher_node, ast.Constant(value=kind)], keywords=[])
                    raise UnsupportedDraft(f"unsupported hash method {method}")
            if tok == "unicode" and self.peek()[1] == ".":
                self.next()
                _, uname = self.next()
                if self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported unicode.{uname}")
                uargs = self.args()
                umap = {"IsLetter": "__go_unicode_is_letter", "IsDigit": "__go_unicode_is_digit",
                        "IsSpace": "__go_unicode_is_space", "ToUpper": "__go_unicode_to_upper",
                        "ToLower": "__go_unicode_to_lower"}
                if uname not in umap or len(uargs) != 1:
                    raise UnsupportedDraft(f"unsupported unicode.{uname}")
                return ast.Call(func=ast.Name(id=umap[uname], ctx=ast.Load()), args=uargs, keywords=[])
            if tok == "utf8" and self.peek()[1] == ".":
                self.next()
                _, uname = self.next()
                uconst = {"RuneError": 65533, "RuneSelf": 128, "MaxRune": 1114111}
                if uname in uconst:
                    return ast.Constant(value=uconst[uname])
                if self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported utf8.{uname}")
                uargs = self.args()
                umap = {"RuneCountInString": "__go_utf8_count_str", "RuneCount": "__go_utf8_count_bytes",
                        "ValidString": "__go_utf8_valid_str", "Valid": "__go_utf8_valid_bytes", "RuneLen": "__go_utf8_runelen",
                        "DecodeRuneInString": "__go_utf8_decode_str"}
                if uname not in umap or len(uargs) != 1:
                    raise UnsupportedDraft(f"unsupported utf8.{uname}")
                return ast.Call(func=ast.Name(id=umap[uname], ctx=ast.Load()), args=uargs, keywords=[])
            if tok == "regexp" and self.peek()[1] == ".":
                self.next()
                _, rname = self.next()
                if rname == "Compile" and self.peek()[1] == "(":
                    rargs = self.args()
                    if len(rargs) == 1:
                        return ast.Call(func=ast.Name(id="__go_regexp_compile", ctx=ast.Load()), args=rargs, keywords=[])
                if rname == "QuoteMeta" and self.peek()[1] == "(":
                    rargs = self.args()
                    if len(rargs) == 1:
                        return ast.Call(func=ast.Name(id="__go_regexp_quote_meta", ctx=ast.Load()), args=rargs, keywords=[])
                if rname == "MatchString" and self.peek()[1] == "(":
                    rargs = self.args()
                    if len(rargs) == 2:
                        return ast.Call(func=ast.Name(id="__go_regexp_match_str", ctx=ast.Load()), args=rargs, keywords=[])
                raise UnsupportedDraft(f"unsupported regexp.{rname}")
            if tok == "mime" and self.peek()[1] == ".":
                self.next()
                _, mname = self.next()
                if mname == "TypeByExtension" and self.peek()[1] == "(":
                    margs = self.args()
                    if len(margs) == 1:
                        return ast.Call(func=ast.Name(id="__go_mime_type_by_ext", ctx=ast.Load()), args=margs, keywords=[])
                raise UnsupportedDraft(f"unsupported mime.{mname}")
            if tok in ("filepath", "path") and self.peek()[1] == ".":
                pkg_name = tok
                self.next()
                _, fname = self.next()
                if fname == "Separator" and self.peek()[1] != "(":
                    return ast.Constant(value="/")
                if self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported {pkg_name}.{fname}")
                fargs = self.args()
                if fname == "Match" and len(fargs) == 2:
                    return ast.Call(func=ast.Name(id="__go_path_match", ctx=ast.Load()), args=fargs, keywords=[])
                fmap = {"Join": "__go_path_join", "Base": "__go_path_base", "Dir": "__go_path_dir",
                        "Ext": "__go_path_ext", "Clean": "__go_path_clean", "ToSlash": "__go_path_identity",
                        "FromSlash": "__go_path_identity", "IsAbs": "__go_path_is_abs", "Rel": "__go_path_rel",
                        "EvalSymlinks": "__go_path_eval_symlinks"}
                if fname not in fmap or (fname != "Join" and len(fargs) != 1 and fname != "Rel"):
                    raise UnsupportedDraft(f"unsupported {pkg_name}.{fname}")
                return ast.Call(func=ast.Name(id=fmap[fname], ctx=ast.Load()), args=fargs, keywords=[])
            if tok == "maps" and self.peek()[1] == ".":
                self.next()
                _, mname = self.next()
                if mname in ("Keys", "Values") and self.peek()[1] == "(":
                    margs = self.args()
                    if len(margs) == 1:
                        helper = "__go_map_keys" if mname == "Keys" else "__go_map_values"
                        return ast.Call(func=ast.Name(id=helper, ctx=ast.Load()), args=margs, keywords=[])
                raise UnsupportedDraft(f"unsupported maps.{mname}")
            if tok == "lo" and self.peek()[1] == ".":
                self.next()
                _, lname = self.next()
                if lname not in ("IndexOf", "Uniq", "Contains") or self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported lo.{lname}")
                largs = self.args()
                if lname == "Contains":
                    if len(largs) != 2:
                        raise UnsupportedDraft("lo.Contains needs two arguments")
                    return ast.Call(func=ast.Attribute(value=largs[0], attr="contains", ctx=ast.Load()), args=[largs[1]], keywords=[])
                if lname == "IndexOf":
                    if len(largs) != 2:
                        raise UnsupportedDraft("lo.IndexOf needs two arguments")
                    return ast.Call(func=ast.Name(id="__go_lo_index_of", ctx=ast.Load()), args=largs, keywords=[])
                if len(largs) != 1:
                    raise UnsupportedDraft("lo.Uniq needs one argument")
                return ast.Call(func=ast.Name(id="__go_lo_uniq", ctx=ast.Load()), args=largs, keywords=[])
            if tok == "cmp" and self.peek()[1] == ".":
                self.next()
                _, cname = self.next()
                if cname != "Compare" or self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported cmp.{cname}")
                cargs = self.args()
                if len(cargs) != 2:
                    raise UnsupportedDraft("unsupported cmp.Compare arity")
                return ast.Call(func=ast.Name(id="__go_compare", ctx=ast.Load()), args=cargs, keywords=[])
            if tok == "exec" and self.peek()[1] == ".":
                self.next()
                _, ename = self.next()
                if self.peek()[1] != "(" or ename != "LookPath":
                    raise UnsupportedDraft(f"unsupported exec.{ename}")
                eargs = self.args()
                if len(eargs) != 1:
                    raise UnsupportedDraft("unsupported exec.LookPath arity")
                return ast.Call(func=ast.Name(id="__go_look_path", ctx=ast.Load()), args=eargs, keywords=[])
            if tok == "json" and self.peek()[1] == ".":
                self.next()
                _, jname = self.next()
                if self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported json.{jname}")
                jargs = self.args()
                if jname == "Marshal":
                    if len(jargs) not in (1, 2):
                        raise UnsupportedDraft("unsupported json.Marshal arity")
                    return ast.Call(func=ast.Name(id="__go_json_marshal", ctx=ast.Load()), args=jargs[:1], keywords=[])
                if jname == "Deterministic" and len(jargs) == 1:
                    return ast.Constant(value=None)
                if jname == "Unmarshal" and len(jargs) >= 2:
                    target = jargs[1]
                    if not (isinstance(target, ast.Call) and isinstance(target.func, ast.Name)
                            and target.func.id == "__go_addr" and len(target.args) == 1
                            and isinstance(target.args[0], ast.Name)):
                        raise UnsupportedDraft("unsupported json.Unmarshal target")
                    return ast.Call(func=ast.Name(id="__go_json_unmarshal", ctx=ast.Load()),
                                    args=[target.args[0], jargs[0]], keywords=[])
                raise UnsupportedDraft(f"unsupported json.{jname}")
            if tok == "http" and self.peek()[1] == ".":
                self.next()
                _, hname = self.next()
                if hname in GO_HTTP_CONSTANTS:
                    return ast.Constant(GO_HTTP_CONSTANTS[hname])
                if hname == "CanonicalHeaderKey" and self.peek()[1] == "(":
                    hargs = self.args()
                    if len(hargs) != 1:
                        raise UnsupportedDraft("unsupported http.CanonicalHeaderKey arity")
                    return ast.Call(func=ast.Name(id="__go_canonical_header_key", ctx=ast.Load()), args=hargs, keywords=[])
                if hname == "ParseTime" and self.peek()[1] == "(":
                    hargs = self.args()
                    if len(hargs) != 1:
                        raise UnsupportedDraft("unsupported http.ParseTime arity")
                    return ast.Call(func=ast.Name(id="__go_http_parse_time", ctx=ast.Load()), args=hargs, keywords=[])
                raise UnsupportedDraft(f"unsupported http.{hname}")
            if tok in ("net", "netguard") and self.peek()[1] == ".":
                self.next()
                _, nname = self.next()
                if self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported net.{nname}")
                nargs = self.args()
                net_map = {"JoinHostPort": ("__go_net_join_host_port", 2), "SplitHostPort": ("__go_net_split_host_port", 1), "ParseIP": ("__go_parse_ip", 1)}
                if nname not in net_map or len(nargs) != net_map[nname][1]:
                    raise UnsupportedDraft(f"unsupported net.{nname}")
                nname = net_map[nname][0]
                return ast.Call(func=ast.Name(id=nname, ctx=ast.Load()), args=nargs, keywords=[])
            if tok == "os" and self.peek()[1] == ".":
                self.next()
                _, oname = self.next()
                if oname in ("PathSeparator", "PathListSeparator") and self.peek()[1] != "(":
                    return ast.Constant(value="/" if oname == "PathSeparator" else ":")
                if oname in ("ModeCharDevice", "ModeType") and self.peek()[1] != "(":
                    return ast.Constant(value=2097152 if oname == "ModeCharDevice" else 2130706432)
                if oname == "Args" and self.peek()[1] != "(":
                    return ast.Call(func=ast.Name(id="__go_os_args", ctx=ast.Load()), args=[], keywords=[])
                if oname in ("Stdin", "Stdout") and self.peek()[1] == ".":
                    self.next()
                    _, smethod = self.next()
                    if smethod != "Stat" or self.peek()[1] != "(":
                        raise UnsupportedDraft(f"unsupported os.{oname}.{smethod}")
                    if self.args():
                        raise UnsupportedDraft("unsupported Stat args")
                    return ast.Call(func=ast.Name(id="__go_stdin_stat", ctx=ast.Load()), args=[ast.Constant(value=0 if oname == "Stdin" else 1)], keywords=[])
                if self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported os.{oname}")
                oargs = self.args()
                os_map = {"Getenv": "__go_getenv", "LookupEnv": "__go_lookup_env",
                          "UserHomeDir": "__go_user_home_dir", "Geteuid": "__go_geteuid",
                          "ReadFile": "__go_read_file", "Hostname": "__go_hostname",
                          "Stat": "__go_stat", "Lstat": "__go_stat", "Readlink": "__go_read_link",
                          "MkdirAll": "__go_mkdir_all", "IsNotExist": "__go_is_not_exist", "Rename": "__go_rename"}
                expected = 0 if oname in ("UserHomeDir", "Geteuid", "Hostname") else 2 if oname in ("MkdirAll", "Rename") else 1
                if oname not in os_map or len(oargs) != expected:
                    raise UnsupportedDraft(f"unsupported os.{oname}")
                return ast.Call(func=ast.Name(id=os_map[oname], ctx=ast.Load()), args=oargs, keywords=[])
            if tok == "url" and self.peek()[1] == ".":
                self.next()
                _, uname = self.next()
                if uname == "Values":
                    if self.peek()[1] != "{":
                        raise UnsupportedDraft("unsupported url.Values")
                    self.next()
                    pairs = []
                    while self.peek()[1] != "}":
                        key = self.expression()
                        if not self.accept(":"):
                            raise UnsupportedDraft("unsupported url.Values entry")
                        if self.peek()[1] == "{":
                            self.next()
                            vals = []
                            while self.peek()[1] != "}":
                                vals.append(self.expression())
                                if self.accept(","):
                                    continue
                                break
                            if not self.accept("}"):
                                raise UnsupportedDraft("unsupported url.Values value")
                            if len(vals) != 1:
                                raise UnsupportedDraft("unsupported url.Values multiple values")
                            val = vals[0]
                        else:
                            val = self.expression()
                        pairs.extend([key, val])
                        if self.accept(","):
                            continue
                        if self.peek()[1] != "}":
                            raise UnsupportedDraft("unsupported url.Values entry")
                    self.next()
                    return ast.Call(func=ast.Name(id="__go_url_values", ctx=ast.Load()), args=pairs, keywords=[])
                if self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported url.{uname}")
                uargs = self.args()
                url_map = {"QueryEscape": "__go_url_query_escape", "PathEscape": "__go_url_path_escape",
                           "QueryUnescape": "__go_url_query_unescape", "PathUnescape": "__go_url_path_unescape",
                           "Parse": "__go_url_parse", "ParseQuery": "__go_url_parse_query"}
                if uname not in url_map or len(uargs) != 1:
                    raise UnsupportedDraft(f"unsupported url.{uname}")
                return ast.Call(func=ast.Name(id=url_map[uname], ctx=ast.Load()), args=uargs, keywords=[])
            if tok == "uuid" and self.peek()[1] == ".":
                self.next()
                _, uname = self.next()
                if uname == "NewString" and self.peek()[1] == "(":
                    uargs = self.args()
                    if uargs:
                        raise UnsupportedDraft("uuid.NewString takes no arguments")
                    return ast.Call(func=ast.Name(id="__go_uuid_new_string", ctx=ast.Load()), args=[], keywords=[])
                if uname in ("NewSHA1", "Parse", "FromBytes") and self.peek()[1] == "(":
                    uargs = self.args()
                    if uname == "NewSHA1":
                        if len(uargs) != 2:
                            raise UnsupportedDraft("uuid.NewSHA1 needs two arguments")
                        return ast.Call(func=ast.Name(id="__go_uuid_new_sha1", ctx=ast.Load()), args=uargs, keywords=[])
                    if len(uargs) != 1:
                        raise UnsupportedDraft(f"uuid.{uname} needs one argument")
                    helper = "__go_uuid_parse" if uname == "Parse" else "__go_uuid_from_bytes"
                    return ast.Call(func=ast.Name(id=helper, ctx=ast.Load()), args=uargs, keywords=[])
                raise UnsupportedDraft(f"unsupported uuid.{uname}")
            if tok == "time" and self.peek()[1] == ".":
                self.next()
                _, tname = self.next()
                time_constants = {
                    "RFC3339": "RFC3339", "RFC3339Nano": "RFC3339Nano",
                    "Nanosecond": 1, "Microsecond": 1000, "Millisecond": 1000000,
                    "Second": 1000000000, "Minute": 60000000000, "Hour": 3600000000000,
                    "UTC": "UTC",
                }
                if tname in time_constants and self.peek()[1] != "(":
                    return ast.Constant(value=time_constants[tname])
                if tname == "Local" and self.peek()[1] == ".":
                    self.next()
                    _, lm = self.next()
                    if lm == "String" and self.peek()[1] == "(":
                        self.args()
                        return ast.Call(func=ast.Name(id="__go_time_local_string", ctx=ast.Load()), args=[], keywords=[])
                if self.peek()[1] == "(":
                    targs = self.args()
                    time_calls = {"Parse": "__go_time_parse", "ParseDuration": "__go_time_parse_duration", "Date": "__go_time_date",
                                  "UnixMicro": "__go_time_unix_micro",
                                  "UnixMilli": "__go_time_unix_milli", "Now": "__go_time_now",
                                  "Since": "__go_time_since", "Until": "__go_time_until",
                                  "Unix": "__go_time_unix"}
                    if tname in time_calls:
                        return ast.Call(func=ast.Name(id=time_calls[tname], ctx=ast.Load()), args=targs, keywords=[])
                raise UnsupportedDraft(f"unsupported time.{tname}")
            if tok == "fnv" and self.peek()[1] == ".":
                self.next()
                _, fname = self.next()
                if fname != "New32a" or self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported fnv.{fname}")
                fargs = self.args()
                if fargs:
                    raise UnsupportedDraft("fnv.New32a needs no arguments")
                return ast.Call(func=ast.Name(id="__go_fnv_new32a", ctx=ast.Load()), args=[], keywords=[])
            if tok == "html" and self.peek()[1] == ".":
                self.next()
                _, hname = self.next()
                if hname != "EscapeString" or self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported html.{hname}")
                hargs = self.args()
                if len(hargs) != 1:
                    raise UnsupportedDraft("html.EscapeString needs one argument")
                return ast.Call(func=ast.Name(id="__go_html_escape_string", ctx=ast.Load()), args=hargs, keywords=[])
            if tok == "runtime" and self.peek()[1] == ".":
                self.next()
                _, rname = self.next()
                runtime_constants = {"GOOS": "linux", "GOARCH": "amd64", "Compiler": "gc"}
                if rname in runtime_constants and self.peek()[1] != "(":
                    return ast.Constant(value=runtime_constants[rname])
                if rname == "Version" and self.peek()[1] == "(":
                    vargs = self.args()
                    if vargs:
                        raise UnsupportedDraft("unsupported runtime.Version args")
                    return ast.Constant(value=go_toolchain_version())
                raise UnsupportedDraft(f"unsupported runtime.{rname}")
            if tok in ("sha256", "sha512", "sha1", "md5") and self.peek()[1] == ".":
                self.next()
                _, cname = self.next()
                const_map = {("sha256", "Size"): 32, ("sha1", "Size"): 20, ("md5", "Size"): 16, ("sha512", "Size"): 64,
                             ("sha256", "BlockSize"): 64, ("md5", "BlockSize"): 64, ("sha1", "BlockSize"): 64}
                if (tok, cname) in const_map and self.peek()[1] != "(":
                    return ast.Constant(value=const_map[(tok, cname)])
                cargs = self.args()
                if cname == "New" and not cargs:
                    return ast.Call(func=ast.Name(id="__go_hash_init", ctx=ast.Load()), args=[ast.Constant(value=tok)], keywords=[])
                if cname in ("Sum256", "Sum512", "Sum", "Sum512_256", "Sum384", "Sum224") and len(cargs) == 1:
                    kind = {"Sum": tok, "Sum256": "sha256", "Sum512": "sha512", "Sum384": "sha512_384", "Sum224": "sha512_224", "Sum512_256": "sha512_256"}.get(cname, tok)
                    return ast.Call(func=ast.Name(id="__go_digest", ctx=ast.Load()), args=[ast.Constant(value=kind), cargs[0]], keywords=[])
                raise UnsupportedDraft(f"unsupported {tok}.{cname}")
            if tok == "hmac" and self.peek()[1] == ".":
                self.next()
                _, hname = self.next()
                if hname != "New" or self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported hmac.{hname}")
                self.expect("(")
                akind, algo = self.next()
                self.expect(".")
                bk, ctor = self.next()
                if akind != "id" or bk != "id" or ctor != "New" or algo not in ("sha256",):
                    raise UnsupportedDraft("unsupported hmac hash algorithm")
                self.expect(",")
                key_node = self.expression()
                self.expect(")")
                return ast.Call(func=ast.Name(id="__go_hash_init", ctx=ast.Load()), args=[ast.Constant(value="hmac_sha256"), key_node], keywords=[])
            if tok == "subtle" and self.peek()[1] == ".":
                self.next()
                _, sname = self.next()
                if sname != "ConstantTimeCompare" or self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported subtle.{sname}")
                sargs = self.args()
                if len(sargs) != 2:
                    raise UnsupportedDraft("subtle.ConstantTimeCompare needs two arguments")
                return ast.Call(func=ast.Name(id="__go_ct_compare", ctx=ast.Load()), args=sargs, keywords=[])
            if tok == "base64" and self.peek()[1] == ".":
                self.next()
                ekind, encoding = self.next()
                if ekind != "id" or not self.accept("."):
                    raise UnsupportedDraft("unsupported base64 selector")
                mkind, method = self.next()
                if mkind != "id" or self.peek()[1] != "(":
                    raise UnsupportedDraft("unsupported base64 method")
                variants = {"StdEncoding": "Standard", "RawStdEncoding": "StandardNoPad",
                            "URLEncoding": "Url", "RawURLEncoding": "UrlNoPad"}
                if encoding not in variants:
                    raise UnsupportedDraft("unsupported base64 encoding")
                bargs = self.args()
                if method == "EncodeToString" and len(bargs) == 1:
                    return ast.Call(func=ast.Name(id="__go_b64_encode", ctx=ast.Load()), args=[ast.Constant(value=variants[encoding]), bargs[0]], keywords=[])
                if method == "DecodeString" and len(bargs) == 1:
                    return ast.Call(func=ast.Name(id="__go_b64_decode", ctx=ast.Load()), args=[ast.Constant(value=variants[encoding]), bargs[0]], keywords=[])
                raise UnsupportedDraft(f"unsupported base64.{method}")
            if tok == "hex" and self.peek()[1] == ".":
                self.next()
                _, hxname = self.next()
                if self.peek()[1] != "(":
                    raise UnsupportedDraft(f"unsupported hex.{hxname}")
                hxargs = self.args()
                if hxname == "EncodeToString" and len(hxargs) == 1:
                    return ast.Call(func=ast.Name(id="__go_hex_encode", ctx=ast.Load()), args=hxargs, keywords=[])
                if hxname == "DecodeString" and len(hxargs) == 1:
                    return ast.Call(func=ast.Name(id="__go_hex_decode", ctx=ast.Load()), args=hxargs, keywords=[])
                raise UnsupportedDraft(f"unsupported hex.{hxname}")
            if tok == "func" and self.peek()[1] == "(":
                return self.func_literal()
            mapped_raw = self.param_map.get(tok, tok)
            if mapped_raw in self.closures and self.peek()[1] == "(":
                cargs = self.args()
                node = ast.Call(func=ast.Name(id="__go_inline_closure", ctx=ast.Load()), args=cargs, keywords=[])
                node.go_closure = self.closures[mapped_raw]
                return node
            if tok == "append" and self.peek()[1] == "(":
                return ast.Call(func=ast.Name(id="__go_append", ctx=ast.Load()), args=self.args(), keywords=[])
            if tok == "copy" and self.peek()[1] == "(":
                return ast.Call(func=ast.Name(id="__go_copy", ctx=ast.Load()), args=self.args(), keywords=[])
            if tok == "delete" and self.peek()[1] == "(":
                return ast.Call(func=ast.Name(id="__go_delete", ctx=ast.Load()), args=self.args(), keywords=[])
            if tok in self.named_structs and self.peek()[1] == "{":
                return self.named_struct_literal(tok)
            if tok in self.named_maps and self.peek()[1] == "{":
                self.expect("{")
                self.expect("}")
                return ast.Call(func=ast.Name(id="__go_make_map", ctx=ast.Load()),
                                args=[ast.Constant(value=self.named_maps[tok])], keywords=[])
            mapped_name = self.param_map.get(tok, tok)
            if mapped_name in self.replacers and self.peek()[1] == ".":
                self.next()
                mk, method = self.next()
                if mk == "id" and method == "Replace" and self.peek()[1] == "(":
                    xargs = self.args()
                    if len(xargs) == 1:
                        return ast.Call(func=ast.Name(id="__go_replacer", ctx=ast.Load()), args=[xargs[0]] + self.replacers[mapped_name], keywords=[])
                raise UnsupportedDraft("unsupported Go replacer method")
            return self.postfix(ast.Name(id=mapped_name, ctx=ast.Load()))
        if tok == "[":
            if self.accept("]"):
                type_parts = []
                depth = 0
                anon_fields = None
                while True:
                    kind, token = self.peek()
                    if token is None:
                        raise UnsupportedDraft("unsupported Go slice type")
                    if depth == 0 and token in ("(", "{"):
                        break
                    if depth == 0 and token == "struct" and self.i + 1 < len(self.tokens) and self.tokens[self.i + 1][1] == "{":
                        type_parts.append(self.next()[1])
                        brace_depth = 0
                        inner_tokens = []
                        while True:
                            kk, bt = self.next()
                            type_parts.append(bt)
                            if bt == "{":
                                brace_depth += 1
                                if brace_depth == 1:
                                    continue
                            elif bt == "}":
                                brace_depth -= 1
                                if brace_depth == 0:
                                    break
                            if brace_depth >= 1:
                                inner_tokens.append((kk, bt))
                        groups = [[]]
                        for tk, tt in inner_tokens:
                            if tt == ";":
                                groups.append([])
                            else:
                                groups[-1].append((tk, tt))
                        parsed_fields = []
                        for group in groups:
                            ids = [tt for tk, tt in group if tk == "id"]
                            if len(ids) >= 2:
                                parsed_fields.extend(ids[:-1])
                        if parsed_fields:
                            anon_fields = parsed_fields
                        continue
                    if token in ("[", "(", "{"):
                        depth += 1
                    elif token in ("]", ")", "}"):
                        depth -= 1
                    type_parts.append(self.next()[1])
                go_type = "[]" + "".join(type_parts)
                if self.peek()[1] == "(":
                    args = self.args()
                    if len(args) != 1:
                        raise UnsupportedDraft("unsupported Go slice conversion")
                    if go_type == "[]rune":
                        return ast.Call(func=ast.Name(id="__go_runes", ctx=ast.Load()), args=args, keywords=[])
                    return ast.Call(func=ast.Name(id="__go_slice_conv", ctx=ast.Load()), args=[ast.Constant(value=go_type)] + args, keywords=[])
                self.expect("{")
                elts = []
                while True:
                    self.skip_seps()
                    if self.accept("}"):
                        break
                    elts.append(self.slice_element())
                    self.skip_seps()
                    if not self.accept(","):
                        self.skip_seps()
                        self.expect("}")
                        break
                node = ast.Call(func=ast.Name(id="__go_typed_list", ctx=ast.Load()), args=[ast.Constant(value=go_type)] + elts, keywords=[])
                if anon_fields is not None:
                    node._anon_struct_fields = anon_fields
                if go_type.startswith("[]*"):
                    base = go_type[3:].strip()
                    pk = {"string": "str", "bool": "bool", "float64": "f64", "float32": "f64",
                          "int": "i64", "int64": "i64", "int32": "i64", "uint32": "i64", "uint64": "i64"}.get(base)
                    if pk is not None:
                        node._ptr_elem = pk
                return node
            size_parts = []
            depth = 0
            while True:
                kind, token = self.peek()
                if token is None:
                    raise UnsupportedDraft("unsupported Go array type")
                if depth == 0 and token == "]":
                    self.next()
                    break
                if token in ("[", "(", "{"):
                    depth += 1
                elif token in ("]", ")", "}"):
                    depth -= 1
                size_parts.append(self.next()[1])
            type_parts = []
            depth = 0
            while True:
                kind, token = self.peek()
                if token is None or (depth == 0 and token in ("{", "(")):
                    break
                if token in ("[", "(", "{"):
                    depth += 1
                elif token in ("]", ")", "}"):
                    depth -= 1
                type_parts.append(self.next()[1])
            go_type = "[" + "".join(size_parts) + "]" + "".join(type_parts)
            if self.peek()[1] == "(":
                args = self.args()
                return ast.Call(func=ast.Name(id="__go_slice_conv", ctx=ast.Load()), args=[ast.Constant(value=go_type)] + args, keywords=[])
            self.expect("{")
            elts = []
            while True:
                self.skip_seps()
                if self.accept("}"):
                    break
                elts.append(self.slice_element())
                self.skip_seps()
                if not self.accept(","):
                    self.skip_seps()
                    self.expect("}")
                    break
            return ast.Call(func=ast.Name(id="__go_typed_list", ctx=ast.Load()), args=[ast.Constant(value=go_type)] + elts, keywords=[])
        if tok == "(":
            expr = self.expression()
            self.expect(")")
            return self.postfix(expr)
        raise UnsupportedDraft("unsupported Go expression")


_GO_MAP_ALIAS_CACHE = {}


def go_project_map_aliases(project):
    key = str(Path(project).resolve()) if "Path" in globals() else str(project)
    cached = _GO_MAP_ALIAS_CACHE.get(key)
    if cached is not None:
        return cached
    result = {}
    try:
        paths = sorted(Path(project).rglob("*.go"))
    except OSError:
        paths = []
    for path in paths:
        if path.name.endswith("_test.go"):
            continue
        try:
            text = path.read_text(errors="replace")
        except OSError:
            continue
        for match in re.finditer(r"(?m)^\s*type\s+([A-Za-z_]\w*)\s+(map\[[^\n{]+)", text):
            btype = go_blood_type(match.group(2).strip())
            if btype:
                result[match.group(1)] = btype
    _GO_MAP_ALIAS_CACHE[key] = result
    return result
