"""Generated module: recorders.curated (split from blood_anything.py)."""
import ast
import re
import shutil
import types
from blood_anything_lib.config import (SKIP_DIRS)
from blood_anything_lib.gate.tests import (sanitize_ident)
from blood_anything_lib.languages.c import (c_like_body_to_js)
from blood_anything_lib.languages.js import (JsParser)
from blood_anything_lib.languages.python import (PyTranslator, UnsupportedDraft)


CURATED_BACKENDS = {
    "php": {
        "extensions": (".php",),
        "pattern": re.compile(r"(?m)^\s*(?:public\s+|private\s+|protected\s+)?(?:static\s+)?function\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*(?::\s*([?A-Za-z_\\][\w\\]*))?\s*\{"),
        "types": {"int": "i64", "float": "f64", "string": "str", "bool": "bool", "void": ""},
        "draft": True,
    },
    "csharp": {
        "extensions": (".cs",),
        "pattern": re.compile(r"(?m)^\s*(?:public\s+|private\s+|internal\s+|protected\s+)?(?:static\s+)?([A-Za-z_][\w<>,.\[\]?]*)\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*\{"),
        "types": {"int": "i64", "long": "i64", "double": "f64", "float": "f64", "string": "str", "bool": "bool", "void": ""},
        "draft": True,
        "ret_group": 1, "name_group": 2, "param_group": 3,
    },
    "kotlin": {
        "extensions": (".kt",),
        "pattern": re.compile(r"(?m)^\s*(?:public\s+|private\s+|internal\s+)?fun\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*(?::\s*([\w<>?]+))?\s*\{"),
        "types": {"Int": "i64", "Long": "i64", "Double": "f64", "Float": "f64", "String": "str", "Boolean": "bool", "Unit": ""},
        "draft": True,
    },
    "swift": {
        "extensions": (".swift",),
        "pattern": re.compile(r"(?m)^\s*(?:public\s+|private\s+|internal\s+)?func\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*(?:->\s*([\w?<>]+))?\s*\{"),
        "types": {"Int": "i64", "Int64": "i64", "Double": "f64", "Float": "f64", "String": "str", "Bool": "bool", "Void": ""},
        "draft": True,
    },
    "powershell": {
        "extensions": (".ps1",),
        "pattern": re.compile(r"(?mi)^\s*function\s+([A-Za-z_][\w-]*)\s*(?:\([^)]*\))?\s*\{"),
        "types": {},
        "draft": False,
    },
}


def _curated_clean_type(raw, language):
    raw = (raw or "").strip().lstrip("$").rstrip("?").replace("?", "")
    if raw.startswith("?"):
        raw = raw[1:]
    base = raw.split("<", 1)[0].split(".", 1)[-1].strip()
    return CURATED_BACKENDS[language]["types"].get(base)


def _curated_parse_params(language, params_raw):
    params = []
    types = []
    for item in (params_raw or "").split(","):
        item = item.strip()
        if not item:
            continue
        if language in ("php",):
            match = re.match(r"(?:(?P<type>[A-Za-z_\\][\w\\]*)\s+)?\$(?P<name>[A-Za-z_]\w*)(?:\s*=\s*[^,]+)?$", item)
            if not match:
                continue
            name = match.group("name")
            btype = _curated_clean_type(match.group("type") or "int", language) or "i64"
        elif language in ("kotlin", "swift"):
            match = re.match(r"(?P<name>[A-Za-z_]\w*)\s*:\s*(?P<type>[A-Za-z_][\w<>?]*)(?:\s*=\s*.+)?$", item)
            if not match:
                continue
            name = match.group("name")
            btype = _curated_clean_type(match.group("type"), language)
        else:
            match = re.match(r"(?:(?:ref|out|params|val|var)\s+)*(?P<type>[A-Za-z_][\w<>,.\[\]?]*)\s+(?P<name>[A-Za-z_]\w*)(?:\s*=\s*.+)?$", item)
            if not match:
                continue
            name = match.group("name")
            btype = _curated_clean_type(match.group("type"), language)
        if not btype:
            continue
        params.append(name)
        types.append(btype)
    return params, types


