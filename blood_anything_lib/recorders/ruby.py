"""Generated module: recorders.ruby (split from blood_anything.py)."""
from pathlib import Path
import json
import re
import shutil
import sys
import tempfile
import types
from blood_anything_lib.config import (SKIP_DIRS)
from blood_anything_lib.languages.python import (UnsupportedDraft)
from blood_anything_lib.recorders.adapter import (generic_type_supported, run_command)
from blood_anything_lib.recorders.common import (safe_args, safe_str, type_name)
from blood_anything_lib.state import (write_text)


RUBY_FUNC_RE = re.compile(r"(?m)^\s*def\s+([A-Za-z_]\w*[!?]?)\s*(?:\(([^)]*)\))?\s*(?:#.*)?$")


def discover_ruby_units(project):
    units = []
    for path in sorted(project.rglob("*.rb")):
        rel = path.relative_to(project)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        try:
            source = path.read_text(errors="replace")
        except OSError:
            continue
        module = ".".join(rel.with_suffix("").parts)
        for match in RUBY_FUNC_RE.finditer(source):
            name = match.group(1)
            raw_params = (match.group(2) or "").strip()
            params = []
            ok = True
            if raw_params:
                for part in raw_params.split(","):
                    part = part.strip()
                    if not part or "=" in part or part.startswith(("*", "&")) or ":" in part:
                        ok = False
                        break
                    params.append(part)
            if not ok:
                continue
            units.append({
                "key": f"{module}:{name}",
                "module": module,
                "func": name,
                "file": str(rel),
                "line": source[: match.start()].count("\n") + 1,
                "language": "ruby",
                "params": params,
                "arity": len(params),
            })
    return units


def scan_ruby_units(project):
    return [{k: unit[k] for k in ("key", "module", "func", "file", "line", "language")} for unit in discover_ruby_units(project)]


