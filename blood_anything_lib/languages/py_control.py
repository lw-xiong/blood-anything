"""Statement/control-flow translation mixin."""
import ast
import json
import copy
import types
from blood_anything_lib.languages.py_common import (UnsupportedDraft, blood_interp, signed_int_literal, http_parse_time_expr, time_ns_from_civil_expr, time_civil_from_ns_expr)
from blood_anything_lib.languages.go_regex_handlers import (find_pattern, match_pattern, replace_pattern)
from blood_anything_lib.languages.go_regex import (_rx_byte_cond, _rx_parse_class, _rx_tokens, _rx_simple_class_match)
from blood_anything_lib.languages.go_types import (go_blood_type, go_return_blood_type)
from blood_anything_lib.recorders.common import (blood_default_literal, blood_literal, blood_type, normalize_structured, option_inner, safe_str, tuple_parts, type_name)


class PyControlMixin:
    def stmt_lines(self, stmts):
        saved_declared = set(self.declared)
        saved_types = dict(self.types)
        try:
            return self._stmt_lines(stmts)
        finally:
            self.declared = saved_declared
            self.types = saved_types
    def _stmt_lines(self, stmts):
        lines = []
        for stmt in stmts:
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                continue
            if isinstance(stmt, ast.Pass):
                continue
            if (
                isinstance(stmt, ast.Expr)
                and isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Attribute)
                and isinstance(stmt.value.func.value, ast.Name)
                and stmt.value.func.value.id == "log"
                and stmt.value.func.attr in ("Info", "Warn", "Error", "Debug", "Print", "Println", "Printf")
            ):
                lines.append(f"// shortcut: log.{stmt.value.func.attr} statement skipped")
                continue
            tuple_lines = self.tuple_assign_lines(stmt)
            if tuple_lines is not None:
                lines.extend(tuple_lines)
                continue
            assign = self.assign_text(stmt)
            if assign is not None:
                lines.append(assign)
                continue
            if isinstance(stmt, ast.For):
                lines.append(self.for_text(stmt))
                continue
            if isinstance(stmt, ast.While):
                lines.append(self.while_text(stmt))
                continue
            if isinstance(stmt, ast.If):
                cond_code, cond_type = self.expr(stmt.test)
                if cond_type != "bool":
                    raise UnsupportedDraft("if condition is not bool")
                body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
                text = f"if {cond_code} {{\n{body}\n}}"
                if stmt.orelse:
                    other = "\n".join("    " + line for line in self.stmt_lines(stmt.orelse))
                    text = f"if {cond_code} {{\n{body}\n}} else {{\n{other}\n}}"
                lines.append(text)
                continue
            append = self.append_text(stmt)
            if append is not None:
                lines.append(append)
                continue
            if isinstance(stmt, ast.Return) and stmt.value is not None:
                if isinstance(stmt.value, ast.Constant) and stmt.value.value is None:
                    if isinstance(self.ret, str) and self.ret.startswith("option<") and self.ret.endswith(">"):
                        lines.append("return .None")
                        continue
                    if isinstance(self.ret, str) and self.ret.startswith("list<") and self.ret.endswith(">"):
                        lines.append(f"return Vec.new<{blood_type(self.ret[5:-1])}>()")
                        continue
                    if isinstance(self.ret, str) and self.ret.startswith("map<str, ") and self.ret.endswith(">"):
                        lines.append(f"return Map.new<str, {blood_type(self.ret[9:-1])}>()")
                        continue
                if isinstance(stmt.value, ast.Tuple) and isinstance(self.ret, str) and self.ret.startswith("tuple<"):
                    expected = tuple_parts(self.ret)
                    if expected and len(expected) == len(stmt.value.elts):
                        pieces = []
                        types = []
                        saved_ret = self.ret
                        for elt, target_part in zip(stmt.value.elts, expected):
                            self.ret = target_part
                            try:
                                part_code, part_type = self.expr(elt)
                            finally:
                                self.ret = saved_ret
                            part_code, part_type = self.coerce_return_constant(elt, part_code, part_type, target_part)
                            if part_type == "str" and isinstance(elt, ast.Name):
                                part_code = f"{part_code}.clone()"
                            pieces.append(part_code)
                            types.append(part_type)
                        code, btype = "(" + ", ".join(pieces) + ")", "tuple<" + ", ".join(types) + ">"
                    else:
                        code, btype = self.expr(stmt.value)
                        code, btype = self.coerce_return_constant(stmt.value, code, btype)
                else:
                    code, btype = self.expr(stmt.value)
                    code, btype = self.coerce_return_constant(stmt.value, code, btype)
                if btype != self.ret:
                    raise UnsupportedDraft(f"return type mismatch: {btype} != {self.ret}")
                lines.append(f"return {self.return_value(stmt.value, code, btype)}")
                continue
            if isinstance(stmt, ast.Break):
                lines.append("break")
                continue
            if isinstance(stmt, ast.Continue):
                lines.append("continue")
                continue
            if isinstance(stmt, ast.Raise):
                lines.append(self.raise_text(stmt))
                continue
            raise UnsupportedDraft("unsupported loop statement")
        return lines
    def while_text(self, stmt):
        if stmt.orelse:
            raise UnsupportedDraft("while else is unsupported")
        saved_types = dict(self.types)
        saved_declared = set(self.declared)
        try:
            body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
            if isinstance(stmt.test, ast.Constant) and stmt.test.value is True:
                return f"loop {{\n{body}\n}}"
            cond_code, cond_type = self.expr(stmt.test)
            if cond_type != "bool":
                raise UnsupportedDraft("while condition is not bool")
            return f"while {cond_code} {{\n{body}\n}}"
        finally:
            self.types = saved_types
            self.declared = saved_declared
    def iter_expr(self, node):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "__go_values" and len(node.args) == 1 and not node.keywords:
            code, typ = self.expr(node.args[0])
            if isinstance(typ, str) and typ.startswith("map<str, ") and typ.endswith(">"):
                return f"{code}.values()", typ[9:-1]
            if isinstance(typ, str) and typ.startswith("list<") and typ.endswith(">"):
                return code, typ[5:-1]
            raise UnsupportedDraft("unsupported Go range value source")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "range":
            args = node.args
            if len(args) == 1:
                start_code = "0i64"
                stop_code, stop_type = self.expr(args[0])
                if isinstance(args[0], ast.Constant) and isinstance(args[0].value, int):
                    stop_code = f"{stop_code}i64"
            elif len(args) in (2, 3):
                start_code, start_type = self.expr(args[0])
                stop_code, stop_type = self.expr(args[1])
                if start_type != "i64":
                    raise UnsupportedDraft("range start must be i64")
                if isinstance(args[0], ast.Constant) and isinstance(args[0].value, int):
                    start_code = f"{start_code}i64"
                if isinstance(args[1], ast.Constant) and isinstance(args[1].value, int):
                    stop_code = f"{stop_code}i64"
                if len(args) == 3:
                    if not (isinstance(args[2], ast.Constant) and args[2].value == 1):
                        raise UnsupportedDraft("only range step 1 is supported")
            else:
                raise UnsupportedDraft("unsupported range call")
            if stop_type != "i64":
                raise UnsupportedDraft("range bound must be i64")
            return f"{start_code}..{stop_code}", "i64"
        iter_code, iter_type = self.expr(node)
        if isinstance(iter_type, str) and iter_type.startswith("map<str, ") and iter_type.endswith(">"):
            return f"{iter_code}.keys()", "str"
        if not (isinstance(iter_type, str) and iter_type.startswith("list<") and iter_type.endswith(">")):
            raise UnsupportedDraft("unsupported for iterable")
        return iter_code, iter_type[5:-1]
    def enumerate_for(self, stmt):
        if not (
            isinstance(stmt.target, ast.Tuple)
            and len(stmt.target.elts) == 2
            and all(isinstance(element, ast.Name) for element in stmt.target.elts)
        ):
            raise UnsupportedDraft("unsupported for target")
        call = stmt.iter
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "enumerate"):
            raise UnsupportedDraft("unsupported for target")
        start_node = None
        if len(call.args) == 1 and not call.keywords:
            pass
        elif len(call.args) == 2 and not call.keywords:
            start_node = call.args[1]
        elif len(call.args) == 1 and len(call.keywords) == 1 and call.keywords[0].arg == "start":
            start_node = call.keywords[0].value
        else:
            raise UnsupportedDraft("unsupported for target")
        index_name = stmt.target.elts[0].id
        value_name = stmt.target.elts[1].id
        seq_code, seq_type = self.expr(call.args[0])
        if not (isinstance(seq_type, str) and seq_type.startswith("list<") and seq_type.endswith(">")):
            raise UnsupportedDraft("unsupported for iterable")
        value_type = seq_type[5:-1]
        start_code = None
        if start_node is not None:
            start_code, start_type = self.expr(start_node)
            if start_type != "i64":
                raise UnsupportedDraft("enumerate start must be i64")
        saved_types = dict(self.types)
        saved_declared = set(self.declared)
        try:
            self.types[index_name] = "i64"
            self.types[value_name] = value_type
            self.declared.add(index_name)
            self.declared.add(value_name)
            body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
        finally:
            self.types = saved_types
            self.declared = saved_declared
        index_var = f"{index_name}_index"
        while index_var in self.types or index_var in self.params:
            index_var += "_"
        access = f"{seq_code}[{index_var}.to_u64()]"
        if value_type == "str":
            access += ".clone()"
        start_lines = ""
        index_expr = index_var
        if start_code is not None:
            start_var = f"{index_name}_start"
            while start_var in self.types or start_var in self.params or start_var == index_var:
                start_var += "_"
            start_lines = f"let {start_var} = {start_code}\n"
            index_expr = f"{index_var} + {start_var}"
        return (
            f"{start_lines}for {index_var} in 0..({seq_code}.len().to_i64()) {{\n"
            f"    let {index_name} = {index_expr}\n"
            f"    let {value_name} = {access}\n"
            f"{body}\n}}"
        )
    def for_text(self, stmt):
        if isinstance(stmt.target, ast.Tuple):
            items_source = None
            if (
                len(stmt.target.elts) == 2
                and all(isinstance(element, ast.Name) for element in stmt.target.elts)
                and isinstance(stmt.iter, ast.Call)
                and isinstance(stmt.iter.func, ast.Attribute)
                and stmt.iter.func.attr == "items"
                and not stmt.iter.args
                and not stmt.iter.keywords
            ):
                items_source = stmt.iter.func.value
            elif (
                len(stmt.target.elts) == 2
                and all(isinstance(element, ast.Name) for element in stmt.target.elts)
                and isinstance(stmt.iter, ast.Call)
                and isinstance(stmt.iter.func, ast.Name)
                and stmt.iter.func.id == "__go_pairs"
                and len(stmt.iter.args) == 1
                and not stmt.iter.keywords
            ):
                items_source = stmt.iter.args[0]
            if items_source is not None:
                map_code, map_type = self.expr(items_source)
                if isinstance(map_type, str) and map_type.startswith("list<") and map_type.endswith(">"):
                    synthetic = ast.For(target=stmt.target, iter=ast.Call(func=ast.Name(id="enumerate", ctx=ast.Load()), args=[items_source], keywords=[]), body=stmt.body)
                    return self.enumerate_for(synthetic)
                if isinstance(map_type, str) and map_type.startswith("map<str, ") and map_type.endswith(">"):
                    key_name = stmt.target.elts[0].id
                    value_name = stmt.target.elts[1].id
                    value_type = map_type[9:-1]
                    entry_var = f"{key_name}_entry"
                    while entry_var in self.types or entry_var in self.params:
                        entry_var += "_"
                    saved_types = dict(self.types)
                    saved_declared = set(self.declared)
                    try:
                        self.types[key_name] = "str"
                        self.types[value_name] = value_type
                        self.declared.add(key_name)
                        self.declared.add(value_name)
                        body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
                    finally:
                        self.types = saved_types
                        self.declared = saved_declared
                    return (
                        f"for {entry_var} in {map_code}.entries() {{\n"
                        f"    let {key_name} = {entry_var}.0\n"
                        f"    let {value_name} = {entry_var}.1\n"
                        f"{body}\n}}"
                    )
                if map_type == "str":
                    index_name = stmt.target.elts[0].id
                    rune_name = stmt.target.elts[1].id
                    saved_types = dict(self.types)
                    saved_declared = set(self.declared)
                    try:
                        if index_name != "_":
                            self.types[index_name] = "i64"
                            self.declared.add(index_name)
                        if rune_name != "_":
                            self.types[rune_name] = "i64"
                            self.declared.add(rune_name)
                        body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
                    finally:
                        self.types = saved_types
                        self.declared = saved_declared
                    pair_var = "go_str_pair"
                    while pair_var in self.types or pair_var in self.params:
                        pair_var += "_"
                    index_decl = "" if index_name == "_" else f"    let {index_name}: i64 = {pair_var}_ix.to_i64()\n"
                    rune_decl = "" if rune_name == "_" else f"    let {rune_name}: i64 = {pair_var}_ch.to_i64()\n"
                    return (
                        f"for {pair_var} in {map_code}.char_indices() {{\n"
                        f"    let {pair_var}_ix: u64 = {pair_var}.0\n"
                        f"    let {pair_var}_ch: u32 = {pair_var}.1\n"
                        f"{index_decl}{rune_decl}"
                        f"{body}\n}}\n"
                    )
                if map_type == "bytes":
                    index_name = stmt.target.elts[0].id
                    byte_name = stmt.target.elts[1].id
                    saved_types = dict(self.types)
                    saved_declared = set(self.declared)
                    try:
                        if index_name != "_":
                            self.types[index_name] = "i64"
                            self.declared.add(index_name)
                        if byte_name != "_":
                            self.types[byte_name] = "i64"
                            self.declared.add(byte_name)
                        body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
                    finally:
                        self.types = saved_types
                        self.declared = saved_declared
                    loop_var = "go_bp_ix"
                    while loop_var in self.types or loop_var in self.params:
                        loop_var += "_"
                    src_var = "go_bp_src"
                    while src_var in self.types or src_var in self.params:
                        src_var += "_"
                    index_decl = "" if index_name == "_" else f"    let {index_name}: i64 = {loop_var}\n"
                    byte_decl = "" if byte_name == "_" else f"    let {byte_name}: i64 = {src_var}[{loop_var}.to_u64()].to_i64()\n"
                    return (
                        f"let {src_var}: Vec<u8> = ({map_code}).clone()\n"
                        f"for {loop_var} in 0..{src_var}.len().to_i64() {{\n"
                        f"{index_decl}{byte_decl}{body}\n}}\n"
                    )
            return self.enumerate_for(stmt)
        if (
            isinstance(stmt.target, ast.Name)
            and isinstance(stmt.iter, ast.Call)
            and isinstance(stmt.iter.func, ast.Name)
            and stmt.iter.func.id == "range"
            and len(stmt.iter.args) == 3
            and not stmt.iter.keywords
            and signed_int_literal(stmt.iter.args[2]) is not None
            and signed_int_literal(stmt.iter.args[2]) not in (0, 1)
        ):
            start_code, start_type = self.expr(stmt.iter.args[0])
            stop_code, stop_type = self.expr(stmt.iter.args[1])
            if start_type != "i64" or stop_type != "i64":
                raise UnsupportedDraft("range bounds must be i64")
            target = stmt.target.id
            step = signed_int_literal(stmt.iter.args[2])
            comparison = "<" if step > 0 else ">"
            already_declared = target in self.declared
            saved_types = dict(self.types)
            saved_declared = set(self.declared)
            try:
                self.types[target] = "i64"
                self.declared.add(target)
                body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
            finally:
                self.types = saved_types
                self.declared = saved_declared
            stop_var = "range_stop"
            while stop_var in self.types or stop_var in self.params or stop_var == target:
                stop_var += "_"
            decl = f"{target} = {start_code}" if already_declared else f"let {target} = {start_code}"
            return (
                f"{decl}\n"
                f"let {stop_var} = {stop_code}\n"
                f"while {target} {comparison} {stop_var} {{\n"
                f"{body}\n"
                f"    {target} = {target} + {step}i64\n"
                f"}}"
            )
        if (
            isinstance(stmt.target, ast.Name)
            and isinstance(stmt.iter, ast.Call)
            and isinstance(stmt.iter.func, ast.Name)
            and stmt.iter.func.id == "__go_keys"
            and len(stmt.iter.args) == 1
            and not stmt.iter.keywords
        ):
            source = stmt.iter.args[0]
            map_code, map_type = self.expr(source)
            if isinstance(map_type, str) and map_type.startswith("map<str, ") and map_type.endswith(">"):
                target = stmt.target.id
                saved_types = dict(self.types)
                saved_declared = set(self.declared)
                try:
                    self.types[target] = "str"
                    body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
                finally:
                    self.types = saved_types
                    self.declared = saved_declared
                return f"for {target} in {map_code}.keys() {{\n{body}\n}}"
            if map_type == "i64":
                synthetic = ast.For(target=stmt.target, iter=ast.Call(func=ast.Name(id="range", ctx=ast.Load()), args=[ast.Constant(value=0), source], keywords=[]), body=stmt.body)
                return self.for_text(synthetic)
            if map_type == "json":
                target = stmt.target.id
                saved_types = dict(self.types)
                saved_declared = set(self.declared)
                try:
                    self.types[target] = "str"
                    body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
                finally:
                    self.types = saved_types
                    self.declared = saved_declared
                pfx = self.fresh("go_jk")
                v, arr, n, i = pfx + "_v", pfx + "_ks", pfx + "_n", pfx + "_i"
                return (
                    f"let {v}: std.json.Value = {map_code}\n"
                    f"let {arr}: Vec<str> = Vec.new<str>()\n"
                    f"match {v} {{\n"
                    f"    std.json.Value.Object {{ keys, values }} => {{\n"
                    f"        let {n}: u64 = keys.len()\n"
                    f"        let {i}: u64 = 0u64\n"
                    f"        while {i} < {n} {{\n"
                    f"            {arr}.push(keys.get({i}).clone())\n"
                    f"            {i} = {i} + 1u64\n"
                    f"        }}\n"
                    f"    }},\n"
                    f"    _ => {{}},\n"
                    f"}}\n"
                    f"for {target} in {arr} {{\n{body}\n}}"
                )
            synthetic = ast.For(target=stmt.target, iter=ast.Call(func=ast.Name(id="range", ctx=ast.Load()), args=[ast.Call(func=ast.Name(id="len", ctx=ast.Load()), args=[source], keywords=[])], keywords=[]), body=stmt.body)
            return self.for_text(synthetic)
        if (
            isinstance(stmt.target, ast.Name)
            and isinstance(stmt.iter, ast.Call)
            and isinstance(stmt.iter.func, ast.Name)
            and stmt.iter.func.id == "__go_values"
            and len(stmt.iter.args) == 1
            and not stmt.iter.keywords
        ):
            source = stmt.iter.args[0]
            source_code, source_type = self.expr(source)
            if source_type == "json":
                target = stmt.target.id
                saved_types = dict(self.types)
                saved_declared = set(self.declared)
                try:
                    self.types[target] = "json"
                    body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
                finally:
                    self.types = saved_types
                    self.declared = saved_declared
                pfx = self.fresh("go_jv")
                v, arr, i, n = pfx + "_v", pfx + "_a", pfx + "_i", pfx + "_n"
                return (
                    f"let {v}: std.json.Value = {source_code}\n"
                    f"let {arr}: Vec<std.json.Value> = Vec.new<std.json.Value>()\n"
                    f"match {v} {{\n"
                    f"    std.json.Value.List {{ items }} => {{\n"
                    f"        let {i}: u64 = 0u64\n"
                    f"        let {n}: u64 = items.len()\n"
                    f"        while {i} < {n} {{\n"
                    f"            {arr}.push(items.get({i}).clone())\n"
                    f"            {i} = {i} + 1u64\n"
                    f"        }}\n"
                    f"    }},\n"
                    f"    _ => {{}},\n"
                    f"}}\n"
                    f"for {target} in {arr} {{\n{body}\n}}"
                )
            if source_type == "bytes":
                target = stmt.target.id
                ch_var = "go_byte_ch"
                while ch_var in self.types or ch_var in self.params:
                    ch_var += "_"
                saved_types = dict(self.types)
                saved_declared = set(self.declared)
                try:
                    self.types[target] = "i64"
                    self.declared.add(target)
                    body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
                finally:
                    self.types = saved_types
                    self.declared = saved_declared
                return (
                    f"for {ch_var} in {source_code} {{\n"
                    f"    let {target}: i64 = {ch_var}.to_i64()\n"
                    f"{body}\n"
                    f"}}"
                )
            if source_type == "str":
                target = stmt.target.id
                ch_var = "go_char"
                u_var = "go_u32"
                while ch_var in self.types or ch_var in self.params:
                    ch_var += "_"
                while u_var in self.types or u_var in self.params or u_var == ch_var:
                    u_var += "_"
                saved_types = dict(self.types)
                saved_declared = set(self.declared)
                try:
                    self.types[target] = "i64"
                    self.declared.add(target)
                    body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
                finally:
                    self.types = saved_types
                    self.declared = saved_declared
                return (
                    f"for {ch_var} in {source_code}.chars() {{\n"
                    f"    let {u_var}: u32 = {ch_var}\n"
                    f"    let {target}: i64 = {u_var}.to_i64()\n"
                    f"{body}\n"
                    f"}}"
                )
        if not isinstance(stmt.target, ast.Name):
            raise UnsupportedDraft("unsupported for target")
        target = stmt.target.id
        saved_types = dict(self.types)
        saved_declared = set(self.declared)
        try:
            bounds, target_type = self.iter_expr(stmt.iter)
            self.types[target] = target_type
            body = "\n".join("    " + line for line in self.stmt_lines(stmt.body))
            return f"for {target} in {bounds} {{\n{body}\n}}"
        finally:
            self.types = saved_types
            self.declared = saved_declared
    def listcomp_return(self, node):
        if len(node.generators) != 1:
            raise UnsupportedDraft("only single-generator comprehensions are supported")
        gen = node.generators[0]
        if gen.is_async or not isinstance(gen.target, ast.Name):
            raise UnsupportedDraft("unsupported comprehension target")
        saved_types = dict(self.types)
        saved_declared = set(self.declared)
        try:
            bounds, target_type = self.iter_expr(gen.iter)
            self.types[gen.target.id] = target_type
            conditions = []
            for condition in gen.ifs:
                cond_code, cond_type = self.expr(condition)
                if cond_type != "bool":
                    raise UnsupportedDraft("comprehension condition is not bool")
                conditions.append(f"({cond_code})")
            code, btype = self.expr(node.elt)
            if btype.startswith("map<"):
                raise UnsupportedDraft("map comprehension is unsupported")
            result_type = f"list<{btype}>"
            if result_type != self.ret:
                raise UnsupportedDraft(f"return type mismatch: {btype} != {self.ret}")
            pushed = f"{code}.clone()" if isinstance(node.elt, ast.Name) and (btype == "str" or btype.startswith("list<")) else code
            body = f"out.push({pushed})"
            if conditions:
                body = f"if {' && '.join(conditions)} {{\n    {body}\n}}"
            return [
                ("stmt", f"let out = Vec.new<{blood_type(btype)}>()"),
                ("stmt", f"for {gen.target.id} in {bounds} {{\n    {body}\n}}"),
                ("expr", "out"),
            ]
        finally:
            self.types = saved_types
            self.declared = saved_declared
    def dictcomp_return(self, node):
        if len(node.generators) != 1:
            raise UnsupportedDraft("only single-generator comprehensions are supported")
        gen = node.generators[0]
        if gen.is_async or not isinstance(gen.target, ast.Name):
            raise UnsupportedDraft("unsupported comprehension target")
        expected_inner = self.ret[9:-1]
        saved_types = dict(self.types)
        saved_declared = set(self.declared)
        try:
            bounds, target_type = self.iter_expr(gen.iter)
            self.types[gen.target.id] = target_type
            conditions = []
            for condition in gen.ifs:
                cond_code, cond_type = self.expr(condition)
                if cond_type != "bool":
                    raise UnsupportedDraft("comprehension condition is not bool")
                conditions.append(f"({cond_code})")
            key_code, key_type = self.expr(node.key)
            if key_type != "str":
                raise UnsupportedDraft("map key must be str")
            value_code, value_type = self.expr(node.value)
            if value_type != expected_inner:
                raise UnsupportedDraft("comprehension value type mismatch")
            if isinstance(node.key, ast.Name) and key_type == "str":
                key_code = f"{key_code}.clone()"
            if expected_inner == "str" and isinstance(node.value, ast.Name):
                value_code = f"{value_code}.clone()"
            body = (
                f"let comp_key = {key_code}\n"
                f"    let comp_value = {value_code}\n"
                f"    out.insert(comp_key, comp_value)"
            )
            if conditions:
                body = f"if {' && '.join(conditions)} {{\n        {body}\n    }}"
            return [
                ("stmt", f"let out = Map.new<str, {blood_type(expected_inner)}>()"),
                ("stmt", f"for {gen.target.id} in {bounds} {{\n    {body}\n}}"),
                ("expr", "out"),
            ]
        finally:
            self.types = saved_types
            self.declared = saved_declared
    def block(self, stmts, final=True):
        lines = []
        for index, stmt in enumerate(stmts):
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                continue
            if isinstance(stmt, ast.Pass):
                continue
            if isinstance(stmt, ast.Return):
                if index != len(stmts) - 1 or stmt.value is None:
                    raise UnsupportedDraft("unsupported return placement")
                if isinstance(stmt.value, ast.Constant) and stmt.value.value is None:
                    if isinstance(self.ret, str) and self.ret.startswith("list<") and self.ret.endswith(">"):
                        lines.append(("expr", f"Vec.new<{blood_type(self.ret[5:-1])}>()"))
                        return lines
                    if isinstance(self.ret, str) and self.ret.startswith("map<str, ") and self.ret.endswith(">"):
                        lines.append(("expr", f"Map.new<str, {blood_type(self.ret[9:-1])}>()"))
                        return lines
                    raise UnsupportedDraft("unsupported nil return")
                if isinstance(stmt.value, ast.ListComp):
                    lines.extend(self.listcomp_return(stmt.value))
                    return lines
                if isinstance(stmt.value, ast.DictComp):
                    if not (isinstance(self.ret, str) and self.ret.startswith("map<str, ") and self.ret.endswith(">")):
                        raise UnsupportedDraft(f"return type mismatch: {btype} != {self.ret}")
                    lines.extend(self.dictcomp_return(stmt.value))
                    return lines
                if (
                    isinstance(stmt.value, ast.BinOp)
                    and isinstance(stmt.value.op, ast.Add)
                    and isinstance(self.ret, str)
                    and self.ret.startswith("list<")
                    and self.ret.endswith(">")
                    and not isinstance(stmt.value.left, ast.List)
                    and not isinstance(stmt.value.right, ast.List)
                ):
                    left_code, left_type = self.expr(stmt.value.left)
                    right_code, right_type = self.expr(stmt.value.right)
                    if left_type != self.ret or right_type != self.ret:
                        raise UnsupportedDraft("list concatenation type mismatch")
                    inner = self.ret[5:-1]
                    out_var = "concat_out"
                    while out_var in self.types or out_var in self.params:
                        out_var += "_"
                    item_var = "concat_item"
                    while item_var in self.types or item_var in self.params or item_var == out_var:
                        item_var += "_"
                    pushed = f"{item_var}.clone()" if inner == "str" else item_var
                    lines.append(("stmt", f"let {out_var} = {left_code}.clone()"))
                    lines.append(("stmt", f"for {item_var} in {right_code} {{\n    {out_var}.push({pushed})\n}}"))
                    lines.append(("expr", out_var))
                    return lines
                if (
                    isinstance(stmt.value, ast.BinOp)
                    and isinstance(stmt.value.op, ast.Add)
                    and isinstance(self.ret, str)
                    and self.ret.startswith("list<")
                    and self.ret.endswith(">")
                    and isinstance(stmt.value.left, ast.List)
                    and not isinstance(stmt.value.right, ast.List)
                ):
                    right_code, right_type = self.expr(stmt.value.right)
                    if right_type != self.ret:
                        raise UnsupportedDraft("list concatenation type mismatch")
                    inner = self.ret[5:-1]
                    lines.append(("stmt", f"let out = Vec.new<{blood_type(inner)}>()"))
                    for element in stmt.value.left.elts:
                        element_code, element_type = self.expr(element)
                        if element_type != inner:
                            raise UnsupportedDraft("list concatenation element type mismatch")
                        if inner == "str" and not isinstance(element, ast.Constant):
                            element_code = f"{element_code}.clone()"
                        lines.append(("stmt", f"out.push({element_code})"))
                    item_var = "concat_item"
                    while item_var in self.types or item_var in self.params:
                        item_var += "_"
                    pushed = f"{item_var}.clone()" if inner == "str" else item_var
                    lines.append(("stmt", f"for {item_var} in {right_code} {{\n    out.push({pushed})\n}}"))
                    lines.append(("expr", "out"))
                    return lines
                if (
                    isinstance(stmt.value, ast.BinOp)
                    and isinstance(stmt.value.op, ast.Add)
                    and isinstance(self.ret, str)
                    and self.ret.startswith("list<")
                    and self.ret.endswith(">")
                    and isinstance(stmt.value.right, ast.List)
                ):
                    left_code, left_type = self.expr(stmt.value.left)
                    if left_type != self.ret:
                        raise UnsupportedDraft("list concatenation type mismatch")
                    inner = self.ret[5:-1]
                    lines.append(("stmt", f"let out = {left_code}.clone()"))
                    for element in stmt.value.right.elts:
                        element_code, element_type = self.expr(element)
                        if element_type != inner:
                            raise UnsupportedDraft("list concatenation element type mismatch")
                        if inner == "str":
                            element_code = f"{element_code}.clone()"
                        lines.append(("stmt", f"out.push({element_code})"))
                    lines.append(("expr", "out"))
                    return lines
                if isinstance(stmt.value, ast.Dict):
                    if not (isinstance(self.ret, str) and self.ret.startswith("map<str, ") and self.ret.endswith(">")):
                        raise UnsupportedDraft(f"return type mismatch: {btype} != {self.ret}")
                    expected_inner = self.ret[9:-1]
                    entries = []
                    inner = None
                    for key_node, value_node in zip(stmt.value.keys, stmt.value.values):
                        if key_node is None:
                            raise UnsupportedDraft("dict unpacking is unsupported")
                        key_code, key_type = self.expr(key_node)
                        if key_type != "str":
                            raise UnsupportedDraft("map key must be str")
                        val_code, val_type = self.expr(value_node)
                        if val_type not in ("i64", "f64", "bool", "str"):
                            raise UnsupportedDraft("unsupported map value type in draft")
                        if inner is None:
                            inner = val_type
                        elif inner != val_type:
                            raise UnsupportedDraft("map value type mismatch")
                        key_value = f"{key_code}.clone()" if key_type == "str" and not isinstance(key_node, ast.Constant) else key_code
                        item_value = f"{val_code}.clone()" if val_type == "str" and not isinstance(value_node, ast.Constant) else val_code
                        entries.append((key_value, item_value))
                    if inner is not None and inner != expected_inner:
                        raise UnsupportedDraft(f"return type mismatch: {btype} != {self.ret}")
                    if not entries:
                        lines.append(("expr", f"Map.new<str, {blood_type(expected_inner)}>()"))
                        return lines
                    lines.append(("stmt", f"let out = Map.new<str, {blood_type(expected_inner)}>()"))
                    for key_code, val_code in entries:
                        lines.append(("stmt", f"out.insert({key_code}, {val_code})"))
                    lines.append(("expr", "out"))
                    return lines
                if (
                    isinstance(stmt.value, ast.Call)
                    and isinstance(stmt.value.func, ast.Name)
                    and stmt.value.func.id in ("min", "max")
                    and len(stmt.value.args) == 1
                    and not stmt.value.keywords
                    and self.ret in ("i64", "f64", "str")
                ):
                    seq_code, seq_type = self.expr(stmt.value.args[0])
                    if isinstance(seq_type, str) and seq_type.startswith("list<") and seq_type.endswith(">") and seq_type[5:-1] == self.ret:
                        best_var = "best_value"
                        while best_var in self.types or best_var in self.params:
                            best_var += "_"
                        item_var = "best_item"
                        while item_var in self.types or item_var in self.params or item_var == best_var:
                            item_var += "_"
                        op = ">" if stmt.value.func.id == "max" else "<"
                        first = f"{seq_code}[0u64].clone()" if self.ret == "str" else f"{seq_code}[0u64]"
                        item_value = f"{item_var}.clone()" if self.ret == "str" else item_var
                        lines.append(("stmt", f"let {best_var} = {first}"))
                        lines.append(("stmt", f"for {item_var} in {seq_code} {{\n    if {item_var} {op} {best_var} {{\n        {best_var} = {item_value}\n    }}\n}}"))
                        lines.append(("expr", best_var))
                        return lines
                if (
                    isinstance(stmt.value, ast.Call)
                    and isinstance(stmt.value.func, ast.Name)
                    and stmt.value.func.id == "list"
                    and len(stmt.value.args) == 1
                    and not stmt.value.keywords
                    and isinstance(self.ret, str)
                    and self.ret in ("list<i64>", "list<str>")
                    and isinstance(stmt.value.args[0], ast.Call)
                    and isinstance(stmt.value.args[0].func, ast.Name)
                    and stmt.value.args[0].func.id == "reversed"
                    and len(stmt.value.args[0].args) == 1
                    and not stmt.value.args[0].keywords
                ):
                    seq_code, seq_type = self.expr(stmt.value.args[0].args[0])
                    if seq_type == self.ret:
                        out_var = "reversed_out"
                        while out_var in self.types or out_var in self.params:
                            out_var += "_"
                        lines.append(("stmt", f"let {out_var} = {seq_code}.clone()"))
                        lines.append(("stmt", f"{out_var}.reverse()"))
                        lines.append(("expr", out_var))
                        return lines
                if (
                    isinstance(stmt.value, ast.Call)
                    and isinstance(stmt.value.func, ast.Name)
                    and stmt.value.func.id == "sorted"
                    and len(stmt.value.args) == 1
                    and isinstance(self.ret, str)
                    and self.ret in ("list<i64>", "list<str>")
                ):
                    reverse = False
                    valid_keywords = True
                    for keyword in stmt.value.keywords:
                        if keyword.arg == "reverse" and isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, bool):
                            reverse = keyword.value.value
                        else:
                            valid_keywords = False
                    if valid_keywords:
                        seq_code, seq_type = self.expr(stmt.value.args[0])
                        if seq_type == self.ret:
                            out_var = "sorted_out"
                            while out_var in self.types or out_var in self.params:
                                out_var += "_"
                            lines.append(("stmt", f"let {out_var} = {seq_code}.clone()"))
                            lines.append(("stmt", f"{out_var}.sort()"))
                            if reverse:
                                lines.append(("stmt", f"{out_var}.reverse()"))
                            lines.append(("expr", out_var))
                            return lines
                if (
                    isinstance(stmt.value, ast.Call)
                    and isinstance(stmt.value.func, ast.Name)
                    and stmt.value.func.id == "sum"
                    and len(stmt.value.args) in (1, 2)
                    and self.ret in ("i64", "f64")
                ):
                    start_node = stmt.value.args[1] if len(stmt.value.args) == 2 else None
                    valid_keywords = True
                    for keyword in stmt.value.keywords:
                        if keyword.arg == "start" and start_node is None:
                            start_node = keyword.value
                        else:
                            valid_keywords = False
                    if valid_keywords:
                        seq_code, seq_type = self.expr(stmt.value.args[0])
                        if isinstance(seq_type, str) and seq_type.startswith("list<") and seq_type.endswith(">") and seq_type[5:-1] == self.ret:
                            initial = "0" if self.ret == "i64" else "0.0"
                            if start_node is not None:
                                start_code, start_type = self.expr(start_node)
                                if start_type != self.ret:
                                    raise UnsupportedDraft("sum start type mismatch")
                                initial = start_code
                            total_var = "sum_total"
                            while total_var in self.types or total_var in self.params:
                                total_var += "_"
                            item_var = "sum_item"
                            while item_var in self.types or item_var in self.params or item_var == total_var:
                                item_var += "_"
                            lines.append(("stmt", f"let {total_var} = {initial}"))
                            lines.append(("stmt", f"for {item_var} in {seq_code} {{\n    {total_var} = {total_var} + {item_var}\n}}"))
                            lines.append(("expr", total_var))
                            return lines
                if isinstance(stmt.value, ast.Tuple) and isinstance(self.ret, str) and self.ret.startswith("tuple<"):
                    expected = tuple_parts(self.ret)
                    if expected and len(expected) == len(stmt.value.elts):
                        pieces = []
                        types = []
                        for elt, target_part in zip(stmt.value.elts, expected):
                            part_code, part_type = self.expr(elt)
                            part_code, part_type = self.coerce_return_constant(elt, part_code, part_type, target_part)
                            if part_type == "str" and isinstance(elt, ast.Name):
                                part_code = f"{part_code}.clone()"
                            pieces.append(part_code)
                            types.append(part_type)
                        code, btype = "(" + ", ".join(pieces) + ")", "tuple<" + ", ".join(types) + ">"
                    else:
                        code, btype = self.expr(stmt.value)
                        code, btype = self.coerce_return_constant(stmt.value, code, btype)
                else:
                    code, btype = self.expr(stmt.value)
                    code, btype = self.coerce_return_constant(stmt.value, code, btype)
                if btype != self.ret:
                    raise UnsupportedDraft(f"return type mismatch: {btype} != {self.ret}")
                lines.append(("expr", self.return_value(stmt.value, code, btype)))
                return lines
            tuple_lines = self.tuple_assign_lines(stmt)
            if tuple_lines is not None:
                lines.extend(("stmt", text) for text in tuple_lines)
                continue
            assign = self.assign_text(stmt)
            if assign is not None:
                lines.append(("stmt", assign))
                continue
            if isinstance(stmt, ast.For):
                lines.append(("stmt", self.for_text(stmt)))
                continue
            if isinstance(stmt, ast.While):
                lines.append(("stmt", self.while_text(stmt)))
                continue
            if isinstance(stmt, ast.If) and index == len(stmts) - 1 and not (not stmt.orelse and self.terminates(stmt.body)):
                cond_code, cond_type = self.expr(stmt.test)
                if cond_type != "bool":
                    raise UnsupportedDraft("if condition is not bool")
                body_lines = self.branch(stmt.body)
                else_lines = self.branch(stmt.orelse)
                lines.append(("expr", f"if {cond_code} {{\n        {body_lines}\n    }} else {{\n        {else_lines}\n    }}"))
                return lines
            if isinstance(stmt, ast.If) and not stmt.orelse and not self.terminates(stmt.body):
                cond_code, cond_type = self.expr(stmt.test)
                if cond_type != "bool":
                    raise UnsupportedDraft("if condition is not bool")
                body_lines = self.branch(stmt.body)
                lines.append(("stmt", f"if {cond_code} {{\n    {body_lines}\n}}"))
                continue
            if (
                isinstance(stmt, ast.If)
                and stmts[index + 1:]
                and self.terminates(stmt.body)
                and all(isinstance(s, (ast.If, ast.Return, ast.Raise)) for s in stmts[index + 1:])
                and all(
                    not isinstance(s, ast.If) or (self.terminates(s.body) and (not s.orelse or self.terminates(s.orelse)))
                    for s in stmts[index + 1:]
                )
                and not (stmt.orelse and self.terminates(stmt.orelse))
            ):
                combined = ast.If(test=stmt.test, body=stmt.body, orelse=stmt.orelse + stmts[index + 1:])
                lines.extend(self.block([combined]))
                return lines
            if isinstance(stmt, ast.If):
                lines.append(("stmt", self.stmt_lines([stmt])[0]))
                continue
            append = self.append_text(stmt)
            if append is not None:
                lines.append(("stmt", append))
                continue
            if isinstance(stmt, ast.Raise):
                lines.append(("stmt", self.raise_text(stmt)))
                continue
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                code, ctype = self.expr(stmt.value)
                lines.append(("stmt", code))
                continue
            raise UnsupportedDraft(f"unsupported statement {type(stmt).__name__}")
        return lines
    def raise_text(self, stmt):
        exc = stmt.exc
        if isinstance(exc, ast.Call):
            exc = exc.func
        if not isinstance(exc, ast.Name) or not safe_str(exc.id):
            raise UnsupportedDraft("unsupported raise target")
        return f"fail PortError.Failed {{ kind: {blood_literal(exc.id)} }}"
    def terminates(self, stmts):
        if not stmts:
            return False
        last = stmts[-1]
        if isinstance(last, (ast.Return, ast.Raise)):
            return True
        if isinstance(last, ast.If) and last.orelse:
            return self.terminates(last.body) and self.terminates(last.orelse)
        return False
    def branch(self, stmts):
        saved_declared = set(self.declared)
        saved_types = dict(self.types)
        try:
            return self._branch(stmts)
        finally:
            self.declared = saved_declared
            self.types = saved_types
    def _branch(self, stmts):
        if not stmts:
            return "let _: bool = true"
        if len(stmts) == 1 and isinstance(stmts[0], ast.Raise):
            return self.raise_text(stmts[0])
        if (len(stmts) > 1 and isinstance(stmts[0], ast.If) and not stmts[0].orelse
                and self.terminates(stmts[0].body)):
            return self.branch([ast.If(test=stmts[0].test, body=stmts[0].body, orelse=stmts[1:])])
        if len(stmts) == 1 and isinstance(stmts[0], ast.Return) and stmts[0].value is not None:
            lines = self.block(stmts)
            if len(lines) == 1:
                return lines[0][1]
            return "\n        ".join(text for _kind, text in lines)
        if len(stmts) == 1 and isinstance(stmts[0], ast.If):
            inner = self.block(stmts)
            return inner[0][1]
        lines = self.block(stmts)
        if lines and lines[-1][0] == "expr":
            return "\n        ".join(text for _kind, text in lines)
        if lines and all(kind == "stmt" for kind, _text in lines):
            return "\n        ".join(text for _kind, text in lines)
        if lines and all(kind == "stmt" for kind, _text in lines[:-1]) and lines[-1][0] == "expr":
            return "\n        ".join(text for _kind, text in lines)
        raise UnsupportedDraft("unsupported branch body")
    def translate(self, node):
        args = []
        source_args = list(node.args.args) + list(node.args.kwonlyargs)
        if self.drop_first:
            source_args = source_args[self.drop_first:]
        for param in source_args:
            name = param.arg
            if name not in self.types:
                raise UnsupportedDraft("parameter type missing")
            arg_text = f"{name}: {blood_type(self.types[name])}"
            if name in self.defaults:
                arg_text += f" = {blood_default_literal(self.types[name], self.defaults[name])}"
            args.append(arg_text)
        assigned = set()
        for sub in ast.walk(node):
            if isinstance(sub, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
                targets = sub.targets if isinstance(sub, ast.Assign) else [sub.target]
                expanded = []
                for target in targets:
                    if isinstance(target, (ast.Tuple, ast.List)):
                        expanded.extend(target.elts)
                    else:
                        expanded.append(target)
                for target in expanded:
                    if isinstance(target, ast.Name) and target.id in self.params:
                        assigned.add(target.id)
                    if isinstance(target, (ast.Subscript, ast.Attribute)) and isinstance(target.value, ast.Name) and target.value.id in self.params:
                        assigned.add(target.value.id)
            if (isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and isinstance(sub.func.value, ast.Name)
                    and sub.func.value.id in self.params
                    and sub.func.attr in ("insert", "push", "remove", "clear", "sort", "reverse", "extend", "update", "take_or")):
                assigned.add(sub.func.value.id)
        shadows = []
        for param in source_args:
            name = param.arg
            if name not in assigned:
                continue
            btype = self.types[name]
            if btype in ("i64", "f64", "bool"):
                shadows.append(f"    let {name} = {name}")
            elif btype == "str" or (isinstance(btype, str) and (btype.startswith("list<") or btype.startswith("map<"))):
                shadows.append(f"    let {name} = {name}.clone()")
            else:
                raise UnsupportedDraft("reassigns a parameter")
        self.declared.update(arg.arg for arg in source_args)
        body = self.block(node.body)
        lines = list(shadows)
        for kind, text in body:
            if kind == "stmt":
                lines.append("    " + text)
            else:
                lines.append("    " + text)
        needs = " needs { " + ", ".join(sorted(self.needs)) + " }" if self.needs else ""
        fails = " fails { PortError }" if self.fails else ""
        header = f"pub fn {self.types['__fn_name__']}({', '.join(args)}) -> {blood_type(self.ret)}{needs}{fails} {{"
        return header + "\n" + "\n".join(lines) + "\n}"
