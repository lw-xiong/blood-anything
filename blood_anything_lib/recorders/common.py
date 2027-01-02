"""Generated module: recorders.common (split from blood_anything.py)."""
from pathlib import Path
import hashlib
import importlib.util
import itertools
import math
import os
import sys
import types
import typing


def load_module(project, unit):
    path = project / unit["file"]
    name = f"_ba_{hashlib.md5(str(path).encode()).hexdigest()}"
    sys.path.insert(0, str(project))
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    source = path.read_bytes()
    exec(compile(source, str(path), "exec"), module.__dict__)
    return module


def normalize_structured(value):
    import dataclasses as _dataclasses
    import enum as _enum
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (bytes, bytearray)):
        return list(value)
    if isinstance(value, _enum.Enum):
        return normalize_structured(value.value)
    if isinstance(value, (set, frozenset)):
        items = [normalize_structured(item) for item in value]
        try:
            return sorted(items)
        except TypeError:
            return sorted(items, key=lambda item: (type(item).__name__, repr(item)))
    if isinstance(value, dict):
        return {normalize_structured(key): normalize_structured(item) for key, item in value.items()}
    if _dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {field.name: normalize_structured(getattr(value, field.name)) for field in _dataclasses.fields(value)}
    if isinstance(value, tuple):
        if hasattr(value, "_fields"):
            return {field: normalize_structured(getattr(value, field)) for field in value._fields}
        return tuple(normalize_structured(item) for item in value)
    if isinstance(value, list):
        return [normalize_structured(item) for item in value]
    return value


def type_name(value):
    if value is None:
        return "option<unknown>"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "i64" if -(2 ** 63) <= value < 2 ** 63 else None
    if isinstance(value, float):
        return "f64" if math.isfinite(value) else None
    if isinstance(value, str):
        return "str"
    if isinstance(value, list):
        if not value:
            return "list<unknown>"
        inner = type_name(value[0])
        if inner is None or inner in ("list<unknown>", "map<unknown>", "option<unknown>"):
            return None
        if any(type_name(item) != inner for item in value[1:]):
            return None
        return f"list<{inner}>"
    if isinstance(value, dict):
        if not value:
            return "map<unknown>"
        key_type = None
        inner = None
        for key, item in value.items():
            ktype = type_name(key)
            if ktype not in ("str", "i64", "bool"):
                return None
            itype = type_name(item)
            if itype is None or itype in ("list<unknown>", "map<unknown>", "option<unknown>"):
                return None
            if key_type is None:
                key_type = ktype
            elif ktype != key_type:
                return None
            if inner is None:
                inner = itype
            elif itype != inner:
                return None
        return f"map<{key_type}, {inner}>"
    if isinstance(value, tuple):
        if len(value) < 2:
            return None
        parts = []
        for item in value:
            itype = type_name(item)
            if itype not in ("i64", "f64", "str", "bool"):
                return None
            parts.append(itype)
        return "tuple<" + ", ".join(parts) + ">"
    return None


def snapshot_instance(instance):
    try:
        data = vars(instance)
    except TypeError:
        return None
    snapshot = {}
    for key, value in data.items():
        if isinstance(key, str) and type_name(value) is not None and safe_value(value):
            snapshot[key] = value
    return snapshot or None


def snapshot_project_files(project):
    import os
    root = Path(project)
    snapshot = {}
    skip_dirs = {".blood-anything", "blood", "__pycache__", ".git", ".venv", "node_modules"}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(name for name in dirnames if name not in skip_dirs)
        for filename in sorted(filenames):
            path = Path(dirpath) / filename
            try:
                stat = path.stat()
            except OSError:
                continue
            snapshot[path.relative_to(root).as_posix()] = (stat.st_size, stat.st_mtime_ns)
            if len(snapshot) >= 2000:
                return snapshot
    return snapshot


def diff_file_effects(before, after):
    effects = []
    for path in sorted(set(before) | set(after)):
        if path not in before:
            effects.append({"path": path, "action": "created"})
        elif path not in after:
            effects.append({"path": path, "action": "deleted"})
        elif before[path] != after[path]:
            effects.append({"path": path, "action": "modified"})
    return effects


def tuple_parts(btype):
    if isinstance(btype, str) and btype.startswith("tuple<") and btype.endswith(">"):
        inner = btype[6:-1]
        return split_types(inner) if inner else []
    return None


def split_types(inner):
    parts = []
    depth = 0
    start = 0
    for index, ch in enumerate(inner):
        if ch in "<([":
            depth += 1
        elif ch in ">)]":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(inner[start:index].strip())
            start = index + 1
    parts.append(inner[start:].strip())
    return parts


def map_parts(btype):
    if not (isinstance(btype, str) and btype.startswith("map<") and btype.endswith(">")):
        return None
    inner = btype[4:-1]
    parts = split_types(inner)
    if len(parts) == 2:
        return parts[0], parts[1]
    return "str", inner


def map_inner(btype):
    parts = map_parts(btype)
    return parts[1] if parts else None


