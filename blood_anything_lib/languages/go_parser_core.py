"""Go parser core mixin: lexer cursor and statement parsing."""
import ast
import copy
import re
from blood_anything_lib.languages.go_common import (GO_HTTP_CONSTANTS, GO_KEYWORDS, GO_TOKEN_RE, UnsupportedDraft, find_go_function, go_blood_type, go_named_result_decls, go_project_func_aliases, go_project_map_aliases, go_project_struct_defs, go_toolchain_version, parse_go_param_names, parse_go_params, signed_int_literal, tokenize_go, unescape_js_string)


class GoParserCoreMixin:
    def __init__(self, source, param_map, struct_defs=None, func_aliases=None, named_maps=None, named_results=None):
        self.tokens = tokenize_go(source)
        self.i = 0
        self.param_map = param_map
        self.builder_vars = set()
        self.replacers = {}
        self.hashers = {}
        self.closures = {}
        self.regexp_vars = {}
        self.regexp_seq = 0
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
                kind_map = {"string": "str", "bool": "bool", "float64": "f64", "float32": "f64",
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
            if (len(names) == 1 and isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name)
                    and expr.func.id == "__go_regexp_must_compile" and len(expr.args) == 1):
                self.regexp_seq += 1
                pat_name = f"__go_rxpat_{self.regexp_seq}"
                self.regexp_vars[self.param_map.get(names[0], names[0])] = pat_name
                self.accept(";")
                return [ast.Assign(targets=[ast.Name(id=pat_name, ctx=ast.Store())], value=expr.args[0])]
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
            if (len(targets) == 2 and isinstance(targets[0], ast.Name) and targets[0].id != "_"
                    and isinstance(targets[1], ast.Name) and isinstance(expr, ast.Call)
                    and isinstance(expr.func, ast.Name) and expr.func.id == "__go_regexp_compile"
                    and len(expr.args) == 1):
                self.regexp_seq += 1
                pat_name = f"__go_rxpat_{self.regexp_seq}"
                self.regexp_vars[targets[0].id] = pat_name
                pat_expr = expr.args[0]
                ok_expr = ast.Call(func=ast.Name(id="__go_regexp_compile_ok", ctx=ast.Load()), args=[pat_expr], keywords=[])
                self.accept(";")
                return [ast.Assign(targets=[ast.Name(id=pat_name, ctx=ast.Store())], value=pat_expr),
                        ast.Assign(targets=[targets[1]], value=ok_expr)]
            if (len(targets) == 1 and isinstance(targets[0], ast.Name) and isinstance(expr, ast.Call)
                    and isinstance(expr.func, ast.Name) and expr.func.id == "__go_regexp_must_compile"
                    and len(expr.args) == 1):
                self.regexp_seq += 1
                pat_name = f"__go_rxpat_{self.regexp_seq}"
                self.regexp_vars[targets[0].id] = pat_name
                self.accept(";")
                return ast.Assign(targets=[ast.Name(id=pat_name, ctx=ast.Store())], value=expr.args[0])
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