RUBY_RECORD_SCRIPT = r"""
require "json"
config = JSON.parse(File.read(ARGV[0]))
SAMPLES = {
  "i64" => [0, 1, -1, 2, 10, 100],
  "f64" => [0.0, 1.5, -2.5, 10.25],
  "str" => ["", "a", "hello", "a@b", "  padded  "],
  "bool" => [true, false]
}
TYPES = ["i64", "str", "bool", "f64"]
LIST_SAMPLES = {
  "list<i64>" => [[], [0], [1, 0], [-1, 1, 0]],
  "list<f64>" => [[], [0.5], [1.5, 0.25]],
  "list<str>" => [[], ["a"], ["b", "a"]],
  "list<bool>" => [[], [true], [false, true]],
  "map<str, i64>" => [{}, {"a" => 0}, {"b" => 1, "a" => 0}],
  "map<str, f64>" => [{}, {"a" => 0.5}, {"b" => 1.5, "a" => 0.25}],
  "map<str, str>" => [{}, {"a" => "a"}, {"b" => "b", "a" => "a"}],
  "map<str, bool>" => [{}, {"a" => true}, {"b" => false, "a" => true}]
}
SAMPLES = SAMPLES.merge(LIST_SAMPLES)
ALL_TYPES = TYPES + LIST_SAMPLES.keys
def cartesian(lists, cap = 24)
  acc = [[]]
  lists.each do |list|
    nxt = []
    acc.each { |prefix| list.each { |item| nxt << (prefix + [item]) } }
    acc = nxt
    if acc.length > cap
      step = (acc.length.to_f / cap).ceil
      acc = acc.each_with_index.select { |_, k| k % step == 0 }.map(&:first).first(cap)
    end
  end
  acc
end
def homogeneous_groups(arity)
  return [{ types: [], args: [[]] }] if arity == 0
  ALL_TYPES.map { |t| { types: Array.new(arity, t), args: cartesian(Array.new(arity, SAMPLES[t])) } }
end
def mixed_groups(arity)
  return [] if arity < 2 || arity > 3
  tuples = [[]]
  arity.times do
    nxt = []
    tuples.each { |prefix| TYPES.each { |t| nxt << (prefix + [t]) } }
    tuples = nxt
  end
  tuples.reject { |types| types.uniq.length == 1 }.map do |types|
    { types: types, args: cartesian(types.map { |t| SAMPLES[t].first(2) }, 4) }
  end
end
def classify(value)
  if value == true || value == false
    [value, "bool"]
  elsif value.is_a?(Integer)
    value >= -(2**63) && value < 2**63 ? [value, "i64"] : nil
  elsif value.is_a?(Float)
    value.finite? ? [value, "f64"] : nil
  elsif value.is_a?(String)
    [value, "str"]
  elsif value.is_a?(Array)
    return nil if value.empty?
    first = classify(value[0]); return nil unless first
    inner = first[1]
    return nil if inner.start_with?("list<", "map<")
    return nil unless value.all? { |item| c = classify(item); c && c[1] == inner }
    [value, "list<#{inner}>"]
  elsif value.is_a?(Hash)
    return nil if value.empty? || !value.keys.all? { |k| k.is_a?(String) }
    first = classify(value.values[0]); return nil unless first
    inner = first[1]
    return nil if inner.start_with?("list<", "map<")
    return nil unless value.values.all? { |item| c = classify(item); c && c[1] == inner }
    [value, "map<str, #{inner}>"]
  end
end
def run_group(receiver, name, group, extra)
  records = []; errors = []; skipped = 0; seen = {}
  (group[:args] + extra).each do |args|
    next unless args.is_a?(Array) && args.length == group[:types].length
    marker = JSON.generate(args)
    next if seen[marker]
    seen[marker] = true
    begin
      result = receiver.send(name, *args)
    rescue Exception => e
      errors << { "args" => args, "error" => e.class.name.to_s }
      next
    end
    classified = classify(result)
    if classified.nil?
      skipped += 1
      next
    end
    begin
      JSON.generate(classified[0])
    rescue Exception
      skipped += 1
      next
    end
    records << { "args" => args, "result" => classified[0], "result_type" => classified[1] }
  end
  { records: records, errors: errors, skipped: skipped, score: records.length, types: group[:types] }
end
out = {}
config["entries"].each do |entry|
  begin
    load entry["path"]
  rescue Exception => e
    out[entry["key"]] = { "error" => "#{e.class}: #{e.message}" }
    next
  end
  units = {}
  receiver = Object.new
  entry["names"].each do |name|
    arity = entry["arities"][name]
    extra = ((entry["extra"] || {})[entry["key"] + name] || (entry["extra"] || {})[name] || []).select { |c| c.is_a?(Array) && c.length == arity }
    best = nil
    keep = lambda do |res|
      if (!res[:records].empty? || !res[:errors].empty?) && (best.nil? || res[:score] > best[:score])
        best = res
      end
    end
    next if config["samples"] == false
    homogeneous_groups(arity).each do |group|
      keep.call(run_group(receiver, name, group, extra))
      break if best && best[:records].length >= 2
    end
    if best.nil? || best[:records].empty?
      mixed_groups(arity).each { |group| keep.call(run_group(receiver, name, group, extra)) }
    end
    if best
      units[name] = { "records" => best[:records], "errors" => best[:errors], "skipped" => best[:skipped], "arity" => arity, "arg_types" => best[:types] }
    end
  end
  out[entry["key"]] = { "units" => units }
end
puts JSON.generate(out)
"""


