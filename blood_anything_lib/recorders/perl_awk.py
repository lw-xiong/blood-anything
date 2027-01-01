"""Generated module: recorders.perl_awk (split from blood_anything.py)."""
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
from blood_anything_lib.recorders.lua import (lua_groups_for_arity)
from blood_anything_lib.state import (write_text)


PERL_SUB_RE = re.compile(r"(?m)^\s*sub\s+([A-Za-z_]\w*)\s*\{")


def perl_sub_arity(body):
    match = re.search(r"my\s*\(\s*([^)]*)\)\s*=\s*@_", body)
    if match:
        return len([part for part in match.group(1).split(",") if part.strip()])
    shifts = len(re.findall(r"\bshift\b", body))
    highest = 0
    for match in re.finditer(r"\$_\[(\d+)\]", body):
        highest = max(highest, int(match.group(1)) + 1)
    return max(shifts, highest)


def discover_perl_units(project):
    units = []
    for pattern in ("*.pl", "*.pm"):
        for path in sorted(project.rglob(pattern)):
            rel = path.relative_to(project)
            if any(part in SKIP_DIRS for part in rel.parts):
                continue
            try:
                source = path.read_text(errors="replace")
            except OSError:
                continue
            module = ".".join(rel.with_suffix("").parts)
            for match in PERL_SUB_RE.finditer(source):
                name = match.group(1)
                if name.startswith("_") or name in ("BEGIN", "END", "import"):
                    continue
                brace = source.find("{", match.start())
                depth = 0
                quote = None
                i = brace
                body = ""
                while i < len(source):
                    ch = source[i]
                    if quote:
                        if ch == "\\":
                            i += 2
                            continue
                        if ch == quote:
                            quote = None
                    elif ch in ("'", '"'):
                        quote = ch
                    elif ch == "#":
                        newline = source.find("\n", i)
                        i = len(source) if newline < 0 else newline
                        continue
                    elif ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                        if depth == 0:
                            body = source[brace + 1:i]
                            break
                    i += 1
                if not body:
                    continue
                units.append({
                    "key": f"{module}:{name}",
                    "module": module,
                    "func": name,
                    "file": str(rel),
                    "line": source[: match.start()].count("\n") + 1,
                    "language": "perl",
                    "arity": perl_sub_arity(body),
                })
    return units


def scan_perl_units(project):
    return [{k: unit[k] for k in ("key", "module", "func", "file", "line", "language")} for unit in discover_perl_units(project)]


AWK_FUNC_RE = re.compile(r"(?m)^\s*function\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*\{")


def discover_awk_units(project):
    units = []
    for pattern in ("*.awk",):
        for path in sorted(project.rglob(pattern)):
            rel = path.relative_to(project)
            if any(part in SKIP_DIRS for part in rel.parts):
                continue
            try:
                source = path.read_text(errors="replace")
            except OSError:
                continue
            module = ".".join(rel.with_suffix("").parts)
            for match in AWK_FUNC_RE.finditer(source):
                name = match.group(1)
                if name.startswith("_"):
                    continue
                params = [part.strip() for part in match.group(2).split(",") if part.strip()]
                if any(not re.match(r"^[A-Za-z_]\w*$", part) for part in params):
                    continue
                brace = source.find("{", match.start())
                depth = 0
                quote = None
                i = brace
                body = ""
                while i < len(source):
                    ch = source[i]
                    if quote:
                        if ch == "\\":
                            i += 2
                            continue
                        if ch == quote:
                            quote = None
                    elif ch in ("'", '"'):
                        quote = ch
                    elif ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                        if depth == 0:
                            body = source[brace + 1 : i]
                            break
                    i += 1
                units.append({
                    "key": f"{module}:{name}",
                    "module": module,
                    "func": name,
                    "file": str(rel),
                    "line": source[: match.start()].count("\n") + 1,
                    "language": "awk",
                    "params": params,
                    "arity": len(params),
                    "prefers_str": '"' in body or any(word in body for word in ("toupper", "tolower", "substr", "sprintf")),
                })
    return units


