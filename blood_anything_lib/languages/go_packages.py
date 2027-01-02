"""Generated module: languages.go_packages (split from blood_anything.py)."""
from pathlib import Path
import os
import re
from blood_anything_lib.config import (STATE_DIR, STATE_FILE)
from blood_anything_lib.languages.go_const import (go_const_eval, go_decl_candidates, go_struct_fields)
from blood_anything_lib.languages.go_types import (strip_go_line_comment)
from blood_anything_lib.state import (load_state)


GO_LOOKUP_CACHE = {}


GO_PROJECT_INDEX = {}


def go_module_path(project):
    try:
        text = (project / "go.mod").read_text()
    except OSError:
        return ""
    match = re.search(r"(?m)^\s*module\s+(\S+)", text)
    return match.group(1) if match else ""


def go_file_imports(project, rel_file):
    try:
        text = (project / rel_file).read_text(errors="replace")
    except OSError:
        return {}
    specs = []
    for block in re.finditer(r"(?m)^import\s*\((.*?)^\)", text, re.S):
        for line in block.group(1).splitlines():
            line = strip_go_line_comment(line).strip()
            if line:
                specs.append(line)
    for single in re.finditer(r'(?m)^import\s+((?:[A-Za-z_.]\w*\s+)?"[^"]+")', text):
        specs.append(single.group(1).strip())
    imports = {}
    for spec in specs:
        match = re.match(r'^(?:([A-Za-z_.]\w*)\s+)?"([^"]+)"$', spec)
        if not match:
            continue
        alias, path = match.group(1), match.group(2)
        if alias in ("_", "."):
            continue
        if not alias:
            alias = path.rstrip("/").split("/")[-1]
        imports[alias] = path
    return imports


def go_import_dir(module_path, import_path):
    if module_path and (import_path == module_path or import_path.startswith(module_path + "/")):
        return import_path[len(module_path):].strip("/").replace(".", "/")
    return None


def go_package_names(project, rel_dir, source_cache):
    names = {}
    directory = project / rel_dir if rel_dir else project
    try:
        paths = sorted(directory.glob("*.go"))
    except OSError:
        return names
    for path in paths:
        if path.name.endswith("_test.go"):
            continue
        key = path.as_posix()
        if key in source_cache:
            text = source_cache[key]
        else:
            try:
                text = path.read_text(errors="replace")
            except OSError:
                continue
            source_cache[key] = text
        for match in re.finditer(r"(?m)^\s*func\s+([A-Za-z_]\w*)\s*\(", text):
            names[path.name] = names.get(path.name, {})
            names[path.name][match.group(1)] = match.group(1)
    return names


def go_package_index(project):
    try:
        stamp = os.path.getmtime(project / STATE_DIR / STATE_FILE)
    except OSError:
        stamp = None
    key = (str(project), stamp)
    if key in GO_PROJECT_INDEX:
        return GO_PROJECT_INDEX[key]
    module_path = go_module_path(project)
    source_cache = {}
    functions = {}
    try:
        state_units = load_state(project).get("units", {})
    except BaseException:
        state_units = {}
    file_lines = {}
    package_dirs = set()
    for unit in state_units.values():
        if unit.get("backend") != "go":
            continue
        rel_file = str(unit.get("file", ""))
        rel_dir = Path(rel_file).parent.as_posix()
        if rel_dir == ".":
            rel_dir = ""
        package_dirs.add(rel_dir)
        try:
            lines = file_lines.get(rel_file)
            if lines is None:
                lines = (project / rel_file).read_text(errors="replace").splitlines()
                file_lines[rel_file] = lines
            line = lines[unit["line"] - 1] if 0 < unit["line"] <= len(lines) else ""
        except (OSError, KeyError, TypeError):
            line = ""
        match = re.match(r"\s*func\s+([A-Za-z_]\w*)\s*\(", line)
        if not match:
            continue
        go_name = match.group(1)
        functions.setdefault(rel_dir, {})[go_name] = (unit.get("blood_fn"), unit.get("return_type"))
    constants = {}
    decls_by_dir = {}
    imports_by_dir = {}
    pending = list(package_dirs)
    visited = set()
    while pending:
        rel_dir = pending.pop(0)
        if rel_dir in visited:
            continue
        visited.add(rel_dir)
        directory = project / rel_dir if rel_dir else project
        decls = []
        imports = {}
        dir_struct_fields = {}
        try:
            paths = sorted(directory.glob("*.go"))
        except OSError:
            paths = []
        for path in paths:
            if path.name.endswith("_test.go"):
                continue
            cache_key = path.as_posix()
            text = source_cache.get(cache_key)
            if text is None:
                try:
                    text = path.read_text(errors="replace")
                except OSError:
                    continue
                source_cache[cache_key] = text
            decls.extend(go_decl_candidates(text))
            dir_struct_fields.update(go_struct_fields(text))
            imports.update(go_file_imports(project, path.relative_to(project).as_posix()))
        decls_by_dir[rel_dir] = decls
        imports_by_dir[rel_dir] = imports
        for import_path in imports.values():
            target = go_import_dir(module_path, import_path)
            if target is not None and target not in visited and target not in pending:
                pending.append(target)
        known = {}
        for _pass in range(6):
            changed = False
            for name, expr in decls:
                if name in known:
                    continue
                value = go_const_eval(expr, known, struct_fields=dir_struct_fields)
                if value is not None:
                    known[name] = value
                    changed = True
            if not changed:
                break
        constants[rel_dir] = known
    for _pass in range(4):
        changed = False
        for rel_dir, decls in decls_by_dir.items():
            known = constants[rel_dir]
            env = dict(known)
            for alias, import_path in imports_by_dir.get(rel_dir, {}).items():
                target = go_import_dir(module_path, import_path)
                if target is None:
                    continue
                target_consts = constants.get(target, {})
                for name, value in target_consts.items():
                    if "." not in name:
                        env[f"{alias}.{name}"] = value
            for name, expr in decls:
                if name in known:
                    continue
                value = go_const_eval(expr, env, struct_fields=dir_struct_fields)
                if value is not None:
                    known[name] = value
                    env[name] = value
                    changed = True
        if not changed:
            break
    GO_PROJECT_INDEX[key] = (module_path, functions, constants)
    return GO_PROJECT_INDEX[key]


def go_module_lookups(project, info):
    try:
        stamp = os.path.getmtime(project / STATE_DIR / STATE_FILE)
    except OSError:
        stamp = None
    key = (str(project), info.get("module"), stamp)
    if key in GO_LOOKUP_CACHE:
        return GO_LOOKUP_CACHE[key]
    module_path, package_functions, package_constants = go_package_index(project)
    rel_file = str(info.get("file", ""))
    rel_dir = Path(rel_file).parent.as_posix()
    if rel_dir == ".":
        rel_dir = ""
    functions = dict(package_functions.get(rel_dir, {}))
    constants = dict(package_constants.get(rel_dir, {}))
    for alias, import_path in go_file_imports(project, rel_file).items():
        target_dir = go_import_dir(module_path, import_path)
        if target_dir is None:
            continue
        for go_name, value in package_functions.get(target_dir, {}).items():
            functions[f"{alias}.{go_name}"] = value
        for name, value in package_constants.get(target_dir, {}).items():
            constants[f"{alias}.{name}"] = value
    GO_LOOKUP_CACHE[key] = (functions, constants)
    return functions, constants
