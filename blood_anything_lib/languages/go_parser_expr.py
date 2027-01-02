"""Go parser expression mixin."""
import ast
import copy
import re
from blood_anything_lib.languages.go_common import (GO_HTTP_CONSTANTS, GO_KEYWORDS, GO_TOKEN_RE, UnsupportedDraft, find_go_function, go_blood_type, go_named_result_decls, go_project_func_aliases, go_project_map_aliases, go_project_struct_defs, go_toolchain_version, parse_go_param_names, parse_go_params, signed_int_literal, tokenize_go, unescape_js_string)


class GoParserExprMixin:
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
                if isinstance(node, ast.Name) and node.id in getattr(self, "regexp_vars", {}) and attr in ("MatchString", "ReplaceAllString", "ReplaceAllStringFunc") and self.peek()[1] == "(":
                    pat = ast.Name(id=self.regexp_vars[node.id], ctx=ast.Load())
                    margs = self.args()
                    if attr == "MatchString" and len(margs) == 1:
                        node = ast.Call(func=ast.Name(id="__go_regexp_dyn_match", ctx=ast.Load()), args=[pat, margs[0]], keywords=[])
                        continue
                    if attr == "ReplaceAllString" and len(margs) == 2:
                        node = ast.Call(func=ast.Name(id="__go_regexp_dyn_replace", ctx=ast.Load()), args=[pat, margs[0], margs[1]], keywords=[])
                        continue
                    if attr == "ReplaceAllStringFunc" and len(margs) == 2:
                        node = ast.Call(func=ast.Name(id="__go_regexp_dyn_replace_func", ctx=ast.Load()), args=[pat, margs[0], margs[1]], keywords=[])
                        continue
                    raise UnsupportedDraft(f"unsupported regexp method {attr}")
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