def scan_awk_units(project):
    return [{k: unit[k] for k in ("key", "module", "func", "file", "line", "language")} for unit in discover_awk_units(project)]


def awk_groups_for_arity(arity):
    types = ["i64", "f64", "str"]
    if arity == 0:
        return [{"types": [], "args": [[]]}]
    groups = []
    for btype in types:
        lists = [samples_for(btype)[:4] for _ in range(arity)]
        combos = list(itertools.product(*lists))
        if len(combos) > 10:
            step = max(1, len(combos) // 10)
            combos = combos[::step][:10]
        groups.append({"types": [btype] * arity, "args": [list(args) for args in combos]})
    if 2 <= arity <= 3:
        for combo_types in itertools.product(types, repeat=arity):
            if len(set(combo_types)) == 1:
                continue
            lists = [samples_for(t)[:3] for t in combo_types]
            combos = list(itertools.product(*lists))[:8]
            groups.append({"types": list(combo_types), "args": [list(args) for args in combos]})
    return groups


def awk_literal(value, btype):
    if btype == "str":
        return json.dumps(value, ensure_ascii=False)
    if btype == "f64":
        return repr(float(value))
    if btype == "bool":
        return "1" if value else "0"
    return str(int(value))


def awk_harness(func, args, types):
    literals = ", ".join(awk_literal(arg, btype) for arg, btype in zip(args, types))
    return (
        "BEGIN {\n"
        f"    result = {func}({literals})\n"
        "    t = result \"\"\n"
        "    if (t ~ /^[+-]?[0-9]+$/) {\n"
        "        printf \"INT\\t%d\\n\", result\n"
        "    } else if (t ~ /^[+-]?[0-9]+([.][0-9]+)?([eE][+-]?[0-9]+)?$/) {\n"
        "        printf \"FLOAT\\t%.17g\\n\", result\n"
        "    } else {\n"
        "        s = t\n"
        "        gsub(/\\\\/, \"\\\\\\\\\", s)\n"
        "        gsub(/\\t/, \"\\\\t\", s)\n"
        "        gsub(/\\r/, \"\\\\r\", s)\n"
        "        gsub(/\\n/, \"\\\\n\", s)\n"
        "        gsub(/\"/, \"\\\\\\\"\", s)\n"
        "        printf \"STR\\t\\\"%s\\\"\\n\", s\n"
        "    }\n"
        "}\n"
    )


def record_awk_units(project, extra, timeout=60, only=None, samples=True):
    awk = shutil.which("awk") or shutil.which("gawk") or shutil.which("mawk")
    if not awk:
        raise SystemExit("awk not found; install awk to record AWK projects")
    units = discover_awk_units(project)
    if only is not None:
        only_set = {only} if isinstance(only, str) else set(only)
        units = [unit for unit in units if unit["key"] in only_set]
    if not units:
        return {}, {}
    reasons, infos = {}, {}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for unit in units:
            arity = unit["arity"]
            extra_cases = extra.get(unit["key"]) or extra.get(unit["func"]) or []
            valid_extra = [case for case in extra_cases if isinstance(case, list) and len(case) == arity]
            groups = awk_groups_for_arity(arity) if samples else ([{"types": None, "args": valid_extra}] if valid_extra else [])
            if unit.get("prefers_str"):
                groups = sorted(groups, key=lambda group: 0 if all(t == "str" for t in (group.get("types") or ["str"])) else 1)
            for group in groups:
                if samples:
                    group["args"] = valid_extra + group["args"]
            best = None
            source_path = (project / unit["file"]).resolve()
            for group in groups:
                records, skipped = [], 0
                expected_types = group.get("types")
                inferred_types = expected_types
                for case_index, args in enumerate(group["args"]):
                    if expected_types is None:
                        inferred_types = [type_name(arg) for arg in args]
                        if any(not t or t in ("list<unknown>", "map<unknown>", "option<unknown>") for t in inferred_types):
                            skipped += 1
                            continue
                    try:
                        if any(type_name(arg) != expected and not (expected == "f64" and type_name(arg) == "i64") for arg, expected in zip(args, inferred_types)):
                            skipped += 1
                            continue
                        harness = Path(tmp) / f"harness-{unit['func']}-{case_index}.awk"
                        harness.write_text(awk_harness(unit["func"], args, inferred_types))
                        completed = subprocess.run([awk, "-f", str(source_path), "-f", str(harness)], cwd=project, capture_output=True, text=True, timeout=timeout)
                    except subprocess.TimeoutExpired:
                        skipped += 1
                        continue
                    if completed.returncode != 0:
                        skipped += 1
                        continue
                    lines = [line for line in completed.stdout.splitlines() if "\t" in line]
                    if not lines:
                        skipped += 1
                        continue
                    kind, payload = lines[-1].split("\t", 1)
                    try:
                        if kind == "INT":
                            value, rtype = int(payload), "i64"
                        elif kind == "FLOAT":
                            value, rtype = float(payload), "f64"
                        elif kind == "STR":
                            value, rtype = json.loads(payload), "str"
                        else:
                            skipped += 1
                            continue
                    except (ValueError, json.JSONDecodeError):
                        skipped += 1
                        continue
                    converted_args = []
                    for arg, expected in zip(args, inferred_types):
                        if expected == "f64" and isinstance(arg, int) and not isinstance(arg, bool):
                            converted_args.append(float(arg))
                        else:
                            converted_args.append(arg)
                    records.append({"args": converted_args, "result": value, "result_type": rtype})
                if not records:
                    continue
                if expected_types is None:
                    expected_types = inferred_types
                result_types = {record["result_type"] for record in records}
                if result_types <= {"i64", "f64"} and "f64" in result_types:
                    for record in records:
                        if record["result_type"] == "i64":
                            record["result"] = float(record["result"])
                            record["result_type"] = "f64"
                    result_types = {"f64"}
                if len(result_types) != 1:
                    continue
                if best is None or len(records) > len(best[0]):
                    best = (records, expected_types, result_types.pop(), skipped)
                if len(records) >= 2:
                    break
            if best is None:
                reasons[unit["key"]] = "no scalar results"
                continue
            records, arg_types, return_type, skipped = best
            infos[unit["key"]] = {
                "key": unit["key"],
                "module": unit["module"],
                "func": unit["func"],
                "file": unit["file"],
                "line": unit["line"],
                "params": unit.get("params") or [f"a{i}" for i in range(arity)],
                "arg_types": arg_types,
                "return_type": return_type,
                "records": records,
                "errors": [],
                "skipped": skipped,
                "backend": "awk",
            }
    return infos, reasons


PERL_RECORD_SCRIPT = r"""
use strict;
use warnings;
no strict 'refs';
use JSON::PP;
local $/;
open my $fh, '<', $ARGV[0] or die "cannot read config: $!";
my $config = decode_json(<$fh>);
close $fh;
my $json = JSON::PP->new->canonical;
my %loaded;
my %load_errors;
for my $entry (@{$config->{entries}}) {
    my $path = $entry->{path};
    if (!$loaded{$path}) {
        $loaded{$path} = 1;
        my $ok;
        {
            no warnings 'redefine';
            do $path;
            if ($@) {
                $load_errors{$path} = $@;
            } elsif ($!) {
                $load_errors{$path} = $!;
            }
        }
    }
    if ($load_errors{$path}) {
        print "BLOODREC " . $json->encode({ key => $entry->{key}, error => $load_errors{$path} }) . "\n";
        next;
    }
    my $name = $entry->{name};
    if (!defined &{$name}) {
        print "BLOODREC " . $json->encode({ key => $entry->{key}, error => "function not found" }) . "\n";
        next;
    }
    my ($best_records, $best_errors, $best_skipped, $best_types) = (undef, undef, 0, undef);
    for my $group (@{$entry->{groups}}) {
        my ($records, $errors, $skipped) = ([], [], 0);
        my %seen;
        for my $args (@{$group->{args}}) {
            my $marker = $json->encode($args);
            next if $seen{$marker}++;
            my @results;
            my $ok = eval { @results = &{$name}(@$args); 1 };
            if (!$ok) {
                push @$errors, { args => $args, error => "$@" };
                next;
            }
            if (scalar(@results) != 1 || !defined $results[0]) {
                $skipped++;
                next;
            }
            my $value = $results[0];
            my $encoded;
            eval { $encoded = $json->encode($value); 1 } or do { $skipped++; next; };
            if (!defined $encoded || $encoded eq 'null') { $skipped++; next; }
            push @$records, { args => $args, result => $value };
        }
        if ((scalar(@$records) > 0 || scalar(@$errors) > 0) && (!defined $best_records || scalar(@$records) > scalar(@$best_records))) {
            $best_records = $records;
            $best_errors = $errors;
            $best_skipped = $skipped;
            $best_types = $group->{types};
        }
        last if defined $best_records && scalar(@$best_records) >= 2;
    }
    my $row;
    if (!defined $best_records) {
        $row = { key => $entry->{key}, types => [], records => [], errors => [], skipped => 0 };
    } else {
        $row = { key => $entry->{key}, types => $best_types, records => $best_records, errors => $best_errors, skipped => $best_skipped };
    }
    print "BLOODREC " . $json->encode($row) . "\n";
}
"""


def record_perl_units(project, extra, timeout=60, only=None, samples=True):
    perl = shutil.which("perl")
    if not perl:
        raise SystemExit("perl not found; install Perl 5 to record Perl projects")
    units = discover_perl_units(project)
    if only is not None:
        only_set = {only} if isinstance(only, str) else set(only)
        units = [unit for unit in units if unit["key"] in only_set]
    if not units:
        return {}, {}
    entries = []
    for unit in units:
        extra_cases = extra.get(unit["key"]) or extra.get(unit["func"]) or []
        valid_extra = [case for case in extra_cases if isinstance(case, list) and len(case) == unit["arity"]]
        groups = lua_groups_for_arity(unit["arity"]) if samples else []
        for group in groups:
            group["args"] = valid_extra + group["args"]
        entries.append({
            "key": unit["key"],
            "path": str((project / unit["file"]).resolve()),
            "name": unit["func"],
            "groups": groups,
        })
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "record.pl"
        write_text(script, PERL_RECORD_SCRIPT)
        config_path = Path(tmp) / "config.json"
        write_text(config_path, json.dumps({"entries": entries}))
        try:
            completed = subprocess.run([perl, str(script), str(config_path)], cwd=project, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return {}, {unit["key"]: "Perl recorder timed out" for unit in units}
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip().splitlines()
        reason = "perl recorder failed" + (": " + detail[-1][:160] if detail else "")
        return {}, {unit["key"]: reason for unit in units}
    rows = {}
    for line in completed.stdout.splitlines():
        if line.startswith("BLOODREC "):
            try:
                row = json.loads(line[len("BLOODREC "):])
                if isinstance(row, dict) and isinstance(row.get("key"), str):
                    rows[row["key"]] = row
            except json.JSONDecodeError:
                pass
    reasons, infos = {}, {}
    for unit in units:
        key = unit["key"]
        data = rows.get(key)
        if not data:
            reasons[key] = "no recorder output"
            continue
        if "error" in data:
            reasons[key] = str(data["error"])
            continue
        arity = unit["arity"]
        raw_types = data.get("types")
        if not (isinstance(raw_types, list) and len(raw_types) == arity and all(isinstance(t, str) and generic_type_supported(t) for t in raw_types)):
            raw_types = None
        records, errors = [], []
        skipped = data.get("skipped", 0) if isinstance(data.get("skipped", 0), int) else 0
        for record in data.get("records", []):
            args, result = record.get("args"), record.get("result")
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
            if all(rt in unknown_types or rt == concrete for rt in return_types):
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
            "backend": "perl",
        }
    return infos, reasons


def find_perl_function(project, info):
    source = (project / info["file"]).read_text(errors="replace")
    pattern = re.compile(rf"(?m)^\s*sub\s+{re.escape(info['func'])}\s*\{{")
    match = pattern.search(source)
    if not match:
        raise UnsupportedDraft("Perl function not found")
    brace = source.find("{", match.start())
    depth = 0
    quote = None
    i = brace
    body = ""
    while i < len(source):
        ch = source[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "#":
            newline = source.find("\n", i)
            i = len(source) if newline < 0 else newline
            continue
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                body = source[brace + 1:i]
                break
        i += 1
    if not body:
        raise UnsupportedDraft("unterminated Perl function")
    params_match = re.search(r"my\s*\(\s*([^)]*)\)\s*=\s*@_", body)
    params = []
    if params_match:
        params = [part.strip().lstrip("$") for part in params_match.group(1).split(",") if part.strip()]
    else:
        params = re.findall(r"\bmy\s+\$(\w+)\s*=\s*shift\b", body)
    return params, body


def perl_body_to_js(body, param_map=None):
    param_map = param_map or {}
    body = re.sub(r"(?m)^\s*my\s*\([^)]*\)\s*=\s*@_;?\s*", "", body)
    body = re.sub(r"(?m)^\s*my\s+\$\w+\s*=\s*shift(?:\s*\(?\s*@_?\s*\)?)?\s*;?\s*", "", body)
    lines = []
    for raw in body.splitlines():
        line = raw.strip()
        if not line:
            continue
        if re.match(r"^my\s*\([^)]*\)\s*=\s*@_;?$", line):
            continue
        if re.match(r"^my\s+\$\w+\s*=\s*shift(?:\s*\(?\s*@_?\s*\)?)?\s*;?$", line):
            continue
        if re.match(r"^die\b.*\bunless\s+ref\(\$\w+\)\s+eq\s+['\"](?:ARRAY|HASH)['\"]\s*;?$", line):
            continue
        match = re.match(r"^(?:for|foreach)\s+my\s+\$(\w+)\s*\(\s*@(?:\{|\$)?\{?(\w+)\}?\}?\s*\)\s*\{$", line)
        if match:
            var = param_map.get(match.group(1), match.group(1))
            source = param_map.get(match.group(2), match.group(2))
            lines.append(f"for (const {var} of {source}) {{")
            continue
        line = re.sub(r"\buc\s*\(\s*\$(\w+)\s*\)", r"String($\1).toUpperCase()", line)
        line = re.sub(r"\blc\s*\(\s*\$(\w+)\s*\)", r"String($\1).toLowerCase()", line)
        line = re.sub(r"\blength\s*\(\s*\$(\w+)\s*\)", r"String($\1).length", line)
        line = re.sub(r"\bint\s*\(\s*\$(\w+)\s*\)", r"Math.trunc($\1)", line)
        line = re.sub(r"\bsqrt\s*\(\s*\$(\w+)\s*\)", r"Math.sqrt($\1)", line)
        line = re.sub(r"\babs\s*\(\s*\$(\w+)\s*\)", r"Math.abs($\1)", line)
        line = re.sub(r'\bsprintf\s*\(\s*"%[sd]i?"\s*,\s*(\$?\w+)\s*\)', r"String(\1)", line)
        line = re.sub(r"\bmy\s+\$", "let ", line)
        line = re.sub(r"\$([A-Za-z_]\w*)", lambda m: param_map.get(m.group(1), m.group(1)), line)
        line = re.sub(r"^unless\s*\((.*)\)\s*\{$", r"if (!(\1)) {", line)
        line = re.sub(r"^until\s*\((.*)\)\s*\{$", r"while (!(\1)) {", line)
        line = re.sub(r"\belsif\b", "else if", line)
        if not line.endswith((";", "{", "}")):
            line += ";"
        lines.append(line)
    body = "\n".join(lines)
    return re.sub(r"\}\s*\n\s*(else\b)", r"} \1", body)