def option_inner(btype):
    if isinstance(btype, str) and btype.startswith("option<") and btype.endswith(">"):
        return btype[7:-1]
    return None


def coerce_map_key(raw, key_type):
    if key_type == "i64":
        return int(raw)
    if key_type == "bool":
        if isinstance(raw, bool):
            return raw
        return str(raw).lower() in ("true", "1")
    return str(raw)


def blood_type(btype):
    if isinstance(btype, str) and btype.startswith("row:"):
        return "str"
    if btype == "url":
        return "(str, str, str, str, str)"
    if btype == "ip":
        return "str"
    if btype == "urlvalues":
        return "Map<str, str>"
    if btype == "fileinfo":
        return "(bool, i64, i64)"
    if btype == "builder":
        return "std.bytes.Bytes"
    if btype == "time":
        return "i64"
    if btype == "json":
        return "std.json.Value"
    if btype == "json_raw":
        return "str"
    if isinstance(btype, str) and btype.startswith("struct{") and btype.endswith("}"):
        fields = [part for part in btype[7:-1].split(",") if part]
        kinds = [part.split(":", 1)[1] for part in fields]
        return "(" + ", ".join(blood_type(kind) for kind in kinds) + ")"
    if btype == "bytes":
        return "Vec<u8>"
    if btype.startswith("list<") and btype.endswith(">"):
        return f"Vec<{blood_type(btype[5:-1])}>"
    if btype.startswith("option<") and btype.endswith(">"):
        return f"Option<{blood_type(option_inner(btype))}>"
    if btype.startswith("map<"):
        key_type, value_type = map_parts(btype)
        return f"Map<{blood_type(key_type)}, {blood_type(value_type)}>"
    parts = tuple_parts(btype)
    if parts is not None:
        return "(" + ", ".join(blood_type(part) for part in parts) + ")"
    return btype


def safe_str(value):
    return isinstance(value, str)


def safe_value(value):
    if value is None:
        return True
    if isinstance(value, str):
        return safe_str(value)
    if isinstance(value, list):
        return all(safe_value(item) for item in value)
    if isinstance(value, dict):
        return all(type_name(key) in ("str", "i64", "bool") and safe_value(item) for key, item in value.items())
    if isinstance(value, tuple):
        return all(safe_value(item) for item in value)
    return type_name(value) is not None


def safe_args(args):
    return isinstance(args, list) and all(safe_value(arg) for arg in args)


def type_from_annotation(annotation):
    origin = typing.get_origin(annotation)
    if origin in (typing.Union, types.UnionType):
        args = typing.get_args(annotation)
        if len(args) == 2 and type(None) in args:
            inner = type_from_annotation(args[0] if args[1] is type(None) else args[1])
            return f"option<{inner}>" if inner else None
        return None
    if annotation is bool:
        return "bool"
    if annotation is int:
        return "i64"
    if annotation is float:
        return "f64"
    if annotation is str:
        return "str"
    if typing.get_origin(annotation) in (list, typing.List):
        args = typing.get_args(annotation)
        if len(args) == 1:
            inner = type_from_annotation(args[0])
            if inner:
                return f"list<{inner}>"
    if typing.get_origin(annotation) in (dict, typing.Dict):
        args = typing.get_args(annotation)
        if len(args) == 2:
            key_type = type_from_annotation(args[0])
            inner = type_from_annotation(args[1])
            if key_type in ("str", "i64", "bool") and inner:
                return f"map<{key_type}, {inner}>"
    if typing.get_origin(annotation) is tuple:
        args = typing.get_args(annotation)
        if len(args) >= 2:
            parts = [type_from_annotation(arg) for arg in args]
            if all(part in ("i64", "f64", "str", "bool") for part in parts):
                return "tuple<" + ", ".join(parts) + ">"
    if hasattr(annotation, "__supertype__"):
        return type_from_annotation(annotation.__supertype__)
    if annotation is bytes:
        return "list<i64>"
    origin = typing.get_origin(annotation)
    origin_name = getattr(origin, "__name__", "")
    if origin_name in ("Iterator", "Iterable", "Generator", "AsyncIterator", "AsyncGenerator"):
        args = typing.get_args(annotation)
        if args:
            inner = type_from_annotation(args[0])
            for candidate in args:
                maybe = type_from_annotation(candidate)
                if maybe in ("i64", "f64", "str", "bool"):
                    inner = maybe
                    break
            if inner in ("i64", "f64", "str", "bool"):
                return f"list<{inner}>"
    if typing.get_origin(annotation) in (set, frozenset, typing.Set, typing.FrozenSet):
        args = typing.get_args(annotation)
        if len(args) == 1:
            inner = type_from_annotation(args[0])
            if inner in ("i64", "f64", "str", "bool"):
                return f"list<{inner}>"
    if isinstance(annotation, type):
        import dataclasses as _dataclasses
        import enum as _enum
        if issubclass(annotation, _enum.Enum):
            values = [member.value for member in annotation]
            if values:
                normalized = [normalize_structured(item) for item in values]
                inner = type_name(normalized[0])
                if inner in ("i64", "str", "bool", "f64") and all(type_name(item) == inner for item in normalized):
                    return inner
        fields = {}
        if _dataclasses.is_dataclass(annotation):
            fields = {field.name: field.type for field in _dataclasses.fields(annotation)}
        elif hasattr(annotation, "_fields") and hasattr(annotation, "__annotations__"):
            fields = dict(annotation.__annotations__)
        elif getattr(annotation, "__annotations__", None):
            fields = dict(annotation.__annotations__)
        if fields:
            field_types = [type_from_annotation(item) for item in fields.values()]
            if all(item in ("i64", "f64", "str", "bool") for item in field_types) and len(set(field_types)) == 1:
                return f"map<str, {field_types[0]}>"
    return None


