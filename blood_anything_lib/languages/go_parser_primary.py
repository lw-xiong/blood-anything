"""Go parser primary/postfix expression mixin."""
import ast
import copy
import re
from blood_anything_lib.languages.go_common import (GO_HTTP_CONSTANTS, GO_KEYWORDS, GO_TOKEN_RE, UnsupportedDraft, find_go_function, go_blood_type, go_named_result_decls, go_project_func_aliases, go_project_map_aliases, go_project_struct_defs, go_toolchain_version, parse_go_param_names, parse_go_params, signed_int_literal, tokenize_go, unescape_js_string)


class GoParserPrimaryMixin:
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
            conversions = {"int": "int", "int8": "int", "int16": "int", "int32": "int", "int64": "int", "uint": "int", "uint8": "int", "uint16": "int", "uint32": "int", "uint64": "int", "uintptr": "int", "float32": "float", "float64": "float", "string": "__go_string", "bool": "bool", "byte": "__go_byte", "rune": "__go_rune"}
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
                bmap = {"Contains": "__go_bytes_contains", "HasPrefix": "__go_bytes_has_prefix", "HasSuffix": "__go_bytes_has_suffix", "Equal": "__go_bytes_equal", "IndexByte": "__go_bytes_index_byte", "Repeat": "__go_bytes_repeat"}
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
                if rname == "MustCompile" and self.peek()[1] == "(":
                    rargs = self.args()
                    if len(rargs) == 1:
                        return ast.Call(func=ast.Name(id="__go_regexp_must_compile", ctx=ast.Load()), args=rargs, keywords=[])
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
