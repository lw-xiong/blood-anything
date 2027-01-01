"""Generated module: recorders.lua (split from blood_anything.py)."""
from pathlib import Path
import itertools
import json
import re
import shutil
import subprocess
import tempfile
import types
from blood_anything_lib.config import (SKIP_DIRS)
from blood_anything_lib.languages.python import (UnsupportedDraft)
from blood_anything_lib.recorders.adapter import (generic_type_supported)
from blood_anything_lib.recorders.common import (safe_args, safe_str, safe_value, samples_for, type_name)
from blood_anything_lib.state import (write_text)


LUA_FUNC_RE = re.compile(r"(?m)^\s*function\s+([A-Za-z_]\w*)\s*\(([^)]*)\)")


LUA_BLOCK_OPEN = ("function", "if", "for", "while", "do", "repeat")


def lua_quote(value):
    out = ['"']
    for ch in value:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def lua_literal(value):
    if value is None:
        return "nil"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return lua_quote(value)
    if isinstance(value, list):
        return "{" + ", ".join(lua_literal(item) for item in value) + "}"
    if isinstance(value, dict):
        parts = []
        for key, item in value.items():
            if isinstance(key, str):
                parts.append("[" + lua_quote(key) + "] = " + lua_literal(item))
            else:
                parts.append("[" + lua_literal(key) + "] = " + lua_literal(item))
        return "{" + ", ".join(parts) + "}"
    return "nil"


def discover_lua_units(project):
    units = []
    for path in sorted(project.rglob("*.lua")):
        rel = path.relative_to(project)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        try:
            source = path.read_text(errors="replace")
        except OSError:
            continue
        module = ".".join(rel.with_suffix("").parts)
        for match in LUA_FUNC_RE.finditer(source):
            name = match.group(1)
            if name.startswith("_") or name == "main":
                continue
            raw_params = match.group(2).strip()
            params = [part.strip() for part in raw_params.split(",") if part.strip()] if raw_params else []
            if any(not re.match(r"^[A-Za-z_]\w*$", part) for part in params):
                continue
            next_match = LUA_FUNC_RE.search(source, match.end())
            block = source[match.start(): next_match.start() if next_match else len(source)]
            units.append({
                "key": f"{module}:{name}",
                "module": module,
                "func": name,
                "file": str(rel),
                "line": source[: match.start()].count("\n") + 1,
                "language": "lua",
                "params": params,
                "arity": len(params),
                "prefers_str": "table.concat" in block or "string." in block,
            })
    return units


def scan_lua_units(project):
    return [{k: unit[k] for k in ("key", "module", "func", "file", "line", "language")} for unit in discover_lua_units(project)]


def lua_samples_for(btype):
    values = samples_for(btype)
    if btype == "str":
        return [value for value in values if value.isascii()]
    return values