def samples_for(btype):
    if btype.startswith("option<") and btype.endswith(">"):
        inner = option_inner(btype)
        values = [None]
        if inner != "unknown":
            values.extend(samples_for(inner)[:3])
        return values
    if btype.startswith("list<") and btype.endswith(">"):
        inner = btype[5:-1]
        if inner == "unknown":
            return [[]]
        base = samples_for(inner)
        nonempty = next((item for item in base if item is not None and item != [] and item != {}), base[0] if base else None)
        allowed = [item for item in base if item is not None and item != [] and item != {}]
        values = [[]]
        if nonempty is not None:
            values.append([nonempty])
        if len(allowed) > 1:
            values.append([allowed[1], allowed[0]])
        if len(allowed) > 2:
            values.append([allowed[2], allowed[1], allowed[0]])
        return values
    if btype.startswith("map<") and btype.endswith(">"):
        key_type, inner = map_parts(btype)
        if inner == "unknown":
            return [{}]
        base = [item for item in samples_for(inner) if item is not None and item != [] and item != {}]
        sample_keys = {"str": ["a", "b", "c"], "i64": [0, 1, -1], "bool": [False, True]}.get(key_type, [0, 1, -1])
        values = [{}]
        if base:
            values.append({sample_keys[0]: base[0]})
        if len(base) > 1 and len(sample_keys) > 1:
            values.append({sample_keys[1]: base[1], sample_keys[0]: base[0]})
        if len(base) > 2 and len(sample_keys) > 2:
            values.append({sample_keys[2]: base[2], sample_keys[0]: base[1], sample_keys[1]: base[0]})
        return values
    parts = tuple_parts(btype)
    if parts is not None:
        if not parts:
            return []
        option_lists = [samples_for(part)[:2] for part in parts]
        values = [tuple(combo) for combo in itertools.product(*option_lists)]
        return values[:8]
    return {
        "i64": [0, 1, -1, 2, 10, 100],
        "f64": [0.0, 1.5, -2.5, 10.25],
        "str": ["", "a", "hello", "0123456789abcdef0123456789abcdef", "a@b", "  padded  ", "Hello World", "Café"],
        "bool": [True, False],
    }[btype]


def blood_literal(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, list):
        return "[" + ", ".join(blood_literal(item) for item in value) + "]"
    if isinstance(value, tuple):
        return "(" + ", ".join(blood_literal(item) for item in value) + ")"
    parts = []
    for ch in value:
        if ch == "\\":
            parts.append("\\\\")
        elif ch == '"':
            parts.append('\\"')
        elif ch == "\n":
            parts.append("\\n")
        elif ch == "\r":
            parts.append("\\r")
        elif ch == "\t":
            parts.append("\\t")
        elif ch == "$":
            parts.append("$$")
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            parts.append(f"\\x{ord(ch):02x}")
        else:
            parts.append(ch)
    return '"' + "".join(parts) + '"'


def blood_literal_typed(value, btype):
    if isinstance(btype, str):
        if btype.startswith("option<") and btype.endswith(">"):
            inner = option_inner(btype)
            if value is None:
                return f"Option<{blood_type(inner)}>.None"
            return f"Option<{blood_type(inner)}>.Some({blood_literal_typed(value, inner)})"
        if btype.startswith("list<") and btype.endswith(">"):
            inner = btype[5:-1]
            return "[" + ", ".join(blood_literal_typed(item, inner) for item in value) + "]"
        if tuple_parts(btype) is not None and isinstance(value, (list, tuple)):
            parts = tuple_parts(btype)
            return "(" + ", ".join(blood_literal_typed(item, part) for item, part in zip(value, parts)) + ")"
    if value is None:
        return "Option<i64>.None"
    return blood_literal(value)


def blood_default_literal(btype, value):
    if btype == "f64" and isinstance(value, int) and not isinstance(value, bool):
        return repr(float(value))
    if isinstance(btype, str) and btype.startswith(("option<", "list<", "tuple<")):
        return blood_literal_typed(value, btype)
    return blood_literal(value)


def scalar_args(args):
    return all(type_name(arg) is not None and safe_value(arg) for arg in args)
