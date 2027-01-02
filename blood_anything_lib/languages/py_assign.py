"""Assignment lowering mixin for the Python-family Blood translator."""
import ast
import json
import copy
import types
from blood_anything_lib.languages.py_common import (UnsupportedDraft, blood_interp, signed_int_literal, http_parse_time_expr, time_ns_from_civil_expr, time_civil_from_ns_expr)
from blood_anything_lib.languages.go_regex_handlers import (find_pattern, match_pattern, replace_pattern)
from blood_anything_lib.languages.go_regex import (_rx_byte_cond, _rx_parse_class, _rx_tokens, _rx_simple_class_match)
from blood_anything_lib.languages.go_types import (go_blood_type, go_return_blood_type)
from blood_anything_lib.recorders.common import (blood_default_literal, blood_literal, blood_type, normalize_structured, option_inner, safe_str, tuple_parts, type_name)


class PyAssignMixin:
    def assign_text(self, stmt):
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            name = stmt.targets[0].id
            if (isinstance(stmt.value, ast.Call) and isinstance(stmt.value.func, ast.Name)
                    and stmt.value.func.id == "__go_hash_init" and stmt.value.args):
                kind = stmt.value.args[0].value if isinstance(stmt.value.args[0], ast.Constant) else None
                lines = [f"let {name} = std.bytes.Bytes.new()"]
                self.declared.add(name)
                self.types[name] = "builder"
                if kind == "hmac_sha256" and len(stmt.value.args) == 2:
                    key_code, key_type = self.expr(stmt.value.args[1])
                    if key_type == "str":
                        key_code = f"std.bytes.of_str({key_code})"
                    elif key_type == "bytes":
                        key_code = f"({key_code}).clone()"
                    else:
                        raise UnsupportedDraft("hmac key must be bytes")
                    key_name = f"{name}_key"
                    self.declared.add(key_name)
                    self.types[key_name] = "bytes"
                    lines.append(f"let {key_name}: Vec<u8> = {key_code}")
                return "\n".join(lines)
            if name == "_":
                code, btype = self.expr(stmt.value)
                return f"let _: {blood_type(btype)} = {code}"
            if isinstance(stmt.value, ast.BinOp) and isinstance(stmt.value.op, ast.Add):
                left_code, left_type = self.expr(stmt.value.left)
                right_code, right_type = self.expr(stmt.value.right)
                if isinstance(left_type, str) and left_type.startswith("list<") and left_type.endswith(">") and left_type == right_type:
                    inner = left_type[5:-1]
                    if name in self.declared and self.types.get(name) != left_type:
                        raise UnsupportedDraft("list concat assignment type mismatch")
                    item_var = "concat_item"
                    while item_var in self.types or item_var in self.params:
                        item_var += "_"
                    pushed = f"{item_var}.clone()" if inner == "str" else item_var
                    if name not in self.declared:
                        self.declared.add(name)
                        self.types[name] = left_type
                        return f"let {name} = {left_code}.clone()\nfor {item_var} in {right_code} {{\n    {name}.push({pushed})\n}}"
                    temp = "concat_tmp"
                    while temp in self.types or temp in self.params or temp == item_var:
                        temp += "_"
                    return f"let {temp} = {left_code}.clone()\nfor {item_var} in {right_code} {{\n    {temp}.push({pushed})\n}}\n{name} = {temp}"
            if (
                isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Name)
                and stmt.value.func.id == "list"
                and len(stmt.value.args) == 1
                and not stmt.value.keywords
                and isinstance(stmt.value.args[0], ast.Call)
                and isinstance(stmt.value.args[0].func, ast.Name)
                and stmt.value.args[0].func.id == "reversed"
                and len(stmt.value.args[0].args) == 1
                and not stmt.value.args[0].keywords
            ):
                seq_code, seq_type = self.expr(stmt.value.args[0].args[0])
                if isinstance(seq_type, str) and seq_type in ("list<i64>", "list<str>"):
                    if name in self.declared and self.types.get(name) != seq_type:
                        raise UnsupportedDraft("reversed assignment type mismatch")
                    if name not in self.declared:
                        self.declared.add(name)
                        self.types[name] = seq_type
                        return f"let {name} = {seq_code}.clone()\n{name}.reverse()"
                    temp = "reversed_tmp"
                    while temp in self.types or temp in self.params:
                        temp += "_"
                    return f"let {temp} = {seq_code}.clone()\n{temp}.reverse()\n{name} = {temp}"
            if (
                isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Name)
                and stmt.value.func.id in ("min", "max")
                and len(stmt.value.args) == 1
                and not stmt.value.keywords
            ):
                seq_code, seq_type = self.expr(stmt.value.args[0])
                if isinstance(seq_type, str) and seq_type.startswith("list<") and seq_type.endswith(">") and seq_type[5:-1] in ("i64", "f64", "str"):
                    inner = seq_type[5:-1]
                    if name in self.declared and self.types.get(name) != inner:
                        raise UnsupportedDraft("min/max assignment type mismatch")
                    op = ">" if stmt.value.func.id == "max" else "<"
                    first = f"{seq_code}[0u64].clone()" if inner == "str" else f"{seq_code}[0u64]"
                    item_var = "best_item"
                    while item_var in self.types or item_var in self.params:
                        item_var += "_"
                    item_value = f"{item_var}.clone()" if inner == "str" else item_var
                    if name not in self.declared:
                        self.declared.add(name)
                        self.types[name] = inner
                        return (
                            f"let {name} = {first}\n"
                            f"for {item_var} in {seq_code} {{\n"
                            f"    if {item_var} {op} {name} {{\n"
                            f"        {name} = {item_value}\n"
                            f"    }}\n"
                            f"}}"
                        )
                    temp = "best_tmp"
                    while temp in self.types or temp in self.params or temp == item_var:
                        temp += "_"
                    return (
                        f"let {temp} = {first}\n"
                        f"for {item_var} in {seq_code} {{\n"
                        f"    if {item_var} {op} {temp} {{\n"
                        f"        {temp} = {item_value}\n"
                        f"    }}\n"
                        f"}}\n"
                        f"{name} = {temp}"
                    )
            if (
                isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Name)
                and stmt.value.func.id == "sorted"
                and len(stmt.value.args) == 1
            ):
                reverse = False
                valid_keywords = True
                for keyword in stmt.value.keywords:
                    if keyword.arg == "reverse" and isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, bool):
                        reverse = keyword.value.value
                    else:
                        valid_keywords = False
                if not valid_keywords:
                    raise UnsupportedDraft("unsupported sorted keyword")
                seq_code, seq_type = self.expr(stmt.value.args[0])
                if isinstance(seq_type, str) and seq_type in ("list<i64>", "list<str>"):
                    if name in self.declared and self.types.get(name) != seq_type:
                        raise UnsupportedDraft("sorted assignment type mismatch")
                    if name not in self.declared:
                        self.declared.add(name)
                        self.types[name] = seq_type
                        suffix = f"\n{name}.reverse()" if reverse else ""
                        return f"let {name} = {seq_code}.clone()\n{name}.sort(){suffix}"
                    temp = "sorted_tmp"
                    while temp in self.types or temp in self.params:
                        temp += "_"
                    suffix = f"\n{temp}.reverse()" if reverse else ""
                    return f"let {temp} = {seq_code}.clone()\n{temp}.sort(){suffix}\n{name} = {temp}"
            if (
                isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Name)
                and stmt.value.func.id == "sum"
                and len(stmt.value.args) in (1, 2)
                and not stmt.value.keywords
            ):
                seq_code, seq_type = self.expr(stmt.value.args[0])
                if isinstance(seq_type, str) and seq_type.startswith("list<") and seq_type.endswith(">") and seq_type[5:-1] in ("i64", "f64"):
                    inner = seq_type[5:-1]
                    if name in self.declared and self.types.get(name) != inner:
                        raise UnsupportedDraft("sum assignment type mismatch")
                    item_var = "sum_item"
                    while item_var in self.types or item_var in self.params:
                        item_var += "_"
                    zero = "0" if inner == "i64" else "0.0"
                    if len(stmt.value.args) == 2:
                        zero, start_type = self.expr(stmt.value.args[1])
                        if start_type != inner:
                            raise UnsupportedDraft("sum start type mismatch")
                    if name in self.declared:
                        acc = "sum_tmp"
                        while acc in self.types or acc in self.params:
                            acc += "_"
                        lines = [f"let {acc}: {blood_type(inner)} = {zero}"]
                        lines.append(f"for {item_var} in {seq_code} {{\n    {acc} = {acc} + {item_var}\n}}")
                        lines.append(f"{name} = {acc}")
                        return "\n".join(lines)
                    self.declared.add(name)
                    self.types[name] = inner
                    lines = [f"let {name}: {blood_type(inner)} = {zero}"]
                    lines.append(f"for {item_var} in {seq_code} {{\n    {name} = {name} + {item_var}\n}}")
                    return "\n".join(lines)
            if isinstance(stmt.value, ast.List) and not stmt.value.elts and isinstance(self.ret, str) and self.ret.startswith("list<") and name not in self.declared:
                self.declared.add(name)
                self.types[name] = self.ret
                return f"let {name} = Vec.new<{blood_type(self.ret[5:-1])}>()"
            if isinstance(stmt.value, ast.Dict) and not stmt.value.keys and name not in self.declared:
                explicit_map = getattr(stmt.value, "_go_map_type", None)
                if explicit_map:
                    self.declared.add(name)
                    self.types[name] = explicit_map
                    return f"let {name} = Map.new<str, {blood_type(explicit_map[9:-1])}>()"
                if isinstance(self.ret, str) and self.ret.startswith("map<str, ") and self.ret.endswith(">"):
                    self.declared.add(name)
                    self.types[name] = self.ret
                    return f"let {name} = Map.new<str, {blood_type(self.ret[9:-1])}>()"
                raise UnsupportedDraft("empty map literal")
            if isinstance(stmt.value, ast.Dict) and name not in self.declared and getattr(stmt.value, "_go_map_type", None) == "map<f64, str>":
                fentries = []
                for key_node, value_node in zip(stmt.value.keys, stmt.value.values):
                    if key_node is None:
                        raise UnsupportedDraft("dict unpacking is unsupported")
                    kc, kt = self.expr(key_node)
                    if kt not in ("f64", "i64"):
                        raise UnsupportedDraft("float map key must be numeric")
                    fk = self.as_f64(key_node, kc) if kt == "i64" else kc
                    vc, vt = self.expr(value_node)
                    if vt != "str":
                        raise UnsupportedDraft("float map value must be str")
                    fentries.append((fk, vc, value_node))
                if not fentries:
                    raise UnsupportedDraft("empty float map")
                self.float_maps[name] = fentries
                self.declared.add(name)
                self.types[name] = "floatmap"
                return f"let {name}: i64 = 0i64"
            if isinstance(stmt.value, ast.Dict) and name not in self.declared and getattr(stmt.value, "_go_map_type", None) == "map<str, json_raw>":
                code, btype = self.expr(stmt.value)
                self.declared.add(name)
                self.types[name] = btype
                return f"let {name}: str = {code}"
            if (
                isinstance(stmt.value, ast.Dict)
                and name not in self.declared
                and stmt.value.keys
                and all(isinstance(key_node, ast.Constant) and isinstance(key_node.value, str)
                        for key_node in stmt.value.keys)
            ):
                hetero = []
                for key_node, value_node in zip(stmt.value.keys, stmt.value.values):
                    vc, vt = self.expr(value_node)
                    hetero.append((key_node.value, vc, vt))
                vtypes = {vt for _, _, vt in hetero}
                if len(vtypes) > 1 and vtypes <= {"str", "bool", "i64", "f64"}:
                    builder = self.fresh("go_jo")
                    lines = [f"let {builder} = std.json.object()"]
                    for key, vc, vt in sorted(hetero, key=lambda item: item[0]):
                        if vt in ("str", "bool"):
                            val = (f"try {{ std.json.Value.parse(std.json.encode({vc}))? }} "
                                   f"catch {{ std.json.Bad {{ .. }} => std.json.Value.Null }}")
                        elif vt == "i64":
                            lit = f"{vc}i64" if vc.isdigit() or (vc.startswith("-") and vc[1:].isdigit()) else vc
                            val = f"std.json.Value.from_i64({lit})"
                        else:
                            val = f"std.json.Value.from_f64({vc})"
                        lines.append(f"{builder}.push({blood_literal(key)}.clone(), {val})")
                    lines.append(f"{builder}.finish()")
                    self.declared.add(name)
                    self.types[name] = "json"
                    return "let " + name + ": std.json.Value = ({\n" + "\n".join(lines) + "\n})"
            if isinstance(stmt.value, ast.Dict) and name not in self.declared:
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
                if inner is None:
                    raise UnsupportedDraft("empty map literal")
                code_lines = [f"let {name} = Map.new<str, {blood_type(inner)}>()"]
                for key_value, item_value in entries:
                    code_lines.append(f"{name}.insert({key_value}, {item_value})")
                self.declared.add(name)
                self.types[name] = f"map<str, {inner}>"
                return "\n".join(code_lines)
            if isinstance(stmt.value, ast.Constant) and stmt.value.value is None:
                known = self.types.get(name) if name in self.declared else self.ret
                if isinstance(known, str) and known.startswith("list<") and known.endswith(">"):
                    code, btype = f"Vec.new<{blood_type(known[5:-1])}>()", known
                elif isinstance(known, str) and known.startswith("map<str, ") and known.endswith(">"):
                    code, btype = f"Map.new<str, {blood_type(known[9:-1])}>()", known
                else:
                    raise UnsupportedDraft("unsupported nil value")
            else:
                code, btype = self.expr(stmt.value)
            if name in self.declared:
                if self.types.get(name) != btype and not ({self.types.get(name), btype} <= {"i64", "f64"}):
                    raise UnsupportedDraft("assignment type mismatch")
                if isinstance(stmt.value, ast.Name) and (btype == "str" or (isinstance(btype, str) and btype.startswith(("list<", "map<")))):
                    code = f"{code}.clone()"
                return f"{name} = {code}"
            if isinstance(stmt.value, ast.Name) and (btype == "str" or (isinstance(btype, str) and btype.startswith(("list<", "map<")))):
                code = f"{code}.clone()"
            self.declared.add(name)
            self.types[name] = btype
            decl_type = "i64" if btype == "fnv32" else blood_type(btype)
            return f"let {name}: {decl_type} = {code}"
        if (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Subscript)
            and isinstance(stmt.targets[0].value, ast.Name)
            and not isinstance(stmt.targets[0].slice, ast.Slice)
        ):
            name = stmt.targets[0].value.id
            map_type = self.types.get(name)
            if map_type == "json":
                key_code, key_type = self.expr(stmt.targets[0].slice)
                if key_type != "str":
                    raise UnsupportedDraft("map key must be str")
                value_code, value_type = self.expr(stmt.value)
                return f"{name} = {self.json_set_expr(name, key_code, value_code, value_type)}"
            if isinstance(map_type, str) and map_type.startswith("map<str, ") and map_type.endswith(">"):
                inner = map_type[9:-1]
                key_code, key_type = self.expr(stmt.targets[0].slice)
                if key_type != "str":
                    raise UnsupportedDraft("map key must be str")
                value_code, value_type = self.expr(stmt.value)
                if value_type != inner:
                    raise UnsupportedDraft("map item type mismatch")
                if not isinstance(stmt.targets[0].slice, ast.Constant):
                    key_code = f"{key_code}.clone()"
                if inner == "str" and not isinstance(stmt.value, ast.Constant):
                    value_code = f"{value_code}.clone()"
                return f"{name}.insert({key_code}, {value_code})"
            if map_type == "bytes":
                index_code, index_type = self.expr(stmt.targets[0].slice)
                if index_type != "i64":
                    raise UnsupportedDraft("bytes index must be i64")
                slice_node = stmt.targets[0].slice
                if isinstance(slice_node, ast.Constant) and isinstance(slice_node.value, int) and not isinstance(slice_node.value, bool) and slice_node.value >= 0:
                    index_code = f"{slice_node.value}u64"
                else:
                    index_code = f"{index_code}.to_u64()"
                value_code, value_type = self.expr(stmt.value)
                if value_type != "i64":
                    raise UnsupportedDraft("bytes item type mismatch")
                return f"{name}[{index_code}] = ({value_code}).to_u8()"
            if isinstance(map_type, str) and map_type.startswith("list<") and map_type.endswith(">"):
                inner = map_type[5:-1]
                if inner in ("i64", "f64", "bool", "str"):
                    index_code, index_type = self.expr(stmt.targets[0].slice)
                    if index_type != "i64":
                        raise UnsupportedDraft("list index must be i64")
                    slice_node = stmt.targets[0].slice
                    if isinstance(slice_node, ast.Constant) and isinstance(slice_node.value, int) and not isinstance(slice_node.value, bool) and slice_node.value >= 0:
                        index_code = f"{slice_node.value}u64"
                    else:
                        index_code = f"{index_code}.to_u64()"
                    value_code, value_type = self.expr(stmt.value)
                    if value_type != inner:
                        raise UnsupportedDraft("list item type mismatch")
                    if inner == "str" and not isinstance(stmt.value, ast.Constant):
                        value_code = f"{value_code}.clone()"
                    return f"{name}[{index_code}] = {value_code}"
        if isinstance(stmt, ast.AugAssign) and isinstance(stmt.target, ast.Name):
            name = stmt.target.id
            if name not in self.types or not isinstance(stmt.op, (ast.Add, ast.Sub, ast.Mult, ast.Mod, ast.Div, ast.BitAnd, ast.BitOr, ast.BitXor, ast.LShift, ast.RShift)):
                raise UnsupportedDraft("unsupported augmented assignment")
            code, btype = self.expr(stmt.value)
            left_type = self.types[name]
            if isinstance(left_type, str) and left_type.startswith("list<") and left_type.endswith(">") and isinstance(stmt.op, ast.Add):
                if btype != left_type:
                    raise UnsupportedDraft("list += element type mismatch")
                inner = left_type[5:-1]
                if isinstance(stmt.value, ast.List):
                    if not stmt.value.elts:
                        raise UnsupportedDraft("empty list += is unsupported")
                    pushes = []
                    for element in stmt.value.elts:
                        element_code, element_type = self.expr(element)
                        if element_type != inner:
                            raise UnsupportedDraft("list += element type mismatch")
                        if inner == "str" and not isinstance(element, ast.Constant):
                            element_code = f"{element_code}.clone()"
                        pushes.append(f"{name}.push({element_code})")
                    return "\n".join(pushes)
                item_var = "concat_item"
                while item_var in self.types or item_var in self.params:
                    item_var += "_"
                pushed = f"{item_var}.clone()" if inner == "str" else item_var
                return f"for {item_var} in {code} {{\n    {name}.push({pushed})\n}}"
            if left_type == "str" and btype == "str" and isinstance(stmt.op, ast.Add):
                chunks = [("expr", name)]
                if isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str) and safe_str(stmt.value.value):
                    chunks.append(("text", stmt.value.value))
                else:
                    self.string_chunks(stmt.value, chunks)
                return f"{name} = {blood_interp(chunks)}"
            sym = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Mod: "%", ast.Div: "/", ast.BitAnd: "&",
                   ast.BitOr: "|", ast.BitXor: "^", ast.LShift: "<<", ast.RShift: ">>"}[type(stmt.op)]
            if isinstance(stmt.op, (ast.BitAnd, ast.BitOr, ast.BitXor, ast.LShift, ast.RShift)):
                if left_type != "i64" or btype != "i64":
                    raise UnsupportedDraft("bitwise operands must be i64")
                return f"{name} = {name} {sym} {code}"
            if isinstance(stmt.op, ast.Mod):
                if left_type != "i64" or btype != "i64":
                    raise UnsupportedDraft("modulo operands must be i64")
                return f"{name} = {name} % {code}"
            if isinstance(stmt.op, ast.Div):
                if left_type not in ("i64", "f64") or btype not in ("i64", "f64"):
                    raise UnsupportedDraft("division operands must be numeric")
                return f"{name} = {name} / {code}"
            if left_type == btype and left_type in ("i64", "f64"):
                return f"{name} = {name} {sym} {code}"
            if left_type in ("i64", "f64") and btype in ("i64", "f64") and sym != "*":
                return f"{name} = {name} {sym} {code}"
            if left_type == "f64" and btype == "i64" and isinstance(stmt.op, (ast.Add, ast.Sub, ast.Mult)):
                return f"{name} = {name} {sym} {self.as_f64(stmt.value, code)}"
            raise UnsupportedDraft("augmented assignment type mismatch")
        return None
    def tuple_assign_lines(self, stmt):
        if not (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], (ast.Tuple, ast.List))):
            return None
        targets = stmt.targets[0].elts
        if len(targets) < 2:
            return None
        if isinstance(stmt.value, (ast.Tuple, ast.List)) and len(targets) == len(stmt.value.elts):
            if not all(isinstance(target, (ast.Name, ast.Subscript)) for target in targets):
                raise UnsupportedDraft("unsupported multiple assignment target")
            evaluated = []
            value_types = []
            for target, value in zip(targets, stmt.value.elts):
                value_code, value_type = self.expr(value)
                if not (value_type in ("i64", "f64", "bool", "str", "bytes") or (isinstance(value_type, str) and value_type.startswith(("list<", "map<")))):
                    raise UnsupportedDraft("unsupported multiple assignment target")
                if isinstance(target, ast.Name):
                    if target.id != "_" and target.id in self.declared and self.types.get(target.id) != value_type:
                        raise UnsupportedDraft("multiple assignment type mismatch")
                    if target.id != "_" and target.id in self.params and self.types.get(target.id) != value_type:
                        raise UnsupportedDraft("multiple assignment type mismatch")
                elif isinstance(target, ast.Subscript):
                    if not isinstance(target.value, ast.Name):
                        raise UnsupportedDraft("unsupported multiple assignment target")
                    base_type = self.types.get(target.value.id)
                    if not (isinstance(base_type, str) and base_type.startswith("list<") and base_type.endswith(">")) or base_type[5:-1] != value_type:
                        raise UnsupportedDraft("multiple assignment type mismatch")
                if value_type == "str" or (isinstance(value_type, str) and value_type.startswith(("list<", "map<"))):
                    value_code = f"{value_code}.clone()"
                evaluated.append(value_code)
                value_types.append(value_type)
            lines = []
            temps = []
            for index, value_code in enumerate(evaluated):
                tmp = f"tmp_{index}"
                while tmp in self.types or tmp in self.params or tmp in temps:
                    tmp += "_"
                temps.append(tmp)
                lines.append(f"let {tmp} = {value_code}")
            for target, tmp, value_type in zip(targets, temps, value_types):
                keep = f"{tmp}.clone()" if value_type == "str" else tmp
                if isinstance(target, ast.Subscript):
                    key_code, key_type = self.expr(target.slice)
                    if key_type != "i64":
                        raise UnsupportedDraft("index target must be i64")
                    lines.append(f"{target.value.id}[({key_code}).to_u64()] = {keep}")
                    continue
                if target.id == "_":
                    continue
                if target.id in self.declared or target.id in self.types:
                    lines.append(f"{target.id} = {keep}")
                else:
                    self.declared.add(target.id)
                    self.types[target.id] = value_type
                    lines.append(f"let {target.id}: {blood_type(value_type)} = {keep}")
            return lines
        if all(isinstance(target, ast.Name) for target in targets):
            value_code, value_type = self.expr(stmt.value)
            parts = tuple_parts(value_type)
            if parts is not None and len(parts) == len(targets) and all(part in ("i64", "f64", "bool", "str", "bytes", "url", "fileinfo", "time", "json", "urlvalues") or (isinstance(part, str) and part.startswith(("list<", "map<", "row:"))) for part in parts):
                lines = []
                tmp = "tuple_tmp"
                while tmp in self.types or tmp in self.params:
                    tmp += "_"
                lines.append(f"let {tmp} = {value_code}")
                for index, (target, part) in enumerate(zip(targets, parts)):
                    name = target.id
                    if name == "_":
                        continue
                    need_clone = part in ("str", "bytes", "urlvalues") or (isinstance(part, str) and part.startswith(("list<", "map<", "row:")))
                    field = f"{tmp}.{index}.clone()" if need_clone else f"{tmp}.{index}"
                    decl_type = "str" if part.startswith("row:") else blood_type(part)
                    if name in self.declared or name in self.types:
                        if self.types.get(name) != part:
                            raise UnsupportedDraft("multiple assignment type mismatch")
                        lines.append(f"{name} = {field}")
                    else:
                        self.declared.add(name)
                        self.types[name] = part
                        lines.append(f"let {name}: {decl_type} = {field}")
                return lines
        return None
