"""Generated module: scan (split from blood_anything.py)."""
import ast
from blood_anything_lib.config import (SKIP_DIRS)
from blood_anything_lib.recorders.bash import (scan_bash_units)
from blood_anything_lib.recorders.c import (scan_c_units, scan_cpp_units)
from blood_anything_lib.recorders.curated import (CURATED_BACKENDS, discover_curated_units)
from blood_anything_lib.recorders.go import (scan_go_units)
from blood_anything_lib.recorders.java import (scan_java_units)
from blood_anything_lib.recorders.js import (scan_js_units)
from blood_anything_lib.recorders.lua import (scan_lua_units)
from blood_anything_lib.recorders.perl_awk import (scan_awk_units, scan_perl_units)
from blood_anything_lib.recorders.ruby import (scan_ruby_units)
from blood_anything_lib.recorders.rust import (scan_rust_units)


def discover_units(project):
    units = []
    for path in sorted(project.rglob("*.py")):
        rel = path.relative_to(project)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        try:
            tree = ast.parse(path.read_bytes())
        except SyntaxError:
            continue
        module = ".".join(rel.with_suffix("").parts)
        if module.endswith(".__init__"):
            module = module[: -len(".__init__")]
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
                units.append({
                    "key": f"{module}:{node.name}",
                    "module": module,
                    "func": node.name,
                    "file": str(rel),
                    "line": node.lineno,
                    "async": isinstance(node, ast.AsyncFunctionDef),
                })
            if isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
                for method in node.body:
                    if not isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) or method.name.startswith("_"):
                        continue
                    decorators = {dec.id for dec in method.decorator_list if isinstance(dec, ast.Name)}
                    kind = "static" if "staticmethod" in decorators else "class" if "classmethod" in decorators else "instance"
                    units.append({
                        "key": f"{module}:{node.name}.{method.name}",
                        "module": module,
                        "func": f"{node.name}.{method.name}",
                        "class": node.name,
                        "method": method.name,
                        "kind": kind,
                        "file": str(rel),
                        "line": method.lineno,
                        "async": isinstance(method, ast.AsyncFunctionDef),
                    })
    return units


def scan_units(project):
    units = []
    for unit in discover_units(project):
        units.append({
            "key": unit["key"], "module": unit["module"], "func": unit["func"],
            "file": unit["file"], "line": unit["line"], "language": "python",
            "async": unit.get("async", False), "kind": unit.get("kind", "module"),
        })
    units.extend(scan_js_units(project))
    units.extend(scan_go_units(project))
    units.extend(scan_c_units(project))
    units.extend(scan_rust_units(project))
    units.extend(scan_ruby_units(project))
    units.extend(scan_cpp_units(project))
    units.extend(scan_java_units(project))
    units.extend(scan_bash_units(project))
    units.extend(scan_lua_units(project))
    units.extend(scan_perl_units(project))
    units.extend(scan_awk_units(project))
    for language in CURATED_BACKENDS:
        for unit in discover_curated_units(project, language):
            units.append({"key": unit["key"], "module": unit["module"], "func": unit["func"], "file": unit["file"], "line": unit["line"], "language": language, "async": False})
    return units