def lua_groups_for_arity(arity):
    types = ["i64", "str", "bool", "f64"]
    list_types = ["list<i64>", "list<f64>", "list<str>", "list<bool>",
                  "map<str, i64>", "map<str, f64>", "map<str, str>", "map<str, bool>"]
    if arity == 0:
        return [{"types": [], "args": [[]]}]
    groups = []
    for btype in types + list_types:
        lists = [lua_samples_for(btype) for _ in range(arity)]
        combos = list(itertools.product(*lists))
        if len(combos) > 24:
            step = max(1, len(combos) // 24)
            combos = combos[::step][:24]
        groups.append({"types": [btype] * arity, "args": [list(args) for args in combos]})
    if 2 <= arity <= 3:
        for combo in itertools.product(types, repeat=arity):
            if len(set(combo)) == 1:
                continue
            lists = [lua_samples_for(t)[:2] for t in combo]
            mixed = list(itertools.product(*lists))
            if len(mixed) > 4:
                mixed = mixed[:4]
            groups.append({"types": list(combo), "args": [list(args) for args in mixed]})
    return groups


def record_lua_units(project, extra, timeout=60, only=None, samples=True):
    lua = shutil.which("lua") or shutil.which("lua5.4") or shutil.which("lua5.3")
    if not lua:
        raise SystemExit("lua not found; install Lua 5.3+ to record Lua projects")
    units = discover_lua_units(project)
    if only is not None:
        only_set = {only} if isinstance(only, str) else set(only)
        units = [unit for unit in units if unit["key"] in only_set]
    if not units:
        return {}, {}
    files = {}
    for unit in units:
        files.setdefault(unit["file"], []).append(unit)
    reasons, infos = {}, {}
    for rel_file, file_units in files.items():
        entries = []
        for unit in file_units:
            extra_cases = extra.get(unit["key"]) or extra.get(unit["func"]) or []
            valid_extra = [case for case in extra_cases if isinstance(case, list) and len(case) == unit["arity"]]
            groups = lua_groups_for_arity(unit["arity"]) if samples else []
            if unit.get("prefers_str"):
                groups = sorted(groups, key=lambda group: 0 if any(isinstance(t, str) and ("str" in t) for t in group["types"]) else 1)
            for group in groups:
                group["args"] = valid_extra + group["args"]
            entries.append({"key": unit["key"], "name": unit["func"], "arity": unit["arity"], "groups": groups})
        script = r"""
local function esc(s)
  s = s:gsub('\\\\', '\\\\\\\\'):gsub('"', '\\\\"'):gsub('\\n', '\\\\n'):gsub('\\r', '\\\\r'):gsub('\\t', '\\\\t')
  return '"' .. s .. '"'
end
local function encode(v)
  local t = type(v)
  if t == 'nil' then return 'null'
  elseif t == 'boolean' then return v and 'true' or 'false'
  elseif t == 'number' then
    if math.type and math.type(v) == 'integer' then return tostring(v) end
    if v ~= v or v == math.huge or v == -math.huge then return 'null' end
    return tostring(v)
  elseif t == 'string' then return esc(v)
  elseif t == 'table' then
    local n = #v
    if n > 0 or next(v) == nil then
      local parts = {}
      for i = 1, n do parts[#parts + 1] = encode(v[i]) end
      return '[' .. table.concat(parts, ',') .. ']'
    end
    local keys = {}
    for k in pairs(v) do if type(k) == 'string' then keys[#keys + 1] = k end end
    table.sort(keys)
    local parts = {}
    for _, k in ipairs(keys) do parts[#parts + 1] = esc(k) .. ':' .. encode(v[k]) end
    return '{' .. table.concat(parts, ',') .. '}'
  end
  return 'null'
end
local unpack_fn = table.unpack or unpack
local function run_group(fn, group)
  local records, errors, skipped = {}, {}, 0
  local seen = {}
  for _, args in ipairs(group.args) do
    local marker = encode(args)
    if not seen[marker] then
      seen[marker] = true
      local packed = table.pack(pcall(fn, unpack_fn(args)))
      if packed[1] then
        local value = packed[2]
        local vt = type(value)
        if vt == 'nil' or vt == 'function' or vt == 'thread' or vt == 'userdata' then
          skipped = skipped + 1
        else
          local encoded = encode(value)
          if encoded == 'null' or encoded == '[]' then skipped = skipped + 1
          else records[#records + 1] = { args = args, result = value } end
        end
      else
        errors[#errors + 1] = { args = args, error = tostring(packed[2]) }
      end
    end
  end
  return { records = records, errors = errors, skipped = skipped, score = #records, types = group.types }
end
local entries = CONFIG_ENTRIES
local source_path = CONFIG_PATH
local loaded, load_err = pcall(dofile, source_path)
for _, entry in ipairs(entries) do
  if not loaded then
    print('BLOODREC ' .. encode({ key = entry.key, error = tostring(load_err) }))
  else
    local fn = _G[entry.name]
    if type(fn) ~= 'function' then
      print('BLOODREC ' .. encode({ key = entry.key, error = 'function not found' }))
    else
      local best = nil
      for _, group in ipairs(entry.groups) do
        local res = run_group(fn, group)
        if (#res.records > 0 or #res.errors > 0) and (best == nil or res.score > best.score) then best = res end
        if best ~= nil and #best.records >= 2 then break end
      end
      if best == nil then
        print('BLOODREC ' .. encode({ key = entry.key, types = {}, records = {}, errors = {}, skipped = 0 }))
      else
        print('BLOODREC ' .. encode({ key = entry.key, types = best.types, records = best.records, errors = best.errors, skipped = best.skipped }))
      end
    end
  end
end
""".replace("CONFIG_ENTRIES", lua_literal(entries)).replace("CONFIG_PATH", lua_literal(str((project / rel_file).resolve())))
        with tempfile.TemporaryDirectory() as tmp:
            script_path = Path(tmp) / "record.lua"
            write_text(script_path, script)
            try:
                completed = subprocess.run([lua, str(script_path)], cwd=project, capture_output=True, text=True, timeout=timeout)
            except subprocess.TimeoutExpired:
                for unit in file_units:
                    reasons[unit["key"]] = "Lua recorder timed out"
                continue
            if completed.returncode != 0:
                detail = (completed.stderr or completed.stdout).strip().splitlines()
                reason = "lua recorder failed" + (": " + detail[-1][:160] if detail else "")
                for unit in file_units:
                    reasons[unit["key"]] = reason
                continue
            rows = {}
            for line in completed.stdout.splitlines():
                if line.startswith("BLOODREC "):
                    try:
                        row = json.loads(line[len("BLOODREC "):])
                        if isinstance(row, dict) and isinstance(row.get("key"), str):
                            rows[row["key"]] = row
                    except json.JSONDecodeError:
                        pass
        for unit in file_units:
            key = unit["key"]
            data = rows.get(key)
            if not data:
                reasons[key] = "no recorder output"
                continue
            if "error" in data:
                reasons[key] = str(data["error"])
                continue
            raw_types = data.get("types")
            arity = unit["arity"]
            if not (isinstance(raw_types, list) and len(raw_types) == arity and all(isinstance(t, str) and generic_type_supported(t) for t in raw_types)):
                raw_types = None
            records, errors = [], []
            skipped = data.get("skipped", 0) if isinstance(data.get("skipped", 0), int) else 0
            for record in data.get("records", []):
                args = record.get("args")
                result = record.get("result")
                if not isinstance(args, list) or len(args) != arity or not safe_args(args) or not safe_value(result):
                    skipped += 1
                    continue
                types = raw_types or [type_name(arg) for arg in args]
                if any(t is None for t in types):
                    skipped += 1
                    continue
                args = list(args)
                ok = True
                for index, (arg, expected) in enumerate(zip(args, types)):
                    actual = type_name(arg)
                    if actual != expected:
                        if expected == "f64" and actual == "i64":
                            args[index] = float(arg)
                        else:
                            ok = False
                            break
                result_type = type_name(result)
                if not ok or result_type is None:
                    skipped += 1
                    continue
                if raw_types is None:
                    raw_types = types
                records.append({"args": args, "result": result, "result_type": result_type})
            if raw_types is None:
                raw_types = []
            for error in data.get("errors", []):
                args = error.get("args")
                if not isinstance(args, list) or len(args) != arity or not safe_args(args) or not safe_str(error.get("error")):
                    continue
                types = raw_types or [type_name(arg) for arg in args]
                if any(t is None for t in types):
                    continue
                args = list(args)
                ok = True
                for index, (arg, expected) in enumerate(zip(args, types)):
                    actual = type_name(arg)
                    if actual != expected:
                        if expected == "f64" and actual == "i64":
                            args[index] = float(arg)
                        else:
                            ok = False
                            break
                if raw_types is None and ok:
                    raw_types = types
                if ok:
                    errors.append({"args": args, "error": error["error"]})
            if raw_types is None or any(t is None for t in raw_types):
                reasons[key] = "mixed argument types"
                continue
            if not records:
                reasons[key] = "no scalar results"
                continue
            return_types = {record["result_type"] for record in records}
            unknown_types = ("list<unknown>", "map<unknown>")
            explicit_types = {rt for rt in return_types if rt not in unknown_types}
            if len(explicit_types) == 1:
                concrete = next(iter(explicit_types))
                if all(rt in unknown_types or rt == concrete for rt in return_types) and all(
                    concrete.startswith(rt.split("<", 1)[0] + "<") for rt in return_types if rt in unknown_types
                ):
                    for record in records:
                        if record["result_type"] in unknown_types:
                            record["result_type"] = concrete
                    return_types = {concrete}
            if return_types <= {"i64", "f64"} and "f64" in return_types:
                for record in records:
                    if record["result_type"] == "i64":
                        record["result"] = float(record["result"])
                        record["result_type"] = "f64"
                return_types = {"f64"}
            if len(return_types) != 1:
                reasons[key] = "mixed return types"
                continue
            if return_types <= {"list<unknown>", "map<unknown>"}:
                reasons[key] = "unresolved return type"
                continue
            infos[key] = {
                "key": key,
                "module": unit["module"],
                "func": unit["func"],
                "file": unit["file"],
                "line": unit["line"],
                "params": [f"a{i}" for i in range(arity)],
                "arg_types": raw_types,
                "return_type": return_types.pop(),
                "records": records,
                "errors": errors,
                "skipped": skipped,
                "backend": "lua",
            }
    return infos, reasons


def find_lua_function(project, info):
    source = (project / info["file"]).read_text(errors="replace")
    lines = source.splitlines()
    pattern = re.compile(rf"^\s*function\s+{re.escape(info['func'])}\s*\(([^)]*)\)")
    start = None
    params = []
    for index, line in enumerate(lines):
        match = pattern.match(line)
        if match:
            raw = match.group(1).strip()
            params = [part.strip() for part in raw.split(",") if part.strip()] if raw else []
            start = index + 1
            break
    if start is None:
        raise UnsupportedDraft("Lua function not found")
    depth = 1
    body = []
    for line in lines[start:]:
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        word = stripped.split()[0]
        if word in ("if", "for", "while", "function") or word == "do":
            depth += 1
        elif word == "end":
            depth -= 1
            if depth == 0:
                break
        if depth > 0:
            body.append(stripped)
    if depth != 0:
        raise UnsupportedDraft("unterminated Lua function")
    return params, body


def lua_expr_to_js(text):
    text = re.sub(r"#\s*([A-Za-z_]\w*)", r"__lua_len(\1)", text)
    def shift_index(match):
        name, expr = match.group(1), match.group(2).strip()
        if re.fullmatch(r"\d+", expr):
            return f"{name}[{max(0, int(expr) - 1)}]"
        return f"{name}[({expr}) - 1]"
    text = re.sub(r"\b([A-Za-z_]\w*)\s*\[\s*([^\]]+)\]", shift_index, text)
    text = re.sub(r"~=", "!=", text)
    text = re.sub(r"\band\b", "&&", text)
    text = re.sub(r"\bor\b", "||", text)
    text = re.sub(r"\bnot\b", "!", text)
    text = re.sub(r"\bmath\.(abs|min|max|floor|ceil|sqrt|trunc|sin|cos|tan|exp)\b", r"Math.\1", text)
    text = re.sub(r"\bstring\.upper\s*\(\s*([^()]+?)\s*\)", r"String(\1).toUpperCase()", text)
    text = re.sub(r"\bstring\.lower\s*\(\s*([^()]+?)\s*\)", r"String(\1).toLowerCase()", text)
    text = re.sub(r"\bstring\.len\s*\(\s*([^()]+?)\s*\)", r"String(\1).length", text)
    text = re.sub(r"\btostring\s*\(\s*([^()]+?)\s*\)", r"String(\1)", text)
    text = re.sub(r"\bstring\.rep\s*\(\s*([^,()]+?)\s*,\s*([^()]+?)\s*\)", r"(String(\1) * \2)", text)
    text = re.sub(r"\btable\.concat\s*\(\s*([^,()]+?)\s*,\s*([^()]+?)\s*\)", r"\1.join(\2)", text)
    text = re.sub(r"\btable\.insert\s*\(\s*([^,()]+?)\s*,\s*([^()]+?)\s*\)", r"\1.push(\2)", text)
    return text


def lua_parse_block(lines, i=0, stop=None):
    stop = set(stop or [])
    nodes = []
    declared = []
    while i < len(lines):
        line = lines[i].strip()
        if not line:
            i += 1
            continue
        word = line.split()[0]
        if word in stop:
            break
        if word == "if" and line.endswith(" then"):
            cond = lua_expr_to_js(line[3: -len(" then")].strip())
            i += 1
            body, i = lua_parse_block(lines, i, {"elseif", "else", "end"})
            branches = [(cond, body)]
            while i < len(lines) and lines[i].strip().startswith("elseif "):
                header = lines[i].strip()
                if not header.endswith(" then"):
                    i += 1
                    continue
                cond2 = lua_expr_to_js(header[7: -len(" then")].strip())
                i += 1
                body2, i = lua_parse_block(lines, i, {"elseif", "else", "end"})
                branches.append((cond2, body2))
            else_body = []
            if i < len(lines) and lines[i].strip() == "else":
                i += 1
                else_body, i = lua_parse_block(lines, i, {"end"})
            if i < len(lines) and lines[i].strip() == "end":
                i += 1
            nodes.append(("if", branches, else_body))
        elif word == "while" and line.endswith(" do"):
            cond = lua_expr_to_js(line[6: -len(" do")].strip())
            i += 1
            body, i = lua_parse_block(lines, i, {"end"})
            if i < len(lines) and lines[i].strip() == "end":
                i += 1
            nodes.append(("while", cond, body))
        elif word == "for" and line.endswith(" do"):
            header = line[4: -len(" do")].strip()
            match = re.match(r"^([A-Za-z_]\w*)\s*=\s*(.+)$", header)
            if not match:
                i += 1
                continue
            var, bounds = match.group(1), match.group(2)
            parts = [part.strip() for part in bounds.split(",")]
            if len(parts) not in (2, 3):
                i += 1
                continue
            start, stop = lua_expr_to_js(parts[0]), lua_expr_to_js(parts[1])
            step = lua_expr_to_js(parts[2]) if len(parts) == 3 else "1"
            i += 1
            body, i = lua_parse_block(lines, i, {"end"})
            if i < len(lines) and lines[i].strip() == "end":
                i += 1
            nodes.append(("for", var, start, stop, step, body))
        elif word == "local":
            rest = line[5:].strip()
            match = re.match(r"^([A-Za-z_]\w*)\s*=\s*(.+)$", rest)
            if match:
                nodes.append(("local", match.group(1), lua_expr_to_js(match.group(2))))
                declared.append(match.group(1))
            i += 1
        elif word in ("return", "break"):
            if word == "return":
                nodes.append(("return", lua_expr_to_js(line[6:].strip())))
            else:
                nodes.append(("jump", "break"))
            i += 1
        else:
            line = lua_expr_to_js(line.rstrip(";"))
            match = re.match(r"^([A-Za-z_]\w*)\s*=(?!=)\s*(.+)$", line)
            if match:
                nodes.append(("assign", match.group(1), match.group(2)))
            else:
                nodes.append(("raw", line))
            i += 1
    return nodes, i


def lua_render_nodes(nodes, params, declared):
    parts = []
    for node in nodes:
        kind = node[0]
        if kind == "if":
            chunks = []
            for index, (cond, body) in enumerate(node[1]):
                head = ("if" if index == 0 else "else if") + f" ({cond})"
                chunks.append(head + " { " + lua_render_nodes(body, params, declared) + " }")
            if node[2]:
                chunks.append("else { " + lua_render_nodes(node[2], params, declared) + " }")
            parts.append(" ".join(chunks))
        elif kind == "while":
            parts.append(f"while ({node[1]}) {{ {lua_render_nodes(node[2], params, declared)} }}")
        elif kind == "for":
            _, var, start, stop, step, body = node
            if step.strip() == "1":
                parts.append(f"for (let {var} = {start}; {var} <= {stop}; {var}++) {{ {lua_render_nodes(body, params, declared)} }}")
            else:
                comparison = ">=" if step.strip().startswith("-") else "<="
                declared.add(var)
                body_js = lua_render_nodes(body, params, declared)
                parts.append(f"let {var} = {start}; while ({var} {comparison} {stop}) {{ {body_js} {var} = {var} + ({step}); }}")
            declared.add(var)
        elif kind == "local":
            name, value = node[1], node[2]
            if name in declared:
                parts.append(f"{name} = {value};")
            else:
                declared.add(name)
                parts.append(f"let {name} = {value};")
        elif kind == "assign":
            name, value = node[1], node[2]
            if name not in declared and name not in params:
                declared.add(name)
                parts.append(f"let {name} = {value};")
            else:
                parts.append(f"{name} = {value};")
        elif kind == "return":
            value = node[1]
            if not value:
                raise UnsupportedDraft("Lua bare return is unsupported")
            parts.append("return " + value + ";")
        elif kind == "jump":
            parts.append(node[1] + ";")
        else:
            if not node[1]:
                continue
            parts.append(node[1] + ";")
    return " ".join(parts)


def lua_body_to_js(lines, params=()):
    nodes, _ = lua_parse_block(lines, 0, set())
    return lua_render_nodes(nodes, set(params), set())