def record_ruby_units(project, extra, timeout=60, only=None, samples=True):
    files = {}
    for unit in discover_ruby_units(project):
        if only is not None:
            only_set = {only} if isinstance(only, str) else set(only)
            if unit["key"] not in only_set:
                continue
        if unit["func"].endswith(("?", "!")):
            continue
        files.setdefault(unit["file"], []).append(unit)
    if not files:
        return {}, {}
    ruby = shutil.which("ruby")
    if not ruby:
        raise SystemExit("ruby not found; install Ruby 3+ to record Ruby projects")
    entries = []
    for rel_file, units in files.items():
        entries.append({
            "key": "file:" + rel_file,
            "path": str((project / rel_file).resolve()),
            "names": [unit["func"] for unit in units],
            "arities": {unit["func"]: unit["arity"] for unit in units},
            "extra": extra,
        })
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "record.rb"
        write_text(script, RUBY_RECORD_SCRIPT)
        config_path = Path(tmp) / "config.json"
        write_text(config_path, json.dumps({"entries": entries, "samples": samples}))
        completed = run_command([ruby, str(script), str(config_path)], project, timeout)
    if completed.returncode != 0:
        sys.stderr.write(completed.stdout + completed.stderr)
        raise SystemExit(f"ruby recorder failed with exit code {completed.returncode}")
    try:
        results = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise SystemExit(f"ruby recorder returned invalid JSON: {error}")
    reasons, infos = {}, {}
    for rel_file, units in files.items():
        result = results.get("file:" + rel_file, {})
        if "error" in result:
            for unit in units:
                reasons[unit["key"]] = f"load failed: {result['error']}"
            continue
        for unit in units:
            key = unit["key"]
            data = result.get("units", {}).get(unit["func"])
            if not data:
                reasons[key] = "not callable"
                continue
            arity = data.get("arity", len(data.get("arg_types") or []))
            raw_types = data.get("arg_types")
            if not (isinstance(raw_types, list) and len(raw_types) == arity and all(isinstance(t, str) and generic_type_supported(t) for t in raw_types)):
                raw_types = None
            records, errors = [], []
            skipped = data.get("skipped", 0)
            for record in data.get("records", []):
                args = record.get("args")
                if not isinstance(args, list) or len(args) != arity or not safe_args(args):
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
                result_type = type_name(record.get("result"))
                if not ok or result_type is None or type_name(record.get("result")) is None:
                    skipped += 1
                    continue
                if raw_types is None:
                    raw_types = types
                records.append({"args": args, "result": record["result"], "result_type": result_type})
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
                "backend": "ruby",
            }
    return infos, reasons


def find_ruby_function(project, info):
    source = (project / info["file"]).read_text(errors="replace")
    lines = source.splitlines()
    name = re.escape(info["func"])
    start = None
    pattern = re.compile(rf"^\s*def\s+{name}\b(.*)$")
    for index, line in enumerate(lines):
        match = pattern.match(line)
        if not match:
            continue
        header = match.group(1)
        if header.lstrip().startswith("(") and ")" in header:
            raw = header[header.index("(") + 1: header.index(")")].strip()
        else:
            raw = header.strip()
        params = [part.strip() for part in raw.split(",") if part.strip()] if raw else []
        start = index + 1
        break
    if start is None:
        raise UnsupportedDraft("Ruby function not found")
    depth = 1
    body_lines = []
    for line in lines[start:]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            if depth == 1:
                continue
            body_lines.append(stripped)
            continue
        word = stripped.split()[0]
        if word in ("def", "class", "module", "case", "begin", "for") or re.match(r"^(if|unless|while|until)\b", stripped) or stripped.endswith(" do") or " do |" in stripped:
            depth += 1
        elif word == "end":
            depth -= 1
            if depth == 0:
                break
        if depth >= 1:
            body_lines.append(stripped)
    if depth != 0:
        raise UnsupportedDraft("unterminated Ruby function")
    return params, body_lines