def curated_functions(source, language):
    spec = CURATED_BACKENDS.get(language)
    if not spec:
        return []
    found = []
    for match in spec["pattern"].finditer(source):
        if language == "powershell":
            name = match.group(1)
            params_raw = ""
            return_type = "int"
        elif language == "csharp":
            return_type = match.group(1).strip()
            name = match.group(2)
            params_raw = match.group(3)
        else:
            name = match.group(1)
            params_raw = match.group(2)
            return_type = match.group(3) or ""
        if name.startswith("__"):
            continue
        brace = source.find("{", match.end() - 1)
        if brace < 0:
            continue
        depth = 0
        end = len(source)
        for index in range(brace, len(source)):
            if source[index] == "{":
                depth += 1
            elif source[index] == "}":
                depth -= 1
                if depth == 0:
                    end = index + 1
                    break
        body_start = brace + 1
        body = source[body_start:end - 1]
        params, types = _curated_parse_params(language, params_raw)
        ret = _curated_clean_type(return_type, language) if return_type else "i64"
        if ret == "":
            ret = "i64"
        found.append({
            "name": name, "params": params, "arg_types": types, "return_type": ret or "i64",
            "body": body, "line": source[:match.start()].count("\n") + 1,
            "body_start": body_start, "end": end,
        })
    return found


def discover_curated_units(project, language):
    units = []
    spec = CURATED_BACKENDS[language]
    for path in sorted(project.rglob("*")):
        if not path.is_file() or path.suffix not in spec["extensions"]:
            continue
        rel = path.relative_to(project)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        try:
            text = path.read_text(errors="replace")
        except OSError:
            continue
        module = ".".join(rel.with_suffix("").parts)
        for fn in curated_functions(text, language):
            units.append({
                "key": f"{module}:{fn['name']}", "module": module, "func": fn["name"],
                "file": str(rel), "line": fn["line"], "language": language, "backend": language,
                "params": fn["params"], "arg_types": fn["arg_types"], "return_type": fn["return_type"],
                "async": False,
            })
    return units


def _curated_tool(language):
    return {"php": ("php",), "csharp": ("dotnet",), "kotlin": ("kotlinc",), "swift": ("swiftc",), "powershell": ("pwsh", "powershell")}[language]


def record_curated_units(project, language, extra, timeout=60, only=None):
    units = discover_curated_units(project, language)
    tool = next((name for name in _curated_tool(language) if shutil.which(name)), None)
    if not tool:
        return {}, {unit["key"]: f"{language} runtime not installed ({_curated_tool(language)[0]} missing)" for unit in units}
    reasons = {}
    infos = {}
    for unit in units:
        if only and unit["key"] != only:
            continue
        reasons[unit["key"]] = f"{language} runtime '{tool}' found but source-level harness recording is not implemented; use adapter or manual records"
    return infos, reasons


def curated_draft_source(language, source):
    functions = curated_functions(source, language)
    if not functions:
        raise UnsupportedDraft("no supported function found")
    fn = functions[0]
    if language == "powershell":
        raise UnsupportedDraft("PowerShell draft parser not available")
    if language == "php":
        body = re.sub(r"\$([A-Za-z_]\w*)", r"\1", fn["body"])
    else:
        body = fn["body"]
    param_map = {name: name for name in fn["params"]}
    js_body = c_like_body_to_js(body, byte_length=False)
    try:
        stmts = JsParser(js_body, param_map).program()
    except Exception as error:
        raise UnsupportedDraft(f"{language} draft parse failed: {error}")
    template = ast.parse(f"def f({', '.join(fn['params'])}):\n    pass\n").body[0]
    template.body = stmts
    type_map = {name: btype for name, btype in zip(fn["params"], fn["arg_types"])}
    type_map["__fn_name__"] = sanitize_ident(f"{language}_{fn['name']}")
    try:
        code = PyTranslator(type_map, fn["return_type"]).translate(template)
    except UnsupportedDraft as error:
        raise UnsupportedDraft(f"{language} draft failed: {error}")
    return code
