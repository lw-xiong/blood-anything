"""Shared Go source helpers, constants and toolchain probing."""
import ast
import re
import subprocess
from pathlib import Path
from blood_anything_lib.languages.go_types import (go_blood_type, parse_go_params)
from blood_anything_lib.languages.js import (unescape_js_string)
from blood_anything_lib.languages.py_common import (UnsupportedDraft, signed_int_literal)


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
    from blood_anything_lib.languages.go import GoParser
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