def ruby_parse_lines(lines, i=0, stop=None):
    stop = stop or set()
    nodes = []
    while i < len(lines):
        line = lines[i].strip()
        if not line:
            i += 1
            continue
        word = line.split()[0]
        if word in stop:
            break
        if word == "if":
            cond = line[2:].strip()
            i += 1
            body, i = ruby_parse_lines(lines, i, {"elsif", "else", "end"})
            branches = [(cond, body)]
            while i < len(lines) and lines[i].strip().startswith("elsif "):
                cond2 = lines[i].strip()[6:].strip()
                i += 1
                body2, i = ruby_parse_lines(lines, i, {"elsif", "else", "end"})
                branches.append((cond2, body2))
            else_body = []
            if i < len(lines) and lines[i].strip() == "else":
                i += 1
                else_body, i = ruby_parse_lines(lines, i, {"end"})
            if i < len(lines) and lines[i].strip() == "end":
                i += 1
            nodes.append(("if", branches, else_body))
        elif word == "unless":
            cond = line[6:].strip()
            i += 1
            body, i = ruby_parse_lines(lines, i, {"else", "end"})
            else_body = []
            if i < len(lines) and lines[i].strip() == "else":
                i += 1
                else_body, i = ruby_parse_lines(lines, i, {"end"})
            if i < len(lines) and lines[i].strip() == "end":
                i += 1
            nodes.append(("if", [("!(" + cond + ")", body)], else_body))
        elif re.match(r"^.+?\.times\s+do\s+\|[^|]+\|$", line):
            match = re.match(r"^(.+?)\.times\s+do\s+\|([^|]+)\|$", line)
            expr, var = match.group(1).strip(), match.group(2).strip()
            i += 1
            body, i = ruby_parse_lines(lines, i, {"end"})
            if i < len(lines) and lines[i].strip() == "end":
                i += 1
            nodes.append(("for_range", var, "0", expr, False, body))
        elif re.match(r"^.+?\.each\s+do\s+\|[^|]+\|$", line):
            match = re.match(r"^(.+?)\.each\s+do\s+\|([^|]+)\|$", line)
            expr, var = match.group(1).strip(), match.group(2).strip()
            i += 1
            body, i = ruby_parse_lines(lines, i, {"end"})
            if i < len(lines) and lines[i].strip() == "end":
                i += 1
            nodes.append(("for_each", var, expr, body))
        elif word == "for":
            match = re.match(r"^for\s+([A-Za-z_]\w*)\s+in\s+(.+)$", line)
            if not match:
                i += 1
                continue
            var, expr = match.group(1), match.group(2).strip()
            range_match = re.match(r"^(.+?)(\.\.\.|\.\.)(.+)$", expr)
            i += 1
            body, i = ruby_parse_lines(lines, i, {"end"})
            if i < len(lines) and lines[i].strip() == "end":
                i += 1
            if range_match:
                nodes.append(("for_range", var, range_match.group(1).strip(), range_match.group(3).strip(), range_match.group(2) == "..", body))
            else:
                nodes.append(("for_each", var, expr, body))
        elif word in ("while", "until"):
            cond = line[5:].strip()
            if word == "until":
                cond = f"!({cond})"
            i += 1
            body, i = ruby_parse_lines(lines, i, {"end"})
            if i < len(lines) and lines[i].strip() == "end":
                i += 1
            nodes.append(("while", cond, body))
        elif word == "return":
            nodes.append(("return", line[6:].strip().rstrip(";")))
            i += 1
        elif word in ("break", "next"):
            nodes.append(("jump", "break" if word == "break" else "continue"))
            i += 1
        else:
            nodes.append(("line", line.rstrip(";")))
            i += 1
    return nodes, i


