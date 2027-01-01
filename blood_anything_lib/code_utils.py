"""Generated module: code_utils (split from blood_anything.py)."""
import re


def function_body_index(text, start):
    i = start
    while i < len(text):
        ch = text[i]
        if ch == '"':
            i += 1
            while i < len(text):
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == '"':
                    break
                i += 1
        elif ch == "/" and i + 1 < len(text) and text[i + 1] == "/":
            newline = text.find("\n", i)
            i = len(text) if newline < 0 else newline
            continue
        elif any(
            text.startswith(clause, i)
            and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_"))
            and (i + len(clause) >= len(text) or not (text[i + len(clause)].isalnum() or text[i + len(clause)] == "_"))
            for clause in ("ensures", "fails", "needs")
        ):
            keyword_end = i
            while keyword_end < len(text) and (text[keyword_end].isalnum() or text[keyword_end] == "_"):
                keyword_end += 1
            brace = text.find("{", keyword_end)
            if brace < 0:
                return -1
            depth = 0
            j = brace
            while j < len(text):
                if text[j] == "{":
                    depth += 1
                elif text[j] == "}":
                    depth -= 1
                    if depth == 0:
                        i = j + 1
                        break
                j += 1
            else:
                return -1
            continue
        elif ch == "{":
            return i
        i += 1
    return -1


def extract_function(text, name):
    match = re.search(rf"\bpub\s+fn\s+{re.escape(name)}\s*\(", text)
    if not match:
        return None
    body_start = function_body_index(text, match.end())
    if body_start < 0:
        return None
    i = body_start
    depth = 0
    in_str = False
    in_char = False
    esc = False
    while i < len(text):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif in_char:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == "'":
                in_char = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "'":
                in_char = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[match.start(): i + 1]
        i += 1
    return None
