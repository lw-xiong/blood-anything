"""Generated module: languages.c (split from blood_anything.py)."""
import re
from blood_anything_lib.languages.python import (UnsupportedDraft)


def preprocess_c(source):
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    source = re.sub(r"//[^\n]*", "", source)
    source = re.sub(
        r"\b(?:const\s+)?(?:unsigned\s+|signed\s+)?(?:long\s+long|long\s+int|long|int|short|double|float|size_t|ssize_t|int8_t|int16_t|int32_t|int64_t|uint8_t|uint16_t|uint32_t|uint64_t|bool)\s+([A-Za-z_]\w*)\s*=",
        r"let \1 =",
        source,
    )
    return source


def find_c_function(project, info):
    source = preprocess_c((project / info["file"]).read_text(errors="replace"))
    name = re.escape(info["func"])
    match = re.search(rf"(?m)^[^\n;{{}}]*\b{name}\s*\(([^)]*)\)\s*\{{", source)
    if not match:
        raise UnsupportedDraft("C function not found")
    params = []
    for part in match.group(1).split(","):
        part = part.strip()
        if not part or part == "void":
            continue
        names = re.findall(r"[A-Za-z_]\w*", part)
        if not names:
            raise UnsupportedDraft("unsupported C parameter list")
        params.append(names[-1])
    start = match.end() - 1
    depth = 0
    quote = None
    i = start
    while i < len(source):
        ch = source[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return params, source[start + 1:i]
        i += 1
    raise UnsupportedDraft("unterminated C function")


def c_like_body_to_js(body, byte_length=False):
    body = re.sub(r"\bstd::to_string\s*\(\s*([^()]*)\s*\)", r"String(\1)", body)
    body = re.sub(r"\bString\.valueOf\s*\(\s*([^()]*)\s*\)", r"String(\1)", body)
    body = re.sub(r"\b(?:Integer|Long)\.toString\s*\(\s*([^()]*)\s*\)", r"String(\1)", body)
    body = re.sub(r"([A-Za-z_]\w*)\.isBlank\s*\(\s*\)", r"(\1.trim().length == 0)", body)
    body = re.sub(r"\.stripLeading\s*\(\s*\)", ".trimStart()", body)
    body = re.sub(r'\bString\.join\s*\(\s*("[^"]*")\s*,\s*([^()]+?)\s*\)', r"\2.join(\1)", body)
    body = re.sub(r"([A-Za-z_]\w*)\.concat\s*\(\s*([^()]+)\s*\)", r"(\1 + \2)", body)
    body = re.sub(r"([A-Za-z_]\w*)\.repeat\s*\(\s*([^()]+)\s*\)", r"(\1 * \2)", body)
    body = re.sub(r"\.stripTrailing\s*\(\s*\)", ".trimEnd()", body)
    body = re.sub(r"\.strip\s*\(\s*\)", ".trim()", body)
    body = re.sub(r"\bstd::(min|max)\s*\(", r"\1(", body)
    body = re.sub(r"\bstd::(?:abs|fabs)\s*\(", "Math.abs(", body)
    body = re.sub(r"\bMath\.floor\s*\(\s*([A-Za-z_]\w*)\s*\)", r"float(Math.floor(\1))", body)
    body = re.sub(r"\bMath\.ceil\s*\(\s*([A-Za-z_]\w*)\s*\)", r"float(Math.ceil(\1))", body)
    body = re.sub(r"\bstd::sqrt\s*\(", "Math.sqrt(", body)
    body = re.sub(r"\bstd::floor\s*\(\s*([A-Za-z_]\w*)\s*\)", r"float(Math.floor(\1))", body)
    body = re.sub(r"\bstd::ceil\s*\(\s*([A-Za-z_]\w*)\s*\)", r"float(Math.ceil(\1))", body)
    body = re.sub(r"\bstd::pow\s*\(", "Math.pow(", body)
    body = re.sub(r"\bstd::(sin|cos|tan)\s*\(", r"Math.\1(", body)
    body = re.sub(r"\bstd::trunc\s*\(\s*([A-Za-z_]\w*)\s*\)", r"float(Math.trunc(\1))", body)
    body = re.sub(r"\bstd::hypot\s*\(", "Math.hypot(", body)
    body = re.sub(r"\bstd::fmax\s*\(", "max(", body)
    body = re.sub(r"\bstd::fmin\s*\(", "min(", body)
    body = re.sub(r"\bstd::(exp|log|log2|atan2)\s*\(", r"Math.\1(", body)
    body = re.sub(r"\.contains\s*\(", ".includes(", body)
    body = re.sub(r"\.indexOf\s*\(", ".find(", body)
    body = re.sub(r"([A-Za-z_]\w*)\.equals\s*\(\s*([^()]*)\s*\)", r"(\1 == \2)", body)
    body = re.sub(r"([A-Za-z_]\w*)\.equalsIgnoreCase\s*\(\s*([^()]*)\s*\)", r"(\1.toLowerCase() == \2.toLowerCase())", body)
    body = re.sub(r"([A-Za-z_]\w*)\.front\s*\(\s*\)", r"\1[0]", body)
    body = re.sub(r"([A-Za-z_]\w*)\.concat\s*\(\s*([^()]*)\s*\)", r"(\1 + \2)", body)
    if byte_length:
        body = re.sub(r"([A-Za-z_]\w*)\.(?:size|length)\s*\(\s*\)", r"__cpp_len(\1)", body)
    else:
        body = re.sub(r"([A-Za-z_]\w*)\.(?:size|length)\s*\(\s*\)", r"\1.length", body)
    body = re.sub(r"([A-Za-z_]\w*)\.(?:empty|isEmpty)\s*\(\s*\)", r"(\1.length == 0)", body)
    body = re.sub(
        r"(?m)^([ \t]*)(?:const\s+)?(?:long\s+long|long|int|short|double|float|bool|boolean|String|std::string|int64_t)\s+([A-Za-z_]\w*)\s*=",
        r"\1let \2 =",
        body,
    )
    body = re.sub(
        r"(?m)^([ \t]*)for\s*\(\s*(?:const\s+)?(?:long\s+long|long|int|double|float|bool|boolean|String|std::string|auto)\s+([A-Za-z_]\w*)\s*:\s*([^)]+)\)\s*\{",
        r"\1for (const \2 of \3) {",
        body,
    )
    return body