def ruby_js_expr(expr):
    expr = re.sub(r"\.upcase\b(?!\s*\()", ".toUpperCase()", expr)
    expr = re.sub(r"\.downcase\b(?!\s*\()", ".toLowerCase()", expr)
    expr = re.sub(r"\.strip\b(?!\s*\()", ".trim()", expr)
    expr = re.sub(r"\.lstrip\b(?!\s*\()", ".trimStart()", expr)
    expr = re.sub(r"\.rstrip\b(?!\s*\()", ".trimEnd()", expr)
    expr = re.sub(r"\.delete_prefix\s*\(", ".removeprefix(", expr)
    expr = re.sub(r"\.index\s*\(", ".find(", expr)
    expr = re.sub(r"\.delete_suffix\s*\(", ".removesuffix(", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.chomp\b(?!\s*\()", r'\1.removesuffix("\\n")', expr)
    expr = re.sub(r"\.start_with\?", ".startsWith", expr)
    expr = re.sub(r"\.end_with\?", ".endsWith", expr)
    expr = re.sub(r"\.include\?", ".includes", expr)
    expr = re.sub(r"\.empty\?", ".length == 0", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.abs\b(?!\s*\()", r"Math.abs(\1)", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.floor\b(?!\s*\()", r"Math.floor(\1)", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.ceil\b(?!\s*\()", r"Math.ceil(\1)", expr)
    expr = re.sub(r"\.gsub\s*\(", ".replace(", expr)
    expr = re.sub(r"\.push\s*\(", ".append(", expr)
    expr = re.sub(r"\.reverse\b(?!\s*\()", ".reverse()", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.to_s\b(?!\s*\()", r"String(\1)", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.to_i\b(?!\s*\()", r"Math.trunc(\1)", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.to_f\b(?!\s*\()", r"float(\1)", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.zero\?", r"(\1 == 0)", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.positive\?", r"(\1 > 0)", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.negative\?", r"(\1 < 0)", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.even\?", r"(\1 % 2 == 0)", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.odd\?", r"(\1 % 2 != 0)", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.between\?\(\s*([^,()]+?)\s*,\s*([^()]+?)\s*\)", r"((\1 >= \2) && (\1 <= \3))", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.clamp\(\s*([^,()]+?)\s*,\s*([^()]+?)\s*\)", r"Math.max(\2, Math.min(\1, \3))", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.first\b(?!\s*\()", r"\1[0]", expr)
    expr = re.sub(r"([A-Za-z_]\w*)\.last\b(?!\s*\()", r"\1[(\1.length - 1)]", expr)
    return expr


def ruby_render_nodes(nodes, params, declared, return_last):
    parts = []
    for index, node in enumerate(nodes):
        last = return_last and index == len(nodes) - 1
        kind = node[0]
        if kind == "if":
            rendered = []
            for bidx, (cond, body) in enumerate(node[1]):
                body_js = ruby_render_nodes(body, params, declared, last)
                head = ("if" if bidx == 0 else "else if") + f" ({ruby_js_expr(cond)})"
                rendered.append(f"{head} {{ {body_js} }}")
            if node[2]:
                rendered.append("else { " + ruby_render_nodes(node[2], params, declared, last) + " }")
            parts.append(" ".join(rendered))
        elif kind == "while":
            body_js = ruby_render_nodes(node[2], params, declared, False)
            parts.append(f"while ({ruby_js_expr(node[1])}) {{ {body_js} }}")
        elif kind == "for_range":
            _, var, start, stop, inclusive, body = node
            body_js = ruby_render_nodes(body, params, declared, False)
            op = "<=" if inclusive else "<"
            parts.append(f"for (let {var} = {ruby_js_expr(start)}; {var} {op} {ruby_js_expr(stop)}; {var}++) {{ {body_js} }}")
        elif kind == "for_each":
            _, var, expr, body = node
            body_js = ruby_render_nodes(body, params, declared, False)
            parts.append(f"for (const {var} of {ruby_js_expr(expr)}) {{ {body_js} }}")
        elif kind == "return":
            parts.append("return " + ruby_js_expr(node[1]) + ";")
        elif kind == "jump":
            parts.append(node[1] + ";")
        else:
            line = node[1]
            match = re.match(r"^([A-Za-z_]\w*)\s*(?<![<>=!])(\+=|-=|\*=|/=|=)(?!=)\s*(.+)$", line)
            if match:
                name, op, value = match.group(1), match.group(2), match.group(3)
                if op == "=":
                    if name not in declared and name not in params:
                        declared.add(name)
                        parts.append(f"let {name} = {ruby_js_expr(value)};")
                    else:
                        parts.append(f"{name} = {ruby_js_expr(value)};")
                else:
                    parts.append(f"{name} {op} {ruby_js_expr(value)};")
            elif last:
                parts.append("return " + ruby_js_expr(line) + ";")
            else:
                parts.append(ruby_js_expr(line) + ";")
    return " ".join(part for part in parts if part)


def ruby_body_to_js(lines, params=()):
    nodes, _ = ruby_parse_lines(lines, 0, set())
    return ruby_render_nodes(nodes, set(params), set(), True)
