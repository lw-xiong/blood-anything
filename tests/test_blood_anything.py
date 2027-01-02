import argparse
import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import blood_anything as ba


def node_supports_ts():
    node = shutil.which("node")
    if not node:
        return False
    version = subprocess.check_output([node, "--version"], text=True).strip().lstrip("v")
    parts = version.split(".")
    try:
        return (int(parts[0]), int(parts[1])) >= (22, 18)
    except (IndexError, ValueError):
        return False


@unittest.skipUnless(shutil.which("node"), "node not installed")
class JavaScriptTests(unittest.TestCase):
    def test_record_js_units_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.js").write_text("export function add(a, b) {\n  return a + b;\n}\n\nexport function slow(x) {\n  let t = 0;\n  for (let i = 0; i < 20000; i++) t += x;\n  return x * 2;\n}\n")
            infos, reasons = ba.record_js_units(project, {})
            self.assertEqual(set(infos), {"app:add", "app:slow"})
            state = {"mode": "transfuse", "units": {}}
            for key, info in infos.items():
                ba.prepare(project, state, info, info)
            self.assertEqual(ba.run_gate(project, state), 1)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a0: i64, a1: i64) -> i64 {\n    a0 + a1\n}\n\npub fn app_slow(a0: i64) -> i64 {\n    a0 * 2\n}\n")
            self.assertEqual(ba.run_gate(project, state), 0)

    def test_record_js_units_isolates_exiting_module(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "good.js").write_text("export function add(a, b) {\n  return a + b;\n}\n")
            (project / "cli.js").write_text("if (process.argv.length < 4) process.exit(2);\nexport function id(x) {\n  return x;\n}\n")
            infos, reasons = ba.record_js_units(project, {}, 20)
            self.assertEqual(sorted(infos), ["good:add"])
            self.assertIn("recorder exited with code 2", reasons.get("cli:", ""))

    def test_js_draft_skips_reexported_function(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "impl.js").write_text("export function add(a, b) {\n  return a + b;\n}\n")
            (project / "index.js").write_text("export { add } from \"./impl.js\";\n")
            state = ba.new_state("transfuse")
            infos, reasons = ba.record_js_units(project, {})
            self.assertIn("index:add", infos, reasons)
            port = project / "blood/port.blood"
            port.parent.mkdir(parents=True, exist_ok=True)
            port.write_text("namespace blood_port\n")
            for key, info in infos.items():
                unit = {"key": key, "func": info["func"], "module": info.get("module", "app"), "file": info["file"], "line": info["line"]}
                ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["drafted"], ["impl:add"])
            self.assertEqual(payload["skipped"]["index:add"], "JS function not found")

    def test_record_js_units_skips_empty_object_with_scalar_return(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.js").write_text("export function maybe(x) {\n  return x === 1 ? {} : x;\n}\n")
            infos, reasons = ba.record_js_units(project, {})
            self.assertEqual(infos, {})
            self.assertEqual(reasons.get("app:maybe"), "mixed return types")

    def test_js_draft_translates_template_literals(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.js").write_text(
                "export function tag(name, n) {\n  return `hi ${name} x${n + 1}`;\n}\n"
            )
            state = ba.new_state("transfuse")
            infos, _ = ba.record_js_units(project, {})
            port = project / "blood/port.blood"
            port.parent.mkdir(parents=True, exist_ok=True)
            port.write_text("namespace blood_port\n")
            for key, info in infos.items():
                unit = {"key": key, "func": info["func"], "module": info.get("module", "app"), "file": info["file"], "line": info["line"]}
                ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["drafted"], ["app:tag"])
            self.assertEqual(payload["tool_version"], ba.__version__)
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_js_records_and_gates_lists(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.js").write_text(
                "export function doubled(xs) {\n  const out = [];\n  for (const x of xs) {\n    out.push(x * 2);\n  }\n  return out;\n}\n"
            )
            state = ba.new_state("transfuse")
            infos, reasons = ba.record_js_units(project, {})
            self.assertEqual(sorted(infos), ["app:doubled"], reasons)
            self.assertEqual(infos["app:doubled"]["arg_types"], ["list<i64>"])
            self.assertEqual(infos["app:doubled"]["return_type"], "list<i64>")
            port = project / "blood/port.blood"
            port.parent.mkdir(parents=True, exist_ok=True)
            port.write_text("namespace blood_port\n")
            for key, info in infos.items():
                unit = {"key": key, "func": info["func"], "module": info.get("module", "app"), "file": info["file"], "line": info["line"]}
                ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            port.write_text(
                "namespace blood_port\n\n"
                "pub fn app_doubled(a0: Vec<i64>) -> Vec<i64> {\n"
                "    let out = Vec.new<i64>()\n"
                "    for x in a0 {\n"
                "        out.push(x * 2)\n"
                "    }\n"
                "    out\n"
                "}\n"
            )
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_js_draft_translates_array_join(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.ts").write_text(
                "export function joinWords(parts: string[], sep: string): string {\n"
                "  return parts.join(sep);\n"
                "}\n\n"
                "export function joinComma(parts: string[]): string {\n"
                "  return parts.join(\",\");\n"
                "}\n"
            )
            state = ba.new_state("transfuse")
            infos, reasons = ba.record_js_units(project, {})
            self.assertEqual(sorted(infos), ["app:joinComma", "app:joinWords"], reasons)
            port = project / "blood/port.blood"
            port.parent.mkdir(parents=True, exist_ok=True)
            port.write_text("namespace blood_port\n")
            for key, info in infos.items():
                unit = {"key": key, "func": info["func"], "module": info.get("module", "app"), "file": info["file"], "line": info["line"]}
                ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:joinComma", "app:joinWords"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_js_draft_translates_list_builders(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.js").write_text(
                "export function doubled(xs) {\n  const out = [];\n  for (const x of xs) {\n    out.push(x * 2);\n  }\n  return out;\n}\n\n"
                "export function head(xs) {\n  return xs[0] * 10;\n}\n"
            )
            state = ba.new_state("transfuse")
            infos, reasons = ba.record_js_units(project, {})
            self.assertEqual(sorted(infos), ["app:doubled", "app:head"], reasons)
            port = project / "blood/port.blood"
            port.parent.mkdir(parents=True, exist_ok=True)
            port.write_text("namespace blood_port\n")
            for key, info in infos.items():
                unit = {"key": key, "func": info["func"], "module": info.get("module", "app"), "file": info["file"], "line": info["line"]}
                ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:doubled", "app:head"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_js_skips_async_functions_with_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.js").write_text(
                "export async function later(x) {\n  return x;\n}\n\n"
                "export function now(x) {\n  return x + 1;\n}\n"
            )
            infos, reasons = ba.record_js_units(project, {})
            self.assertEqual(sorted(infos), ["app:now"])
            self.assertEqual(reasons, {"app:later": "async functions are not recorded"})

    def test_js_skips_unknown_empty_collection_returns(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.js").write_text(
                "export function nothing() {\n  return [];\n}\n"
                "export function emptyMap() {\n  return {};\n}\n"
                "export function alwaysEmpty(xs) {\n  const out = [];\n  return out;\n}\n"
            )
            infos, reasons = ba.record_js_units(project, {})
            self.assertEqual(infos, {})
            self.assertEqual(reasons["app:nothing"], "unresolved return type")
            self.assertEqual(reasons["app:emptyMap"], "unresolved return type")

    def test_js_records_zero_argument_functions(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.js").write_text("export function answer() {\n  return 42;\n}\n")
            infos, reasons = ba.record_js_units(project, {})
            self.assertIn("app:answer", infos, reasons)
            self.assertEqual(infos["app:answer"]["arg_types"], [])
            self.assertEqual(infos["app:answer"]["return_type"], "i64")
            state = ba.new_state("transfuse")
            port = project / "blood/port.blood"
            port.parent.mkdir(parents=True, exist_ok=True)
            port.write_text("namespace blood_port\n")
            for key, info in infos.items():
                unit = {"key": key, "func": info["func"], "module": info["module"], "file": info["file"], "line": 0}
                ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            port.write_text("namespace blood_port\n\npub fn app_answer() -> i64 {\n    42\n}\n")
            self.assertEqual(ba.run_gate(project, state, held_out=2, seed=1), 0)

    def test_js_draft_translates_case_methods(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.js").write_text(
                "export function shout(text) {\n  return text.toUpperCase();\n}\n"
            )
            state = ba.new_state("transfuse")
            infos, _ = ba.record_js_units(project, {})
            port = project / "blood/port.blood"
            port.parent.mkdir(parents=True, exist_ok=True)
            port.write_text("namespace blood_port\n")
            for key, info in infos.items():
                unit = {"key": key, "func": info["func"], "module": info.get("module", "app"), "file": info["file"], "line": info["line"]}
                ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:shout"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_scan_labels_typescript_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.ts").write_text("export function add(a: number, b: number): number {\n  return a + b;\n}\n")
            (project / "app.js").write_text("export function sub(a, b) {\n  return a - b;\n}\n")
            units = {unit["key"]: unit for unit in ba.scan_js_units(project)}
            self.assertEqual(units["app:add"]["language"], "typescript")
            self.assertEqual(units["app:sub"]["language"], "javascript")

    def test_js_bleed_unit(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.js").write_text("export function add(a, b) {\n  return a + b;\n}\n")
            units = ba.discover_js_units(project)
            self.assertEqual([u["key"] for u in units], ["app:"])
            info, reason = ba.record_one(project, {**units[0], "key": "app:add", "func": "add"}, {})
            self.assertIsNone(reason)
            assert info is not None
            self.assertEqual(info["return_type"], "i64")


class GenericAdapterTests(unittest.TestCase):
    ADAPTER = """#!/usr/bin/env python3
import json
import sys

if sys.argv[1] == "list":
    print(json.dumps({"units": [{"key": "app:sum", "module": "app", "func": "sum", "file": "app.rb", "params": [{"name": "a", "type": "i64"}, {"name": "b", "type": "i64"}], "returns": "i64"}]}))
else:
    for line in sys.stdin:
        req = json.loads(line)
        a, b = req["args"]
        print(json.dumps({"id": req["id"], "ok": True, "value": a + b}))
"""

    def test_record_generic_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            adapter = project / ".blood-anything/adapter"
            adapter.parent.mkdir(parents=True)
            adapter.write_text(self.ADAPTER)
            adapter.chmod(0o755)
            command = ba.adapter_command(project)
            self.assertEqual(command, [str(adapter)])
            infos, reasons = ba.record_generic(project, command, {})
            self.assertEqual(set(infos), {"app:sum"})
            info = infos["app:sum"]
            self.assertEqual(info["return_type"], "i64")
            self.assertEqual(info["cases"] if "cases" in info else len(info["records"]), 24)
            state = {"mode": "transfuse", "units": {}}
            ba.prepare(project, state, info, info)
            self.assertEqual(ba.run_gate(project, state), 1)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_sum(a: i64, b: i64) -> i64 {\n    a + b\n}\n")
            self.assertEqual(ba.run_gate(project, state), 0)

    def test_generic_tuple_arguments_and_returns(self):
        adapter_src = """#!/usr/bin/env python3
import json
import sys

if sys.argv[1] == "list":
    print(json.dumps({"units": [{"key": "app:swap", "module": "app", "func": "swap", "file": "app.rs", "params": [{"name": "pair", "type": "tuple<i64, str>"}], "returns": "tuple<i64, str>"}]}))
else:
    for line in sys.stdin:
        req = json.loads(line)
        print(json.dumps({"id": req["id"], "ok": True, "value": req["args"][0]}))
"""
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            adapter = project / ".blood-anything/adapter"
            adapter.parent.mkdir(parents=True)
            adapter.write_text(adapter_src)
            adapter.chmod(0o755)
            infos, reasons = ba.record_generic(project, ba.adapter_command(project), {"app:swap": [[[5, "x"]], ["bad", 1]]})
            self.assertIn("app:swap", infos, reasons)
            info = infos["app:swap"]
            self.assertEqual(info["return_type"], "tuple<i64, str>")
            self.assertIn({"args": [(0, "")], "result": (0, ""), "result_type": "tuple<i64, str>"}, info["records"])
            self.assertIn({"args": [(5, "x")], "result": (5, "x"), "result_type": "tuple<i64, str>"}, info["records"])
            self.assertFalse(any(record["args"] == ["bad", 1] for record in info["records"]))
            state = {"mode": "transfuse", "units": {}}
            ba.prepare(project, state, info, info)
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\n"
                "pub fn app_swap(pair: (i64, str)) -> (i64, str) {\n"
                "    (pair.0, pair.1.clone())\n"
                "}\n"
            )
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_generic_extra_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            adapter = project / ".blood-anything/adapter"
            adapter.parent.mkdir(parents=True)
            adapter.write_text(self.ADAPTER)
            adapter.chmod(0o755)
            infos, reasons = ba.record_generic(project, ba.adapter_command(project), {"app:sum": [[7, 8]]})
            self.assertIn({"args": [7, 8], "result": 15, "result_type": "i64"}, infos["app:sum"]["records"])


class HelperTests(unittest.TestCase):
    def test_blood_literal_escapes(self):
        self.assertEqual(ba.blood_literal('a"b\n'), '"a\\"b\\n"')
        self.assertEqual(ba.blood_literal("$5 ${x}"), '"$$5 $${x}"')
        self.assertEqual(ba.blood_literal(True), "true")
        self.assertEqual(ba.blood_literal(3), "3")
        self.assertEqual(ba.blood_literal(1.5), "1.5")

    def test_type_name(self):
        self.assertEqual(ba.type_name(True), "bool")
        self.assertEqual(ba.type_name(1), "i64")
        self.assertEqual(ba.type_name(2 ** 63 - 1), "i64")
        self.assertIsNone(ba.type_name(2 ** 63))
        self.assertIsNone(ba.type_name(-(2 ** 63) - 1))
        self.assertEqual(ba.type_name(1.0), "f64")
        self.assertEqual(ba.type_name("x"), "str")
        self.assertEqual(ba.type_name([1, 2]), "list<i64>")
        self.assertEqual(ba.type_name([]), "list<unknown>")
        self.assertIsNone(ba.type_name([1, "x"]))
        self.assertIsNone(ba.type_name(float("inf")))

    def test_discover_units_skips_hidden_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\ndef _priv() -> int:\n    return 1\n")
            (project / ".venv").mkdir()
            (project / ".venv/x.py").write_text("def hidden() -> int:\n    return 1\n")
            units = ba.discover_units(project)
            self.assertEqual([u["key"] for u in units], ["app:add"])

    def test_discover_units_honors_python_source_encoding(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "bom.py").write_bytes(
                b"\xef\xbb\xbfdef add(x):\n    return x + 1\n"
            )
            (project / "latin.py").write_bytes(
                b"# coding: latin-1\ndef caf\xe9():\n    return 1\n"
            )
            (project / "broken.py").write_bytes(b"# coding: does-not-exist\ndef bad(): pass\n")
            units = ba.discover_units(project)
            self.assertEqual([u["key"] for u in units], ["bom:add", "latin:caf\u00e9"])

    def test_find_py_function_preserves_declared_encoding(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_bytes(
                b"# coding: cp1251\ndef label():\n    return '\xcf\xf0\xe8\xe2\xe5\xf2'\n"
            )
            node = ba.find_py_function(project, {"file": "app.py", "func": "label"})
            self.assertEqual(node.body[0].value.value, "\u041f\u0440\u0438\u0432\u0435\u0442")

    def test_find_py_function_accepts_utf8_bom(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_bytes(
                b"\xef\xbb\xbfdef add(x):\n    return x + 1\n"
            )
            node = ba.find_py_function(project, {"file": "app.py", "func": "add"})
            self.assertEqual(node.name, "add")

    def test_draft_unit_preserves_encoded_module_constants(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_bytes(
                b"# coding: cp1251\nGREETING = '\xcf\xf0\xe8\xe2\xe5\xf2'\ndef label() -> str:\n    return GREETING\n"
            )
            unit = ba.discover_units(project)[0]
            recorded, reason = ba.record_unit(project, unit, {})
            self.assertIsNone(reason)
            info = {**unit, **recorded, "blood_fn": "app_label"}
            code, reason = ba.draft_unit(project, info)
            self.assertIsNone(reason)
            self.assertEqual(code, 'pub fn app_label() -> str {\n    "\u041f\u0440\u0438\u0432\u0435\u0442"\n}')

    def test_record_python_units_honors_source_encoding(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "bom.py").write_bytes(
                b"\xef\xbb\xbfdef add(x: int) -> int:\n    return x + 1\n"
            )
            (project / "encoded.py").write_bytes(
                b"# coding: cp1251\ndef label() -> str:\n    return '\xcf\xf0\xe8\xe2\xe5\xf2'\n"
            )
            units = ba.discover_units(project)
            recorded, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(reasons, {})
            self.assertEqual(sorted(recorded), ["bom:add", "encoded:label"])
            self.assertEqual(recorded["encoded:label"]["records"][0]["result"], "\u041f\u0440\u0438\u0432\u0435\u0442")

    def test_record_python_units_skips_hanging_unit(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def quick(x: int) -> int:\n    return x + 1\n\ndef spin(x: int) -> int:\n    while True:\n        x += 1\n"
            )
            units = ba.discover_units(project)
            started = time.monotonic()
            recorded, reasons = ba.record_python_units(project, units, {}, 2)
            self.assertLess(time.monotonic() - started, 20)
            self.assertEqual(sorted(recorded), ["app:quick"])
            self.assertIn("recorder timed out", reasons.get("app:spin", ""))

    def test_record_python_units_kills_child_processes_on_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "import subprocess, time\n\ndef spin() -> int:\n    child = subprocess.Popen(['sleep', '30'])\n    open('child.pid', 'w').write(str(child.pid))\n    time.sleep(30)\n    return 1\n"
            )
            units = ba.discover_units(project)
            recorded, reasons = ba.record_python_units(project, units, {}, 1)
            self.assertEqual(recorded, {})
            self.assertIn("recorder timed out", reasons.get("app:spin", ""))
            pid = int((project / "child.pid").read_text())
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.05)
            self.assertRaises(ProcessLookupError, os.kill, pid, 0)

    def test_record_unit_infers_unannotated_types(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a, b):\n    return a + b\n")
            unit = ba.discover_units(project)[0]
            info, reason = ba.record_unit(project, unit, {})
            self.assertIsNone(reason)
            assert info is not None
            self.assertEqual(info["arg_types"], ["i64", "i64"])
            self.assertEqual(info["return_type"], "i64")

    def test_record_unit_uses_extra_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def double(x: int) -> int:\n    return x * 2\n")
            unit = ba.discover_units(project)[0]
            info, reason = ba.record_unit(project, unit, {"app:double": [[7]]})
            self.assertIsNone(reason)
            assert info is not None
            self.assertIn({"args": [7], "result": 14, "result_type": "i64"}, info["records"])


@unittest.skipUnless(shutil.which("blood") or (Path.home() / ".local/blood/blood").exists(), "blood compiler not installed")
class BloodTests(unittest.TestCase):
    def test_record_alias_runs_transfuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["record", str(project)]), 0)
            self.assertTrue((project / ".blood-anything/state.json").exists())

    def test_bleed_gate_and_transfuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\ndef slow(x: int) -> int:\n    total = 0\n    for _ in range(30000):\n        total += x\n    return x * 3\n")
            (project / "run.py").write_text("import app\nprint(app.slow(2))\n")
            state = {"mode": "bleed", "units": {}}
            unit = ba.profile_hot(project, ["python3", "run.py"])
            self.assertEqual(unit["key"], "app:slow")
            info, reason = ba.record_unit(project, unit, {})
            self.assertIsNone(reason)
            assert info is not None
            ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            self.assertEqual(ba.run_gate(project, state), 1)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_slow(x: i64) -> i64 {\n    x * 3\n}\n")
            self.assertEqual(ba.run_gate(project, state), 0)

            state2 = {"mode": "transfuse", "units": {}}
            for discovered in ba.discover_units(project):
                info, _ = ba.record_unit(project, discovered, {})
                if info:
                    ba.prepare(project, state2, discovered, info)
            self.assertEqual(set(state2["units"]), {"app:add", "app:slow"})
            self.assertIn("app:add", (project / "blood/port_tests.blood").read_text())

    def test_inputs_file_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "cases.json").write_text(json.dumps({"app:add": [[2, 3]]}))
            self.assertEqual(ba.load_extra(project, "cases.json"), {"app:add": [[2, 3]]})


@unittest.skipUnless(shutil.which("blood") or (Path.home() / ".local/blood/blood").exists(), "blood compiler not installed")
class ProvenanceTests(unittest.TestCase):
    def setup_add(self, project, source="def add(a: int, b: int) -> int:\n    return a + b\n"):
        (project / "app.py").write_text(source)
        state = ba.new_state("bleed")
        unit = ba.discover_units(project)[0]
        infos, reasons = ba.record_python_units(project, [unit], {}, 30)
        self.assertIn(unit["key"], infos, reasons)
        ba.prepare(project, state, unit, infos[unit["key"]])
        return state

    def test_stale_recording_fails_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            state = self.setup_add(project)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a: i64, b: i64) -> i64 {\n    a + b\n}\n")
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\n")
            self.assertEqual(ba.run_gate(project, state, held_out=0), 1)
            args = argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=30)
            self.assertEqual(ba.cmd_transfuse(args), 0)
            loaded = ba.load_state(project)
            self.assertEqual(ba.run_gate(project, loaded, held_out=0), 0)
            self.assertEqual(loaded["units"]["app:add"]["blood_fn"], "app_add")
            self.assertIn("pub fn app_add", (project / "blood/port.blood").read_text())

    def test_tampered_tests_are_regenerated(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            state = self.setup_add(project)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a: i64, b: i64) -> i64 {\n    999\n}\n")
            (project / "blood/port_tests.blood").write_text('namespace blood_port\n\ntest "fake" {\n    assert app_add(1, 2) == 999\n}\n')
            self.assertEqual(ba.run_gate(project, state, held_out=0), 1)
            self.assertNotIn("assert app_add(1, 2) == 999", (project / "blood/port_tests.blood").read_text())

    def test_stub_detection_ignores_whitespace(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            state = self.setup_add(project)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a: i64, b: i64) -> i64 {\n  // stub\n  0\n}\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.run_gate(project, state, held_out=0, as_json=True), 1)
            report = json.loads(buf.getvalue())
            self.assertEqual(report["reason"], "unported_units")

    def test_collision_gets_unique_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "a_b.py").write_text("def c(x: int) -> int:\n    return x\n")
            (project / "a.py").write_text("def b_c(x: int) -> int:\n    return x\n")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            state = ba.new_state("transfuse")
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            names = {info["blood_fn"] for info in state["units"].values()}
            self.assertEqual(len(names), 2)

    def test_injected_key_escaped(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            unit = {"key": 'app:bad"key', "module": "app", "func": "bad", "file": "", "line": 1}
            info = {**unit, "params": ["x"], "arg_types": ["i64"], "return_type": "i64", "records": [{"args": [1], "result": 1, "result_type": "i64"}], "errors": [], "skipped": 0, "backend": "python"}
            state = ba.new_state("transfuse")
            ba.prepare(project, state, unit, info)
            fn = state["units"][unit["key"]]["blood_fn"]
            (project / "blood/port.blood").write_text(f"namespace blood_port\n\npub fn {fn}(x: i64) -> i64 {{\n    x\n}}\n")
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_exception_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            source = "def check(x: int) -> int:\n    if x < 0:\n        raise ValueError\n    return x * 2\n"
            (project / "app.py").write_text(source)
            state = ba.new_state("bleed")
            unit = ba.discover_units(project)[0]
            infos, reasons = ba.record_python_units(project, [unit], {}, 30)
            self.assertIn(unit["key"], infos, reasons)
            info = infos[unit["key"]]
            self.assertGreater(len(info["errors"]), 0)
            self.assertEqual({e["error"] for e in info["errors"]}, {"ValueError"})
            ba.prepare(project, state, unit, info)
            port = project / "blood/port.blood"
            text = port.read_text()
            self.assertIn("pub enum PortError", text)
            self.assertIn("fails { PortError }", text)
            fn = state["units"][unit["key"]]["blood_fn"]
            good = f"""namespace blood_port

@derive(Discard)
pub enum PortError {{
    Failed {{ kind: str }}
}}

pub fn {fn}(x: i64) -> i64 fails {{ PortError }} {{
    if x < 0 {{
        fail PortError.Failed {{ kind: "ValueError" }}
    }} else {{
        x * 2
    }}
}}
"""
            port.write_text(good)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)
            port.write_text(good.replace('kind: "ValueError"', 'kind: "TypeError"'))
            self.assertEqual(ba.run_gate(project, state, held_out=0), 1)

    def test_held_out_catches_cheating_port(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def inc(x: int) -> int:\n    return x + 1\n")
            unit = ba.discover_units(project)[0]
            infos, reasons = ba.record_python_units(project, [unit], {"app:inc": [[1]]}, 30, samples=False)
            self.assertIn("app:inc", infos, reasons)
            state = ba.new_state("bleed")
            ba.prepare(project, state, unit, infos["app:inc"])
            fn = state["units"]["app:inc"]["blood_fn"]
            (project / "blood/port.blood").write_text(f"namespace blood_port\n\npub fn {fn}(x: i64) -> i64 {{\n    if x == 1 {{ 2 }} else {{ 3 }}\n}}\n")
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=2), 1)

    def test_adapter_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            with self.assertRaises(SystemExit) as ctx:
                ba.record_generic(project, ["sh", "-c", "sleep 2"], {}, timeout=0.3)
            self.assertIn("timed out", str(ctx.exception))

    def test_worth_it_command_estimates_ceiling(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def add(a: int, b: int) -> int:\n    return a + b\n\n"
                "def slow(x: int) -> int:\n    total = 0\n    for _ in range(300000):\n        total += x\n    return x * 3\n"
            )
            (project / "run.py").write_text("import app\nprint(app.slow(2))\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["worth-it", str(project), "--json", "--", "python3", "run.py"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["tool_version"], ba.__version__)
            self.assertEqual(payload["hot_unit"], "app:slow")
            self.assertEqual(payload["target"], 1.5)
            self.assertTrue(payload["meets_target"])
            self.assertGreaterEqual(payload["ceiling_speedup"], 1.5)
            self.assertGreaterEqual(payload["hot_time_ms"], 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["worth-it", str(project), "--target", "1.0", "--limit", "1", "--", "python3", "run.py"]), 0)
            self.assertIn("hot unit: app:slow", buf.getvalue())

    def test_profile_command_lists_hot_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def add(a: int, b: int) -> int:\n    return a + b\n\n"
                "def slow(x: int) -> int:\n    total = 0\n    for _ in range(30000):\n        total += x\n    return x * 3\n"
            )
            (project / "run.py").write_text("import app\nprint(app.slow(2))\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["profile", str(project), "--json", "--", "python3", "run.py"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["tool_version"], ba.__version__)
            self.assertEqual(payload["units"][0]["key"], "app:slow")
            self.assertGreaterEqual(payload["units"][0]["time_ms"], 0)
            self.assertIn("percent", payload["units"][0])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["profile", str(project), "--limit", "1", "--", "python3", "run.py"]), 0)
            self.assertIn("app:slow", buf.getvalue())

    def test_ci_command_prints_and_writes_workflow(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["ci", str(project)]), 0)
            self.assertIn("blood-anything gate .", buf.getvalue())
            self.assertIn(f"@v{ba.__version__}", buf.getvalue())
            self.assertFalse((project / ".github/workflows/blood-anything.yml").exists())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["ci", str(project), "--write"]), 0)
            target = project / ".github/workflows/blood-anything.yml"
            self.assertTrue(target.exists())
            self.assertIn("blood-anything gate .", target.read_text())
            target.write_text("keep me\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["ci", str(project), "--write"]), 0)
            self.assertEqual(target.read_text(), "keep me\n")
            self.assertIn("kept existing", buf.getvalue())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["ci", str(project), "--write", "--force"]), 0)
            self.assertIn("blood-anything gate .", target.read_text())

    def test_report_no_units_omits_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["report", str(project), "--no-units", "--json"]), 0)
            self.assertNotIn("units", json.loads(buf.getvalue()))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["report", str(project), "--no-units"]), 0)
            self.assertNotIn("app:add", buf.getvalue())

    def test_report_title_overrides_heading(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["report", str(project), "--title", "Migration Report"]), 0)
            self.assertIn("# Migration Report", buf.getvalue())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["report", str(project), "--title", "Migration Report", "--json"]), 0)
            self.assertEqual(json.loads(buf.getvalue())["title"], "Migration Report")

    def test_report_command_markdown_and_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["report", str(project)]), 0)
            markdown = buf.getvalue()
            self.assertIn("# Blood Anything report:", markdown)
            self.assertIn("app:add", markdown)
            self.assertIn("Last gate: not run", markdown)
            self.assertIn("Confidence: unverified", markdown)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["report", str(project), "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["tool_version"], ba.__version__)
            self.assertEqual(payload["summary"]["stubs"], 1)
            self.assertEqual(payload["coverage"]["percent"], 100.0)
            self.assertEqual(payload["gate_history"], [])
            self.assertEqual(payload["confidence"], "unverified")
            self.assertEqual(payload["rules"], [])
            out = project / "REPORT.md"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["report", str(project), "--out", str(out)]), 0)
            self.assertIn("app:add", out.read_text())

    def test_languages_filter(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(ba.main(["languages", "--language", "python", "--json"]), 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual([row["name"] for row in payload["builtin"]], ["python"])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(ba.main(["languages", "--language", "python"]), 0)
        self.assertIn("python", buf.getvalue())
        self.assertNotIn("javascript", buf.getvalue())

    def test_languages_command_lists_backends(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(ba.main(["languages", "--json"]), 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["tool_version"], ba.__version__)
        self.assertEqual([row["name"] for row in payload["builtin"]], ["python", "javascript", "typescript", "go", "c", "rust", "ruby", "cpp", "java", "bash", "lua", "perl", "awk", "php", "csharp", "kotlin", "swift", "powershell"])
        self.assertEqual(payload["adapter"]["draft_languages"], [])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(ba.main(["languages"]), 0)
        self.assertIn("python", buf.getvalue())
        self.assertIn("adapter", buf.getvalue())

    def test_projects_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in ("alpha", "beta"):
                child = folder / name
                child.mkdir()
                (child / "app.py").write_text("def f(x: int) -> int:\n    return x\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["projects", str(folder), "--filter", "beta", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual([row["name"] for row in payload["projects"]], ["beta"])

    def test_projects_sort_by_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            small = folder / "small"
            small.mkdir()
            (small / "app.py").write_text("def f(x: int) -> int:\n    return x\n")
            large = folder / "large"
            large.mkdir()
            (large / "app.py").write_text("def f(x: int) -> int:\n    return x\n\ndef g(x: int) -> int:\n    return x + 1\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["projects", str(folder), "--sort", "units", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual([row["name"] for row in payload["projects"]], ["large", "small"])
            self.assertGreaterEqual(payload["projects"][0]["units"], payload["projects"][1]["units"])

    def test_projects_limit_caps_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in ("alpha", "beta"):
                child = folder / name
                child.mkdir()
                (child / "app.py").write_text("def f(x: int) -> int:\n    return x\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["projects", str(folder), "--limit", "1", "--json"]), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["projects"]), 1)

    def test_projects_command_lists_child_projects(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            one = folder / "alpha"
            two = folder / "beta"
            one.mkdir()
            two.mkdir()
            (one / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            (two / "app.py").write_text("def sub(a: int, b: int) -> int:\n    return a - b\n\ndef mul(a: int, b: int) -> int:\n    return a * b\n")
            (folder / "empty").mkdir()
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["projects", str(folder), "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["tool_version"], ba.__version__)
            self.assertEqual([row["name"] for row in payload["projects"]], ["alpha", "beta"])
            self.assertEqual([row["units"] for row in payload["projects"]], [1, 2])
            self.assertEqual(payload["projects"][0]["languages"], ["python"])
            self.assertIn("last_gate", payload["projects"][0])
            self.assertIsNone(payload["projects"][0]["last_gate"])
            self.assertIsNone(payload["projects"][0]["confidence"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["projects", str(folder)]), 0)
            self.assertIn("alpha", buf.getvalue())
            self.assertIn("beta", buf.getvalue())

    def test_confidence_min_enforces_level(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["confidence", str(project), "--min", "gated", "--json"]), 1)
            payload = json.loads(buf.getvalue())
            self.assertFalse(payload["meets_minimum"])
            self.assertEqual(payload["required_level"], "gated")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["confidence", str(project), "--min", "unverified"]), 0)

    def test_confidence_command_summarizes_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["confidence", str(project), "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["level"], "unverified")
            self.assertEqual(payload["evidence"]["records"], payload["evidence"]["records"])
            self.assertGreater(payload["evidence"]["records"], 0)
            self.assertEqual(payload["evidence"]["passing_gates"], 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["confidence", str(project)]), 0)
            self.assertIn("confidence: unverified", buf.getvalue())

    def test_rules_remove(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["rules", str(project), "--add", "rule one"]), 0)
                self.assertEqual(ba.main(["rules", str(project), "--add", "rule two"]), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["rules", str(project), "--remove", "rule one", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["removed"], "rule one")
            self.assertEqual(payload["rules"], ["rule two"])

    def test_rules_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["rules", str(project), "--add", "rule one"]), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["rules", str(project), "--clear", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["cleared"], 1)
            self.assertEqual(payload["rules"], [])
            self.assertEqual(ba.load_rules(project), [])

    def test_rules_export_writes_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["rules", str(project), "--add", "rule one"]), 0)
            target = project / "rules-export.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["rules", str(project), "--export", str(target)]), 0)
            self.assertEqual(json.loads(target.read_text()), ["rule one"])

    def test_rules_import_merges_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            source = project / "incoming.json"
            source.write_text(json.dumps(["rule one", "rule two"]))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["rules", str(project), "--import", str(source), "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["imported"], 2)
            self.assertEqual(payload["rules"], ["rule one", "rule two"])

    def test_rules_command_add_and_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["rules", str(project), "--add", "clamp returns 0 for empty input", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["added"], "clamp returns 0 for empty input")
            self.assertEqual(payload["rules"], ["clamp returns 0 for empty input"])
            self.assertTrue((project / ".blood-anything/rules.json").exists())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["rules", str(project), "--add", "clamp returns 0 for empty input"]), 0)
            self.assertEqual(len(ba.load_rules(project)), 1)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["rules", str(project)]), 0)
            self.assertIn("clamp returns 0 for empty input", buf.getvalue())

    def test_diff_failures_out_writes_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a0: i64, a1: i64) -> i64 {\n    a0 - a1\n}\n")
            failures = project / "failures.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["diff", str(project), "--failures-out", str(failures), "--json"]), 1)
            payload = json.loads(failures.read_text())
            self.assertTrue(payload["failures"])

    def test_diff_unit_filters_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a0: i64, a1: i64) -> i64 {\n    a0 - a1\n}\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["diff", str(project), "--unit", "app:add", "--json"]), 1)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["failures"])
            self.assertTrue(all("app:add" in str(item) for item in payload["failures"]))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["diff", str(project), "--unit", "app:missing", "--json"]), 0)

    def test_diff_summary_prints_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a0: i64, a1: i64) -> i64 {\n    a0 - a1\n}\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["diff", str(project), "--summary"]), 1)
            self.assertIn("failures", buf.getvalue())
            self.assertIn("diagnostics", buf.getvalue())

    def test_compare_alias_runs_diff(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a0: i64, a1: i64) -> i64 {\n    a0 + a1\n}\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["compare", str(project), "--json"]), 0)
            self.assertTrue(json.loads(buf.getvalue())["passed"])

    def test_diff_command_shows_port_differences(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            port = project / "blood/port.blood"
            port.write_text("namespace blood_port\n\npub fn app_add(a0: i64, a1: i64) -> i64 {\n    a0 - a1\n}\n")
            state_before = (project / ".blood-anything/state.json").read_text()
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["diff", str(project), "--json"]), 1)
            payload = json.loads(buf.getvalue())
            self.assertFalse(payload["passed"])
            self.assertTrue(payload["failures"])
            self.assertEqual((project / ".blood-anything/state.json").read_text(), state_before)
            port.write_text("namespace blood_port\n\npub fn app_add(a0: i64, a1: i64) -> i64 {\n    a0 + a1\n}\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["diff", str(project), "--json"]), 0)
            self.assertTrue(json.loads(buf.getvalue())["passed"])

    def test_map_status_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["map", str(project), "--status", "stub", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(len(payload["units"]), 1)
            self.assertEqual(payload["units"][0]["status"], "stub")

    def test_map_ready_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["map", str(project), "--ready", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(all(row["readiness"] == "ready" for row in payload["units"]))

    def test_map_sort_by_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def safe(x: int) -> int:\n    return x\n\ndef risky(x: int) -> int:\n    if x == 0:\n        raise ValueError('zero')\n    return x\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["map", str(project), "--sort", "errors", "--json"]), 0)
            rows = json.loads(buf.getvalue())["units"]
            self.assertEqual([row["key"] for row in rows][0], "app:risky")
            self.assertGreaterEqual(rows[0]["errors"], rows[1]["errors"])

    def test_map_errors_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def safe(x: int) -> int:\n    return x\n\ndef risky(x: int) -> int:\n    if x == 0:\n        raise ValueError('zero')\n    return x\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["map", str(project), "--errors", "--json"]), 0)
            rows = json.loads(buf.getvalue())["units"]
            self.assertEqual([row["key"] for row in rows], ["app:risky"])

    def test_map_cases_min_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["map", str(project), "--cases-min", "1", "--json"]), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["units"]), 1)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["map", str(project), "--cases-min", "999", "--json"]), 0)
            self.assertEqual(json.loads(buf.getvalue())["units"], [])

    def test_map_command_lists_units_with_blood_fns(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["map", str(project), "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["tool_version"], ba.__version__)
            self.assertEqual(payload["units"][0]["key"], "app:add")
            self.assertEqual(payload["units"][0]["blood_fn"], "app_add")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["map", str(project)]), 0)
            self.assertIn("app:add", buf.getvalue())
            self.assertIn("app_add", buf.getvalue())

    def test_next_all_includes_ranked_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\ndef sub(a: int, b: int) -> int:\n    return a - b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["next", str(project), "--all", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(len(payload["units"]), 2)
            self.assertEqual(payload["top_unit"], payload["units"][0])

    def test_next_limit_caps_ranked_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\ndef sub(a: int, b: int) -> int:\n    return a - b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["next", str(project), "--limit", "1", "--json"]), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["units"]), 1)

    def test_next_command_prints_next_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["next", str(project), "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["tool_version"], ba.__version__)
            self.assertIn("transfuse", payload["next_step"])
            self.assertEqual(payload["top_unit"]["key"], "app:add")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["next", str(project)]), 0)
            self.assertIn("next:", buf.getvalue())

    def test_explain_search_filters_topics(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(ba.main(["explain", "--search", "stale", "--json"]), 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["search"], "stale")
        self.assertIn("stale_recordings", payload["topics"])
        self.assertLess(len(payload["topics"]), len(ba.EXPLAIN_TOPICS))

    def test_explain_command_topics_and_errors(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(ba.main(["explain"]), 0)
        self.assertIn("stale_recordings", buf.getvalue())
        self.assertIn("ownership", buf.getvalue())
        self.assertIn("confidence", buf.getvalue())
        self.assertIn("contract", buf.getvalue())
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(ba.main(["explain", "stale_recordings", "--json"]), 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["tool_version"], ba.__version__)
        self.assertEqual(payload["topic"], "stale_recordings")
        self.assertIn("--refresh", payload["text"])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(ba.main(["explain", "nope"]), 1)
        self.assertIn("unknown topic", buf.getvalue())

    def test_contract_out_writes_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            manifest = project / "manifest.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["contract", str(project), "--out", str(manifest)]), 0)
            written = json.loads(manifest.read_text())
            self.assertEqual(written["digest"], ba.contract_payload(project)["digest"])

    def test_contract_check_detects_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            manifest = project / "manifest.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["contract", str(project), "--out", str(manifest)]), 0)
                self.assertEqual(ba.main(["contract", str(project), "--check", str(manifest)]), 0)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a - b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["contract", str(project), "--check", str(manifest), "--json"]), 1)
            payload = json.loads(buf.getvalue())
            self.assertFalse(payload["check"]["matches"])

    def test_contract_command_prints_digest_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a: i64, b: i64) -> i64 {\n    a + b\n}\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["contract", str(project), "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["tool_version"], ba.__version__)
            self.assertEqual(len(payload["digest"]), 64)
            self.assertIn(".blood-anything/state.json", payload["files"])
            self.assertIn("blood/port.blood", payload["files"])
            self.assertIn("app.py", payload["files"])
            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                self.assertEqual(ba.main(["contract", str(project), "--json"]), 0)
            self.assertEqual(json.loads(buf2.getvalue())["digest"], payload["digest"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["contract", str(project)]), 0)
            self.assertIn(payload["digest"], buf.getvalue())

    def test_cases_errors_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def risky(x: int) -> int:\n    if x == 0:\n        raise ValueError('zero')\n    return x\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["cases", str(project), "--errors", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(sorted(payload["units"]), ["app:risky"])
            self.assertGreater(payload["summary"]["errors"], 0)

    def test_cases_limit_caps_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["cases", str(project), "--limit", "2", "--json"]), 0)
            info = json.loads(buf.getvalue())["units"]["app:add"]
            self.assertEqual(len(info["records"]), 2)
            self.assertEqual(info["counts"]["records"], 24)

    def test_cases_search_filters_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\ndef sub(a: int, b: int) -> int:\n    return a - b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["cases", str(project), "--search", "add", "--json"]), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["units"]), ["app:add"])

    def test_cases_command_lists_records_and_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["cases", str(project), "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["tool_version"], ba.__version__)
            self.assertEqual(payload["summary"]["units"], 1)
            self.assertGreater(payload["summary"]["records"], 0)
            self.assertEqual(payload["units"]["app:add"]["result_types"], ["i64"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["cases", str(project), "--unit", "app:add", "--show"]), 0)
            self.assertIn("app:add", buf.getvalue())
            self.assertIn("->", buf.getvalue())

    def test_drift_detects_behavior_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["drift", str(project), "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertFalse(payload["changed"])
            self.assertEqual(payload["summary"]["units"], 1)
            self.assertGreater(payload["summary"]["checked_cases"], 0)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a - b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["drift", str(project), "--json"]), 1)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["changed"])
            self.assertTrue(payload["units"][0]["changed"])
            self.assertTrue(payload["units"][0]["differences"])

    def test_analyze_include_and_exclude_filters(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\ndef sub(a: int, b: int) -> int:\n    return a - b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["analyze", str(project), "--include", "add", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual([row["key"] for row in payload["units"]], ["app:add"])
            self.assertEqual(payload["filtered"], 1)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["analyze", str(project), "--exclude", "sub", "--json"]), 0)
            self.assertEqual([row["key"] for row in json.loads(buf.getvalue())["units"]], ["app:add"])

    def test_analyze_limit_caps_ranked_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\ndef sub(a: int, b: int) -> int:\n    return a - b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["analyze", str(project), "--limit", "1", "--json"]), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["units"]), 1)

    def test_scan_include_and_exclude_filters(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\ndef sub(a: int, b: int) -> int:\n    return a - b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["scan", str(project), "--include", "add", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual([unit["key"] for unit in payload["units"]], ["app:add"])
            self.assertEqual(payload["summary"]["total"], 1)

    def test_scan_summary_prints_counts_by_language(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["scan", str(project), "--summary"]), 0)
            self.assertIn("python", buf.getvalue())
            self.assertIn("1 static candidates", buf.getvalue())
            self.assertNotIn("app:add", buf.getvalue())

    def test_analyze_ready_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\nasync def later(a: int) -> int:\n    return a\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["analyze", str(project), "--ready", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["units"])
            self.assertTrue(all(row["readiness"] == "ready" for row in payload["units"]))
            self.assertIn("app:later", [row["key"] for row in payload["units"]])

    def test_analyze_status_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["analyze", str(project), "--status", "stub", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["units"])
            self.assertTrue(all(row["status"] == "stub" for row in payload["units"]))

    def test_analyze_blocked_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\nasync def later(a: int) -> int:\n    return a\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["analyze", str(project), "--blocked", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["units"], [])

    def test_plan_alias_runs_analyze(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["plan", str(project), "--json"]), 0)
            self.assertEqual(json.loads(buf.getvalue())["units"][0]["key"], "app:add")

    def test_analyze_ranks_migration_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def add(a: int, b: int) -> int:\n    return a + b\n\n"
                "def sub(a: int, b: int) -> int:\n    return a - b\n"
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["analyze", str(project), "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["tool_version"], ba.__version__)
            self.assertEqual(payload["summary"]["unrecorded"], 2)
            self.assertEqual(payload["summary"]["by_language"], {"python": 2})
            self.assertIn("transfuse", payload["next_step"])
            self.assertEqual([row["key"] for row in payload["units"]], ["app:add", "app:sub"])
            self.assertEqual({row["readiness"] for row in payload["units"]}, {"ready"})
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            state = ba.load_state(project)
            add_stub = state["units"]["app:add"]["stub"]
            sub_stub = state["units"]["app:sub"]["stub"]
            port = project / "blood/port.blood"
            port.write_text("namespace blood_port\n\n" + add_stub + "\n\n" + sub_stub + "\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["analyze", str(project), "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["summary"]["stubs"], 2)
            self.assertIn("draft", payload["next_step"])
            self.assertEqual(payload["units"][0]["status"], "stub")
            port.write_text("namespace blood_port\n\npub fn app_add(a0: i64, a1: i64) -> i64 {\n    a0 + a1\n}\n\n" + sub_stub + "\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["analyze", str(project), "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["summary"]["ported"], 1)
            self.assertEqual(payload["summary"]["stubs"], 1)
            self.assertEqual(payload["units"][0]["status"], "stub")
            self.assertEqual(payload["units"][1]["status"], "ported")

    def test_scan_limit_caps_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\ndef sub(a: int, b: int) -> int:\n    return a - b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["scan", str(project), "--limit", "1", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(len(payload["units"]), 1)
            self.assertEqual(payload["summary"]["total"], 1)

    def test_scan_language_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            (project / "app.js").write_text("export function twice(x) { return x * 2; }\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["scan", str(project), "--language", "javascript", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["units"])
            self.assertTrue(all(unit["language"] == "javascript" for unit in payload["units"]))

    def test_scan_does_not_execute(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "bad.py").write_text("raise RuntimeError('import must not run')\ndef ok(a: int) -> int:\n    return a\n")
            (project / "app.js").write_text("export async function later(x) {\n  return x;\n}\nexport function now(x) {\n  return x;\n}\n")
            units = ba.scan_units(project)
            keys = {u["key"]: u for u in units}
            self.assertIn("bad:ok", keys)
            self.assertIn("app:now", keys)
            self.assertTrue(keys["app:later"]["async"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_scan(argparse.Namespace(project=str(project), adapter=None, json=True)), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["tool_version"], ba.__version__)
            self.assertEqual(len(payload["units"]), len(units))
            self.assertEqual(payload["summary"]["total"], len(units))
            self.assertEqual(sum(payload["summary"]["by_language"].values()), len(units))
            self.assertGreaterEqual(payload["summary"]["async"], 1)

    def test_gate_history_limit_trims_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            state_path = project / ".blood-anything/state.json"
            state = json.loads(state_path.read_text())
            state["gate_history"] = [{"seed": 0, "held_out": 8}, {"seed": 1, "held_out": 8}]
            state_path.write_text(json.dumps(state))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["gate", str(project), "--history", "--limit", "1", "--json"]), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["history"]), 1)

    def test_gate_history_flag_prints_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            state = self.setup_add(project)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a: i64, b: i64) -> i64 {\n    a + b\n}\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.run_gate(project, state, held_out=0), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["gate", str(project), "--history", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(len(payload["history"]), 1)

    def test_log_command_lists_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            state_path = project / ".blood-anything/state.json"
            state = json.loads(state_path.read_text())
            state["gate_history"] = [{"seed": 0, "held_out": 8, "tool_version": "test", "tests": "ok"}]
            state_path.write_text(json.dumps(state))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["log", str(project), "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["entries"][0]["event"], "gate_passed")
            self.assertEqual(len(payload["entries"]), 1)

    def test_history_reverse_orders_oldest_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            state_path = project / ".blood-anything/state.json"
            state = json.loads(state_path.read_text())
            state["gate_history"] = [{"seed": 1}, {"seed": 2}]
            state_path.write_text(json.dumps(state))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["history", str(project), "--reverse", "--json"]), 0)
            self.assertEqual([entry["seed"] for entry in json.loads(buf.getvalue())["history"]], [2, 1])

    def test_history_command_lists_gate_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            state = self.setup_add(project)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a: i64, b: i64) -> i64 {\n    a + b\n}\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.run_gate(project, state, held_out=0), 0)
                self.assertEqual(ba.run_gate(project, ba.load_state(project), held_out=0), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["history", str(project), "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(len(payload["history"]), 2)
            self.assertIn("tool_version", payload["history"][0])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["history", str(project), "--limit", "1"]), 0)
            self.assertEqual(len(buf.getvalue().strip().splitlines()), 1)
            self.assertIn("seed=0", buf.getvalue())

    def test_gate_records_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            state = self.setup_add(project)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a: i64, b: i64) -> i64 {\n    a + b\n}\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.run_gate(project, state, held_out=0), 0)
                self.assertEqual(ba.run_gate(project, ba.load_state(project), held_out=0), 0)
            saved = ba.load_state(project)
            self.assertEqual(len(saved["gate_history"]), 2)
            self.assertEqual(saved["gate_history"][-1]["tests"], saved["last_gate"]["tests"])

    def test_verify_alias_runs_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a0: i64, a1: i64) -> i64 {\n    a0 + a1\n}\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["verify", str(project), "--held-out", "0"]), 0)

    def test_gate_json_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            state = self.setup_add(project)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a: i64, b: i64) -> i64 {\n    a + b\n}\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.run_gate(project, state, held_out=0, as_json=True)
            report = json.loads(buf.getvalue())
            self.assertEqual(code, 0)
            self.assertTrue(report["passed"])
            self.assertEqual(report["tool_version"], ba.__version__)
            self.assertEqual(report["units"], 1)

    def test_cli_accepts_unit_after_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.main(["bleed", str(project), "--unit", "app:add"])
            self.assertEqual(code, 0)
            self.assertIn("pub fn app_add", (project / "blood/port.blood").read_text())

    def test_legacy_schema_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            state = {"mode": "bleed", "units": {}}
            (project / "blood").mkdir()
            (project / "blood/port.blood").write_text("namespace blood_port\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.run_gate(project, state, held_out=0, as_json=True)
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(buf.getvalue())["reason"], "legacy_state")


@unittest.skipUnless(shutil.which("blood") or (Path.home() / ".local/blood/blood").exists(), "blood compiler not installed")
class FeatureTests(unittest.TestCase):
    def test_translate_alias_runs_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
                self.assertEqual(ba.main(["translate", str(project), "--dry-run", "--json"]), 0)

    def test_draft_translates_simple_python_and_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def add(a: int, b: int) -> int:\n    return a + b\n\n"
                "def clamp(value: int, low: int, high: int) -> int:\n    if value < low:\n        return low\n    elif value > high:\n        return high\n    else:\n        return value\n\n"
                "def is_pos(x: int) -> bool:\n    return x > 0\n\n"
                "def looped(x: int) -> int:\n    total = 0\n    for i in range(x):\n        total += i\n    return total\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertIn("app:add", report["drafted"])
            self.assertIn("app:clamp", report["drafted"])
            self.assertIn("app:is_pos", report["drafted"])
            self.assertIn("app:looped", report["drafted"])
            self.assertEqual(report["skipped"], {})
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_draft_translates_simple_js_and_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.js").write_text(
                "export function sum(a, b) {\n  return a + b;\n}\n\n"
                "export function clamp(value, low, high) {\n  if (value < low) return low;\n  if (value > high) return high;\n  return value;\n}\n\n"
                "export const pick = (a, b) => a > b ? a : b;\n"
            )
            state = ba.new_state("transfuse")
            infos, _ = ba.record_js_units(project, {})
            port = project / "blood/port.blood"
            port.parent.mkdir(parents=True, exist_ok=True)
            port.write_text("namespace blood_port\n")
            for key, info in infos.items():
                unit = {"key": key, "func": info["func"], "module": info.get("module", "app"), "file": info["file"], "line": info["line"]}
                ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:clamp", "app:pick", "app:sum"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_setup_agent_alias(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["setup-agent", str(project)]), 0)
            self.assertIn("wrote", buf.getvalue())

    @unittest.skipUnless(node_supports_ts(), "node with native TypeScript support not installed")
    def test_typescript_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.ts").write_text(
                "export function sum(a: number, b: number): number {\n  return a + b;\n}\n\n"
                "export function clamp(value: number, low: number, high: number): number {\n  if (value < low) return low;\n  if (value > high) return high;\n  return value;\n}\n\n"
                "export const pick = (a: number, b: number): number => a > b ? a : b;\n"
            )
            state = ba.new_state("transfuse")
            infos, _ = ba.record_js_units(project, {})
            port = project / "blood/port.blood"
            port.parent.mkdir(parents=True, exist_ok=True)
            port.write_text("namespace blood_port\n")
            for key, info in infos.items():
                unit = {"key": key, "func": info["func"], "module": info.get("module", "app"), "file": info["file"], "line": info["line"]}
                ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:clamp", "app:pick", "app:sum"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_bridge_builds_and_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def add(a: int, b: int) -> int:\n    return a + b\n\n"
                "def greet(x: str) -> str:\n    return x\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a0: i64, a1: i64) -> i64 {\n    a0 + a1\n}\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_bridge(argparse.Namespace(project=str(project), json=True, timeout=120)), 0)
            report = json.loads(buf.getvalue())
            self.assertTrue(report["built"])
            self.assertEqual(report["exported"], ["app_add"])
            self.assertEqual(report["tool_version"], ba.__version__)
            spec = importlib.util.spec_from_file_location("bridge_probe", report["module"])
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.assertEqual(module.app_add(19, 23), 42)
            self.assertEqual(module.app_add(-5, 2), -3)

    def test_go_draft_translates_simple_adapter_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\n"
                "func Sum(a, b int64) int64 {\n\treturn a + b\n}\n\n"
                "func Clamp(value, low, high int64) int64 {\n\tif value < low {\n\t\treturn low\n\t}\n\tif value > high {\n\t\treturn high\n\t}\n\treturn value\n}\n"
            )
            state = ba.new_state("transfuse")
            units = [
                {"key": "app:sum", "module": "app", "func": "sum", "file": "app.go", "line": 0},
                {"key": "app:clamp", "module": "app", "func": "clamp", "file": "app.go", "line": 0},
            ]
            infos = {
                "app:sum": {"params": ["a0", "a1"], "arg_types": ["i64", "i64"], "return_type": "i64", "records": [{"args": [1, 2], "result": 3, "result_type": "i64"}, {"args": [-1, 1], "result": 0, "result_type": "i64"}], "errors": [], "backend": "adapter"},
                "app:clamp": {"params": ["a0", "a1", "a2"], "arg_types": ["i64", "i64", "i64"], "return_type": "i64", "records": [{"args": [5, 0, 3], "result": 3, "result_type": "i64"}, {"args": [-1, 0, 3], "result": 0, "result_type": "i64"}, {"args": [2, 0, 3], "result": 2, "result_type": "i64"}], "errors": [], "backend": "adapter"},
            }
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:clamp", "app:sum"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(node_supports_ts(), "node with native TypeScript support not installed")
    def test_ts_type_hints_record_mixed_args_and_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.ts").write_text(
                "export function choose(flag: boolean, a: number, b: number): number {\n  if (flag) return a;\n  return b;\n}\n\n"
                "export function repeat(text: string, times: number): string {\n  return text.repeat(times);\n}\n"
            )
            infos, _ = ba.record_js_units(project, {})
            self.assertEqual(infos["app:choose"]["arg_types"], ["bool", "i64", "i64"])
            self.assertEqual(infos["app:repeat"]["arg_types"], ["str", "i64"])
            state = ba.new_state("transfuse")
            for key, info in infos.items():
                unit = {"key": key, "func": info["func"], "module": info["module"], "file": info["file"], "line": 0}
                ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertIn("app:choose", report["drafted"])
            self.assertIn("app:repeat", report["skipped"])
            del state["units"]["app:repeat"]
            ba.save_state(project, state)
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_ts_draft_translates_math_floor_and_sqrt(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.ts").write_text(
                "export function floorDiv(a: number, b: number): number {\n"
                "  return Math.floor(a / b);\n"
                "}\n\n"
                "export function root(x: number): number {\n"
                "  return Math.sqrt(x);\n"
                "}\n"
            )
            infos, reasons = ba.record_js_units(project, {})
            self.assertEqual(sorted(infos), ["app:floorDiv", "app:root"], reasons)
            self.assertEqual(infos["app:floorDiv"]["return_type"], "i64")
            self.assertEqual(infos["app:root"]["return_type"], "f64")
            state = ba.new_state("transfuse")
            port = project / "blood/port.blood"
            port.parent.mkdir(parents=True, exist_ok=True)
            port.write_text("namespace blood_port\n")
            for key, info in infos.items():
                unit = {"key": key, "func": info["func"], "module": info["module"], "file": info["file"], "line": 0}
                ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:floorDiv", "app:root"])
            port_text = port.read_text()
            self.assertIn(".floor()", port_text)
            self.assertIn(".sqrt()", port_text)
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_ts_draft_translates_string_and_number_casts(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.ts").write_text(
                "export function tag(n: number): string {\n"
                "  return \"n\" + String(n);\n"
                "}\n\n"
                "export function id(x: number): number {\n"
                "  return Number(x);\n"
                "}\n"
            )
            infos, reasons = ba.record_js_units(project, {})
            self.assertEqual(sorted(infos), ["app:id", "app:tag"], reasons)
            state = ba.new_state("transfuse")
            port = project / "blood/port.blood"
            port.parent.mkdir(parents=True, exist_ok=True)
            port.write_text("namespace blood_port\n")
            for key, info in infos.items():
                ba.prepare(project, state, {"key": key, "func": info["func"], "module": info["module"], "file": info["file"], "line": 0}, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:id", "app:tag"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_ts_draft_translates_math_trunc(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.ts").write_text(
                "export function cut(x: number): number {\n  return Math.trunc(x);\n}\n"
            )
            infos, reasons = ba.record_js_units(project, {})
            self.assertEqual(sorted(infos), ["app:cut"], reasons)
            state = ba.new_state("transfuse")
            port = project / "blood/port.blood"
            port.parent.mkdir(parents=True, exist_ok=True)
            port.write_text("namespace blood_port\n")
            for key, info in infos.items():
                ba.prepare(project, state, {"key": key, "func": info["func"], "module": info["module"], "file": info["file"], "line": 0}, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:cut"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)
            import ast
            tree = ast.parse("def f(x):\n    return trunc(x)\n")
            translator = ba.PyTranslator({"x": "f64", "__fn_name__": "f"}, "i64")
            self.assertIn("(x.to_i64())", translator.translate(tree.body[0]))

    def test_ts_draft_translates_else_if_chains(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.ts").write_text(
                "export function grade(n: number): string {\n"
                "  if (n >= 90) return \"A\";\n"
                "  else if (n >= 80) return \"B\";\n"
                "  else if (n >= 70) return \"C\";\n"
                "  else return \"F\";\n"
                "}\n"
            )
            infos, reasons = ba.record_js_units(project, {})
            self.assertEqual(sorted(infos), ["app:grade"], reasons)
            state = ba.new_state("transfuse")
            port = project / "blood/port.blood"
            port.parent.mkdir(parents=True, exist_ok=True)
            port.write_text("namespace blood_port\n")
            for key, info in infos.items():
                ba.prepare(project, state, {"key": key, "func": info["func"], "module": info["module"], "file": info["file"], "line": 0}, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:grade"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_ts_draft_translates_increment_statements(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.ts").write_text(
                "export function countWhile(n: number): number {\n"
                "  let i = 0;\n"
                "  let total = 0;\n"
                "  while (i < n) {\n"
                "    total += i;\n"
                "    i++;\n"
                "  }\n"
                "  return total;\n"
                "}\n\n"
                "export function countDown(n: number): number {\n"
                "  let total = 0;\n"
                "  while (n > 0) {\n"
                "    total += n;\n"
                "    n--;\n"
                "  }\n"
                "  return total;\n"
                "}\n"
            )
            infos, reasons = ba.record_js_units(project, {})
            self.assertEqual(sorted(infos), ["app:countDown", "app:countWhile"], reasons)
            state = ba.new_state("transfuse")
            port = project / "blood/port.blood"
            port.parent.mkdir(parents=True, exist_ok=True)
            port.write_text("namespace blood_port\n")
            for key, info in infos.items():
                ba.prepare(project, state, {"key": key, "func": info["func"], "module": info["module"], "file": info["file"], "line": 0}, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:countDown", "app:countWhile"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_ts_draft_translates_inclusive_for_loop(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.ts").write_text(
                "export function sumTo(n: number): number {\n"
                "  let total = 0;\n"
                "  for (let i = 1; i <= n; i++) {\n"
                "    total += i;\n"
                "  }\n"
                "  return total;\n"
                "}\n"
            )
            infos, reasons = ba.record_js_units(project, {})
            self.assertEqual(sorted(infos), ["app:sumTo"], reasons)
            state = ba.new_state("transfuse")
            port = project / "blood/port.blood"
            port.parent.mkdir(parents=True, exist_ok=True)
            port.write_text("namespace blood_port\n")
            for key, info in infos.items():
                ba.prepare(project, state, {"key": key, "func": info["func"], "module": info["module"], "file": info["file"], "line": 0}, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:sumTo"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_ts_draft_translates_object_literals(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.ts").write_text(
                "export function wrap(n: number): Record<string, number> {\n"
                "  return { value: n };\n"
                "}\n"
            )
            infos, reasons = ba.record_js_units(project, {})
            self.assertEqual(sorted(infos), ["app:wrap"], reasons)
            self.assertEqual(infos["app:wrap"]["return_type"], "map<str, i64>")
            state = ba.new_state("transfuse")
            port = project / "blood/port.blood"
            port.parent.mkdir(parents=True, exist_ok=True)
            port.write_text("namespace blood_port\n")
            for key, info in infos.items():
                unit = {"key": key, "func": info["func"], "module": info["module"], "file": info["file"], "line": 0}
                ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:wrap"])
            self.assertIn('out.insert("value", a0)', (project / "blood/port.blood").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_ts_records_and_gates_maps(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.ts").write_text(
                "export function lookup(scores: Record<string, number>, key: string): number {\n"
                "  if (!(key in scores)) return -1;\n"
                "  return scores[key];\n"
                "}\n\n"
                "export function wrap(n: number): Record<string, number> {\n"
                "  return { value: n };\n"
                "}\n"
            )
            infos, reasons = ba.record_js_units(project, {})
            self.assertEqual(sorted(infos), ["app:lookup", "app:wrap"], reasons)
            self.assertEqual(infos["app:lookup"]["arg_types"], ["map<str, i64>", "str"])
            self.assertEqual(infos["app:wrap"]["return_type"], "map<str, i64>")
            state = ba.new_state("transfuse")
            port = project / "blood/port.blood"
            port.parent.mkdir(parents=True, exist_ok=True)
            port.write_text("namespace blood_port\n")
            for key, info in infos.items():
                unit = {"key": key, "func": info["func"], "module": info["module"], "file": info["file"], "line": 0}
                ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            port.write_text(
                "namespace blood_port\n\n"
                "pub fn app_lookup(scores: Map<str, i64>, key: str) -> i64 {\n"
                "    scores.get(key) ?? -1\n"
                "}\n\n"
                "pub fn app_wrap(n: i64) -> Map<str, i64> {\n"
                "    let out = Map.new<str, i64>()\n"
                "    out.insert(\"value\", n)\n"
                "    out\n"
                "}\n"
            )
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_ts_draft_translates_list_includes(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.ts").write_text(
                "export function has(xs: number[], n: number): boolean {\n"
                "  return xs.includes(n);\n"
                "}\n\n"
                "export function missing(xs: Array<string>, s: string): boolean {\n"
                "  return !xs.includes(s);\n"
                "}\n"
            )
            infos, reasons = ba.record_js_units(project, {})
            self.assertEqual(sorted(infos), ["app:has", "app:missing"], reasons)
            state = ba.new_state("transfuse")
            for key, info in infos.items():
                unit = {"key": key, "func": info["func"], "module": info["module"], "file": info["file"], "line": 0}
                ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:has", "app:missing"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_ts_list_annotations_hint_recording_and_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.ts").write_text(
                "export function scale(xs: number[], factor: number): number[] {\n"
                "  const out = [];\n"
                "  for (const x of xs) {\n"
                "    out.push(x * factor);\n"
                "  }\n"
                "  return out;\n"
                "}\n\n"
                "export function shoutAll(xs: Array<string>): string[] {\n"
                "  const out = [];\n"
                "  for (const x of xs) {\n"
                "    out.push(x.toUpperCase());\n"
                "  }\n"
                "  return out;\n"
                "}\n"
            )
            infos, reasons = ba.record_js_units(project, {})
            self.assertEqual(sorted(infos), ["app:scale", "app:shoutAll"], reasons)
            self.assertEqual(infos["app:scale"]["arg_types"], ["list<i64>", "i64"])
            self.assertEqual(infos["app:shoutAll"]["arg_types"], ["list<str>"])
            state = ba.new_state("transfuse")
            for key, info in infos.items():
                unit = {"key": key, "func": info["func"], "module": info["module"], "file": info["file"], "line": 0}
                ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:scale", "app:shoutAll"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_c_and_rust_drafts_translate_adapter_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.c").write_text(
                "long add_c(long a, long b) {\n    return a + b;\n}\n\n"
                "long clamp_c(long value, long low, long high) {\n    if (value < low) {\n        return low;\n    } else if (value > high) {\n        return high;\n    } else {\n        return value;\n    }\n}\n"
            )
            (project / "app.rs").write_text(
                "pub fn add_rs(a: i64, b: i64) -> i64 {\n    a + b\n}\n\n"
                "pub fn clamp_rs(x: i64, lo: i64, hi: i64) -> i64 {\n    if x < lo {\n        lo\n    } else if x > hi {\n        hi\n    } else {\n        x\n    }\n}\n"
            )
            state = ba.new_state("transfuse")
            records_sum = [{"args": [1, 2], "result": 3, "result_type": "i64"}, {"args": [-1, 1], "result": 0, "result_type": "i64"}]
            records_clamp = [{"args": [5, 0, 3], "result": 3, "result_type": "i64"}, {"args": [-1, 0, 3], "result": 0, "result_type": "i64"}, {"args": [2, 0, 3], "result": 2, "result_type": "i64"}]
            specs = [
                ({"key": "app:add_c", "module": "app", "func": "add_c", "file": "app.c", "line": 0}, ["a0", "a1"], records_sum),
                ({"key": "app:clamp_c", "module": "app", "func": "clamp_c", "file": "app.c", "line": 0}, ["a0", "a1", "a2"], records_clamp),
                ({"key": "app:add_rs", "module": "app", "func": "add_rs", "file": "app.rs", "line": 0}, ["a0", "a1"], records_sum),
                ({"key": "app:clamp_rs", "module": "app", "func": "clamp_rs", "file": "app.rs", "line": 0}, ["a0", "a1", "a2"], records_clamp),
            ]
            for unit, params, records in specs:
                info = {"params": params, "arg_types": ["i64"] * len(params), "return_type": "i64", "records": records, "errors": [], "backend": "adapter"}
                ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:add_c", "app:add_rs", "app:clamp_c", "app:clamp_rs"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_draft_dry_run_does_not_modify_port(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            state = ba.new_state("transfuse")
            unit = ba.discover_units(project)[0]
            infos, _ = ba.record_python_units(project, [unit], {}, 30)
            ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            before = (project / "blood/port.blood").read_text()
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True, dry_run=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(report["drafted"], ["app:add"])
            self.assertTrue(report["dry_run"])
            self.assertEqual((project / "blood/port.blood").read_text(), before)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_js_draft_translates_loops(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.js").write_text(
                "export function sumTo(n) {\n  let total = 0;\n  for (let i = 0; i < n; i++) {\n    total += i;\n  }\n  return total;\n}\n"
            )
            state = ba.new_state("transfuse")
            infos, _ = ba.record_js_units(project, {})
            self.assertEqual(sorted(infos), ["app:sumTo"])
            for key, info in infos.items():
                unit = {"key": key, "func": info["func"], "module": info["module"], "file": info["file"], "line": 0}
                ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(report["drafted"], ["app:sumTo"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_js_draft_translates_while_and_break(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.js").write_text(
                "export function sumDown(n) {\n"
                "  let total = 0;\n"
                "  let i = n;\n"
                "  while (i > 0) {\n"
                "    total += i;\n"
                "    i -= 1;\n"
                "    if (i === 2) {\n"
                "      break;\n"
                "    }\n"
                "  }\n"
                "  return total;\n"
                "}\n"
            )
            state = ba.new_state("transfuse")
            infos, _ = ba.record_js_units(project, {})
            self.assertEqual(sorted(infos), ["app:sumDown"])
            for key, info in infos.items():
                unit = {"key": key, "func": info["func"], "module": info["module"], "file": info["file"], "line": 0}
                ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:sumDown"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_draft_translates_python_loops_and_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def sum_to(n: int) -> int:\n    total = 0\n    for i in range(n):\n        total += i\n    return total\n\n"
                "def sum_range(a: int, b: int) -> int:\n    total = 0\n    for i in range(a, b):\n        total = total + i\n    return total\n\n"
                "def count_pos(xs: list[int]) -> int:\n    total = 0\n    for x in xs:\n        if x > 0:\n            total += 1\n    return total\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:count_pos", "app:sum_range", "app:sum_to"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=3), 0)

    def test_go_draft_translates_loops(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\n"
                "func SumTo(n int64) int64 {\n\ttotal := 0\n\tfor i := 0; i < n; i++ {\n\t\ttotal = total + i\n\t}\n\treturn total\n}\n\n"
                "func CountPos(xs []int64) int64 {\n\ttotal := 0\n\tfor _, x := range xs {\n\t\tif x > 0 {\n\t\t\ttotal = total + 1\n\t\t}\n\t}\n\treturn total\n}\n"
            )
            state = ba.new_state("transfuse")
            units = [
                {"key": "app:sum_to", "module": "app", "func": "sum_to", "file": "app.go", "line": 0},
                {"key": "app:count_pos", "module": "app", "func": "count_pos", "file": "app.go", "line": 0},
            ]
            infos = {
                "app:sum_to": {"params": ["n"], "arg_types": ["i64"], "return_type": "i64", "records": [{"args": [0], "result": 0, "result_type": "i64"}, {"args": [4], "result": 6, "result_type": "i64"}], "errors": [], "backend": "adapter"},
                "app:count_pos": {"params": ["xs"], "arg_types": ["list<i64>"], "return_type": "i64", "records": [{"args": [[]], "result": 0, "result_type": "i64"}, {"args": [[-1, 2, 0, 5]], "result": 2, "result_type": "i64"}], "errors": [], "backend": "adapter"},
            }
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:count_pos", "app:sum_to"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_translates_indexed_range_loops(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\n"
                "func IndexSum(xs []int64) int64 {\n"
                "\ttotal := 0\n"
                "\tfor i, x := range xs {\n"
                "\t\ttotal += i + x\n"
                "\t}\n"
                "\treturn total\n"
                "}\n\n"
                "func IndexOnly(xs []int64) int64 {\n"
                "\ttotal := 0\n"
                "\tfor i := range xs {\n"
                "\t\ttotal += i\n"
                "\t}\n"
                "\treturn total\n"
                "}\n"
            )
            state = ba.new_state("transfuse")
            units = [
                {"key": "app:index_sum", "module": "app", "func": "index_sum", "file": "app.go", "line": 0},
                {"key": "app:index_only", "module": "app", "func": "index_only", "file": "app.go", "line": 0},
            ]
            infos = {
                "app:index_sum": {"params": ["xs"], "arg_types": ["list<i64>"], "return_type": "i64", "records": [
                    {"args": [[]], "result": 0, "result_type": "i64"},
                    {"args": [[10, 20]], "result": 31, "result_type": "i64"},
                ], "errors": [], "backend": "adapter"},
                "app:index_only": {"params": ["xs"], "arg_types": ["list<i64>"], "return_type": "i64", "records": [
                    {"args": [[]], "result": 0, "result_type": "i64"},
                    {"args": [[10, 20, 30]], "result": 3, "result_type": "i64"},
                ], "errors": [], "backend": "adapter"},
            }
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:index_only", "app:index_sum"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_translates_break_and_continue(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\n"
                "func FirstPos(xs []int64) int64 {\n"
                "\ttotal := 0\n"
                "\tfor _, x := range xs {\n"
                "\t\tif x < 0 {\n"
                "\t\t\tcontinue\n"
                "\t\t}\n"
                "\t\tif x > 100 {\n"
                "\t\t\tbreak\n"
                "\t\t}\n"
                "\t\ttotal += x\n"
                "\t}\n"
                "\treturn total\n"
                "}\n"
            )
            state = ba.new_state("transfuse")
            unit = {"key": "app:first_pos", "module": "app", "func": "first_pos", "file": "app.go", "line": 0}
            info = {"params": ["xs"], "arg_types": ["list<i64>"], "return_type": "i64", "records": [
                {"args": [[]], "result": 0, "result_type": "i64"},
                {"args": [[-5, 3, 9]], "result": 12, "result_type": "i64"},
                {"args": [[1, 200, 4]], "result": 1, "result_type": "i64"},
            ], "errors": [], "backend": "adapter"}
            ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:first_pos"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_translates_while_style_for_loops(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\n"
                "func SumTo(n int64) int64 {\n"
                "\ttotal := 0\n"
                "\ti := 1\n"
                "\tfor i <= n {\n"
                "\t\ttotal += i\n"
                "\t\ti += 1\n"
                "\t}\n"
                "\treturn total\n"
                "}\n"
            )
            state = ba.new_state("transfuse")
            unit = {"key": "app:sum_to", "module": "app", "func": "sum_to", "file": "app.go", "line": 0}
            info = {"params": ["n"], "arg_types": ["i64"], "return_type": "i64", "records": [{"args": [0], "result": 0, "result_type": "i64"}, {"args": [4], "result": 10, "result_type": "i64"}], "errors": [], "backend": "adapter"}
            ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:sum_to"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_translates_compound_assignments(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\n"
                "func SumTo(n int64) int64 {\n\ttotal := 0\n\tfor i := 1; i <= n; i++ {\n\t\ttotal += i\n\t}\n\treturn total\n}\n"
            )
            state = ba.new_state("transfuse")
            unit = {"key": "app:sum_to", "module": "app", "func": "sum_to", "file": "app.go", "line": 0}
            info = {"params": ["n"], "arg_types": ["i64"], "return_type": "i64", "records": [{"args": [0], "result": 0, "result_type": "i64"}, {"args": [4], "result": 10, "result_type": "i64"}], "errors": [], "backend": "adapter"}
            ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:sum_to"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_translates_inclusive_for_loop(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\n"
                "func SumTo(n int64) int64 {\n\ttotal := 0\n\tfor i := 1; i <= n; i++ {\n\t\ttotal = total + i\n\t}\n\treturn total\n}\n"
            )
            state = ba.new_state("transfuse")
            unit = {"key": "app:sum_to", "module": "app", "func": "sum_to", "file": "app.go", "line": 0}
            info = {"params": ["n"], "arg_types": ["i64"], "return_type": "i64", "records": [{"args": [0], "result": 0, "result_type": "i64"}, {"args": [4], "result": 10, "result_type": "i64"}], "errors": [], "backend": "adapter"}
            ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:sum_to"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_rust_draft_translates_break_and_continue(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rs").write_text(
                "pub fn first_pos(xs: Vec<i64>) -> i64 {\n"
                "    let mut total = 0;\n"
                "    for x in xs {\n"
                "        if x < 0 {\n"
                "            continue;\n"
                "        }\n"
                "        if x > 100 {\n"
                "            break;\n"
                "        }\n"
                "        total += x;\n"
                "    }\n"
                "    total\n"
                "}\n"
            )
            state = ba.new_state("transfuse")
            unit = {"key": "app:first_pos", "module": "app", "func": "first_pos", "file": "app.rs", "line": 0}
            info = {"params": ["xs"], "arg_types": ["list<i64>"], "return_type": "i64", "records": [
                {"args": [[]], "result": 0, "result_type": "i64"},
                {"args": [[-5, 3, 9]], "result": 12, "result_type": "i64"},
                {"args": [[1, 200, 4]], "result": 1, "result_type": "i64"},
            ], "errors": [], "backend": "adapter"}
            ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:first_pos"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_rust_draft_translates_while_loops(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rs").write_text(
                "pub fn sum_to(n: i64) -> i64 {\n"
                "    let mut total = 0;\n"
                "    let mut i = 1;\n"
                "    while i <= n {\n"
                "        total += i;\n"
                "        i += 1;\n"
                "    }\n"
                "    total\n"
                "}\n"
            )
            state = ba.new_state("transfuse")
            unit = {"key": "app:sum_to", "module": "app", "func": "sum_to", "file": "app.rs", "line": 0}
            info = {"params": ["n"], "arg_types": ["i64"], "return_type": "i64", "records": [{"args": [0], "result": 0, "result_type": "i64"}, {"args": [4], "result": 10, "result_type": "i64"}], "errors": [], "backend": "adapter"}
            ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:sum_to"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_rust_draft_translates_inclusive_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rs").write_text(
                "pub fn sum_to(n: i64) -> i64 {\n    let mut total = 0;\n    for i in 1..=n {\n        total += i;\n    }\n    total\n}\n"
            )
            state = ba.new_state("transfuse")
            unit = {"key": "app:sum_to", "module": "app", "func": "sum_to", "file": "app.rs", "line": 0}
            info = {"params": ["n"], "arg_types": ["i64"], "return_type": "i64", "records": [{"args": [0], "result": 0, "result_type": "i64"}, {"args": [4], "result": 10, "result_type": "i64"}], "errors": [], "backend": "adapter"}
            ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:sum_to"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_c_draft_translates_loops(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.c").write_text(
                "long sum_to(long n) {\n    long total = 0;\n    for (long i = 0; i < n; i++) {\n        total = total + i;\n    }\n    return total;\n}\n"
            )
            state = ba.new_state("transfuse")
            unit = {"key": "app:sum_to", "module": "app", "func": "sum_to", "file": "app.c", "line": 0}
            info = {"params": ["n"], "arg_types": ["i64"], "return_type": "i64", "records": [{"args": [0], "result": 0, "result_type": "i64"}, {"args": [4], "result": 6, "result_type": "i64"}], "errors": [], "backend": "adapter"}
            ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(report["drafted"], ["app:sum_to"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_rust_draft_translates_loops(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rs").write_text(
                "pub fn sum_to(n: i64) -> i64 {\n    let mut total = 0;\n    for i in 0..n {\n        total += i;\n    }\n    total\n}\n"
            )
            state = ba.new_state("transfuse")
            unit = {"key": "app:sum_to", "module": "app", "func": "sum_to", "file": "app.rs", "line": 0}
            info = {"params": ["n"], "arg_types": ["i64"], "return_type": "i64", "records": [{"args": [0], "result": 0, "result_type": "i64"}, {"args": [4], "result": 6, "result_type": "i64"}], "errors": [], "backend": "adapter"}
            ba.prepare(project, state, unit, info)
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(report["drafted"], ["app:sum_to"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_draft_translates_python_list_builders(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def collect(xs: list[int]) -> list[int]:\n    out = []\n    for x in xs:\n        if x > 0:\n            out.append(x)\n    return out\n\n"
                "def fixed() -> list[int]:\n    return [1, 2, 3]\n\n"
                "def echoes(xs: list[str]) -> list[str]:\n    return xs\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:collect", "app:echoes", "app:fixed"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=2), 0)

    def test_python_records_keyword_only_parameters(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def weighted(value: int, *, factor: int) -> int:\n    return value * factor\n")
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(infos["app:weighted"]["params"], ["value", "factor"])
            self.assertEqual(infos["app:weighted"]["arg_types"], ["i64", "i64"])
            ba.prepare(project, state, units[0], infos[units[0]["key"]])
            self.assertEqual(infos["app:weighted"]["records"][0]["result"], infos["app:weighted"]["records"][0]["args"][0] * infos["app:weighted"]["records"][0]["args"][1])
            ba.save_state(project, state)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_weighted(value: i64, factor: i64) -> i64 {\n    value * factor\n}\n")
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_keyword_only_parameters(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def weighted(value: int, *, factor: int) -> int:\n    return value * factor\n")
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            ba.prepare(project, state, units[0], infos[units[0]["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:weighted"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_optional_annotations_record_as_inner_type(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "from typing import Optional\n\n"
                "def bump(value: Optional[int], step: int = 1) -> int:\n"
                "    if value is None:\n"
                "        return step\n"
                "    return value + step\n\n"
                "def label(name: Optional[str] = None, fallback: str = \"x\") -> str:\n"
                "    if name is None:\n"
                "        return fallback\n"
                "    return name + fallback\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:bump", "app:label"], reasons)
            self.assertEqual(infos["app:bump"]["arg_types"], ["option<i64>", "i64"])
            self.assertEqual(infos["app:bump"]["param_defaults"], {"step": 1})
            self.assertEqual(infos["app:label"]["arg_types"], ["option<str>", "str"])
            self.assertEqual(infos["app:label"]["param_defaults"], {"name": None, "fallback": "x"})
            self.assertTrue(any(record["args"] == [None, 1] for record in infos["app:bump"]["records"]))
            self.assertTrue(any(record["args"] == [None] for record in infos["app:label"]["records"]))
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            port = state["units"]
            (project / "blood/port.blood").write_text(
                f"namespace blood_port\n\n"
                f"pub fn {port['app:bump']['blood_fn']}(value: Option<i64>, step: i64 = 1) -> i64 {{\n    (value ?? 0) + step\n}}\n\n"
                f"pub fn {port['app:label']['blood_fn']}(name: Option<str> = Option<str>.None, fallback: str = \"x\") -> str {{\n    if name.is_none() {{\n        fallback.clone()\n    }} else {{\n        let a = name ?? \"\"\n        \"${{a}}${{fallback}}\"\n    }}\n}}\n"
            )
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_rich_types_none_nested_and_non_string_map_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "from typing import Optional\n\n"
                "def maybe_add(value: Optional[int], fallback: int = 5) -> Optional[int]:\n"
                "    if value is None:\n        return fallback\n"
                "    return value + fallback\n\n"
                "def maybe_label(name: Optional[str] = None) -> str:\n"
                "    if name is None:\n        return \"none\"\n"
                "    return name\n\n"
                "def echo_grid(rows: list[list[int]]) -> list[list[int]]:\n"
                "    return rows\n\n"
                "def echo_map(mapping: dict[int, str]) -> dict[int, str]:\n"
                "    return mapping\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(reasons, {})
            self.assertEqual(infos["app:maybe_add"]["arg_types"], ["option<i64>", "i64"])
            self.assertEqual(infos["app:maybe_add"]["return_type"], "option<i64>")
            self.assertEqual(infos["app:maybe_label"]["arg_types"], ["option<str>"])
            self.assertEqual(infos["app:maybe_label"]["param_defaults"], {"name": None})
            self.assertEqual(infos["app:echo_grid"]["arg_types"], ["list<list<i64>>"])
            self.assertEqual(infos["app:echo_grid"]["return_type"], "list<list<i64>>")
            self.assertEqual(infos["app:echo_map"]["arg_types"], ["map<i64, str>"])
            self.assertEqual(infos["app:echo_map"]["return_type"], "map<i64, str>")
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            port = state["units"]
            (project / "blood/port.blood").write_text(
                f"namespace blood_port\n\n"
                f"pub fn {port['app:maybe_add']['blood_fn']}(value: Option<i64>, fallback: i64 = 5) -> Option<i64> {{\n"
                "    if value.is_some() {\n        Option<i64>.Some((value ?? 0) + fallback)\n    } else {\n        Option<i64>.Some(fallback)\n    }\n}\n\n"
                f"pub fn {port['app:maybe_label']['blood_fn']}(name: Option<str> = Option<str>.None) -> str {{\n"
                "    if name.is_none() {\n        \"none\"\n    } else {\n        (name ?? \"\").clone()\n    }\n}\n\n"
                f"pub fn {port['app:echo_grid']['blood_fn']}(rows: Vec<Vec<i64>>) -> Vec<Vec<i64>> {{\n    rows.clone()\n}}\n\n"
                f"pub fn {port['app:echo_map']['blood_fn']}(mapping: Map<i64, str>) -> Map<i64, str> {{\n    mapping.clone()\n}}\n"
            )
            self.assertEqual(ba.run_gate(project, state, timeout=60, held_out=0, seed=0), 0)
            self.assertEqual(ba.run_gate(project, state, timeout=60, held_out=4, seed=1), 0)


    def test_python_draft_translates_explicit_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def classify(n: int) -> int:\n"
                "    if n < 0:\n"
                "        raise ValueError(\"negative\")\n"
                "    if n == 0:\n"
                "        raise ZeroDivisionError(\"zero\")\n"
                "    return n * 2\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertIn("app:classify", infos, reasons)
            self.assertEqual(sorted({e["error"] for e in infos["app:classify"]["errors"]}), ["ValueError", "ZeroDivisionError"])
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:classify"])
            port = (project / "blood/port.blood").read_text()
            self.assertIn("fails { PortError }", port)
            self.assertIn('fail PortError.Failed { kind: "ValueError" }', port)
            self.assertIn('fail PortError.Failed { kind: "ZeroDivisionError" }', port)
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_default_parameters(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def scaled(value: int, factor: int = 3) -> int:\n"
                "    return value * factor\n\n"
                "def tagged(text: str, suffix: str = \"!\") -> str:\n"
                "    return text + suffix\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:scaled", "app:tagged"], reasons)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:scaled", "app:tagged"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_default_argument_values_are_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def bonus(a: int, extra: int = 10) -> int:\n"
                "    return a + extra\n\n"
                "def doubled(a: int, extra: int = None) -> int:\n"
                "    return a * 2\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:bonus", "app:doubled"], reasons)
            self.assertIn([0, 10], [record["args"] for record in infos["app:bonus"]["records"]])
            self.assertNotIn(None, [record["args"][1] for record in infos["app:doubled"]["records"]])
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            self.assertIn('assert app_bonus(0, 10) == 10', (project / "blood/port_tests.blood").read_text())
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\n"
                "pub fn app_bonus(a: i64, extra: i64 = 10) -> i64 {\n"
                "    a + extra\n"
                "}\n\n"
                "pub fn app_doubled(a: i64, extra: i64) -> i64 {\n"
                "    a * 2\n"
                "}\n"
            )
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_dollar_strings_escape_in_generated_tests(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def echo(s: str) -> str:\n    return s\n")
            state = ba.new_state("transfuse")
            unit = ba.discover_units(project)[0]
            infos, _ = ba.record_python_units(project, [unit], {"app:echo": [["$5"], ["a$$b"]]}, 30)
            ba.prepare(project, state, unit, infos["app:echo"])
            ba.save_state(project, state)
            self.assertIn('assert app_echo("$$5") == "$$5"', (project / "blood/port_tests.blood").read_text())
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\n"
                "pub fn app_echo(s: str) -> str {\n"
                "    s.clone()\n"
                "}\n"
            )
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_math_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "import math\n\n"
                "def scaled_floor(x: float) -> int:\n"
                "    return math.floor(x * 2.5)\n\n"
                "def root(x: int) -> float:\n"
                "    return math.sqrt(abs(x))\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:root", "app:scaled_floor"], reasons)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:root", "app:scaled_floor"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_keeps_non_returning_if_statements_plain(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def capped(xs: list[int]) -> int:\n"
                "    total = 0\n"
                "    for x in xs:\n"
                "        total += x\n"
                "    if total > 100:\n"
                "        total = 0\n"
                "    return total\n"
            )
            state = ba.new_state("transfuse")
            unit = ba.discover_units(project)[0]
            infos, reasons = ba.record_python_units(project, [unit], {}, 30)
            self.assertIn("app:capped", infos, reasons)
            ba.prepare(project, state, unit, infos["app:capped"])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:capped"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_builds_empty_map_locals(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def build(k: str, v: int) -> dict[str, int]:\n"
                "    d = {}\n"
                "    d[k] = v\n"
                "    return d\n"
            )
            state = ba.new_state("transfuse")
            unit = ba.discover_units(project)[0]
            infos, reasons = ba.record_python_units(project, [unit], {}, 30)
            self.assertIn("app:build", infos, reasons)
            ba.prepare(project, state, unit, infos["app:build"])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:build"])
            self.assertIn("let d = Map.new<str, i64>()", (project / "blood/port.blood").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_dict_comprehensions(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def lengths(words: list[str]) -> dict[str, int]:\n"
                "    return {w: len(w) for w in words}\n\n"
                "def positive(xs: list[int]) -> dict[str, int]:\n"
                "    return {str(x): x for x in xs if x > 0}\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:lengths", "app:positive"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:lengths", "app:positive"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_map_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def clear_big(m: dict[str, int]) -> dict[str, int]:\n"
                "    out = m.copy()\n"
                "    if len(out) > 1:\n"
                "        out.clear()\n"
                "    return out\n"
            )
            state = ba.new_state("transfuse")
            unit = ba.discover_units(project)[0]
            infos, reasons = ba.record_python_units(project, [unit], {}, 30)
            self.assertIn("app:clear_big", infos, reasons)
            ba.prepare(project, state, unit, infos["app:clear_big"])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:clear_big"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_map_update_from_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def merged(a: dict[str, int], b: dict[str, int]) -> dict[str, int]:\n"
                "    out = a.copy()\n"
                "    out.update(b)\n"
                "    return out\n\n"
                "def merged_names(a: dict[str, str], b: dict[str, str]) -> dict[str, str]:\n"
                "    out = a.copy()\n"
                "    out.update(b)\n"
                "    return out\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:merged", "app:merged_names"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:merged", "app:merged_names"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_map_pop_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def pop_default(m: dict[str, int], k: str) -> int:\n"
                "    out = m.copy()\n"
                "    value = out.pop(k, 0)\n"
                "    return value\n\n"
                "def pop_str(m: dict[str, str], k: str) -> str:\n"
                "    out = m.copy()\n"
                "    value = out.pop(k, \"\")\n"
                "    return value\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:pop_default", "app:pop_str"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:pop_default", "app:pop_str"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_map_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def merge(m: dict[str, int], k: str, v: int) -> dict[str, int]:\n"
                "    out = m.copy()\n"
                "    out.update({\"x\": 1, \"y\": v})\n"
                "    return out\n\n"
                "def label(m: dict[str, str], s: str) -> dict[str, str]:\n"
                "    out = m.copy()\n"
                "    out.update({s: \"v\"})\n"
                "    return out\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:label", "app:merge"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:label", "app:merge"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_map_item_assignment(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def add_item(m: dict[str, int], k: str, v: int) -> dict[str, int]:\n"
                "    out = m.copy()\n"
                "    out[k] = v\n"
                "    return out\n\n"
                "def touch(m: dict[str, str], v: str) -> dict[str, str]:\n"
                "    out = m.copy()\n"
                "    out[\"key\"] = v\n"
                "    return out\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:add_item", "app:touch"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:add_item", "app:touch"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_map_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def dup_map(m: dict[str, int]) -> dict[str, int]:\n"
                "    out = m.copy()\n"
                "    return out\n\n"
                "def dup_names(m: dict[str, str]) -> dict[str, str]:\n"
                "    out = m.copy()\n"
                "    return out\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:dup_map", "app:dup_names"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:dup_map", "app:dup_names"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_list_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def dup(xs: list[int]) -> list[int]:\n"
                "    ys = xs.copy()\n"
                "    return ys\n\n"
                "def dup_names(xs: list[str]) -> list[str]:\n"
                "    ys = xs.copy()\n"
                "    return ys\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:dup", "app:dup_names"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:dup", "app:dup_names"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_list_augassign_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def joinset(a: list[int], b: list[int]) -> list[int]:\n"
                "    out = a.copy()\n"
                "    out += b\n"
                "    return out\n\n"
                "def join_names(a: list[str], b: list[str]) -> list[str]:\n"
                "    out = a.copy()\n"
                "    out += b\n"
                "    return out\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:join_names", "app:joinset"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:join_names", "app:joinset"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_list_augassign(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def positives(xs: list[int]) -> list[int]:\n"
                "    out = []\n"
                "    for x in xs:\n"
                "        if x > 0:\n"
                "            out += [x]\n"
                "    return out\n\n"
                "def words(xs: list[str]) -> list[str]:\n"
                "    out = []\n"
                "    for x in xs:\n"
                "        out += [x, \"!\"]\n"
                "    return out\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:positives", "app:words"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:positives", "app:words"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_list_extend(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def combine(a: list[int], b: list[int]) -> list[int]:\n"
                "    out = []\n"
                "    for x in a:\n"
                "        out.append(x)\n"
                "    out.extend(b)\n"
                "    return out\n\n"
                "def names(a: list[str], b: list[str]) -> list[str]:\n"
                "    out = []\n"
                "    for s in a:\n"
                "        out.append(s)\n"
                "    out.extend(b)\n"
                "    return out\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:combine", "app:names"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:combine", "app:names"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_list_sort_reverse_keyword(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def desc_inplace(xs: list[int]) -> list[int]:\n"
                "    out = []\n"
                "    for x in xs:\n"
                "        out.append(x)\n"
                "    out.sort(reverse=True)\n"
                "    return out\n"
            )
            state = ba.new_state("transfuse")
            unit = ba.discover_units(project)[0]
            infos, reasons = ba.record_python_units(project, [unit], {}, 30)
            self.assertIn("app:desc_inplace", infos, reasons)
            ba.prepare(project, state, unit, infos["app:desc_inplace"])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:desc_inplace"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_list_sort_reverse_and_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def sorted_desc(xs: list[int]) -> list[int]:\n"
                "    out = []\n"
                "    for x in xs:\n"
                "        out.append(x)\n"
                "    out.sort()\n"
                "    out.reverse()\n"
                "    return out\n\n"
                "def cleared(xs: list[str]) -> list[str]:\n"
                "    out = []\n"
                "    for x in xs:\n"
                "        out.append(x)\n"
                "    if len(out) > 100:\n"
                "        out.clear()\n"
                "    return out\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:cleared", "app:sorted_desc"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["drafted"], ["app:cleared", "app:sorted_desc"])
            self.assertEqual(payload["skipped"], {})
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_shadows_reassigned_scalar_parameters(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def count_down(n: int) -> int:\n"
                "    total = 0\n"
                "    while n > 0:\n"
                "        total += n\n"
                "        n -= 1\n"
                "    return total\n"
            )
            state = ba.new_state("transfuse")
            unit = ba.discover_units(project)[0]
            infos, reasons = ba.record_python_units(project, [unit], {}, 30)
            self.assertIn("app:count_down", infos, reasons)
            ba.prepare(project, state, unit, infos["app:count_down"])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:count_down"])
            self.assertIn("    let n = n\n", (project / "blood/port.blood").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)
            import ast
            tree = ast.parse("def relabel(s: str) -> str:\n    s = s.strip()\n    return s\n")
            translator = ba.PyTranslator({"s": "str", "__fn_name__": "relabel"}, "str")
            code = translator.translate(tree.body[0])
            self.assertIn("let s = s.clone()", code)

    def test_draft_only_filters_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def add(a: int, b: int) -> int:\n    return a + b\n\n"
                "def mul(a: int, b: int) -> int:\n    return a * b\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = ba.cmd_draft(argparse.Namespace(project=str(project), json=True, dry_run=True, only="app:add"))
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:add"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = ba.cmd_draft(argparse.Namespace(project=str(project), json=True, dry_run=True, only="app:nope"))
            self.assertEqual(rc, 1)
            self.assertIn("draft failed: unknown unit app:nope", buf.getvalue())

    def test_python_draft_translates_list_literal_concatenation(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def prepend(xs: list[int], head: int) -> list[int]:\n"
                "    return [head] + xs\n\n"
                "def wrap_names(names: list[str], tag: str) -> list[str]:\n"
                "    return [tag] + names\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:prepend", "app:wrap_names"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:prepend", "app:wrap_names"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_list_value_concatenation_assignments(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def joined_new(a: list[int], b: list[int]) -> list[int]:\n"
                "    out = a + b\n"
                "    return out\n\n"
                "def joined_rewrite(a: list[str], b: list[str]) -> list[str]:\n"
                "    out = a.copy()\n"
                "    out = a + b\n"
                "    return out\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:joined_new", "app:joined_rewrite"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:joined_new", "app:joined_rewrite"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_list_value_concatenation(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def concat(a: list[int], b: list[int]) -> list[int]:\n"
                "    return a + b\n\n"
                "def concat_names(a: list[str], b: list[str]) -> list[str]:\n"
                "    return a + b\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:concat", "app:concat_names"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:concat", "app:concat_names"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_list_concatenation_return(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def with_one(xs: list[int]) -> list[int]:\n"
                "    return xs + [1]\n\n"
                "def tagged(names: list[str], tag: str) -> list[str]:\n"
                "    return names + [tag, \"x\"]\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:tagged", "app:with_one"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:tagged", "app:with_one"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_enumerate_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def positions(xs: list[int], base: int) -> list[int]:\n"
                "    out = []\n"
                "    for i, x in enumerate(xs, start=base):\n"
                "        if x >= base:\n"
                "            out.append(i)\n"
                "    return out\n\n"
                "def offset(xs: list[str]) -> list[int]:\n"
                "    out = []\n"
                "    for i, x in enumerate(xs, 10):\n"
                "        out.append(i)\n"
                "    return out\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:offset", "app:positions"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:offset", "app:positions"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_records_mixed_int_float_results_as_f64(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def sum_floats(xs: list[float]) -> float:\n    return sum(xs)\n"
            )
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:sum_floats"], reasons)
            info = infos["app:sum_floats"]
            self.assertEqual(info["return_type"], "f64")
            empty = [record for record in info["records"] if record["args"] == [[]]]
            self.assertEqual(empty[0]["result"], 0.0)
            self.assertEqual(empty[0]["result_type"], "f64")

    def test_python_draft_translates_mixed_float_comparisons(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def positive(x: float) -> bool:\n"
                "    return x > 0\n\n"
                "def bounded(x: float) -> bool:\n"
                "    return -1 < x < 1.5\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:bounded", "app:positive"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:bounded", "app:positive"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_float_powers(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def square(x: float) -> float:\n"
                "    return x ** 2\n\n"
                "def cube(x: float) -> float:\n"
                "    return x ** 3\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:cube", "app:square"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:cube", "app:square"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_math_fabs(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "import math\n\n"
                "def mag(x: float) -> float:\n"
                "    return math.fabs(x)\n\n"
                "def imagn(n: int) -> float:\n"
                "    return math.fabs(n)\n\n"
                "def magnitude(x: float) -> float:\n"
                "    return abs(x)\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:imagn", "app:mag", "app:magnitude"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:imagn", "app:mag", "app:magnitude"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_math_trunc(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "import math\n\n"
                "def cut(x: float) -> int:\n"
                "    return math.trunc(x)\n"
            )
            state = ba.new_state("transfuse")
            unit = ba.discover_units(project)[0]
            infos, reasons = ba.record_python_units(project, [unit], {}, 30)
            self.assertIn("app:cut", infos, reasons)
            ba.prepare(project, state, unit, infos["app:cut"])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:cut"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_bool_of_strings(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def has_text(s: str) -> bool:\n"
                "    return bool(s)\n"
            )
            state = ba.new_state("transfuse")
            unit = ba.discover_units(project)[0]
            infos, reasons = ba.record_python_units(project, [unit], {}, 30)
            self.assertIn("app:has_text", infos, reasons)
            ba.prepare(project, state, unit, infos["app:has_text"])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:has_text"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_bool_conversions(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def truthy(n: int) -> bool:\n"
                "    return bool(n)\n\n"
                "def nonzero(x: float) -> bool:\n"
                "    return bool(x)\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:nonzero", "app:truthy"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:nonzero", "app:truthy"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_variadic_min_max(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def low3(a: int, b: int, c: int) -> int:\n"
                "    return min(a, b, c)\n\n"
                "def high3(a: int, b: int, c: int) -> int:\n"
                "    return max(a, b, c)\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:high3", "app:low3"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:high3", "app:low3"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_clones_indexed_strings(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def first_word(text: str) -> str:\n"
                "    parts = text.split(\",\")\n"
                "    return parts[0]\n\n"
                "def second(xs: list[str]) -> str:\n"
                "    if len(xs) == 0:\n"
                "        return \"\"\n"
                "    return xs[0]\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:first_word", "app:second"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:first_word", "app:second"])
            self.assertIn("parts[0u64].clone()", (project / "blood/port.blood").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_skips_negative_list_indexes(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def last(xs: list[int]) -> int:\n"
                "    if len(xs) == 0:\n"
                "        return 0\n"
                "    return xs[-1]\n"
            )
            state = ba.new_state("transfuse")
            unit = ba.discover_units(project)[0]
            infos, reasons = ba.record_python_units(project, [unit], {}, 30)
            self.assertIn("app:last", infos, reasons)
            ba.prepare(project, state, unit, infos["app:last"])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["drafted"], [])
            self.assertEqual(payload["skipped"], {"app:last": "negative list index"})

    def test_python_draft_annotates_new_local_types(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def keep(a: int) -> int:\n"
                "    unused = 0\n"
                "    label = \"x\"\n"
                "    return a\n"
            )
            state = ba.new_state("transfuse")
            unit = ba.discover_units(project)[0]
            infos, reasons = ba.record_python_units(project, [unit], {}, 30)
            self.assertIn("app:keep", infos, reasons)
            ba.prepare(project, state, unit, infos["app:keep"])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:keep"])
            self.assertIn("let unused: i64 = 0", (project / "blood/port.blood").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_tuple_len(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def tuple_len(pair: tuple[int, int, int]) -> int:\n"
                "    return len(pair)\n"
            )
            state = ba.new_state("transfuse")
            unit = ba.discover_units(project)[0]
            infos, reasons = ba.record_python_units(project, [unit], {}, 30)
            self.assertIn("app:tuple_len", infos, reasons)
            ba.prepare(project, state, unit, infos["app:tuple_len"])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:tuple_len"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_tuple_unpacking_from_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def pair_sum(pair: tuple[int, int]) -> int:\n"
                "    a, b = pair\n"
                "    return a + b\n\n"
                "def unpack_add(pair: tuple[int, int], extra: int) -> int:\n"
                "    a, b = pair\n"
                "    return a + b + extra\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:pair_sum", "app:unpack_add"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:pair_sum", "app:unpack_add"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_tuple_swap_assignment(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def swap_add(a: int, b: int) -> int:\n"
                "    a, b = b, a\n"
                "    return a * 10 + b\n\n"
                "def swap_pair(a: int, b: int) -> int:\n"
                "    a, b = a + 1, b + 2\n"
                "    return a - b\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:swap_add", "app:swap_pair"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:swap_add", "app:swap_pair"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_sum_inside_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def sum_or_zero(xs: list[int]) -> int:\n"
                "    if len(xs) == 0:\n"
                "        return 0\n"
                "    return sum(xs)\n"
            )
            state = ba.new_state("transfuse")
            unit = ba.discover_units(project)[0]
            infos, reasons = ba.record_python_units(project, [unit], {}, 30)
            self.assertIn("app:sum_or_zero", infos, reasons)
            ba.prepare(project, state, unit, infos["app:sum_or_zero"])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:sum_or_zero"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_clones_list_literal_string_elements(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def wrap(s: str) -> list[str]:\n"
                "    out = [s, \"x\"]\n"
                "    return out\n\n"
                "def fixed() -> list[int]:\n"
                "    return [1, 2]\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:fixed", "app:wrap"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:fixed", "app:wrap"])
            self.assertIn("[s.clone(), \"x\"]", (project / "blood/port.blood").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_map_literal_locals(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def build(x: int) -> dict[str, int]:\n"
                "    d = {\"a\": x, \"b\": 2}\n"
                "    return d\n\n"
                "def named(s: str) -> dict[str, str]:\n"
                "    d = {\"k\": s, \"lit\": \"v\"}\n"
                "    return d\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:build", "app:named"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:build", "app:named"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_string_min_max_lists(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def longest(xs: list[str]) -> str:\n"
                "    if len(xs) == 0:\n"
                "        return \"\"\n"
                "    return max(xs)\n\n"
                "def shortest(xs: list[str]) -> str:\n"
                "    if len(xs) == 0:\n"
                "        return \"\"\n"
                "    return min(xs)\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:longest", "app:shortest"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:longest", "app:shortest"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_min_max_list_returns(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def biggest(xs: list[int]) -> int:\n"
                "    if len(xs) == 0:\n"
                "        return 0\n"
                "    return max(xs)\n\n"
                "def smallest(xs: list[float]) -> float:\n"
                "    if len(xs) == 0:\n"
                "        return 0.0\n"
                "    return min(xs)\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:biggest", "app:smallest"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:biggest", "app:smallest"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_sorted_reverse_returns(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def descending(xs: list[int]) -> list[int]:\n"
                "    return sorted(xs, reverse=True)\n\n"
                "def ascending(xs: list[str]) -> list[str]:\n"
                "    return sorted(xs, reverse=False)\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:ascending", "app:descending"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:ascending", "app:descending"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_sorted_returns(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def sorted_ints(xs: list[int]) -> list[int]:\n"
                "    return sorted(xs)\n\n"
                "def sorted_names(xs: list[str]) -> list[str]:\n"
                "    return sorted(xs)\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:sorted_ints", "app:sorted_names"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:sorted_ints", "app:sorted_names"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_sorted_reverse_assignments(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def sort_desc(xs: list[int]) -> list[int]:\n"
                "    ys = sorted(xs, reverse=True)\n"
                "    return ys\n\n"
                "def rewrite_desc(xs: list[str]) -> list[str]:\n"
                "    out = xs.copy()\n"
                "    out = sorted(out, reverse=True)\n"
                "    return out\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:rewrite_desc", "app:sort_desc"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:rewrite_desc", "app:sort_desc"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_minmax_assignments(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def largest(xs: list[int]) -> int:\n"
                "    if len(xs) == 0:\n"
                "        return 0\n"
                "    best = max(xs)\n"
                "    return best\n\n"
                "def smallest_name(xs: list[str]) -> str:\n"
                "    if len(xs) == 0:\n"
                "        return \"\"\n"
                "    best = min(xs)\n"
                "    return best\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:largest", "app:smallest_name"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:largest", "app:smallest_name"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_list_reversed_assignments(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def flip_into(xs: list[int]) -> list[int]:\n"
                "    ys = list(reversed(xs))\n"
                "    return ys\n\n"
                "def flip_rewrite(xs: list[str]) -> list[str]:\n"
                "    out = xs.copy()\n"
                "    out = list(reversed(out))\n"
                "    return out\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:flip_into", "app:flip_rewrite"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:flip_into", "app:flip_rewrite"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_list_reversed_return(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def flipped(xs: list[int]) -> list[int]:\n"
                "    return list(reversed(xs))\n\n"
                "def flipped_names(xs: list[str]) -> list[str]:\n"
                "    return list(reversed(xs))\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:flipped", "app:flipped_names"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:flipped", "app:flipped_names"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_sorted_assignments(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def sort_into(xs: list[int]) -> list[int]:\n"
                "    ys = sorted(xs)\n"
                "    return ys\n\n"
                "def sort_rewrite(xs: list[str]) -> list[str]:\n"
                "    out = xs.copy()\n"
                "    out = sorted(out)\n"
                "    return out\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:sort_into", "app:sort_rewrite"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:sort_into", "app:sort_rewrite"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_sum_assignments_with_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def total_from(xs: list[int]) -> int:\n"
                "    total = sum(xs, 10)\n"
                "    return total\n\n"
                "def total_float(xs: list[float]) -> float:\n"
                "    total = sum(xs, 0.5)\n"
                "    return total\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:total_float", "app:total_from"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:total_float", "app:total_from"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_sum_assignments(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def total_of(xs: list[int]) -> int:\n"
                "    total = sum(xs)\n"
                "    return total + 1\n\n"
                "def accumulate(xs: list[float]) -> float:\n"
                "    total = 0.0\n"
                "    total = sum(xs)\n"
                "    return total\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:accumulate", "app:total_of"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:accumulate", "app:total_of"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_sum_with_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def total(xs: list[int]) -> int:\n"
                "    return sum(xs, 10)\n\n"
                "def offset(xs: list[float]) -> float:\n"
                "    return sum(xs, start=0.5)\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:offset", "app:total"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:offset", "app:total"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_sum_returns(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def sum_ints(xs: list[int]) -> int:\n"
                "    return sum(xs)\n\n"
                "def sum_floats(xs: list[float]) -> float:\n"
                "    return sum(xs)\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:sum_floats", "app:sum_ints"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(sorted(payload["drafted"]), ["app:sum_floats", "app:sum_ints"])
            self.assertEqual(payload["skipped"], {})
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_string_repetition(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def dashes(n: int) -> str:\n"
                "    return \"-\" * n\n\n"
                "def repeat_word(s: str, n: int) -> str:\n"
                "    return s * n\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:dashes", "app:repeat_word"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:dashes", "app:repeat_word"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_string_augassign_concatenation(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def bang(s: str) -> str:\n"
                "    out = \"\"\n"
                "    if len(s) > 0:\n"
                "        out += s + \"!\"\n"
                "    return out\n"
            )
            state = ba.new_state("transfuse")
            unit = ba.discover_units(project)[0]
            infos, reasons = ba.record_python_units(project, [unit], {}, 30)
            self.assertIn("app:bang", infos, reasons)
            ba.prepare(project, state, unit, infos["app:bang"])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:bang"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_map_items_iteration(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def sum_pairs(m: dict[str, int]) -> int:\n"
                "    total = 0\n"
                "    for k, v in m.items():\n"
                "        total += v + 1\n"
                "    return total\n\n"
                "def count_long(m: dict[str, int]) -> int:\n"
                "    count = 0\n"
                "    for k, v in m.items():\n"
                "        if len(k) > 1:\n"
                "            count += v\n"
                "    return count\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:count_long", "app:sum_pairs"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:count_long", "app:sum_pairs"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_map_keys_and_values_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def sum_values(m: dict[str, int]) -> int:\n"
                "    total = 0\n"
                "    for v in m.values():\n"
                "        total += v\n"
                "    return total\n\n"
                "def long_keys(m: dict[str, int]) -> int:\n"
                "    count = 0\n"
                "    for k in m.keys():\n"
                "        if len(k) > 1:\n"
                "            count += 1\n"
                "    return count\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:long_keys", "app:sum_values"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:long_keys", "app:sum_values"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_map_key_iteration(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def key_total(m: dict[str, int]) -> int:\n"
                "    total = 0\n"
                "    for k in m:\n"
                "        total += m.get(k, 0)\n"
                "    return total\n\n"
                "def key_count(m: dict[str, int]) -> int:\n"
                "    count = 0\n"
                "    for k in m:\n"
                "        count += 1\n"
                "    return count\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:key_count", "app:key_total"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:key_count", "app:key_total"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_whitespace_split(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def words(text: str) -> list[str]:\n"
                "    return text.split()\n\n"
                "def word_count(text: str) -> int:\n"
                "    return len(text.split())\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:word_count", "app:words"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:word_count", "app:words"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_string_join(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def joined(parts: list[str], sep: str) -> str:\n"
                "    return sep.join(parts)\n\n"
                "def joined_default(parts: list[str]) -> str:\n"
                "    return \",\".join(parts)\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:joined", "app:joined_default"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:joined", "app:joined_default"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_strip_with_chars(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def trimmed(text: str) -> str:\n"
                "    return text.strip(\"xy\")\n\n"
                "def trimmed_var(text: str, cut: str) -> str:\n"
                "    return text.strip(cut)\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:trimmed", "app:trimmed_var"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:trimmed", "app:trimmed_var"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_string_splitlines(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def lines_of(text: str) -> list[str]:\n"
                "    return text.splitlines()\n\n"
                "def count_lines(text: str) -> int:\n"
                "    return len(text.splitlines())\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            extra = {
                "app:lines_of": [["a\nb"], ["a\n"], [""], ["\n"], ["a\r\nb"]],
                "app:count_lines": [["a\nb"], ["a\n"], [""], ["\n"], ["a\r\nb"]],
            }
            infos, reasons = ba.record_python_units(project, units, extra, 30)
            self.assertEqual(sorted(infos), ["app:count_lines", "app:lines_of"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:count_lines", "app:lines_of"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_string_split_maxsplit(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def head_two(text: str) -> list[str]:\n"
                "    return text.split(\",\", 1)\n\n"
                "def unlimited(text: str) -> list[str]:\n"
                "    return text.split(\",\", -1)\n\n"
                "def limited(text: str, n: int) -> list[str]:\n"
                "    return text.split(\",\", n)\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            extra = {
                "app:head_two": [["a,b,c"], ["a"], [""]],
                "app:unlimited": [["a,b,c"], ["a"], [""]],
                "app:limited": [["a,b,c", 1], ["a,b,c", 0], ["a,b,c", -1]],
            }
            infos, reasons = ba.record_python_units(project, units, extra, 30)
            self.assertEqual(sorted(infos), ["app:head_two", "app:limited", "app:unlimited"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:head_two", "app:limited", "app:unlimited"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_string_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def index_or_neg(text: str, needle: str) -> int:\n"
                "    if needle in text:\n"
                "        return text.index(needle)\n"
                "    return -1\n"
            )
            state = ba.new_state("transfuse")
            unit = ba.discover_units(project)[0]
            extra = {"app:index_or_neg": [["hello", "lo"], ["hello", "z"], ["", ""], ["a@b", "b"]]}
            infos, reasons = ba.record_python_units(project, [unit], extra, 30)
            self.assertIn("app:index_or_neg", infos, reasons)
            ba.prepare(project, state, unit, infos["app:index_or_neg"])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:index_or_neg"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_remove_prefix_suffix(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def drop_prefix(text: str, prefix: str) -> str:\n"
                "    return text.removeprefix(prefix)\n\n"
                "def drop_suffix(text: str, suffix: str) -> str:\n"
                "    return text.removesuffix(suffix)\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            extra = {
                "app:drop_prefix": [["hello", "he"], ["hello", "z"], ["", ""], ["hello", ""]],
                "app:drop_suffix": [["hello", "lo"], ["hello", "z"], ["", ""], ["hello", ""]],
            }
            infos, reasons = ba.record_python_units(project, units, extra, 30)
            self.assertEqual(sorted(infos), ["app:drop_prefix", "app:drop_suffix"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:drop_prefix", "app:drop_suffix"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_range_negative_step_loops(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def countdown(n: int) -> list[int]:\n"
                "    out = []\n"
                "    for i in range(n, 0, -1):\n"
                "        out.append(i)\n"
                "    return out\n\n"
                "def down_even(n: int) -> list[int]:\n"
                "    out = []\n"
                "    for i in range(n, 0, -2):\n"
                "        out.append(i)\n"
                "    return out\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:countdown", "app:down_even"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:countdown", "app:down_even"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_range_step_loops(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def evens(n: int) -> list[int]:\n"
                "    out = []\n"
                "    for i in range(0, n, 2):\n"
                "        out.append(i)\n"
                "    return out\n\n"
                "def skip_three(n: int) -> int:\n"
                "    total = 0\n"
                "    for i in range(1, n, 3):\n"
                "        total += i\n"
                "    return total\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:evens", "app:skip_three"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:evens", "app:skip_three"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_string_find(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def find_sub(text: str, needle: str) -> int:\n"
                "    return text.find(needle)\n\n"
                "def has_sub(text: str, needle: str) -> bool:\n"
                "    return text.find(needle) >= 0\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            extra = {
                "app:find_sub": [["hello", "lo"], ["hello", "z"], ["", ""], ["a@b", "b"]],
                "app:has_sub": [["hello", "lo"], ["hello", "z"], ["", ""], ["a@b", "b"]],
            }
            infos, reasons = ba.record_python_units(project, units, extra, 30)
            self.assertEqual(sorted(infos), ["app:find_sub", "app:has_sub"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:find_sub", "app:has_sub"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_string_rsplit_unlimited(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def rparts(text: str) -> list[str]:\n"
                "    return text.rsplit(\",\")\n\n"
                "def rwords(text: str) -> list[str]:\n"
                "    return text.rsplit()\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            extra = {
                "app:rparts": [["a,b,c"], ["a"], [""]],
                "app:rwords": [["a b c"], ["  a  b  "], [""]],
            }
            infos, reasons = ba.record_python_units(project, units, extra, 30)
            self.assertEqual(sorted(infos), ["app:rparts", "app:rwords"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:rparts", "app:rwords"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_string_split(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def parts(text: str) -> list[str]:\n"
                "    return text.split(\",\")\n\n"
                "def count_parts(text: str) -> int:\n"
                "    return len(text.split(\",\"))\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:count_parts", "app:parts"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:count_parts", "app:parts"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_string_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def count_a(s: str) -> int:\n"
                "    return s.count(\"a\")\n\n"
                "def count_needle(s: str, needle: str) -> int:\n"
                "    return s.count(needle)\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:count_a", "app:count_needle"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:count_a", "app:count_needle"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_counts_characters_not_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def size(text: str) -> int:\n"
                "    return len(text)\n\n"
                "def gaps(text: str) -> int:\n"
                "    return text.count(\"\")\n\n"
                "def where(text: str) -> int:\n"
                "    return text.find(\"a\")\n\n"
                "def at(text: str) -> int:\n"
                "    if \"a\" not in text:\n"
                "        return -1\n"
                "    return text.index(\"a\")\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            extra = {f"app:{name}": [["Ж日 Café"]] for name in ("at", "gaps", "size", "where")}
            infos, reasons = ba.record_python_units(project, units, extra, 30)
            self.assertEqual(sorted(infos), ["app:at", "app:gaps", "app:size", "app:where"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:at", "app:gaps", "app:size", "app:where"])
            self.assertEqual(ba.run_gate(project, state, held_out=8, seed=1), 0)

    def test_gate_rejects_ascii_only_string_port(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def shout(text: str) -> str:\n    return text.upper()\n")
            state = ba.new_state("transfuse")
            unit = ba.discover_units(project)[0]
            infos, reasons = ba.record_python_units(project, [unit], {}, 30)
            self.assertEqual(sorted(infos), ["app:shout"], reasons)
            ba.prepare(project, state, unit, infos["app:shout"])
            ba.save_state(project, state)
            port = project / "blood/port.blood"
            port.write_text("namespace blood_port\n\npub fn app_shout(text: str) -> str {\n    std.text.ascii_upper_str(text)\n}\n")
            self.assertEqual(ba.run_gate(project, state, held_out=0), 1)
            port.write_text("namespace blood_port\n\npub fn app_shout(text: str) -> str {\n    text.upper()\n}\n")
            self.assertEqual(ba.run_gate(project, state, held_out=8, seed=1), 0)

    def test_python_draft_translates_string_membership(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def has_text(s: str, needle: str) -> bool:\n"
                "    return needle in s\n\n"
                "def lacks_z(s: str) -> bool:\n"
                "    return \"z\" not in s\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:has_text", "app:lacks_z"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:has_text", "app:lacks_z"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_returns_inside_if_statements(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def any_positive(xs: list[int]) -> bool:\n"
                "    for x in xs:\n"
                "        if x > 0:\n"
                "            return True\n"
                "    return False\n\n"
                "def first_found(xs: list[int], target: int) -> int:\n"
                "    for i, x in enumerate(xs):\n"
                "        if x == target:\n"
                "            return i\n"
                "    return -1\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:any_positive", "app:first_found"], reasons)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:any_positive", "app:first_found"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_elif_chain_with_final_return(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def band(n: int) -> int:\n"
                "    if n < 0:\n"
                "        return -1\n"
                "    elif n == 0:\n"
                "        return 0\n"
                "    return 1\n"
            )
            state = ba.new_state("transfuse")
            unit = ba.discover_units(project)[0]
            infos, reasons = ba.record_python_units(project, [unit], {}, 30)
            self.assertIn("app:band", infos, reasons)
            ba.prepare(project, state, unit, infos["app:band"])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:band"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_enumerate_loops(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def weighted_total(xs: list[int]) -> int:\n"
                "    total = 0\n"
                "    for i, x in enumerate(xs):\n"
                "        total = total + x * i\n"
                "    return total\n\n"
                "def indexed_names(names: list[str]) -> list[str]:\n"
                "    out = []\n"
                "    for i, name in enumerate(names):\n"
                "        out.append(name)\n"
                "    return out\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:indexed_names", "app:weighted_total"], reasons)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:indexed_names", "app:weighted_total"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_numeric_conversions(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def truncate(x: float) -> int:\n"
                "    return int(x)\n\n"
                "def widen(n: int) -> float:\n"
                "    return float(n) * 0.5\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:truncate", "app:widen"], reasons)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:truncate", "app:widen"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_str_conversion(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def label(n: int) -> str:\n"
                "    return \"n=\" + str(n)\n\n"
                "def plain(n: int) -> str:\n"
                "    return str(n)\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:label", "app:plain"], reasons)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:label", "app:plain"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_string_augmented_assignment(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def wrap(prefix: str, suffix: str) -> str:\n"
                "    out = \"<\"\n"
                "    out += prefix\n"
                "    out += suffix\n"
                "    out += \">\"\n"
                "    return out\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:wrap"], reasons)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:wrap"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_chained_string_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def clean(text: str) -> str:\n"
                "    return text.strip().lower()\n\n"
                "def tag(text: str) -> str:\n"
                "    return text.upper().replace(\"A\", \"B\")\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:clean", "app:tag"], reasons)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:clean", "app:tag"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_case_string_methods(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def shout(text: str) -> str:\n"
                "    return text.upper()\n\n"
                "def whisper(text: str) -> str:\n"
                "    return text.lower()\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:shout", "app:whisper"], reasons)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:shout", "app:whisper"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_list_membership(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def has(xs: list[int], target: int) -> bool:\n"
                "    return target in xs\n\n"
                "def missing(xs: list[str], needle: str) -> bool:\n"
                "    return needle not in xs\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:has", "app:missing"], reasons)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:has", "app:missing"])
            port = (project / "blood/port.blood").read_text()
            self.assertIn("xs.contains(target)", port)
            self.assertIn("(!xs.contains(needle.clone()))", port)
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_map_membership(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def has(scores: dict[str, int], key: str) -> bool:\n"
                "    return key in scores\n\n"
                "def missing(scores: dict[str, int], key: str) -> bool:\n"
                "    return key not in scores\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:has", "app:missing"], reasons)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:has", "app:missing"])
            self.assertIn("scores.contains(key)", (project / "blood/port.blood").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_string_concatenation(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def wrap(text: str, tag: str) -> str:\n"
                "    return tag + \":\" + text\n\n"
                "def bracket(text: str) -> str:\n"
                "    return \"[\" + text + \"]\"\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:bracket", "app:wrap"], reasons)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:bracket", "app:wrap"])
            self.assertIn('"${tag}:${text}"', (project / "blood/port.blood").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_f_strings(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def greet(name: str, n: int) -> str:\n"
                "    return f\"hi {name} x{n + 1} $5\"\n"
            )
            state = ba.new_state("transfuse")
            unit = ba.discover_units(project)[0]
            infos, reasons = ba.record_python_units(project, [unit], {}, 30)
            self.assertIn("app:greet", infos, reasons)
            ba.prepare(project, state, unit, infos["app:greet"])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:greet"])
            port = (project / "blood/port.blood").read_text()
            self.assertIn('"hi ${name} x${(n + 1)} $$5"', port)
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_tuple_argument_indexing(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def pick(pair: tuple[int, str]) -> str:\n"
                "    return pair[1] if pair[0] >= 0 else \"neg\"\n\n"
                "def sum_pair(pair: tuple[int, int]) -> int:\n"
                "    return pair[0] + pair[1] * 2\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:pick", "app:sum_pair"], reasons)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:pick", "app:sum_pair"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_tuple_returns(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def stats(a: int, b: int) -> tuple[int, int, bool]:\n"
                "    return (a + b, a - b, a > b)\n\n"
                "def mix(a: int) -> tuple[int, str]:\n"
                "    return (a, \"even\" if a % 2 == 0 else \"odd\")\n\n"
                "def tagged(text: str) -> tuple[int, str]:\n"
                "    return (len(text), text)\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:mix", "app:stats", "app:tagged"], reasons)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:mix", "app:stats", "app:tagged"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_tuple_returns_record_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def stats(a: int, b: int) -> tuple[int, int, bool]:\n"
                "    return (a + b, a - b, a > b)\n\n"
                "def mix(a: int) -> tuple[int, str]:\n"
                "    return (a, \"even\" if a % 2 == 0 else \"odd\")\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:mix", "app:stats"], reasons)
            self.assertEqual(infos["app:stats"]["return_type"], "tuple<i64, i64, bool>")
            self.assertEqual(infos["app:mix"]["return_type"], "tuple<i64, str>")
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            self.assertIn("-> (i64, i64, bool)", (project / "blood/port.blood").read_text())
            self.assertIn("(0, 0, false)", (project / "blood/port.blood").read_text())
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\n"
                "pub fn app_stats(a: i64, b: i64) -> (i64, i64, bool) {\n"
                "    (a + b, a - b, a > b)\n"
                "}\n\n"
                "pub fn app_mix(a: i64) -> (i64, str) {\n"
                "    (a, if a % 2 == 0 { \"even\" } else { \"odd\" })\n"
                "}\n"
            )
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_tuple_arguments_record_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def pick(pair: tuple[int, str]) -> str:\n"
                "    return pair[1] if pair[0] >= 0 else \"neg\"\n\n"
                "def sum_pair(pair: tuple[int, int], scale: int) -> int:\n"
                "    return (pair[0] + pair[1]) * scale\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:pick", "app:sum_pair"], reasons)
            self.assertEqual(infos["app:pick"]["arg_types"], ["tuple<i64, str>"])
            self.assertEqual(infos["app:sum_pair"]["arg_types"], ["tuple<i64, i64>", "i64"])
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            port = (project / "blood/port.blood").read_text()
            self.assertIn("app_pick(pair: (i64, str)) -> str", port)
            self.assertIn('assert app_pick((0, "")) == ""', (project / "blood/port_tests.blood").read_text())
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\n"
                "pub fn app_pick(pair: (i64, str)) -> str {\n"
                "    if pair.0 >= 0 { pair.1.clone() } else { \"neg\" }\n"
                "}\n\n"
                "pub fn app_sum_pair(pair: (i64, i64), scale: i64) -> i64 {\n"
                "    (pair.0 + pair.1) * scale\n"
                "}\n"
            )
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_string_maps(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def get_name(m: dict[str, str], key: str, default: str) -> str:\n    return m.get(key, default)\n\n"
                "def make_map() -> dict[str, str]:\n    return {\"a\": \"x\", \"b\": \"y\"}\n\n"
                "def empty_map() -> dict[str, str]:\n    return {}\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:empty_map", "app:get_name", "app:make_map"], reasons)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:empty_map", "app:get_name", "app:make_map"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_compiler_version_check_state_provenance_and_upgrade_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            fake = project / "oldblood"
            fake.write_text("#!/bin/sh\necho 'blood 0.0.23'\n")
            fake.chmod(0o755)
            ba.write_text(project / ".blood-anything/state.json", json.dumps({"schema": ba.SCHEMA, "units": {}, "compiler": {"version": "0.0.22"}}))
            ba.write_text(project / "blood/port.blood", "namespace blood_port\n")
            original_bin = ba.blood_bin
            ba.blood_bin = lambda: str(fake)
            ba._BLOOD_VERSION_CACHE.clear()
            try:
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    upgrade_code = ba.cmd_upgrade(argparse.Namespace(project=str(project), repair=False, json=True, timeout=30, held_out=0, seed=0))
                self.assertEqual(upgrade_code, 1)
                unsupported_report = json.loads(buf.getvalue())
                self.assertEqual(unsupported_report["behavior"]["reason"], "unsupported_compiler")
                self.assertIn("unsupported Blood compiler 0.0.23", unsupported_report["error"])
                self.assertTrue((project / ".blood-anything/compatibility-report.json").exists())
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code = ba.run_gate(project, {"schema": ba.SCHEMA, "units": {}}, as_json=True)
                self.assertEqual(code, 1)
                report = json.loads(buf.getvalue())
                self.assertEqual(report["reason"], "unsupported_compiler")
                self.assertIn("unsupported Blood compiler 0.0.23", report["error"])
                with self.assertRaisesRegex(RuntimeError, "unsupported Blood compiler 0.0.23"):
                    ba.check_compiler()
            finally:
                ba.blood_bin = original_bin
                ba._BLOOD_VERSION_CACHE.clear()
            (project / "app.py").write_text("def double(x: int) -> int:\n    return x * 2\n")
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            ba.prepare(project, state, units[0], infos[units[0]["key"]])
            self.assertEqual(state["compiler"]["version"], ba.blood_version())
            fn_name = state["units"]["app:double"]["blood_fn"]
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\n"
                f"pub fn {fn_name}(x: i64) -> i64 {{\n"
                "    let mut out = x\n"
                "    out = out + x\n"
                "    out\n"
                "}\n"
            )
            ba.save_state(project, state)
            diag = ba.parse_diagnostics(
                f"[check] rejected old_syntax: `let mut` was removed at port.blood:4:5",
                (project / "blood/port.blood").read_text(), state,
            )
            self.assertEqual(diag[0]["category"], "syntax")
            self.assertEqual(diag[0]["unit"], "app:double")
            self.assertEqual(diag[0]["blood_fn"], fn_name)
            self.assertEqual(diag[0]["source_file"], "app.py")
            self.assertEqual(diag[0]["source_func"], "double")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.cmd_upgrade(argparse.Namespace(project=str(project), repair=True, json=True, timeout=120, held_out=4, seed=1))
            self.assertEqual(code, 0, buf.getvalue())
            upgrade_report = json.loads(buf.getvalue())
            self.assertTrue(upgrade_report["passed"])
            self.assertTrue(upgrade_report["compile"]["repaired"])
            self.assertTrue(upgrade_report["behavior"]["passed"])
            self.assertNotIn("let mut", (project / "blood/port.blood").read_text())
            ir = json.loads((project / ".blood-anything/ir.json").read_text())
            self.assertEqual(ir["ir_version"], 1)
            self.assertEqual(ir["units"][0]["key"], "app:double")
            self.assertEqual(ir["units"][0]["signature"]["return_type"], "i64")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["ir", str(project)]), 0)
            self.assertEqual(json.loads(buf.getvalue())["units"][0]["key"], "app:double")
            self.assertEqual(upgrade_report["stdlib"]["changes"], [])
            saved_push = ba.STDLIB_PROFILES["0.0.24"]["text_push_i64"]
            ba.STDLIB_PROFILES["0.0.24"]["text_push_i64"] = "std.text.old_push"
            try:
                changes = ba.stdlib_changes("0.0.24", "0.0.25")
                self.assertEqual(changes, [{"api": "text_push_i64", "recorded": "std.text.old_push", "current": "std.text.push_i64"}])
            finally:
                ba.STDLIB_PROFILES["0.0.24"]["text_push_i64"] = saved_push
            self.assertTrue((project / ".blood-anything/compatibility-report.json").exists())
            self.assertTrue((project / ".blood-anything/last-good/port.blood").exists())
            saved = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(saved["last_gate"]["seed"], 1)
            self.assertEqual(saved["last_gate"]["compiler"], ba.blood_version())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["upgrade", str(project), "--json"]), 0)
            self.assertTrue(json.loads(buf.getvalue())["behavior"]["passed"])
            broken = (
                "namespace blood_port\n\n"
                f"pub fn {fn_name}(x: i64) -> i64 {{\n"
                "    let mut out = x\n"
                "    out = out + x + 1\n"
                "    out\n"
                "}\n"
            )
            (project / "blood/port.blood").write_text(broken)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.cmd_upgrade(argparse.Namespace(project=str(project), repair=True, json=True, timeout=120, held_out=4, seed=1))
            self.assertEqual(code, 1)
            failed = json.loads(buf.getvalue())
            self.assertTrue(failed["preserved_previous"])
            self.assertFalse(failed["behavior"]["passed"])
            self.assertEqual((project / "blood/port.blood").read_text(), broken)

    def test_python_class_methods_record_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "class Calc:\n"
                "    def __init__(self):\n"
                "        self.base = 10\n\n"
                "    def bump(self, x: int) -> int:\n"
                "        self.base = self.base + x\n"
                "        return self.base\n\n"
                "    @staticmethod\n"
                "    def triple(x: int) -> int:\n"
                "        return x * 3\n\n"
                "    @classmethod\n"
                "    def pair_sum(cls, a: int, b: int) -> int:\n"
                "        return a + b\n\n"
                "class NeedsArgs:\n"
                "    def __init__(self, value: int):\n"
                "        self.value = value\n\n"
                "    def get(self) -> int:\n"
                "        return self.value\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            self.assertEqual(sorted(u["key"] for u in units), [
                "app:Calc.bump", "app:Calc.pair_sum", "app:Calc.triple", "app:NeedsArgs.get",
            ])
            self.assertIn("app:Calc.bump", [u["key"] for u in ba.scan_units(project)])
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:Calc.bump", "app:Calc.pair_sum", "app:Calc.triple", "app:NeedsArgs.get"])
            self.assertEqual(reasons, {})
            self.assertEqual(infos["app:Calc.bump"]["arg_types"], ["i64"])
            self.assertEqual(infos["app:Calc.bump"]["records"][0]["result"], 10 + infos["app:Calc.bump"]["records"][0]["args"][0])
            self.assertTrue(infos["app:Calc.bump"]["state_transitions"])
            self.assertEqual(infos["app:Calc.bump"]["state_transitions"][0]["before"], {"base": 10})
            self.assertEqual(infos["app:NeedsArgs.get"]["arg_types"], ["i64"])
            self.assertEqual(infos["app:NeedsArgs.get"]["records"][0]["result"], infos["app:NeedsArgs.get"]["records"][0]["args"][0])
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            bump = state["units"]["app:Calc.bump"]["blood_fn"]
            triple = state["units"]["app:Calc.triple"]["blood_fn"]
            pair = state["units"]["app:Calc.pair_sum"]["blood_fn"]
            needs = state["units"]["app:NeedsArgs.get"]["blood_fn"]
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\n"
                f"pub fn {bump}(x: i64) -> i64 {{\n    x + 10\n}}\n\n"
                f"pub fn {triple}(x: i64) -> i64 {{\n    x * 3\n}}\n\n"
                f"pub fn {pair}(a: i64, b: i64) -> i64 {{\n    a + b\n}}\n\n"
                f"pub fn {needs}(value: i64) -> i64 {{\n    value\n}}\n"
            )
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                bench_code = ba.cmd_bench(argparse.Namespace(project=str(project), unit="app:Calc.triple", runs=1, timeout=60, json=True, all=False, single_unit=True))
            self.assertEqual(bench_code, 0, buf.getvalue())
            self.assertIn('"speedup"', buf.getvalue())
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\n" + "\n\n".join(state["units"][key]["stub"] for key in sorted(state["units"])) + "\n"
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True, dry_run=True)), 0)
                report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:Calc.pair_sum", "app:Calc.triple"])
            self.assertIn("app:Calc.bump", report["skipped"])
            self.assertIn("app:NeedsArgs.get", report["skipped"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            port_text = (project / "blood/port.blood").read_text()
            bump_block = ba.extract_function(port_text, bump)
            self.assertIsNotNone(bump_block)
            manual_bump = f"pub fn {bump}(x: i64) -> i64 {{\n    x + 10\n}}"
            port_text = port_text.replace(bump_block, manual_bump)
            needs_block = ba.extract_function(port_text, needs)
            self.assertIsNotNone(needs_block)
            manual_needs = f"pub fn {needs}(value: i64) -> i64 {{\n    value\n}}"
            (project / "blood/port.blood").write_text(port_text.replace(needs_block, manual_needs))
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_list_comprehensions(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def double_squares(xs: list[int]) -> list[int]:\n    return [x * x for x in xs]\n\n"
                "def even_doubles(xs: list[int]) -> list[int]:\n    return [x * 2 for x in xs if x % 2 == 0]\n\n"
                "def countdown_list(n: int) -> list[int]:\n    return [i + 1 for i in range(n)]\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:countdown_list", "app:double_squares", "app:even_doubles"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_draft_translates_while_loops(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def sum_down(n: int) -> int:\n"
                "    total = 0\n"
                "    i = n\n"
                "    while i > 0:\n"
                "        total += i\n"
                "        i -= 1\n"
                "    return total\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            ba.prepare(project, state, units[0], infos[units[0]["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:sum_down"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_maps_record_gate_and_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def lookup(m: dict[str, int], key: str) -> int:\n    return m.get(key, -1)\n\n"
                "def make() -> dict[str, int]:\n    return {\"a\": 1, \"b\": 2}\n\n"
                "def clear() -> dict[str, int]:\n    return {}\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            self.assertEqual(infos["app:lookup"]["arg_types"], ["map<str, i64>", "str"])
            self.assertEqual(infos["app:make"]["return_type"], "map<str, i64>")
            self.assertEqual(infos["app:clear"]["return_type"], "map<str, i64>")
            port_text = (project / "blood/port.blood").read_text()
            self.assertIn("pub fn app_lookup(m: Map<str, i64>, key: str) -> i64", port_text)
            self.assertIn("Map.new<str, i64>()", port_text)
            ba.save_state(project, state)
            port = (
                "namespace blood_port\n\n"
                "pub fn app_lookup(m: Map<str, i64>, key: str) -> i64 {\n    if m.contains(key) {\n        m.get(key) ?? -1\n    } else {\n        -1\n    }\n}\n\n"
                "pub fn app_make() -> Map<str, i64> {\n    let out = Map.new<str, i64>()\n    out.insert(\"a\", 1)\n    out.insert(\"b\", 2)\n    out\n}\n\n"
                "pub fn app_clear() -> Map<str, i64> {\n    Map.new<str, i64>()\n}\n"
            )
            (project / "blood/port.blood").write_text(port)
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                bench_code = ba.cmd_bench(argparse.Namespace(project=str(project), unit="app:make", runs=1, timeout=60, json=True, all=False, single_unit=True))
            self.assertEqual(bench_code, 0, buf.getvalue())
            self.assertIn('"speedup"', buf.getvalue())
            stub_text = "namespace blood_port\n\n" + "\n\n".join(state["units"][key]["stub"] for key in sorted(state["units"])) + "\n"
            (project / "blood/port.blood").write_text(stub_text)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:clear", "app:lookup", "app:make"])
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=1), 0)

    def test_python_lists_record_draft_skip_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def total(xs: list[int]) -> int:\n    return sum(xs)\n\n"
                "def positives(xs: list[int]) -> list[int]:\n    return [x for x in xs if x > 0]\n\n"
                "def count(items: list[str], needle: str) -> int:\n    return sum(1 for x in items if x == needle)\n\n"
                "def zero() -> int:\n    return 0\n\n"
                "def nothing() -> list[int]:\n    return []\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            self.assertEqual(infos["app:total"]["arg_types"], ["list<i64>"])
            self.assertEqual(infos["app:positives"]["return_type"], "list<i64>")
            self.assertIn("pub fn app_total(xs: Vec<i64>) -> i64", (project / "blood/port.blood").read_text())
            self.assertIn("// stub", (project / "blood/port.blood").read_text())
            ba.save_state(project, state)
            port = (
                "namespace blood_port\n\n"
                "pub fn app_total(xs: Vec<i64>) -> i64 {\n    let total = 0\n    for x in xs {\n        total = total + x\n    }\n    total\n}\n\n"
                "pub fn app_positives(xs: Vec<i64>) -> Vec<i64> {\n    let out = Vec.new<i64>()\n    for x in xs {\n        if x > 0 {\n            out.push(x)\n        }\n    }\n    out\n}\n\n"
                "pub fn app_count(items: Vec<str>, needle: str) -> i64 {\n    let total = 0\n    for item in items {\n        if item == needle {\n            total = total + 1\n        }\n    }\n    total\n}\n\n"
                "pub fn app_zero() -> i64 {\n    0\n}\n\n"
                "pub fn app_nothing() -> Vec<i64> {\n    Vec.new<i64>()\n}\n"
            )
            (project / "blood/port.blood").write_text(port)
            self.assertEqual(ba.run_gate(project, state, held_out=6, seed=2), 0)

    def test_contracts_applies_requires_and_ensures(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a: i64, b: i64) -> i64 {\n    a + b\n}\n")
            (project / ".blood-anything/contracts.json").write_text(json.dumps({"app:add": {"requires": ["a >= -100"], "ensures": ["r == a + b"]}}))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_contracts(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(report["applied"], ["app:add"])
            self.assertEqual(report["tool_version"], ba.__version__)
            port_text = (project / "blood/port.blood").read_text()
            self.assertIn("requires a >= -100", port_text)
            self.assertIn("ensures { r => r == a + b }", port_text)
            self.assertIsNotNone(ba.extract_function(port_text, "app_add"))
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_contracts(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual((project / "blood/port.blood").read_text().count("requires a >="), 1)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_transfuse_only_filters_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def add(a: int, b: int) -> int:\n    return a + b\n\n"
                "def mul(a: int, b: int) -> int:\n    return a * b\n"
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only="app:add"))
            self.assertEqual(code, 0)
            self.assertIn("prepared 1 units", buf.getvalue())
            self.assertEqual(sorted(ba.load_state(project)["units"]), ["app:add"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=30, only="app:add"))
            self.assertEqual(code, 0)
            self.assertEqual(sorted(ba.load_state(project)["units"]), ["app:add"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None))
            self.assertEqual(code, 0)
            self.assertEqual(sorted(ba.load_state(project)["units"]), ["app:add", "app:mul"])
            with self.assertRaises(SystemExit) as ctx:
                with contextlib.redirect_stdout(io.StringIO()):
                    ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only="app:missing"))
            self.assertIn("no recordable unit matched --only app:missing", str(ctx.exception))

    def test_ir_includes_compiler_and_last_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None))
            state = ba.load_state(project)
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\npub fn app_add(a: int, b: int) -> i64 {\n    a + b\n}\n".replace("a: int, b: int", "a: i64, b: i64")
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.run_gate(project, state, held_out=2, seed=1), 0)
            saved = ba.load_state(project)
            ir = json.loads((project / ".blood-anything/ir.json").read_text())
            self.assertEqual(ir["compiler"], saved["compiler"])
            self.assertEqual(ir["last_gate"]["seed"], 1)
            self.assertEqual(ir["last_gate"]["held_out"], 2)

    def test_ir_reports_skipped_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def ok(a: int) -> int:\n    return a\n\n"
                "def var(*args: int):\n    return object()\n"
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            state = ba.load_state(project)
            self.assertEqual(state["skipped"].get("app:var"), "no JSON-serializable calls")
            ir = ba.build_ir(state)
            self.assertEqual(ir["skipped"].get("app:var"), "no JSON-serializable calls")
            self.assertEqual([unit["key"] for unit in ir["units"]], ["app:ok"])

    def test_inputs_file_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "cases.json").write_text("[1, 2]")
            with self.assertRaises(SystemExit) as ctx:
                ba.load_extra(project, "cases.json")
            self.assertIn("JSON object", str(ctx.exception))
            (project / "cases.json").write_text("{not json")
            with self.assertRaises(SystemExit) as ctx:
                ba.load_extra(project, "cases.json")
            self.assertIn("not valid JSON", str(ctx.exception))
            (project / "cases.json").write_text('{"app:f": [[1], "x"]}')
            with self.assertRaises(SystemExit) as ctx:
                ba.load_extra(project, "cases.json")
            self.assertIn("argument lists", str(ctx.exception))
            (project / "cases.json").write_text('{"app:f": [[1, 2], [3, 4]]}')
            self.assertEqual(ba.load_extra(project, "cases.json"), {"app:f": [[1, 2], [3, 4]]})

    def test_context_unit_filters_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["context", str(project), "--unit", "app:add"]), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["units"]), ["app:add"])

    def test_context_summary_omits_unit_details(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["context", str(project), "--summary"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertNotIn("units", payload)
            self.assertIn("coverage", payload)
            self.assertEqual(payload["confidence"], "unverified")

    def test_context_reports_backend_and_matches_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            payload = ba.context_payload(project.resolve())
            self.assertEqual(payload["units"]["app:add"]["backend"], "python")
            self.assertIn("compiler", payload)
            self.assertIn("last_gate", payload)
            self.assertEqual(payload["confidence"], "unverified")
            self.assertEqual(payload["rules"], [])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["context", str(project)]), 0)
            self.assertEqual(json.loads(buf.getvalue()), payload)

    def test_load_state_rejects_corrupt_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            state_path = project / ".blood-anything/state.json"
            state_path.parent.mkdir(parents=True)
            state_path.write_text("{broken")
            with self.assertRaises(SystemExit) as ctx:
                ba.load_state(project)
            self.assertIn("not valid JSON", str(ctx.exception))
            state_path.write_text("[1, 2]")
            with self.assertRaises(SystemExit) as ctx:
                ba.load_state(project)
            self.assertIn("JSON object", str(ctx.exception))

    def test_transfuse_json_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None, json=True))
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["prepared"], 1)
            self.assertEqual(payload["recorded"], 1)
            self.assertEqual(payload["skipped"], {})
            self.assertEqual(payload["tool_version"], ba.__version__)
            self.assertTrue(payload["port"].endswith("blood/port.blood"))

    def test_doctor_human_output_prints_tool_version(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ba.cmd_doctor(argparse.Namespace(json=False))
        self.assertIn(rc, (0, 1))
        self.assertIn(f"blood-anything: {ba.__version__}", buf.getvalue())

    def test_doctor_platform_field(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(ba.main(["doctor", "--json"]), 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["platform"], sys.platform)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(ba.main(["doctor"]), 0)
        self.assertIn("platform: " + sys.platform, buf.getvalue())

    def test_doctor_json_output(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ba.cmd_doctor(argparse.Namespace(json=True))
        payload = json.loads(buf.getvalue())
        self.assertEqual(rc, 0 if payload["compiler"]["supported"] else 1)
        self.assertTrue(payload["blood"])
        self.assertTrue(payload["version"])
        self.assertTrue(payload["python"])
        self.assertIn("git", payload)
        self.assertEqual(payload["tool_version"], ba.__version__)
        self.assertIn("compiler", payload)
        self.assertIn("supported", payload["compiler"])

    def test_doctor_reports_language_toolchains(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ba.cmd_doctor(argparse.Namespace(json=True))
        payload = json.loads(buf.getvalue())
        self.assertEqual(rc, 0 if payload["compiler"]["supported"] else 1)
        toolchains = payload["toolchains"]
        for name in ("python", "javascript", "typescript", "go", "c", "cpp", "rust", "ruby", "java", "bash", "lua", "perl"):
            self.assertIn(name, toolchains)
            self.assertIn("path", toolchains[name])
        self.assertEqual(toolchains["python"]["path"], sys.executable)

    def test_bleed_json_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = ba.cmd_bleed(argparse.Namespace(project=str(project), unit="app:add", inputs=None, adapter=None, refresh=False, timeout=30, json=True))
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["key"], "app:add")
            self.assertGreaterEqual(payload["cases"], 1)
            self.assertEqual(payload["tool_version"], ba.__version__)
            self.assertTrue(payload["port"].endswith("blood/port.blood"))
            self.assertTrue((project / "blood/port.blood").exists())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = ba.cmd_bleed(argparse.Namespace(project=str(project), unit="app:add", inputs=None, adapter=None, refresh=False, timeout=30, json=True))
            self.assertEqual(rc, 0)
            self.assertTrue(json.loads(buf.getvalue())["already_prepared"])

    def test_status_strict_fails_on_stubs(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["status", str(project), "--strict"]), 1)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a: i64, b: i64) -> i64 {\n    a + b\n}\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["status", str(project), "--strict"]), 0)

    def test_status_unit_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\ndef sub(a: int, b: int) -> int:\n    return a - b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["status", str(project), "--unit", "app:add", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual([row["key"] for row in payload["units"]], ["app:add"])

    def test_status_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\ndef sub(a: int, b: int) -> int:\n    return a - b\n")
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a0: i64, a1: i64) -> i64 {\n    a0 + a1\n}\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_status(argparse.Namespace(project=str(project), json=True)), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["schema"], ba.SCHEMA)
            self.assertEqual(payload["stale"], [])
            self.assertEqual(payload["skipped"], {})
            self.assertEqual(payload["summary"]["total"], 2)
            self.assertEqual(payload["summary"]["ported"], 1)
            self.assertEqual(payload["summary"]["missing"], 1)
            self.assertEqual(payload["project"], str(project.resolve()))
            self.assertEqual(payload["tool_version"], ba.__version__)
            self.assertEqual(payload["backend_version"], ba.BLOOD_BACKEND_VERSION)
            self.assertIn("compiler", payload)
            marks = {row["key"]: row["status"] for row in payload["units"]}
            self.assertEqual(marks, {"app:add": "ported", "app:sub": "missing"})
            add = next(row for row in payload["units"] if row["key"] == "app:add")
            self.assertEqual(add["backend"], "python")
            self.assertEqual(add["file"], "app.py")
            self.assertFalse(add["stale"])

    def test_coverage_counts_adapter_units(self):
        adapter_src = """#!/usr/bin/env python3
import json
import sys

if sys.argv[1] == "list":
    print(json.dumps({"units": [
        {"key": "app:sum", "module": "app", "func": "sum", "file": "app.rb", "params": [{"name": "a", "type": "i64"}, {"name": "b", "type": "i64"}], "returns": "i64"},
        {"key": "app:weird", "module": "app", "func": "weird", "file": "app.rb", "params": [{"name": "x", "type": "option<i64>"}], "returns": "i64"},
    ]}))
else:
    for line in sys.stdin:
        req = json.loads(line)
        a, b = req["args"]
        print(json.dumps({"id": req["id"], "ok": True, "value": a + b}))
"""
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            adapter = project / ".blood-anything/adapter"
            adapter.parent.mkdir(parents=True)
            adapter.write_text(adapter_src)
            adapter.chmod(0o755)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            payload = ba.coverage_payload(project)
            self.assertEqual(payload["discovered"], 2)
            self.assertEqual(payload["recorded_in_scan"], 1)
            self.assertEqual(payload["percent"], 50.0)
            rows = {row["key"]: row for row in payload["units"]}
            self.assertEqual(rows["app:sum"]["language"], "adapter")
            self.assertEqual(rows["app:weird"]["language"], "adapter")

    def test_coverage_fail_under_threshold(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\ndef sub(a: int, b: int) -> int:\n    return a - b\n")
            state = ba.new_state("transfuse")
            unit = ba.discover_units(project)[0]
            infos, _ = ba.record_python_units(project, [unit], {}, 30)
            ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            buf = io.StringIO()
            err = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
                code = ba.cmd_coverage(argparse.Namespace(project=str(project), json=True, fail_under=60))
            self.assertEqual(code, 1)
            self.assertIn("below required 60", err.getvalue())
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_coverage(argparse.Namespace(project=str(project), json=True, fail_under=50)), 0)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_coverage(argparse.Namespace(project=str(project), json=True)), 0)

    def test_bridge_exports_f64_bool_and_unit_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def add(a: int, b: int) -> int:\n    return a + b\n\n"
                "def scale(x: float) -> float:\n    return x * 2.0\n\n"
                "def negate(x: bool) -> bool:\n    return not x\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\n"
                "pub fn app_add(a0: i64, a1: i64) -> i64 {\n    a0 + a1\n}\n\n"
                "pub fn app_scale(a0: f64) -> f64 {\n    a0 * 2.0\n}\n\n"
                "pub fn app_negate(a0: bool) -> bool {\n    !a0\n}\n"
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.cmd_bridge(argparse.Namespace(project=str(project), json=True, timeout=120, unit="app:add"))
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(buf.getvalue())["exported"], ["app_add"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.cmd_bridge(argparse.Namespace(project=str(project), json=True, timeout=120, unit=None))
            self.assertEqual(code, 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["exported"]), ["app_add", "app_negate", "app_scale"])
            spec = importlib.util.spec_from_file_location("bridge_multi", report["module"])
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.assertEqual(module.app_add(2, 3), 5)
            self.assertAlmostEqual(module.app_scale(1.25), 2.5)
            self.assertFalse(module.app_negate(True))

    def test_bridge_skips_units_with_needs_or_fails_clauses(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def ok(a: int) -> int:\n    return a\n")
            state = ba.new_state("transfuse")
            unit = ba.discover_units(project)[0]
            infos, _ = ba.record_python_units(project, [unit], {}, 30)
            ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\n"
                "pub fn app_ok(a: i64) -> i64 needs { std.sys.Stdio } {\n    a\n}\n"
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.cmd_bridge(argparse.Namespace(project=str(project), json=True, timeout=60, unit=None))
            report = json.loads(buf.getvalue())
            self.assertEqual(code, 1)
            self.assertFalse(report["built"])
            self.assertIn("needs or fails", report["skipped"]["app:ok"])

    def test_bridge_exports_c_host_header(self):
        compiler = shutil.which("cc") or shutil.which("gcc")
        if not compiler:
            self.skipTest("C compiler not found")
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def add(a: int, b: int) -> int:\n    return a + b\n\n"
                "def trim_text(text: str) -> str:\n    return text.strip()\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\n"
                "pub fn app_add(a: i64, b: i64) -> i64 {\n    a + b\n}\n\n"
                "pub fn app_trim_text(text: str) -> str {\n    text.trim().clone()\n}\n"
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.cmd_bridge(argparse.Namespace(project=str(project), json=True, timeout=120, unit=None))
            self.assertEqual(code, 0, buf.getvalue())
            report = json.loads(buf.getvalue())
            library = Path(report["library"])
            artifact = project / ".blood-anything"
            host_source = artifact / "host.c"
            host_source.write_text(
                "#include <stdint.h>\n"
                "#include <stdio.h>\n"
                "#include <string.h>\n"
                '#include "bridge.h"\n'
                "int main(void) {\n"
                '    if (ba_app_add(20, 22) != 42) return 1;\n'
                "    uint8_t out[64];\n"
                '    int64_t n = ba_app_trim_text((const uint8_t *)"  hi  ", 6, out, sizeof out);\n'
                '    if (n != 2 || memcmp(out, "hi", 2) != 0) return 2;\n'
                '    puts("c-host-ok");\n'
                "    return 0;\n"
                "}\n"
            )
            binary = artifact / "host"
            build = subprocess.run(
                [compiler, str(host_source), "-I", str(artifact), str(library), f"-Wl,-rpath,{artifact}", "-o", str(binary)],
                capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            run = subprocess.run([str(binary)], capture_output=True, text=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertEqual(run.stdout.strip(), "c-host-ok")

    def test_bridge_exports_strings(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def trim_text(text: str) -> str:\n    return text.strip()\n\n"
                "def text_len(text: str) -> int:\n    return len(text)\n\n"
                "def label(text: str, count: int) -> str:\n    return text + str(count)\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            port = (
                "namespace blood_port\n\n"
                "pub fn app_trim_text(text: str) -> str {\n    text.trim().clone()\n}\n\n"
                "pub fn app_text_len(text: str) -> i64 {\n    text.len().to_i64()\n}\n\n"
                "pub fn app_label(text: str, count: i64) -> str {\n    let out = text.clone()\n    std.text.push_i64(mut out, count)\n    out\n}\n"
            )
            (project / "blood/port.blood").write_text(port)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.cmd_bridge(argparse.Namespace(project=str(project), json=True, timeout=120, unit=None))
            self.assertEqual(code, 0, buf.getvalue())
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["exported"]), ["app_label", "app_text_len", "app_trim_text"])
            spec = importlib.util.spec_from_file_location("bridge_strings", report["module"])
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.assertEqual(module.app_trim_text("  hello  "), "hello")
            self.assertEqual(module.app_trim_text(""), "")
            self.assertEqual(module.app_text_len("hello"), 5)
            self.assertEqual(module.app_label("n=", 42), "n=42")
            self.assertEqual(module.app_trim_text("x" * 300).__len__(), 300)

    def test_bridge_exports_numeric_lists(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def double_all(values: list[int]) -> list[int]:\n    return [v * 2 for v in values]\n\n"
                "def total(values: list[int]) -> int:\n    return sum(values)\n\n"
                "def scale_all(values: list[float]) -> list[float]:\n    return [v * 0.5 for v in values]\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            port = (
                "namespace blood_port\n\n"
                "pub fn app_double_all(values: Vec<i64>) -> Vec<i64> {\n    let out = Vec.new<i64>()\n    for v in values {\n        out.push(v * 2)\n    }\n    out\n}\n\n"
                "pub fn app_total(values: Vec<i64>) -> i64 {\n    let total = 0\n    for v in values {\n        total = total + v\n    }\n    total\n}\n\n"
                "pub fn app_scale_all(values: Vec<f64>) -> Vec<f64> {\n    let out = Vec.new<f64>()\n    for v in values {\n        out.push(v * 0.5)\n    }\n    out\n}\n"
            )
            (project / "blood/port.blood").write_text(port)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.cmd_bridge(argparse.Namespace(project=str(project), json=True, timeout=120, unit=None))
            self.assertEqual(code, 0, buf.getvalue())
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["exported"]), ["app_double_all", "app_scale_all", "app_total"])
            self.assertEqual(report["skipped"], {})
            spec = importlib.util.spec_from_file_location("bridge_lists", report["module"])
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.assertEqual(module.app_double_all([1, 2, 3]), [2, 4, 6])
            self.assertEqual(module.app_double_all([]), [])
            self.assertEqual(module.app_total([1, 2, 3]), 6)
            self.assertEqual(module.app_total([]), 0)
            self.assertEqual(module.app_scale_all([2.0, 4.0, 6.0]), [1.0, 2.0, 3.0])
            self.assertEqual(len(module.app_double_all(list(range(300)))), 300)

    def test_bridge_exports_map_returns(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def add_fee(prices: dict[str, int], fee: int) -> dict[str, int]:\n"
                "    out = {}\n"
                "    for key in prices:\n"
                "        out[key] = prices[key] + fee\n"
                "    return out\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\n"
                "pub fn app_add_fee(prices: Map<str, i64>, fee: i64) -> Map<str, i64> {\n"
                "    let out = Map.new<str, i64>()\n"
                "    for key in prices.keys() {\n"
                "        let value = prices.get(key.clone()) ?? 0\n"
                "        out.insert(key.clone(), value + fee)\n"
                "    }\n"
                "    out\n"
                "}\n"
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.cmd_bridge(argparse.Namespace(project=str(project), json=True, timeout=120, unit=None))
            self.assertEqual(code, 0, buf.getvalue())
            report = json.loads(buf.getvalue())
            self.assertEqual(report["exported"], ["app_add_fee"])
            spec = importlib.util.spec_from_file_location("bridge_map_ret", report["module"])
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.assertEqual(module.app_add_fee({"a": 1, "b": 2}, 10), {"a": 11, "b": 12})
            self.assertEqual(module.app_add_fee({}, 5), {})
            self.assertEqual(module.app_add_fee({"": 5}, 1), {"": 6})
            big = "k" * 300
            self.assertEqual(module.app_add_fee({big: 1}, 1), {big: 2})

    def test_bridge_exports_map_arguments(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def get_price(prices: dict[str, int], key: str, default: int) -> int:\n"
                "    return prices.get(key, default)\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\n"
                "pub fn app_get_price(prices: Map<str, i64>, key: str, default: i64) -> i64 {\n"
                "    prices.get(key) ?? default\n"
                "}\n"
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.cmd_bridge(argparse.Namespace(project=str(project), json=True, timeout=120, unit=None))
            self.assertEqual(code, 0, buf.getvalue())
            report = json.loads(buf.getvalue())
            self.assertEqual(report["exported"], ["app_get_price"])
            spec = importlib.util.spec_from_file_location("bridge_maps", report["module"])
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.assertEqual(module.app_get_price({"a": 1, "b": 2}, "b", 0), 2)
            self.assertEqual(module.app_get_price({}, "a", 9), 9)
            self.assertEqual(module.app_get_price({"": 5}, "", 0), 5)

    def test_bridge_exports_string_list_returns(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def shout_all(parts: list[str]) -> list[str]:\n"
                "    out = []\n"
                "    for part in parts:\n"
                "        out.append(part.upper())\n"
                "    return out\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\n"
                "pub fn app_shout_all(parts: Vec<str>) -> Vec<str> {\n"
                "    let out = Vec.new<str>()\n"
                "    for part in parts {\n"
                "        out.push(part.upper())\n"
                "    }\n"
                "    out\n"
                "}\n"
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.cmd_bridge(argparse.Namespace(project=str(project), json=True, timeout=120, unit=None))
            self.assertEqual(code, 0, buf.getvalue())
            report = json.loads(buf.getvalue())
            self.assertEqual(report["exported"], ["app_shout_all"])
            spec = importlib.util.spec_from_file_location("bridge_strlist_ret", report["module"])
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.assertEqual(module.app_shout_all(["ab", "c"]), ["AB", "C"])
            self.assertEqual(module.app_shout_all([]), [])
            self.assertEqual(module.app_shout_all(["", "xyz"]), ["", "XYZ"])
            self.assertEqual(module.app_shout_all(["x" * 300, "y"]), ["X" * 300, "Y"])

    def test_bridge_exports_string_lists(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def total_len(parts: list[str]) -> int:\n"
                "    total = 0\n"
                "    for part in parts:\n"
                "        total += len(part)\n"
                "    return total\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\n"
                "pub fn app_total_len(parts: Vec<str>) -> i64 {\n"
                "    let total = 0\n"
                "    for part in parts {\n"
                "        total = total + part.len().to_i64()\n"
                "    }\n"
                "    total\n"
                "}\n"
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.cmd_bridge(argparse.Namespace(project=str(project), json=True, timeout=120, unit=None))
            self.assertEqual(code, 0, buf.getvalue())
            report = json.loads(buf.getvalue())
            self.assertEqual(report["exported"], ["app_total_len"])
            spec = importlib.util.spec_from_file_location("bridge_strlists", report["module"])
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.assertEqual(module.app_total_len(["ab", "cde"]), 5)
            self.assertEqual(module.app_total_len([]), 0)
            self.assertEqual(module.app_total_len(["", "xyz"]), 3)

    def test_bridge_exports_bool_lists(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def invert(values: list[bool]) -> list[bool]:\n    return [not v for v in values]\n")
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            ba.prepare(project, state, units[0], infos[units[0]["key"]])
            ba.save_state(project, state)
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\n"
                "pub fn app_invert(values: Vec<bool>) -> Vec<bool> {\n"
                "    let out = Vec.new<bool>()\n"
                "    for v in values {\n        out.push(!v)\n    }\n    out\n}\n"
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.cmd_bridge(argparse.Namespace(project=str(project), json=True, timeout=120, unit=None))
            self.assertEqual(code, 0, buf.getvalue())
            report = json.loads(buf.getvalue())
            spec = importlib.util.spec_from_file_location("bridge_bool_lists", report["module"])
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.assertEqual(module.app_invert([True, False, True]), [False, True, False])
            self.assertEqual(module.app_invert([]), [])

    def test_coverage_stale_lists_changed_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a - b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["coverage", str(project), "--stale", "--json"]), 0)
            self.assertEqual(json.loads(buf.getvalue())["stale"], ["app:add"])

    def test_fuzz_journal_appends_json_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a0: i64, a1: i64) -> i64 {\n    a0 + a1\n}\n")
            journal = project / "fuzz.jsonl"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["fuzz", str(project), "--cases", "2", "--seed", "1", "--journal", str(journal), "--json"]), 0)
            entry = json.loads(journal.read_text().splitlines()[0])
            self.assertTrue(entry["passed"])
            self.assertEqual(entry["cases"], 2)

    def test_audit_strict_fails_on_warnings_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["audit", str(project)]), 0)
                self.assertEqual(ba.main(["audit", str(project), "--strict"]), 1)
            out = project / "audit.json"
            with contextlib.redirect_stdout(io.StringIO()):
                ba.main(["audit", str(project), "--out", str(out)])
            self.assertIn("findings", json.loads(out.read_text()))

    def test_verifier_detects_state_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["verifier", str(project), "--json"]), 0)
            state_path = project / ".blood-anything/state.json"
            state = json.loads(state_path.read_text())
            state["units"]["app:add"]["arg_types"] = []
            state_path.write_text(json.dumps(state))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["verifier", str(project), "--json"]), 1)
            self.assertIn("arg_types", [item["code"] for item in json.loads(buf.getvalue())["findings"]])

    def test_audit_command_reports_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["audit", str(project), "--json"]), 1)
            payload = json.loads(buf.getvalue())
            self.assertGreater(payload["summary"]["errors"], 0)
            self.assertIn("unported", [item["code"] for item in payload["findings"]])

    def test_obligations_check_validates_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def clamp(x: int, low: int, high: int) -> int:\n    return max(low, min(x, high))\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            state_dir = project / ".blood-anything"
            (state_dir / "contracts.json").write_text(json.dumps({"app:clamp": {"requires": "low <= high"}}))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["obligations", str(project), "--check", "--json"]), 0)
            (state_dir / "contracts.json").write_text(json.dumps({"app:missing": {"requires": "x > 0"}}))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["obligations", str(project), "--check", "--json"]), 1)
            self.assertEqual(json.loads(buf.getvalue())["check"]["missing_units"], ["app:missing"])

    def test_obligations_command_lists_contracts(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            state_dir = project / ".blood-anything"
            state_dir.mkdir()
            (state_dir / "contracts.json").write_text(json.dumps({"app:clamp": {"requires": "low <= high", "ensures": ["r >= low"]}}))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["obligations", str(project), "--json"]), 0)
            rows = json.loads(buf.getvalue())["obligations"]
            self.assertEqual(rows[0]["unit"], "app:clamp")
            self.assertEqual(rows[0]["ensures"], ["r >= low"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["obligations", str(project)]), 0)
            self.assertIn("app:clamp: 1 requires, 1 ensures", buf.getvalue())

    def test_coverage_missing_lists_unrecorded_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            with (project / "app.py").open("a") as handle:
                handle.write("\ndef extra(x: int) -> int:\n    return x\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["coverage", str(project), "--missing", "--json"]), 0)
            self.assertIn("app:extra", json.loads(buf.getvalue())["missing"])

    def test_coverage_skipped_lists_reasons(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            state_path = project / ".blood-anything/state.json"
            state = json.loads(state_path.read_text())
            state["skipped"] = {"app:later": "async functions are not recorded"}
            state_path.write_text(json.dumps(state))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["coverage", str(project), "--skipped", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["skipped"]["app:later"], "async functions are not recorded")

    def test_ci_check_detects_stale_workflow(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["ci", str(project), "--check"]), 1)
                self.assertEqual(ba.main(["ci", str(project), "--write"]), 0)
                self.assertEqual(ba.main(["ci", str(project), "--check"]), 0)
            workflow = project / ".github/workflows/blood-anything.yml"
            workflow.write_text("stale\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["ci", str(project), "--check"]), 1)

    def test_cases_sort_by_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def risky(x: int) -> int:\n    if x == 0:\n        raise ValueError('zero')\n    return x\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["cases", str(project), "--sort", "errors", "--json"]), 0)
            self.assertEqual(json.loads(buf.getvalue())["sort"], "errors")

    def test_map_limit_caps_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\ndef sub(a: int, b: int) -> int:\n    return a - b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["map", str(project), "--limit", "1", "--json"]), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["units"]), 1)

    def test_analyze_sort_by_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def zeta(x: int) -> int:\n    return x\n\ndef alpha(x: int) -> int:\n    return x\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["analyze", str(project), "--sort", "key", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual([row["key"] for row in payload["units"]], ["app:alpha", "app:zeta"])
            self.assertEqual(payload["sort"], "key")

    def test_diff_category_filters_diagnostics(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a0: i64, a1: i64) -> i64 {\n    a0 - a1\n}\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                ba.main(["diff", str(project), "--category", "syntax", "--json"])
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["category"], "syntax")
            self.assertTrue(all(item.get("category") == "syntax" for item in payload["diagnostics"]))

    def test_coverage_files_lists_per_file_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["coverage", str(project), "--files", "--json"]), 0)
            self.assertEqual(json.loads(buf.getvalue())["files"]["app.py"]["recorded"], 1)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["coverage", str(project), "--files"]), 0)
            self.assertIn("1/1", buf.getvalue())

    def test_projects_language_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            child = folder / "alpha"
            child.mkdir()
            (child / "app.py").write_text("def f(x: int) -> int:\n    return x\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["projects", str(folder), "--language", "python", "--json"]), 0)
            self.assertEqual([row["name"] for row in json.loads(buf.getvalue())["projects"]], ["alpha"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["projects", str(folder), "--language", "ruby", "--json"]), 0)
            self.assertEqual(json.loads(buf.getvalue())["projects"], [])

    def test_projects_min_units_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            small = folder / "small"
            small.mkdir()
            (small / "app.py").write_text("def f(x: int) -> int:\n    return x\n")
            large = folder / "large"
            large.mkdir()
            (large / "app.py").write_text("def f(x: int) -> int:\n    return x\n\ndef g(x: int) -> int:\n    return x + 1\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["projects", str(folder), "--min-units", "2", "--json"]), 0)
            self.assertEqual([row["name"] for row in json.loads(buf.getvalue())["projects"]], ["large"])

    def test_status_sort_by_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def safe(x: int) -> int:\n    return x\n\ndef risky(x: int) -> int:\n    if x == 0:\n        raise ValueError('zero')\n    return x\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["status", str(project), "--sort", "errors", "--json"]), 0)
            rows = json.loads(buf.getvalue())["units"]
            self.assertEqual(rows[0]["key"], "app:risky")
            self.assertGreaterEqual(rows[0]["errors"], rows[1]["errors"])

    def test_history_out_writes_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            target = project / "history.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["history", str(project), "--out", str(target)]), 0)
            self.assertIn("history", json.loads(target.read_text()))

    def test_shadow_alias_runs_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["shadow", str(project), "--json"]), 0)
            self.assertFalse(json.loads(buf.getvalue())["changed"])

    def test_draft_limit_caps_drafted_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\ndef sub(a: int, b: int) -> int:\n    return a - b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["draft", str(project), "--dry-run", "--limit", "1", "--json"]), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["drafted"]), 1)

    def test_scan_async_only_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\nasync def later(a: int) -> int:\n    return a\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["scan", str(project), "--async-only", "--json"]), 0)
            units = json.loads(buf.getvalue())["units"]
            self.assertTrue(units)
            self.assertTrue(all(unit.get("async") for unit in units))

    def test_log_out_writes_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            target = project / "log.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["log", str(project), "--out", str(target)]), 0)
            self.assertIn("entries", json.loads(target.read_text()))

    def test_canary_flags_constant_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def one(x: int) -> int:\n    return 1\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["canary", str(project), "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["units"][0]["status"], "weak")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["canary", str(project), "--strict"]), 1)

    def test_mcp_verifier_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            text, failed = ba.mcp_tool_call("verifier", {"project": str(project)}, project)
            self.assertFalse(failed)
            self.assertTrue(json.loads(text)["ok"])

    def test_mcp_canary_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            text, failed = ba.mcp_tool_call("canary", {"project": str(project)}, project)
            self.assertFalse(failed)
            self.assertIn("units", json.loads(text))

    def test_mcp_transfuse_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            text, failed = ba.mcp_tool_call("transfuse", {"project": str(project)}, project)
            self.assertFalse(failed)
            self.assertTrue((project / ".blood-anything/state.json").exists())

    def test_diff_write_known_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a0: i64, a1: i64) -> i64 {\n    a0 - a1\n}\n")
            known = project / "known.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["diff", str(project), "--write-known-failures", str(known), "--json"]), 1)
            data = json.loads(known.read_text())
            self.assertIsInstance(data, list)
            self.assertTrue(data)

    def test_diff_known_failures_suppresses_known(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a0: i64, a1: i64) -> i64 {\n    a0 - a1\n}\n")
            known = project / "known.json"
            with contextlib.redirect_stdout(io.StringIO()):
                ba.main(["diff", str(project), "--write-known-failures", str(known), "--json"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["diff", str(project), "--known-failures", str(known), "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["failures"], [])
            self.assertGreater(payload["known_matches"], 0)

    def test_confidence_units_includes_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["confidence", str(project), "--units", "--json"]), 0)
            self.assertEqual(json.loads(buf.getvalue())["units"][0]["key"], "app:add")

    def test_map_open_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["map", str(project), "--open", "--json"]), 0)
            rows = json.loads(buf.getvalue())["units"]
            self.assertTrue(rows)
            self.assertTrue(all(row["status"] != "ported" for row in rows))

    def test_map_search_filters_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\ndef sub(a: int, b: int) -> int:\n    return a - b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["map", str(project), "--search", "sub", "--json"]), 0)
            self.assertEqual([row["key"] for row in json.loads(buf.getvalue())["units"]], ["app:sub"])

    def test_status_stale_only_filters_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a - b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["status", str(project), "--stale-only", "--json"]), 0)
            self.assertEqual([row["key"] for row in json.loads(buf.getvalue())["units"]], ["app:add"])

    def test_contract_diff_lists_changed_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            manifest = project / "manifest.json"
            with contextlib.redirect_stdout(io.StringIO()):
                ba.main(["contract", str(project), "--out", str(manifest)])
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a - b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["contract", str(project), "--diff", str(manifest), "--json"]), 1)
            self.assertEqual(json.loads(buf.getvalue())["diff"]["changed"], ["app.py"])

    def test_coverage_recorded_lists_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["coverage", str(project), "--recorded", "--json"]), 0)
            self.assertEqual(json.loads(buf.getvalue())["recorded"], ["app:add"])

    def test_cases_result_type_filters_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["cases", str(project), "--result-type", "i64", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(sorted(payload["units"]), ["app:add"])
            self.assertTrue(all(record["result_type"] == "i64" for record in payload["units"]["app:add"]["records"]))

    def test_languages_check_reports_toolchains(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(ba.main(["languages", "--check", "--json"]), 0)
        payload = json.loads(buf.getvalue())
        for row in payload["builtin"]:
            self.assertIn("available", row)
            self.assertIsInstance(row["available"], bool)
            self.assertIn("toolchain", row)
        python_row = next(row for row in payload["builtin"] if row["name"] == "python")
        self.assertTrue(python_row["available"])
        summary = payload["toolchain_summary"]
        self.assertEqual(set(summary["available"]) | set(summary["missing"]), {row["name"] for row in payload["builtin"]})
        self.assertFalse(set(summary["available"]) & set(summary["missing"]))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(ba.main(["languages", "--check", "--language", "rust"]), 0)
        self.assertIn("built-in rustc harness", buf.getvalue())

    def test_languages_check_summary_respects_filters(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(ba.main(["languages", "--check", "--language", "rust", "--json"]), 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual([row["name"] for row in payload["builtin"]], ["rust"])
        self.assertEqual(payload["toolchain_summary"]["available"] + payload["toolchain_summary"]["missing"], ["rust"])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(ba.main(["languages", "--check", "--ext", ".lua", "--json"]), 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual([row["name"] for row in payload["builtin"]], ["lua"])
        self.assertEqual(payload["toolchain_summary"]["available"] + payload["toolchain_summary"]["missing"], ["lua"])

    def test_languages_check_human_summary_line(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(ba.main(["languages", "--check", "--language", "rust"]), 0)
        self.assertTrue(any(line.startswith("toolchains: ") and "available" in line for line in buf.getvalue().splitlines()))

    def test_languages_ext_filter(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(ba.main(["languages", "--ext", ".ts", "--json"]), 0)
        self.assertEqual([row["name"] for row in json.loads(buf.getvalue())["builtin"]], ["typescript"])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(ba.main(["languages", "--ext", "py", "--json"]), 0)
        self.assertEqual([row["name"] for row in json.loads(buf.getvalue())["builtin"]], ["python"])

    def test_audit_summary_only_omits_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["audit", str(project), "--summary-only", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertGreaterEqual(payload["summary"]["findings"], 1)
            self.assertNotIn("findings", payload)

    def test_obligations_filter_matches_unit(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            state_dir = project / ".blood-anything"
            state_dir.mkdir()
            (state_dir / "contracts.json").write_text(json.dumps({"app:clamp": {"requires": "x >= 0"}, "app:clamp2": {"ensures": "r >= 0"}}))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["obligations", str(project), "--filter", "clamp2", "--json"]), 0)
            self.assertEqual([row["unit"] for row in json.loads(buf.getvalue())["obligations"]], ["app:clamp2"])

    def test_log_event_filters_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            state_path = project / ".blood-anything/state.json"
            state = json.loads(state_path.read_text())
            state["gate_history"] = [{"seed": 0, "held_out": 8, "tool_version": "test", "tests": "ok"}]
            state_path.write_text(json.dumps(state))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["log", str(project), "--event", "gate_passed", "--json"]), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["entries"]), 1)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["log", str(project), "--event", "other", "--json"]), 0)
            self.assertEqual(json.loads(buf.getvalue())["entries"], [])

    def test_history_count_prints_number(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            state_path = project / ".blood-anything/state.json"
            state = json.loads(state_path.read_text())
            state["gate_history"] = [{"seed": 0}, {"seed": 1}]
            state_path.write_text(json.dumps(state))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["history", str(project), "--count"]), 0)
            self.assertEqual(buf.getvalue().strip(), "2")

    def test_setup_check_detects_missing_and_stale_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["setup", str(project), "--check"]), 1)
                self.assertEqual(ba.main(["setup", str(project), "--write"]), 0)
                self.assertEqual(ba.main(["setup", str(project), "--check"]), 0)
            skill = project / ".agents/skills/blood-anything/SKILL.md"
            skill.write_text("stale\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["setup", str(project), "--check"]), 1)

    def test_report_no_history_omits_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["report", str(project), "--no-history", "--json"]), 0)
            self.assertNotIn("gate_history", json.loads(buf.getvalue()))

    def test_next_quiet_prints_only_next_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["next", str(project), "--quiet"]), 0)
            self.assertIn("transfuse", buf.getvalue())
            self.assertNotIn("top unit", buf.getvalue())

    def test_scan_files_lists_counts_per_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            (project / "other.py").write_text("def sub(a: int, b: int) -> int:\n    return a - b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["scan", str(project), "--files", "--json"]), 0)
            self.assertEqual(json.loads(buf.getvalue())["files"], {"app.py": 1, "other.py": 1})

    def test_rules_has_checks_presence(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["rules", str(project), "--add", "rule one"]), 0)
                self.assertEqual(ba.main(["rules", str(project), "--has", "rule one"]), 0)
                self.assertEqual(ba.main(["rules", str(project), "--has", "missing", "--json"]), 1)

    def test_map_summary_counts_statuses(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["map", str(project), "--summary", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["shown"], 1)
            self.assertEqual(payload["counts"], {"stub": 1})

    def test_doctor_out_writes_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "doctor.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["doctor", "--out", str(target)]), 0)
            payload = json.loads(target.read_text())
            self.assertIn("blood", payload)
            self.assertEqual(payload["tool_version"], ba.__version__)

    def test_setup_skill_mentions_new_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["setup", str(project)]), 0)
            skill = (project / ".agents/skills/blood-anything/SKILL.md").read_text()
            self.assertIn("canary --strict", skill)
            self.assertIn("verifier", skill)
            self.assertIn("obligations --check", skill)

    def test_generated_agents_mentions_inspection_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            ba.write_package(project)
            text = (project / "blood/AGENTS.md").read_text()
            self.assertIn("canary", text)
            self.assertIn("verifier", text)
            self.assertIn("contract", text)

    def test_bundle_exports_and_lists_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "proj"
            project.mkdir()
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            archive = Path(tmp) / "export.tar.gz"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["bundle", str(project), "--out", str(archive), "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertIn("blood/port.blood", payload["files"])
            self.assertIn(".blood-anything/state.json", payload["files"])
            self.assertTrue(archive.exists())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["bundle", "--list", str(archive), "--json"]), 0)
            self.assertIn("app.py", json.loads(buf.getvalue())["files"])

    def test_diff_prune_known_failures_removes_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a0: i64, a1: i64) -> i64 {\n    a0 - a1\n}\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                ba.main(["diff", str(project), "--json"])
            failures = json.loads(buf.getvalue())["failures"]
            known = project / "known.json"
            known.write_text(json.dumps(failures + ["stale failure"]))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                ba.main(["diff", str(project), "--prune-known-failures", str(known), "--json"])
            self.assertNotIn("stale failure", json.loads(known.read_text()))
            self.assertGreater(json.loads(buf.getvalue())["pruned_known"], 0)

    def test_coverage_min_recorded_enforced(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["coverage", str(project), "--min-recorded", "1"]), 0)
                self.assertEqual(ba.main(["coverage", str(project), "--min-recorded", "2"]), 1)

    def test_coverage_max_skipped_enforced(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            state_path = project / ".blood-anything/state.json"
            state = json.loads(state_path.read_text())
            state["skipped"] = {"app:later": "async"}
            state_path.write_text(json.dumps(state))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["coverage", str(project), "--max-skipped", "0"]), 1)
                self.assertEqual(ba.main(["coverage", str(project), "--max-skipped", "1"]), 0)

    def test_status_summary_only_omits_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["status", str(project), "--summary-only", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["summary"]["total"], 1)
            self.assertNotIn("units", payload)

    def test_projects_summary_totals(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in ("alpha", "beta"):
                child = folder / name
                child.mkdir()
                (child / "app.py").write_text("def f(x: int) -> int:\n    return x\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["projects", str(folder), "--summary", "--json"]), 0)
            summary = json.loads(buf.getvalue())["summary"]
            self.assertEqual(summary["projects"], 2)
            self.assertEqual(summary["units"], 2)

    def test_analyze_summary_only_omits_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["analyze", str(project), "--summary-only", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["summary"]["total"], 1)
            self.assertNotIn("units", payload)

    def test_cases_summary_only_omits_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["cases", str(project), "--summary-only", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["summary"]["units"], 1)
            self.assertNotIn("units", payload)

    def test_explain_count_prints_topic_count(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(ba.main(["explain", "--count"]), 0)
        self.assertEqual(buf.getvalue().strip(), str(len(ba.EXPLAIN_TOPICS)))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(ba.main(["explain", "--search", "stale", "--count", "--json"]), 0)
        self.assertGreaterEqual(json.loads(buf.getvalue())["count"], 1)

    def test_history_latest_returns_last_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            state_path = project / ".blood-anything/state.json"
            state = json.loads(state_path.read_text())
            state["gate_history"] = [{"seed": 0}, {"seed": 1}]
            state_path.write_text(json.dumps(state))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["history", str(project), "--latest", "--json"]), 0)
            history = json.loads(buf.getvalue())["history"]
            self.assertEqual(len(history), 1)
            self.assertEqual(history[0]["seed"], 1)

    def test_rules_count_prints_number(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["rules", str(project), "--add", "rule one"]), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["rules", str(project), "--count"]), 0)
            self.assertEqual(buf.getvalue().strip(), "1")

    def test_scan_out_writes_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            target = project / "scan.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["scan", str(project), "--out", str(target)]), 0)
            self.assertEqual(json.loads(target.read_text())["summary"]["total"], 1)

    def test_map_out_writes_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            target = project / "map.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["map", str(project), "--out", str(target)]), 0)
            self.assertEqual(json.loads(target.read_text())["units"][0]["key"], "app:add")

    def test_context_out_writes_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            target = project / "ctx.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["context", str(project), "--out", str(target)]), 0)
            self.assertIn("app:add", json.loads(target.read_text())["units"])

    def test_verifier_out_writes_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            target = project / "verifier.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["verifier", str(project), "--out", str(target)]), 0)
            self.assertTrue(json.loads(target.read_text())["ok"])

    def test_canary_out_writes_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            target = project / "canary.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["canary", str(project), "--out", str(target)]), 0)
            self.assertIn("units", json.loads(target.read_text()))

    def test_projects_out_writes_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            child = folder / "alpha"
            child.mkdir()
            (child / "app.py").write_text("def f(x: int) -> int:\n    return x\n")
            target = folder / "projects.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["projects", str(folder), "--out", str(target)]), 0)
            self.assertEqual(json.loads(target.read_text())["projects"][0]["name"], "alpha")

    def test_next_out_writes_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            target = project / "next.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["next", str(project), "--out", str(target)]), 0)
            self.assertIn("next_step", json.loads(target.read_text()))

    def test_coverage_out_writes_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            target = project / "coverage.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["coverage", str(project), "--out", str(target)]), 0)
            self.assertIn("percent", json.loads(target.read_text()))

    def test_obligations_out_writes_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            state_dir = project / ".blood-anything"
            state_dir.mkdir()
            (state_dir / "contracts.json").write_text(json.dumps({"app:f": {"requires": "x >= 0"}}))
            target = project / "obligations.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["obligations", str(project), "--out", str(target)]), 0)
            self.assertEqual(json.loads(target.read_text())["obligations"][0]["unit"], "app:f")

    def test_cases_out_writes_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            target = project / "cases.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["cases", str(project), "--out", str(target)]), 0)
            self.assertEqual(json.loads(target.read_text())["summary"]["units"], 1)

    def test_analyze_out_writes_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            target = project / "analyze.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["analyze", str(project), "--out", str(target)]), 0)
            self.assertEqual(json.loads(target.read_text())["summary"]["total"], 1)

    def test_status_out_writes_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            target = project / "status.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["status", str(project), "--out", str(target)]), 0)
            self.assertEqual(json.loads(target.read_text())["summary"]["total"], 1)

    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_builtin_transfuse_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\n"
                "func Sum(a, b int64) int64 {\n\treturn a + b\n}\n\n"
                "func Clamp(value, low, high int64) int64 {\n\tif value < low {\n\t\treturn low\n\t}\n\tif value > high {\n\t\treturn high\n\t}\n\treturn value\n}\n"
            )
            self.assertEqual([u["key"] for u in ba.discover_go_units(project)], ["app:sum", "app:clamp"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(state["units"]["app:sum"]["backend"], "go")
            self.assertGreaterEqual(state["units"]["app:sum"]["cases"], 2)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:clamp", "app:sum"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_recorder_uses_module_imports_embeds_and_toolchain_version(self):
        version = subprocess.run(["go", "env", "GOVERSION"], capture_output=True, text=True).stdout.strip().removeprefix("go").split(".")
        if len(version) < 2 or not version[0].isdigit():
            self.skipTest("unknown Go version")
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text(f"module example.com/demo\n\ngo {version[0]}.{version[1]}\n")
            (project / "internal" / "util").mkdir(parents=True)
            (project / "internal" / "util" / "util.go").write_text("package util\n\nfunc Double(x int64) int64 {\n\treturn x * 2\n}\n")
            (project / "data.txt").write_text("hello")
            (project / "app.go").write_text(
                "package app\n\n"
                "import (\n\t_ \"embed\"\n\t\"encoding/json\"\n\t\"example.com/demo/internal/util\"\n)\n\n"
                "//go:embed data.txt\nvar data string\n\n"
                "func Total(x int64) int64 {\n\treturn util.Double(x) + int64(len(data))\n}\n\n"
                "func Encode(x int64) string {\n\tb, _ := json.Marshal([]int64{x})\n\treturn string(b)\n}\n"
            )
            infos, reasons = ba.record_go_units(project, {}, timeout=120)
            self.assertIn("internal.util.util:double", infos, reasons)
            self.assertIn("app:total", infos, reasons)
            self.assertIn("app:encode", infos, reasons)
            totals = {tuple(r["args"]): r["result"] for r in infos["app:total"]["records"]}
            self.assertEqual(totals.get((1,)), 7)
            encodes = {tuple(r["args"]): r["result"] for r in infos["app:encode"]["records"]}
            self.assertEqual(encodes.get((1,)), "[1]")

    @unittest.skipUnless(shutil.which("cc") or shutil.which("gcc"), "C compiler not installed")
    def test_c_builtin_transfuse_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.c").write_text(
                "long add_c(long a, long b) {\n    return a + b;\n}\n\n"
                "long clamp_c(long value, long low, long high) {\n    if (value < low) {\n        return low;\n    } else if (value > high) {\n        return high;\n    } else {\n        return value;\n    }\n}\n"
            )
            self.assertEqual([u["key"] for u in ba.discover_c_units(project)], ["app:add_c", "app:clamp_c"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(state["units"]["app:add_c"]["backend"], "c")
            self.assertGreaterEqual(state["units"]["app:add_c"]["cases"], 2)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:add_c", "app:clamp_c"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("rustc"), "rustc not installed")
    def test_rust_builtin_transfuse_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rs").write_text(
                "pub fn add_rs(a: i64, b: i64) -> i64 {\n    a + b\n}\n\n"
                "pub fn clamp_rs(x: i64, lo: i64, hi: i64) -> i64 {\n    if x < lo {\n        lo\n    } else if x > hi {\n        hi\n    } else {\n        x\n    }\n}\n"
            )
            self.assertEqual([u["key"] for u in ba.discover_rust_units(project)], ["app:add_rs", "app:clamp_rs"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(state["units"]["app:add_rs"]["backend"], "rust")
            self.assertGreaterEqual(state["units"]["app:add_rs"]["cases"], 2)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:add_rs", "app:clamp_rs"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("ruby"), "ruby not installed")
    def test_ruby_builtin_transfuse_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rb").write_text(
                "def add(a, b)\n  a + b\nend\n\n"
                "def clamp(value, low, high)\n  if value < low\n    low\n  elsif value > high\n    high\n  else\n    value\n  end\nend\n"
            )
            self.assertEqual([u["key"] for u in ba.discover_ruby_units(project)], ["app:add", "app:clamp"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(state["units"]["app:add"]["backend"], "ruby")
            self.assertEqual(state["units"]["app:add"]["arg_types"], ["i64", "i64"])
            self.assertEqual(state["units"]["app:add"]["return_type"], "i64")
            self.assertGreaterEqual(state["units"]["app:add"]["cases"], 2)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:add", "app:clamp"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("g++"), "g++ not installed")
    def test_cpp_builtin_transfuse_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.cpp").write_text(
                "long long add_cpp(long long a, long long b) {\n    return a + b;\n}\n\n"
                "long long clamp_cpp(long long value, long long low, long long high) {\n    if (value < low) {\n        return low;\n    } else if (value > high) {\n        return high;\n    } else {\n        return value;\n    }\n}\n"
            )
            self.assertEqual([u["key"] for u in ba.discover_cpp_units(project)], ["app:add_cpp", "app:clamp_cpp"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(state["units"]["app:add_cpp"]["backend"], "cpp")
            self.assertGreaterEqual(state["units"]["app:add_cpp"]["cases"], 2)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:add_cpp", "app:clamp_cpp"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("javac") and shutil.which("java"), "JDK not installed")
    def test_java_builtin_transfuse_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "App.java").write_text(
                "public class App {\n"
                "    public static long add(long a, long b) {\n        return a + b;\n    }\n\n"
                "    public static long clamp(long value, long low, long high) {\n"
                "        if (value < low) {\n            return low;\n        } else if (value > high) {\n            return high;\n        } else {\n            return value;\n        }\n    }\n}\n"
            )
            self.assertEqual([u["key"] for u in ba.discover_java_units(project)], ["App:add", "App:clamp"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(state["units"]["App:add"]["backend"], "java")
            self.assertGreaterEqual(state["units"]["App:add"]["cases"], 2)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["App:add", "App:clamp"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("ruby"), "ruby not installed")
    def test_ruby_draft_translates_while_and_locals(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rb").write_text(
                "def sum_to(n)\n  total = 0\n  i = 0\n  while i < n\n    total = total + i\n    i = i + 1\n  end\n  total\nend\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:sum_to"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("bash"), "bash not installed")
    def test_bash_builtin_transfuse_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.sh").write_text(
                "greet() {\n  echo \"hello $1\"\n}\n\n"
                "add_shell() {\n  echo $(($1 + $2))\n}\n"
            )
            self.assertEqual([u["key"] for u in ba.discover_bash_units(project)], ["app:greet", "app:add_shell"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            unit = state["units"]["app:greet"]
            self.assertEqual(unit["backend"], "bash")
            self.assertEqual(unit["arg_types"], ["str"])
            self.assertEqual(unit["return_type"], "str")
            self.assertGreaterEqual(unit["cases"], 2)
            self.assertIn("hello a", [record["result"] for record in unit["records"]])

    def test_bash_recorder_timeout_kills_child_processes(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.sh").write_text("spawn() {\n  sleep 30 &\n  sleep 30\n}\n")
            started = time.monotonic()
            infos, reasons = ba.record_bash_units(project, {}, timeout=1)
            self.assertLess(time.monotonic() - started, 10)
            self.assertEqual(infos, {})
            self.assertEqual(reasons.get("app:spawn"), "no string results")

    def test_bash_recorder_ignores_top_level_script_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.sh").write_text("greet() {\n  echo \"hello $1\"\n}\n\necho ran > top_level_marker\n")
            infos, reasons = ba.record_bash_units(project, {}, timeout=20)
            self.assertEqual(list(infos), ["app:greet"], reasons)
            self.assertFalse((project / "top_level_marker").exists())

    @unittest.skipUnless(shutil.which("rustc"), "rustc not installed")
    def test_rust_builtin_vec_record_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rs").write_text(
                "pub fn total(values: Vec<i64>) -> i64 {\n    let mut total = 0;\n    for v in values {\n        total = total + v;\n    }\n    total\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(state["units"]["app:total"]["arg_types"], ["list<i64>"])
            self.assertGreaterEqual(state["units"]["app:total"]["cases"], 2)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:total"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("rustc"), "rustc not installed")
    def test_rust_builtin_strings_record_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rs").write_text(
                "pub fn echo(s: String) -> String {\n    s\n}\n\n"
                "pub fn is_blank(s: &str) -> bool {\n    s == \"\"\n}\n"
            )
            self.assertEqual([(u["key"], u["arg_types"], u["return_type"]) for u in ba.discover_rust_units(project)],
                             [("app:echo", ["str"], "str"), ("app:is_blank", ["str"], "bool")])
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(state["units"]["app:echo"]["arg_types"], ["str"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:echo", "app:is_blank"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("g++") and shutil.which("javac") and shutil.which("java"), "g++/JDK not installed")
    def test_cpp_and_java_string_builtins(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.cpp").write_text(
                "#include <string>\n\nstd::string echo_cpp(const std::string& s) {\n    return s;\n}\n"
            )
            (project / "App.java").write_text(
                "public class App {\n    public static String echo_java(String s) {\n        return s;\n    }\n}\n"
            )
            self.assertEqual([(u["key"], u["arg_types"], u["return_type"]) for u in ba.discover_cpp_units(project)], [("app:echo_cpp", ["str"], "str")])
            self.assertEqual([(u["key"], u["arg_types"], u["return_type"]) for u in ba.discover_java_units(project)], [("App:echo_java", ["str"], "str")])
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(state["units"]["app:echo_cpp"]["arg_types"], ["str"])
            self.assertEqual(state["units"]["App:echo_java"]["arg_types"], ["str"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["App:echo_java", "app:echo_cpp"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("g++") and shutil.which("javac") and shutil.which("java"), "g++/JDK not installed")
    def test_cpp_and_java_multifile_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "helper.cpp").write_text("long long helper_double(long long x) {\n    return x * 2;\n}\n")
            (project / "app.cpp").write_text("long long helper_double(long long x);\n\nlong long wrapper(long long x) {\n    return helper_double(x);\n}\n")
            (project / "Helper.java").write_text("public class Helper {\n    public static long twice(long x) {\n        return x * 2;\n    }\n}\n")
            (project / "App.java").write_text("public class App {\n    public static long wrapper(long x) {\n        return Helper.twice(x);\n    }\n}\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            for key in ("app:wrapper", "helper:helper_double", "App:wrapper", "Helper:twice"):
                self.assertIn(key, state["units"])
                self.assertGreaterEqual(state["units"][key]["cases"], 2)
            self.assertEqual(state["units"]["app:wrapper"]["backend"], "cpp")
            self.assertEqual(state["units"]["App:wrapper"]["backend"], "java")

    @unittest.skipUnless(shutil.which("ruby"), "ruby not installed")
    def test_ruby_draft_translates_for_and_times_loops(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rb").write_text(
                "def sum_for(n)\n  total = 0\n  for i in 0...n\n    total = total + i\n  end\n  total\nend\n\n"
                "def sum_times(n)\n  total = 0\n  n.times do |i|\n    total = total + i\n  end\n  total\nend\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:sum_for", "app:sum_times"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("lua") or shutil.which("lua5.4") or shutil.which("lua5.3"), "lua not installed")
    def test_lua_builtin_transfuse_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.lua").write_text(
                "function add(a, b)\n  return a + b\nend\n\n"
                "function clamp(x, lo, hi)\n  if x < lo then\n    return lo\n  elseif x > hi then\n    return hi\n  else\n    return x\n  end\nend\n\n"
                "function sum_to(n)\n  local total = 0\n  for i = 0, n - 1 do\n    total = total + i\n  end\n  return total\nend\n"
            )
            self.assertEqual([u["key"] for u in ba.discover_lua_units(project)], ["app:add", "app:clamp", "app:sum_to"])
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(state["units"]["app:add"]["backend"], "lua")
            self.assertEqual(state["units"]["app:add"]["arg_types"], ["i64", "i64"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:add", "app:clamp", "app:sum_to"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_builtin_lists_strings_convert_and_increment(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\n"
                "func CountPos(xs []int64) int64 {\n\ttotal := int64(0)\n\tfor _, x := range xs {\n\t\tif x > 0 {\n\t\t\ttotal++\n\t\t}\n\t}\n\treturn total\n}\n\n"
                "func Echo(s string) string {\n\treturn s\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(state["units"]["app:count_pos"]["arg_types"], ["list<i64>"])
            self.assertEqual(state["units"]["app:echo"]["arg_types"], ["str"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:count_pos", "app:echo"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_switch_literals_calls_and_if_init(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\n"
                "import (\n\t\"slices\"\n\t\"strings\"\n)\n\n"
                "const Greeting = \"hi\"\n\n"
                "func trim(s string) string {\n\treturn strings.TrimSpace(s)\n}\n\n"
                "func Label(s string) string {\n\tif t := trim(s); t == \"\" {\n\t\treturn \"empty\"\n\t}\n\treturn \"ok\"\n}\n\n"
                "func Pick(mode string) string {\n\tswitch mode {\n\tcase \"a\", \"b\":\n\t\treturn Greeting\n\tdefault:\n\t\treturn \"other\"\n\t}\n}\n\n"
                "func Names() []string {\n\treturn []string{\n\t\t\"alice\",\n\t\t\"bob\",\n\t}\n}\n\n"
                "func Swap(a, b int64) int64 {\n\ta, b = b, a\n\treturn a*10 + b\n}\n\n"
                "func Count(n int64) int64 {\n\ttotal := int64(0)\n\tfor range n {\n\t\ttotal += 1\n\t}\n\treturn total\n}\n\n"
                "func Has(xs []string, want string) bool {\n\treturn slices.Contains(xs, want)\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:count", "app:has", "app:label", "app:names", "app:pick", "app:swap", "app:trim"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:count", "app:has", "app:label", "app:names", "app:pick", "app:swap", "app:trim"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_string_slices_map_literals_and_append(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\n"
                "import \"strings\"\n\n"
                "func Head3(s string) string {\n\tt := strings.TrimSpace(s)\n\tif len(t) > 3 {\n\t\treturn t[:3]\n\t}\n\treturn t\n}\n\n"
                "func Tail(s string) string {\n\tif len(s) < 2 {\n\t\treturn \"\"\n\t}\n\treturn s[1:]\n}\n\n"
                "func Collect(xs []string, x string) []string {\n\tout := []string{}\n\tout = append(out, x)\n\tfor _, v := range xs {\n\t\tout = append(out, v)\n\t}\n\treturn out\n}\n\n"
                "func Header(token string) map[string]string {\n\theaders := map[string]string{\n\t\t\"Authorization\": \"Bearer \" + token,\n\t\t\"Accept\":        \"application/json\",\n\t}\n\treturn headers\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:collect", "app:head3", "app:header", "app:tail"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:collect", "app:head3", "app:header", "app:tail"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_map_reads_str_index_param_shadow_and_const_concat(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\n"
                "import \"strings\"\n\n"
                "const prefix = \"tag:\"\n\n"
                "func Expand(s string) string {\n\treturn prefix + s\n}\n\n"
                "func Has(m map[string]bool, k string) bool {\n\tif m[k] {\n\t\treturn true\n\t}\n\treturn false\n}\n\n"
                "func Count(m map[string]int64, k string) int64 {\n\treturn m[k] + 1\n}\n\n"
                "func Lookup(m map[string]string, k string) string {\n\treturn m[k]\n}\n\n"
                "func FirstByte(s string) int64 {\n\tif len(s) == 0 {\n\t\treturn 0\n\t}\n\treturn int64(s[0])\n}\n\n"
                "func Clean(s string) string {\n\ts = strings.TrimSpace(s)\n\tif strings.HasPrefix(s, \"#\") {\n\t\ts = strings.TrimPrefix(s, \"#\")\n\t}\n\treturn s\n}\n\n"
                "func Dedup(xs []string) []string {\n\tout := []string{}\n\tfor _, x := range xs {\n\t\tif !contains(out, x) {\n\t\t\tout = append(out, x)\n\t\t}\n\t}\n\treturn out\n}\n\n"
                "func contains(xs []string, x string) bool {\n\tfor _, v := range xs {\n\t\tif v == x {\n\t\t\treturn true\n\t\t}\n\t}\n\treturn false\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:clean", "app:contains", "app:count", "app:dedup", "app:expand", "app:first_byte", "app:has", "app:lookup"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:clean", "app:contains", "app:count", "app:dedup", "app:expand", "app:first_byte", "app:has", "app:lookup"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_bitwise_make_var_rune_and_descending_loops(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\n"
                "func Bits(x int64) int64 {\n\ta := x & 0xff\n\tb := a << 2\n\tc := b >> 1\n\treturn c | 1\n}\n\n"
                "func Build(xs []string) []string {\n\tout := make([]string, 0, len(xs))\n\tseen := make(map[string]bool)\n\tfor _, x := range xs {\n\t\tif !seen[x] {\n\t\t\tseen[x] = true\n\t\t\tout = append(out, x)\n\t\t}\n\t}\n\treturn out\n}\n\n"
                "func Countdown(s string) int64 {\n\tfor i := len(s) - 1; i >= 0; i-- {\n\t\tif s[i] == '<' {\n\t\t\treturn int64(i)\n\t\t}\n\t}\n\treturn -1\n}\n\n"
                "func First(q string) int64 {\n\ti := 0\n\tfor {\n\t\tif i >= len(q) {\n\t\t\treturn -1\n\t\t}\n\t\tif q[i] == '/' {\n\t\t\treturn int64(i)\n\t\t}\n\t\ti++\n\t}\n}\n\n"
                "func Digits(s string) bool {\n\tfor _, r := range s {\n\t\tif r < '0' || r > '9' {\n\t\t\treturn false\n\t\t}\n\t}\n\treturn s != \"\"\n}\n\n"
                "func VarZero(s string) int64 {\n\tvar total int64\n\tvar tag string\n\tvar flags []string\n\tif s == \"\" {\n\t\treturn total + int64(len(tag)) + int64(len(flags))\n\t}\n\treturn total + 1\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:bits", "app:build", "app:countdown", "app:digits", "app:first", "app:var_zero"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:bits", "app:build", "app:countdown", "app:digits", "app:first", "app:var_zero"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_strings_cut_index_byte_and_multiline_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\n"
                "import \"strings\"\n\n"
                "func KeyValue(s string) string {\n\t_, v, ok := strings.Cut(s, \"=\")\n\tif !ok {\n\t\treturn s\n\t}\n\treturn v\n}\n\n"
                "func TrimHash(s string) string {\n\tif rest, ok := strings.CutPrefix(s, \"#\"); ok {\n\t\treturn rest\n\t}\n\treturn s\n}\n\n"
                "func DropExe(s string) string {\n\tif base, ok := strings.CutSuffix(s, \".exe\"); ok {\n\t\treturn base\n\t}\n\treturn s\n}\n\n"
                "func SlashPos(s string) int64 {\n\treturn int64(strings.IndexByte(s, '/'))\n}\n\n"
                "func Kind(mode string) string {\n\tswitch mode {\n\tcase \"a\", \"b\",\n\t\t\"c\", \"d\":\n\t\treturn \"ab\"\n\tdefault:\n\t\treturn \"z\"\n\t}\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:drop_exe", "app:key_value", "app:kind", "app:slash_pos", "app:trim_hash"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:drop_exe", "app:key_value", "app:kind", "app:slash_pos", "app:trim_hash"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_make_len_trim_cutsets_list_slices_nil_and_hex_escapes(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\n"
                "import \"strings\"\n\n"
                "func Zeros(n int64) []int64 {\n\tif n <= 0 {\n\t\treturn nil\n\t}\n\treturn make([]int64, n)\n}\n\n"
                "func StripSlash(s string) string {\n\treturn strings.TrimRight(s, \"/\")\n}\n\n"
                "func StripLead(s string) string {\n\treturn strings.TrimLeft(s, \"/\")\n}\n\n"
                "func Middle(xs []int64) []int64 {\n\tif len(xs) < 3 {\n\t\treturn xs\n\t}\n\treturn xs[1:3]\n}\n\n"
                "func Maybe(xs []string) []string {\n\tif len(xs) == 0 {\n\t\treturn nil\n\t}\n\treturn xs\n}\n\n"
                "func Key(s string) string {\n\treturn \"k\\x1f\" + s\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:key", "app:maybe", "app:middle", "app:strip_lead", "app:strip_slash", "app:zeros"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:key", "app:maybe", "app:middle", "app:strip_lead", "app:strip_slash", "app:zeros"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_strings_builder_and_tuple_assign_in_loops(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\n"
                "import \"strings\"\n\n"
                "func QuoteBasic(s string) string {\n\tvar b strings.Builder\n\tb.Grow(len(s) + 2)\n\tb.WriteByte('\"')\n\tfor i := 0; i < len(s); i++ {\n\t\tc := s[i]\n\t\tswitch {\n\t\tcase c == '\"':\n\t\t\tb.WriteString(`\\\"`)\n\t\tcase c == '\\\\':\n\t\t\tb.WriteString(`\\\\`)\n\t\tdefault:\n\t\t\tb.WriteByte(c)\n\t\t}\n\t}\n\tb.WriteByte('\"')\n\treturn b.String()\n}\n\n"
                "func Normalize(s string) string {\n\tvar b strings.Builder\n\tfor _, r := range s {\n\t\tif r >= 'a' && r <= 'z' || r >= 'A' && r <= 'Z' {\n\t\t\tb.WriteRune(r)\n\t\t}\n\t}\n\treturn b.String()\n}\n\n"
                "func Pairs(s string) string {\n\tvar b strings.Builder\n\tfor _, pair := range strings.Split(s, \",\") {\n\t\tk, v, ok := strings.Cut(pair, \"=\")\n\t\tif !ok {\n\t\t\tcontinue\n\t\t}\n\t\tb.WriteString(k)\n\t\tb.WriteByte(':')\n\t\tb.WriteString(v)\n\t\tb.WriteByte(';')\n\t}\n\treturn b.String()\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:normalize", "app:pairs", "app:quote_basic"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:normalize", "app:pairs", "app:quote_basic"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_last_index_quoted_interpolation_and_local_const(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\n"
                "import \"strings\"\n\n"
                "func LastSlash(s string) int64 {\n\treturn int64(strings.LastIndex(s, \"/\"))\n}\n\n"
                "func LastDot(s string) int64 {\n\treturn int64(strings.LastIndexByte(s, '.'))\n}\n\n"
                "func Wrap(s string) string {\n\treturn \"[\" + strings.TrimSuffix(s, \"/\") + \"]\"\n}\n\n"
                "func Suffix(s string) string {\n\tconst sep = \"-\"\n\tif i := strings.LastIndex(s, sep); i >= 0 {\n\t\treturn s[i+1:]\n\t}\n\treturn s\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:last_dot", "app:last_slash", "app:suffix", "app:wrap"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:last_dot", "app:last_slash", "app:suffix", "app:wrap"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_strconv_atoi_and_tail_if_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\nimport (\n\t\"strconv\"\n\t\"strings\"\n)\n\n"
                "func ParsePositive(raw string, fallback int) int {\n\tif n, err := strconv.Atoi(strings.TrimSpace(raw)); err == nil && n > 0 {\n\t\treturn n\n\t}\n\treturn fallback\n}\n\n"
                "func ParseOrDefault(v string, fallback int) int {\n\tn, err := strconv.Atoi(v)\n\tif err != nil {\n\t\treturn fallback\n\t}\n\treturn n\n}\n\n"
                "func SumArgs(a string, b string) int {\n\tx, errA := strconv.Atoi(a)\n\ty, errB := strconv.Atoi(b)\n\tif errA != nil || errB != nil {\n\t\treturn 0\n\t}\n\treturn x + y\n}\n\n"
                "func Strip(raw string) string {\n\ttrimmed := strings.TrimSpace(raw)\n\tif trimmed == \"\" {\n\t\treturn \"\"\n\t}\n\tif strings.HasPrefix(trimmed, \"bearer \") {\n\t\tt := strings.TrimSpace(trimmed[len(\"bearer \"):])\n\t\tif t == \"\" {\n\t\t\treturn trimmed\n\t\t}\n\t\treturn t\n\t}\n\treturn trimmed\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:parse_or_default", "app:parse_positive", "app:strip", "app:sum_args"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:parse_or_default", "app:parse_positive", "app:strip", "app:sum_args"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_list_index_assign_and_contains_any(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\nimport \"strings\"\n\n"
                "func PrefixCols(alias string, cols string) string {\n\tparts := strings.Split(cols, \", \")\n\tfor i, c := range parts {\n\t\tparts[i] = alias + \".\" + c\n\t}\n\treturn strings.Join(parts, \", \")\n}\n\n"
                "func HasAny(s string, chars string) bool {\n\treturn strings.ContainsAny(s, chars)\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:has_any", "app:prefix_cols"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:has_any", "app:prefix_cols"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_cut_last_index_any_runes_trim_replace(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\nimport \"strings\"\n\n"
                "func CutLastPair(s string, sep string) string {\n\ta, b, ok := strings.CutLast(s, sep)\n\tif !ok {\n\t\treturn s\n\t}\n\treturn a + \"|\" + b\n}\n\n"
                "func FirstAny(s string, chars string) int64 {\n\treturn int64(strings.IndexAny(s, chars))\n}\n\n"
                "func HasRune(s string) bool {\n\treturn strings.ContainsRune(s, 'x')\n}\n\n"
                "func TrimCutsets(s string) string {\n\treturn strings.TrimRight(strings.TrimLeft(s, \" \\t-\"), \" -.\")\n}\n\n"
                "func ReplaceAllDash(s string) string {\n\treturn strings.Replace(s, \"-\", \"_\", -1)\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:cut_last_pair", "app:first_any", "app:has_rune", "app:replace_all_dash", "app:trim_cutsets"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:cut_last_pair", "app:first_any", "app:has_rune", "app:replace_all_dash", "app:trim_cutsets"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_parallel_new_locals_and_general_for_condition(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\nimport \"strings\"\n\n"
                "func Swap(a int64, b int64) int64 {\n\tx, y := a, b\n\tx, y = y, x\n\treturn x*10 + y\n}\n\n"
                "func Diff(a int64, b int64) int64 {\n\tsmall, large := a, b\n\tif small > large {\n\t\tsmall, large = large, small\n\t}\n\treturn large - small\n}\n\n"
                "func Labels() string {\n\thost, path := \"\", \"\"\n\tif len(host) == 0 {\n\t\tpath = \"root\"\n\t}\n\treturn host + \"/\" + path\n}\n\n"
                "func IndexFold(s string, sub string) int {\n\tfor i := 0; i+len(sub) <= len(s); i++ {\n\t\tif strings.EqualFold(s[i:i+len(sub)], sub) {\n\t\t\treturn i\n\t\t}\n\t}\n\treturn -1\n}\n\n"
                "func CountDown(n int) int {\n\ttotal := 0\n\tfor i := n; i > 0; i-- {\n\t\ttotal = total + i\n\t}\n\treturn total\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:count_down", "app:diff", "app:index_fold", "app:labels", "app:swap"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:count_down", "app:diff", "app:index_fold", "app:labels", "app:swap"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_map_comma_ok_and_slice_literal_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\n"
                "func Score(m map[string]int, key string) int {\n\tv, ok := m[key]\n\tif !ok {\n\t\treturn -1\n\t}\n\treturn v\n}\n\n"
                "func Lookup(m map[string]string, key string) string {\n\tif v, ok := m[key]; ok {\n\t\treturn v\n\t}\n\treturn \"missing\"\n}\n\n"
                "func HasAttr(attributes map[string]string, app string) bool {\n\tfor _, key := range []string{\"application\", \"app_id\"} {\n\t\tif value, ok := attributes[key]; ok && value == app {\n\t\t\treturn true\n\t\t}\n\t}\n\treturn false\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:has_attr", "app:lookup", "app:score"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:has_attr", "app:lookup", "app:score"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_package_params_slice_and_map_constants(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\nimport \"strings\"\n\n"
                "var tierNames = []string{\"free\", \"plus\", \"pro\"}\n\n"
                "var seatSuffixes = [...]string{\"/search\", \"/fetch\"}\n\n"
                "var regionEnabled = map[string]bool{\"us-east-1\": true, \"eu-central-1\": false}\n\n"
                "var aliasMap = map[string]string{\"claude\": \"anthropic\", \"gpt\": \"openai\"}\n\n"
                "const baseName = \"work\"\n"
                "const flagName = baseName + \"Flag\"\n\n"
                "var maxBytes = 256 << 10\n\n"
                "func MaxBytes() int {\n\treturn maxBytes\n}\n\n"
                "func IsTier(name string) bool {\n\tfor _, tier := range tierNames {\n\t\tif tier == name {\n\t\t\treturn true\n\t\t}\n\t}\n\treturn false\n}\n\n"
                "func SeatCount(suffix string) int {\n\tfor i, s := range seatSuffixes {\n\t\tif s == suffix {\n\t\t\treturn i\n\t\t}\n\t}\n\treturn -1\n}\n\n"
                "func RegionOn(region string) bool {\n\tif v, ok := regionEnabled[region]; ok {\n\t\treturn v\n\t}\n\treturn false\n}\n\n"
                "func Alias(name string) string {\n\tif v, ok := aliasMap[strings.ToLower(name)]; ok {\n\t\treturn v\n\t}\n\treturn name\n}\n\n"
                "func Flag() string {\n\treturn flagName\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:alias", "app:flag", "app:is_tier", "app:max_bytes", "app:region_on", "app:seat_count"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:alias", "app:flag", "app:is_tier", "app:max_bytes", "app:region_on", "app:seat_count"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_math_round_nan_inf_and_max_int64(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\nimport \"math\"\n\n"
                "func RoundHalf(x float64) float64 {\n\treturn math.Round(x)\n}\n\n"
                "func IsNaNValue(x float64) bool {\n\treturn math.IsNaN(x)\n}\n\n"
                "func IsFinite(x float64) bool {\n\treturn !math.IsNaN(x) && !math.IsInf(x, 0)\n}\n\n"
                "func Saturate(v float64) int64 {\n\tif v >= float64(math.MaxInt64) {\n\t\treturn math.MaxInt64\n\t}\n\treturn int64(math.Round(v))\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:is_finite", "app:is_na_n_value", "app:round_half", "app:saturate"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:is_finite", "app:is_na_n_value", "app:round_half", "app:saturate"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_integer_division_grouped_const_replace_split_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n"
                "\n"
                "import (\n"
                "\t\"slices\"\n"
                "\t\"strings\"\n"
                ")\n"
                "\n"
                "func PayloadSize(rawLen int) int {\n"
                "\tif rawLen <= 0 {\n"
                "\t\treturn 0\n"
                "\t}\n"
                "\treturn ((rawLen + 2) / 3) * 4\n"
                "}\n"
                "\n"
                "func Ratio(used int, limit int) float64 {\n"
                "\tif limit <= 0 {\n"
                "\t\treturn -1\n"
                "\t}\n"
                "\treturn float64(used) / float64(limit)\n"
                "}\n"
                "\n"
                "func ReplaceFirst(text string, obj string) string {\n"
                "\treturn strings.TrimSpace(strings.Replace(text, obj, \"\", 1))\n"
                "}\n"
                "\n"
                "func HeadingIndex(changelog string, heading string) int {\n"
                "\toffset := 0\n"
                "\tfor _, line := range strings.SplitAfter(changelog, \"\\n\") {\n"
                "\t\tif strings.TrimRight(line, \"\\r\\n \\t\") == heading {\n"
                "\t\t\treturn offset\n"
                "\t\t}\n"
                "\t\toffset += len(line)\n"
                "\t}\n"
                "\treturn -1\n"
                "}\n"
                "\n"
                "func PlanRank(plan string) int {\n"
                "\ttiers := []string{\"free\", \"pro\", \"enterprise\"}\n"
                "\tplan = strings.ToLower(strings.TrimSpace(plan))\n"
                "\tif plan == \"\" {\n"
                "\t\treturn len(tiers)\n"
                "\t}\n"
                "\tif i := slices.Index(tiers, plan); i >= 0 {\n"
                "\t\treturn i\n"
                "\t}\n"
                "\treturn len(tiers)\n"
                "}\n"
                "\n"
                "func ContainsX(s string) bool {\n"
                "\tfor i := 0; i < len(s); i++ {\n"
                "\t\tif strings.IndexByte(\"xyz\", s[i]) >= 0 {\n"
                "\t\t\treturn true\n"
                "\t\t}\n"
                "\t}\n"
                "\treturn false\n"
                "}\n"
                "\n"
                "func KiloBytes(n int) int {\n"
                "\tconst (\n"
                "\t\tkb = 1024\n"
                "\t)\n"
                "\treturn n / kb\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:contains_x", "app:heading_index", "app:kilo_bytes", "app:payload_size", "app:plan_rank", "app:ratio", "app:replace_first"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:contains_x", "app:heading_index", "app:kilo_bytes", "app:payload_size", "app:plan_rank", "app:ratio", "app:replace_first"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_multi_name_var_and_parse_int_base10(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n"
                "\n"
                "import (\n"
                "\t\"strconv\"\n"
                "\t\"strings\"\n"
                ")\n"
                "\n"
                "func Luhn(s string) bool {\n"
                "\tvar sum, digits int\n"
                "\tdouble := false\n"
                "\tfor i := len(s) - 1; i >= 0; i-- {\n"
                "\t\tc := s[i]\n"
                "\t\tif c < '0' || c > '9' {\n"
                "\t\t\treturn false\n"
                "\t\t}\n"
                "\t\td := int(c - '0')\n"
                "\t\tif double {\n"
                "\t\t\td *= 2\n"
                "\t\t\tif d > 9 {\n"
                "\t\t\t\td -= 9\n"
                "\t\t\t}\n"
                "\t\t\tdigits++\n"
                "\t\t}\n"
                "\t\tdouble = !double\n"
                "\t\tsum += d\n"
                "\t}\n"
                "\treturn digits > 0 && sum%10 == 0\n"
                "}\n"
                "\n"
                "func ParseThreshold(raw string, fallback int64) int64 {\n"
                "\tif raw == \"\" {\n"
                "\t\treturn fallback\n"
                "\t}\n"
                "\tms, err := strconv.ParseInt(strings.TrimSpace(raw), 10, 64)\n"
                "\tif err != nil || ms < 0 {\n"
                "\t\treturn fallback\n"
                "\t}\n"
                "\treturn ms\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:luhn", "app:parse_threshold"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:luhn", "app:parse_threshold"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_strings_new_replacer(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n"
                "\n"
                "import \"strings\"\n"
                "\n"
                "func EscapeLike(s string) string {\n"
                "\treplacer := strings.NewReplacer(`\\`, `\\\\`, `%`, `\\%`, `_`, `\\_`)\n"
                "\treturn replacer.Replace(s)\n"
                "}\n"
                "\n"
                "func NormaliseKind(entity string) string {\n"
                "\tk := strings.ToUpper(strings.NewReplacer(\" \", \"_\", \"-\", \"_\").Replace(entity))\n"
                "\tif k == \"\" {\n"
                "\t\treturn \"SECRET\"\n"
                "\t}\n"
                "\treturn k\n"
                "}\n"
                "\n"
                "func AutoFamily(family string) string {\n"
                "\tsafe := strings.NewReplacer(\"/\", \"-\", \":\", \"-\", \" \", \"-\").Replace(family)\n"
                "\treturn \"combo-\" + safe\n"
                "}\n"
                "\n"
                "func HtmlUnescape(s string) string {\n"
                "\trepl := strings.NewReplacer(\n"
                "\t\t\"&amp;\", \"&\", \"&lt;\", \"<\", \"&gt;\", \">\", \"&quot;\", `\"`, \"&#39;\", \"'\",\n"
                "\t\t\"&apos;\", \"'\", \"&nbsp;\", \" \", \"&#x2F;\", \"/\", \"&#47;\", \"/\",\n"
                "\t)\n"
                "\treturn repl.Replace(s)\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:auto_family", "app:escape_like", "app:html_unescape", "app:normalise_kind"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:auto_family", "app:escape_like", "app:html_unescape", "app:normalise_kind"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_strings_map_simple_callbacks(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n"
                "\n"
                "import \"strings\"\n"
                "\n"
                "func SanitizedFileName(name string) string {\n"
                "\treturn strings.Map(func(r rune) rune {\n"
                "\t\tif r == '\"' || r == '\\r' || r == '\\n' {\n"
                "\t\t\treturn '_'\n"
                "\t\t}\n"
                "\t\treturn r\n"
                "\t}, name)\n"
                "}\n"
                "\n"
                "func DecodedLen(b64 string) int {\n"
                "\tif b64 == \"\" {\n"
                "\t\treturn 0\n"
                "\t}\n"
                "\tcompact := strings.Map(func(r rune) rune {\n"
                "\t\tif r == ' ' || r == '\\t' || r == '\\n' || r == '\\r' {\n"
                "\t\t\treturn -1\n"
                "\t\t}\n"
                "\t\treturn r\n"
                "\t}, b64)\n"
                "\treturn len(compact) * 3 / 4\n"
                "}\n"
                "\n"
                "func DigitsOnly(s string) string {\n"
                "\treturn strings.Map(func(r rune) rune {\n"
                "\t\tswitch {\n"
                "\t\tcase r >= '0' && r <= '9':\n"
                "\t\t\treturn r\n"
                "\t\t}\n"
                "\t\treturn -1\n"
                "\t}, s)\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:decoded_len", "app:digits_only", "app:sanitized_file_name"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:decoded_len", "app:digits_only", "app:sanitized_file_name"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_rune_slice_conversions(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n"
                "\n"
                "import \"strings\"\n"
                "\n"
                "func MaskKey(key string) string {\n"
                "\tif key == \"\" {\n"
                "\t\treturn \"\"\n"
                "\t}\n"
                "\tr := []rune(key)\n"
                "\tif len(r) <= 12 {\n"
                "\t\treturn \"****\"\n"
                "\t}\n"
                "\treturn string(r[:6]) + \"\u2026\" + string(r[len(r)-4:])\n"
                "}\n"
                "\n"
                "func FirstRunes(value string) string {\n"
                "\tconst maxRunes = 4\n"
                "\trunes := []rune(value)\n"
                "\tif len(runes) <= maxRunes {\n"
                "\t\treturn \"\"\n"
                "\t}\n"
                "\treturn string(runes[:maxRunes]) + \"\u2026\"\n"
                "}\n"
                "\n"
                "func DedupKey(s string) string {\n"
                "\ts = strings.TrimSpace(s)\n"
                "\trunes := []rune(s)\n"
                "\tif len(runes) > 10 {\n"
                "\t\treturn string(runes[:10])\n"
                "\t}\n"
                "\treturn s\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:dedup_key", "app:first_runes", "app:mask_key"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:dedup_key", "app:first_runes", "app:mask_key"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_nil_returns_in_branches_and_empty_for_post(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n"
                "\n"
                "import \"strings\"\n"
                "\n"
                "func Keep(xs []string) []string {\n"
                "\tif len(xs) == 0 {\n"
                "\t\treturn nil\n"
                "\t}\n"
                "\tout := make([]string, 0, len(xs))\n"
                "\tfor _, x := range xs {\n"
                "\t\tif x != \"\" {\n"
                "\t\t\tout = append(out, x)\n"
                "\t\t}\n"
                "\t}\n"
                "\treturn out\n"
                "}\n"
                "\n"
                "func SplitModels(s string) []string {\n"
                "\tif s == \"\" {\n"
                "\t\treturn nil\n"
                "\t}\n"
                "\tparts := strings.Split(s, \",\")\n"
                "\tout := make([]string, 0, len(parts))\n"
                "\tfor _, m := range parts {\n"
                "\t\tif m = strings.TrimSpace(m); m != \"\" {\n"
                "\t\t\tout = append(out, m)\n"
                "\t\t}\n"
                "\t}\n"
                "\treturn out\n"
                "}\n"
                "\n"
                "func Compact(s string) string {\n"
                "\tvar b strings.Builder\n"
                "\tfor i := 0; i < len(s); {\n"
                "\t\tif s[i] == ' ' {\n"
                "\t\t\ti++\n"
                "\t\t\tcontinue\n"
                "\t\t}\n"
                "\t\tb.WriteByte(s[i])\n"
                "\t\ti++\n"
                "\t}\n"
                "\treturn b.String()\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:compact", "app:keep", "app:split_models"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:compact", "app:keep", "app:split_models"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_string_index_rune_range_sort_strings_byte_rune_conv(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n"
                "\n"
                "import (\n"
                "\t\"sort\"\n"
                "\t\"strings\"\n"
                ")\n"
                "\n"
                "func CommaGroup(s string) string {\n"
                "\tvar b strings.Builder\n"
                "\tfor i, r := range s {\n"
                "\t\tif i > 0 && (len(s)-i)%3 == 0 {\n"
                "\t\t\tb.WriteByte(',')\n"
                "\t\t}\n"
                "\t\tb.WriteRune(r)\n"
                "\t}\n"
                "\treturn b.String()\n"
                "}\n"
                "\n"
                "func SortedKeys(adapterAliases map[string]bool) []string {\n"
                "\tout := make([]string, 0, len(adapterAliases))\n"
                "\tfor k := range adapterAliases {\n"
                "\t\tout = append(out, k)\n"
                "\t}\n"
                "\tsort.Strings(out)\n"
                "\treturn out\n"
                "}\n"
                "\n"
                "func EncodeChecksum(ts int64) []int64 {\n"
                "\treturn []int64{\n"
                "\t\tint64(byte(ts >> 40)),\n"
                "\t\tint64(byte(ts >> 32)),\n"
                "\t\tint64(rune(ts % 256)),\n"
                "\t}\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:comma_group", "app:encode_checksum", "app:sorted_keys"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:comma_group", "app:encode_checksum", "app:sorted_keys"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_closures_sort_funcs_crypto_url_path_and_early_returns(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n"
                "\n"
                "import (\n"
                "\t\"crypto/hmac\"\n"
                "\t\"crypto/sha256\"\n"
                "\t\"crypto/subtle\"\n"
                "\t\"encoding/base64\"\n"
                "\t\"net/url\"\n"
                "\t\"path/filepath\"\n"
                "\t\"sort\"\n"
                "\t\"strings\"\n"
                ")\n"
                "\n"
                "func LogLabel(s string) string {\n"
                "\treturn strings.Join(strings.FieldsFunc(s, func(r rune) bool {\n"
                "\t\treturn r == '\\n' || r == '\\r' || r == '\\t'\n"
                "\t}), \" \")\n"
                "}\n"
                "\n"
                "func HasToken(m, token string) bool {\n"
                "\treturn strings.ContainsFunc(m, func(r rune) bool { return r == '/' })\n"
                "}\n"
                "\n"
                "func SortByLen(xs []string) []string {\n"
                "\tout := append([]string{}, xs...)\n"
                "\tsort.SliceStable(out, func(i, j int) bool {\n"
                "\t\treturn len(out[i]) < len(out[j])\n"
                "\t})\n"
                "\treturn out\n"
                "}\n"
                "\n"
                "func SortDesc(xs []int64) []int64 {\n"
                "\tout := append([]int64{}, xs...)\n"
                "\tsort.Slice(out, func(i, j int) bool { return out[i] > out[j] })\n"
                "\treturn out\n"
                "}\n"
                "\n"
                "func Verify(token, secret string) bool {\n"
                "\tparts := strings.Split(token, \".\")\n"
                "\tif len(parts) != 3 {\n"
                "\t\treturn false\n"
                "\t}\n"
                "\tmac := hmac.New(sha256.New, []byte(secret))\n"
                "\tmac.Write([]byte(parts[0] + \".\" + parts[1]))\n"
                "\tgot, err := base64.RawURLEncoding.DecodeString(parts[2])\n"
                "\tif err != nil || subtle.ConstantTimeCompare(mac.Sum(nil), got) != 1 {\n"
                "\t\treturn false\n"
                "\t}\n"
                "\treturn true\n"
                "}\n"
                "\n"
                "func B64(s string) string {\n"
                "\treturn base64.StdEncoding.EncodeToString([]byte(s))\n"
                "}\n"
                "\n"
                "func ParseKV(s string) map[string]string {\n"
                "\tout := map[string]string{}\n"
                "\tfor _, pair := range strings.Split(s, \",\") {\n"
                "\t\tk, v, ok := strings.Cut(pair, \"=\")\n"
                "\t\tif !ok { continue }\n"
                "\t\tk = strings.TrimSpace(k)\n"
                "\t\tif k == \"\" { continue }\n"
                "\t\tif dec, err := url.QueryUnescape(strings.TrimSpace(v)); err == nil { v = dec }\n"
                "\t\tout[k] = strings.TrimSpace(v)\n"
                "\t}\n"
                "\treturn out\n"
                "}\n"
                "\n"
                "func Esc(s string) string { return url.QueryEscape(s) }\n"
                "func PEsc(s string) string { return url.PathEscape(s) }\n"
                "func JoinAll(dir, name string) string { return filepath.Join(dir, \"auth\", name) }\n"
                "func BaseOf(p string) string { return filepath.Base(p) }\n"
                "func DirOf(p string) string { return filepath.Dir(p) }\n"
                "func ExtOf(p string) string { return filepath.Ext(p) }\n"
                "\n"
                "func Strip(raw string) string {\n"
                "\ttrimmed := strings.TrimSpace(raw)\n"
                "\tif trimmed == \"\" {\n"
                "\t\treturn \"\"\n"
                "\t}\n"
                "\tif len(trimmed) >= 7 && strings.EqualFold(trimmed[:7], \"bearer \") {\n"
                "\t\ttrimmed = strings.TrimSpace(trimmed[7:])\n"
                "\t}\n"
                "\tif len(trimmed) >= 6 && strings.EqualFold(trimmed[:6], \"token=\") {\n"
                "\t\ttrimmed = strings.TrimSpace(trimmed[6:])\n"
                "\t}\n"
                "\treturn trimmed\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            expected = ["app:b64", "app:base_of", "app:dir_of", "app:esc", "app:ext_of", "app:has_token",
                        "app:join_all", "app:log_label", "app:p_esc", "app:parse_k_v", "app:sort_by_len",
                        "app:sort_desc", "app:strip", "app:verify"]
            self.assertEqual(sorted(state["units"]), expected)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), expected, report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_fixed_arrays_byte_range_and_compound_bitwise(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n"
                "\n"
                "import (\n"
                "\t\"encoding/base64\"\n"
                "\t\"strings\"\n"
                ")\n"
                "\n"
                "func IsPublicIPv4(s string) bool {\n"
                "\tvar octets [4]int\n"
                "\tfor i, part := range strings.Split(s, \".\") {\n"
                "\t\tif i >= 4 { return false }\n"
                "\t\tn := 0\n"
                "\t\tif part == \"\" { return false }\n"
                "\t\tfor _, c := range part {\n"
                "\t\t\tif c < '0' || c > '9' { return false }\n"
                "\t\t\tn = n*10 + int(c-'0')\n"
                "\t\t}\n"
                "\t\tif n > 255 { return false }\n"
                "\t\toctets[i] = n\n"
                "\t}\n"
                "\tswitch {\n"
                "\tcase octets[0] == 0, octets[0] == 10:\n"
                "\t\treturn false\n"
                "\tcase octets[0] == 127:\n"
                "\t\treturn false\n"
                "\tcase octets[0] == 169 && octets[1] == 254:\n"
                "\t\treturn false\n"
                "\tcase octets[0] == 172 && octets[1] >= 16 && octets[1] <= 31:\n"
                "\t\treturn false\n"
                "\tcase octets[0] == 192 && octets[1] == 168:\n"
                "\t\treturn false\n"
                "\tcase octets[0] >= 224:\n"
                "\t\treturn false\n"
                "\t}\n"
                "\treturn true\n"
                "}\n"
                "\n"
                "func CursorChecksumAt(unixMinutes int64, machineID string) string {\n"
                "\tts := uint64(unixMinutes)\n"
                "\tbytes6 := []byte{\n"
                "\t\tbyte(ts >> 40), byte(ts >> 32), byte(ts >> 24),\n"
                "\t\tbyte(ts >> 16), byte(ts >> 8), byte(ts),\n"
                "\t}\n"
                "\tkey := 165\n"
                "\tfor i, b := range bytes6 {\n"
                "\t\tb = (b ^ byte(key)) + byte(i%256)\n"
                "\t\tb &= 0xFF\n"
                "\t\tbytes6[i] = b\n"
                "\t\tkey = int(b)\n"
                "\t}\n"
                "\treturn base64.RawURLEncoding.EncodeToString(bytes6) + machineID\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:cursor_checksum_at", "app:is_public_i_pv4"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:cursor_checksum_at", "app:is_public_i_pv4"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_bitwise_not_div_mod_assign_and_literal_ranges(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n"
                "\n"
                "import \"encoding/hex\"\n"
                "\n"
                "func Itoa(n int) string {\n"
                "\tif n == 0 { return \"0\" }\n"
                "\tvar buf [20]byte\n"
                "\ti := len(buf)\n"
                "\tfor n > 0 {\n"
                "\t\ti--\n"
                "\t\tbuf[i] = byte('0' + n%10)\n"
                "\t\tn /= 10\n"
                "\t}\n"
                "\treturn string(buf[i:])\n"
                "}\n"
                "\n"
                "func DescendingTimeHex(timeMs uint64, counter uint64) string {\n"
                "\tcurrent := timeMs*0x1000 + counter\n"
                "\tvalue := ^current & (uint64(1)<<48 - 1)\n"
                "\tvar timeBytes [6]byte\n"
                "\tfor i := range 6 {\n"
                "\t\ttimeBytes[i] = byte((value >> (40 - 8*uint64(i))) & 0xff)\n"
                "\t}\n"
                "\treturn hex.EncodeToString(timeBytes[:])\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:descending_time_hex", "app:itoa"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:descending_time_hex", "app:itoa"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_path_package_and_ext_edge_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n"
                "\n"
                "import (\n"
                "\t\"path\"\n"
                "\t\"strings\"\n"
                ")\n"
                "\n"
                "func JailbreakFileStem(p string) string {\n"
                "\tbase := path.Base(p)\n"
                "\treturn strings.TrimSuffix(base, path.Ext(base))\n"
                "}\n"
                "\n"
                "func IsCandidate(p string) bool {\n"
                "\tbase := strings.ToLower(path.Base(p))\n"
                "\tfor _, readme := range []string{\"readme.md\", \"readme.markdown\", \"readme.txt\"} {\n"
                "\t\tif base == readme { return false }\n"
                "\t}\n"
                "\treturn strings.HasSuffix(base, \".json\")\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:is_candidate", "app:jailbreak_file_stem"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:is_candidate", "app:jailbreak_file_stem"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_indexfunc_formatuint_parsebool_path_abs_and_runelen(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n"
                "\n"
                "import (\n"
                "\t\"path/filepath\"\n"
                "\t\"strconv\"\n"
                "\t\"strings\"\n"
                "\t\"unicode/utf8\"\n"
                ")\n"
                "\n"
                "func FmtUint(n uint64) string { return strconv.FormatUint(n, 10) }\n"
                "\n"
                "func ParseB(s string) bool {\n"
                "\tb, err := strconv.ParseBool(strings.TrimSpace(s))\n"
                "\tif err != nil { return false }\n"
                "\treturn b\n"
                "}\n"
                "\n"
                "func FirstSlash(s string) int64 {\n"
                "\treturn int64(strings.IndexFunc(s, func(r rune) bool { return r == '/' }))\n"
                "}\n"
                "\n"
                "func IsAbsP(p string) bool { return filepath.IsAbs(p) }\n"
                "func Slash(p string) string { return filepath.ToSlash(p) }\n"
                "\n"
                "func RuneLenOf(r int) int {\n"
                "\treturn utf8.RuneLen(rune(r))\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            expected = ["app:first_slash", "app:fmt_uint", "app:is_abs_p", "app:parse_b", "app:rune_len_of", "app:slash"]
            self.assertEqual(sorted(state["units"]), expected)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), expected, report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_strings_and_cmp_compare(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n"
                "\n"
                "import (\n"
                "\t\"cmp\"\n"
                "\t\"strings\"\n"
                ")\n"
                "\n"
                "func C(a, b string) int { return strings.Compare(a, b) }\n"
                "func N(a, b int) int { return cmp.Compare(a, b) }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(sorted(state["units"]), ["app:c", "app:n"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), ["app:c", "app:n"], report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_unicode_helpers_rune_escapes_and_constant_index_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n"
                "\n"
                "import (\n"
                "\t\"strings\"\n"
                "\t\"unicode\"\n"
                ")\n"
                "\n"
                "func NormalizeStem(stem string) string {\n"
                "\tvar b strings.Builder\n"
                "\tpendingSep := false\n"
                "\tfor _, r := range strings.ToLower(strings.TrimSpace(stem)) {\n"
                "\t\tswitch {\n"
                "\t\tcase unicode.IsLetter(r) || unicode.IsDigit(r) || r == '.':\n"
                "\t\t\tif pendingSep && b.Len() > 0 { b.WriteByte('-') }\n"
                "\t\t\tpendingSep = false\n"
                "\t\t\tb.WriteRune(r)\n"
                "\t\tdefault:\n"
                "\t\t\tpendingSep = true\n"
                "\t\t}\n"
                "\t}\n"
                "\treturn strings.Trim(b.String(), \"-\")\n"
                "}\n"
                "\n"
                "func TitleCase(s string) string {\n"
                "\tlower := strings.ToLower(s)\n"
                "\twords := strings.Fields(lower)\n"
                "\tfor i, w := range words {\n"
                "\t\tr := []rune(w)\n"
                "\t\tr[0] = unicode.ToUpper(r[0])\n"
                "\t\twords[i] = string(r)\n"
                "\t}\n"
                "\treturn strings.Join(words, \" \")\n"
                "}\n"
                "\n"
                "func NormalizeSig(raw string) string {\n"
                "\tvar b strings.Builder\n"
                "\tb.Grow(len(raw))\n"
                "\tfor _, r := range raw {\n"
                "\t\tswitch r {\n"
                "\t\tcase ' ', '\\t', '\\n', '\\r', '\\u200B', '\\u200C', '\\u200D', '\\u2060', '\\uFEFF':\n"
                "\t\t\tcontinue\n"
                "\t\tdefault:\n"
                "\t\t\tb.WriteRune(r)\n"
                "\t\t}\n"
                "\t}\n"
                "\treturn b.String()\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            expected = ["app:normalize_sig", "app:normalize_stem", "app:title_case"]
            self.assertEqual(sorted(state["units"]), expected)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), expected, report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_url_parse_fields_methods_and_query(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "urlparse.go").write_text(
                "package app\n"
                "\n"
                "import (\n"
                "\t\"net/url\"\n"
                "\t\"path\"\n"
                "\t\"strconv\"\n"
                "\t\"strings\"\n"
                ")\n"
                "\n"
                "func Edge(raw string) bool {\n"
                "\tu, err := url.Parse(strings.TrimSpace(raw))\n"
                "\tif err != nil { return false }\n"
                "\thost := strings.ToLower(u.Hostname())\n"
                "\tif host == \"vercel.app\" || strings.HasSuffix(host, \".vercel.app\") { return true }\n"
                "\treturn strings.HasSuffix(strings.ToLower(u.Path), \"/.netlify/functions/relay\")\n"
                "}\n"
                "\n"
                "func IsValid(v string) bool {\n"
                "\tparsed, err := url.Parse(v)\n"
                "\tif err != nil || parsed.Host == \"\" { return false }\n"
                "\treturn parsed.Scheme == \"http\" || parsed.Scheme == \"https\"\n"
                "}\n"
                "\n"
                "func BaseName(rawURL string) string {\n"
                "\tu, err := url.Parse(rawURL)\n"
                "\tif err != nil { return \"prompt.md\" }\n"
                "\tbase := path.Base(u.Path)\n"
                "\tif base == \"\" || base == \".\" || base == \"/\" { return u.Hostname() }\n"
                "\treturn base\n"
                "}\n"
                "\n"
                "func PortOf(s string) int64 {\n"
                "\tu, err := url.Parse(s)\n"
                "\tif err != nil { return 0 }\n"
                "\tp, err := strconv.Atoi(u.Port())\n"
                "\tif err != nil { return 0 }\n"
                "\treturn int64(p)\n"
                "}\n"
                "\n"
                "func CleanAuthCode(code string) string {\n"
                "\tif code == \"\" { return \"\" }\n"
                "\tif u, err := url.Parse(code); err == nil && u.Query().Get(\"code\") != \"\" {\n"
                "\t\treturn u.Query().Get(\"code\")\n"
                "\t}\n"
                "\treturn code\n"
                "}\n"
                "\n"
                "func HasX(s string) bool {\n"
                "\tu, err := url.Parse(s)\n"
                "\tif err != nil { return false }\n"
                "\treturn u.Query().Has(\"x\")\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            expected = ["urlparse:base_name", "urlparse:clean_auth_code", "urlparse:edge", "urlparse:has_x", "urlparse:is_valid", "urlparse:port_of"]
            self.assertEqual(sorted(state["units"]), expected)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), expected, report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_os_environment_helpers_and_capability_propagation(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n"
                "\n"
                "import (\n"
                "\t\"os\"\n"
                "\t\"strings\"\n"
                ")\n"
                "\n"
                "func FeatureOn() bool {\n"
                "\tv := strings.ToLower(strings.TrimSpace(os.Getenv(\"FEATURE_FLAG\")))\n"
                "\treturn v != \"0\" && v != \"false\" && v != \"off\"\n"
                "}\n"
                "\n"
                "func EnvOr(name string, def string) string {\n"
                "\tif v, ok := os.LookupEnv(name); ok && v != \"\" { return v }\n"
                "\treturn def\n"
                "}\n"
                "\n"
                "func Caller() bool { return !FeatureOn() }\n"
                "\n"
                "func HomeCfg() string {\n"
                "\thome, err := os.UserHomeDir()\n"
                "\tif err != nil { return \"/fallback\" }\n"
                "\treturn home + \"/.config\"\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            expected = ["app:caller", "app:env_or", "app:feature_on", "app:home_cfg"]
            self.assertEqual(sorted(state["units"]), expected)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), expected, report["skipped"])
            port = (project / "blood/port.blood").read_text()
            self.assertEqual(len(ba.env_needing_functions(port)), 4)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)
            self.assertIn("provide { std.sys.Host }", (project / "blood/port_tests.blood").read_text())

    def test_go_draft_http_net_urlvalues_and_strconv_formatting(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "web_helpers.go").write_text(
                "package app\n"
                "\n"
                "import (\n"
                "\t\"math\"\n"
                "\t\"net\"\n"
                "\t\"net/http\"\n"
                "\t\"net/url\"\n"
                "\t\"strconv\"\n"
                "\t\"strings\"\n"
                ")\n"
                "\n"
                "func CrudVerb(method string) string {\n"
                "\tswitch method {\n"
                "\tcase http.MethodPost: return \"create\"\n"
                "\tcase http.MethodPut, http.MethodPatch: return \"update\"\n"
                "\tcase http.MethodDelete: return \"delete\"\n"
                "\tcase http.MethodGet, http.MethodHead: return \"read\"\n"
                "\tdefault: return method\n"
                "\t}\n"
                "}\n"
                "\n"
                "func OutcomeForStatus(status int) string {\n"
                "\tswitch {\n"
                "\tcase status == http.StatusUnauthorized || status == http.StatusForbidden || status == http.StatusTooManyRequests:\n"
                "\t\treturn \"denied\"\n"
                "\tcase status >= 400 || status == 0:\n"
                "\t\treturn \"failure\"\n"
                "\tdefault:\n"
                "\t\treturn \"success\"\n"
                "\t}\n"
                "}\n"
                "\n"
                "func OwnedHeader(name string) bool {\n"
                "\tswitch http.CanonicalHeaderKey(name) {\n"
                "\tcase \"X-Media-Items\", \"X-Media-Bytes\":\n"
                "\t\treturn true\n"
                "\t}\n"
                "\treturn false\n"
                "}\n"
                "\n"
                "func JoinHost(scheme string, host string, port string) string {\n"
                "\tif (scheme == \"https\" && port == \"443\") || (scheme == \"http\" && port == \"80\") { port = \"\" }\n"
                "\tif port != \"\" { return net.JoinHostPort(host, port) }\n"
                "\tif strings.Contains(host, \":\") { return \"[\" + host + \"]\" }\n"
                "\treturn host\n"
                "}\n"
                "\n"
                "func SplitHost(rest string) string {\n"
                "\thost, port, err := net.SplitHostPort(rest)\n"
                "\tif err != nil { return \"\" }\n"
                "\treturn host + \":\" + port\n"
                "}\n"
                "\n"
                "func IsLoopHost(host string) bool {\n"
                "\tif host == \"localhost\" { return true }\n"
                "\tip := net.ParseIP(host)\n"
                "\treturn ip != nil && ip.IsLoopback()\n"
                "}\n"
                "\n"
                "func IsPrivateAddr(addr string) bool {\n"
                "\traw := strings.ToLower(strings.Trim(addr, \"[]\"))\n"
                "\tif mapped, ok := strings.CutPrefix(raw, \"::ffff:\"); ok { raw = mapped }\n"
                "\tip := net.ParseIP(raw)\n"
                "\tif ip == nil { return true }\n"
                "\tif ip.IsLoopback() || ip.IsPrivate() || ip.IsLinkLocalUnicast() || ip.IsLinkLocalMulticast() || ip.IsUnspecified() || ip.IsMulticast() {\n"
                "\t\treturn true\n"
                "\t}\n"
                "\treturn false\n"
                "}\n"
                "\n"
                "func IsMulticastOnly(s string) bool {\n"
                "\tip := net.ParseIP(s)\n"
                "\tif ip == nil { return false }\n"
                "\treturn ip.IsMulticast()\n"
                "}\n"
                "\n"
                "func FormBody(at string, freq string) string {\n"
                "\tbody := url.Values{}\n"
                "\tif at != \"\" { body.Set(\"at\", at) }\n"
                "\tbody.Set(\"f.req\", freq)\n"
                "\treturn body.Encode()\n"
                "}\n"
                "\n"
                "func AuthURL(base string, clientID string, state string) string {\n"
                "\tparams := url.Values{\"client_id\": {clientID}, \"state\": {state}}\n"
                "\tif clientID == \"placeholder\" { params.Set(\"agent_hint\", \"test value\") }\n"
                "\treturn base + \"?\" + params.Encode()\n"
                "}\n"
                "\n"
                "func NumSpeakers(raw string) string {\n"
                "\tif raw == \"\" { return \"\" }\n"
                "\tn, err := strconv.ParseFloat(raw, 64)\n"
                "\tif err != nil || math.IsNaN(n) || math.IsInf(n, 0) || n != math.Trunc(n) { return \"\" }\n"
                "\tif n < 1 || n > 32 { return \"\" }\n"
                "\treturn strconv.FormatFloat(n, 'f', -1, 64)\n"
                "}\n"
                "\n"
                "func PerTokenPrice(ratePer1M float64) string {\n"
                "\tif ratePer1M == 0 { return \"0\" }\n"
                "\tperToken := ratePer1M / 1000000.0\n"
                "\tstr := strconv.FormatFloat(perToken, 'f', 12, 64)\n"
                "\tstr = strings.TrimRight(str, \"0\")\n"
                "\tstr = strings.TrimRight(str, \".\")\n"
                "\tif str == \"\" { return \"0\" }\n"
                "\treturn str\n"
                "}\n"
                "\n"
                "func QuoteArg(arg string) string {\n"
                "\tif arg == \"\" { return \"''\" }\n"
                "\tif !strings.ContainsAny(arg, \" \\t\\n\\\"'\\\\\") { return arg }\n"
                "\treturn strconv.Quote(arg)\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            expected = [
                "web_helpers:auth_u_r_l", "web_helpers:crud_verb", "web_helpers:form_body",
                "web_helpers:is_loop_host", "web_helpers:is_multicast_only", "web_helpers:is_private_addr",
                "web_helpers:join_host", "web_helpers:num_speakers", "web_helpers:outcome_for_status",
                "web_helpers:owned_header", "web_helpers:per_token_price", "web_helpers:quote_arg",
                "web_helpers:split_host",
            ]
            self.assertEqual(sorted(state["units"]), expected)
            self.assertEqual(sorted(report["drafted"]), expected, report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_os_files_json_marshal_and_eval_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "fs_json.go").write_text(
                "package app\n"
                "\n"
                "import (\n"
                "\t\"encoding/json\"\n"
                "\t\"os\"\n"
                "\t\"path/filepath\"\n"
                ")\n"
                "\n"
                "func ReadOr(path string, def string) string {\n"
                "\tdata, err := os.ReadFile(path)\n"
                "\tif err != nil { return def }\n"
                "\treturn string(data) + \"!\"\n"
                "}\n"
                "\n"
                "func FileSize(path string) int64 {\n"
                "\tinfo, err := os.Stat(path)\n"
                "\tif err != nil { return -1 }\n"
                "\tif info.IsDir() { return -2 }\n"
                "\treturn info.Size()\n"
                "}\n"
                "\n"
                "func SameLink(path string) string {\n"
                "\ttarget, err := os.Readlink(path)\n"
                "\tif err != nil { return \"\" }\n"
                "\treturn target\n"
                "}\n"
                "\n"
                "func LExists(p string) bool {\n"
                "\t_, err := os.Lstat(p)\n"
                "\treturn err == nil\n"
                "}\n"
                "\n"
                "func JSONQuote(s string) string {\n"
                "\tb, err := json.Marshal(s)\n"
                "\tif err != nil { return \"\\\"\\\"\" }\n"
                "\treturn string(b)\n"
                "}\n"
                "\n"
                "func MetadataUserID(deviceID string, accountUUID string, sessionID string) string {\n"
                "\tb, _ := json.Marshal(map[string]string{\n"
                "\t\t\"device_id\":    deviceID,\n"
                "\t\t\"account_uuid\": accountUUID,\n"
                "\t\t\"session_id\":   sessionID,\n"
                "\t})\n"
                "\treturn string(b)\n"
                "}\n"
                "\n"
                "func Resolved(path string) string {\n"
                "\tif resolved, err := filepath.EvalSymlinks(path); err == nil {\n"
                "\t\treturn resolved\n"
                "\t}\n"
                "\treturn filepath.Clean(path)\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            expected = [
                "fs_json:file_size", "fs_json:j_s_o_n_quote", "fs_json:l_exists",
                "fs_json:metadata_user_i_d", "fs_json:read_or", "fs_json:resolved", "fs_json:same_link",
            ]
            self.assertEqual(sorted(state["units"]), expected)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), expected, report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_fmt_fprintf_and_bytes_contains(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "fmt_bytes.go").write_text(
                "package app\n"
                "\n"
                "import (\n"
                "\t\"bytes\"\n"
                "\t\"fmt\"\n"
                "\t\"strings\"\n"
                ")\n"
                "\n"
                "func EncodeURIComponent(s string) string {\n"
                "\tconst safe = \"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.!~*'()\"\n"
                "\tvar b strings.Builder\n"
                "\tb.Grow(len(s) * 3)\n"
                "\tfor i := range len(s) {\n"
                "\t\tif strings.IndexByte(safe, s[i]) >= 0 {\n"
                "\t\t\tb.WriteByte(s[i])\n"
                "\t\t\tcontinue\n"
                "\t\t}\n"
                "\t\tfmt.Fprintf(&b, \"%%%02X\", s[i])\n"
                "\t}\n"
                "\treturn b.String()\n"
                "}\n"
                "\n"
                "func HostsEntry(domain string) string {\n"
                "\tvar b strings.Builder\n"
                "\tb.WriteString(\"\\n# 9router-mitm\\n\")\n"
                "\tfmt.Fprintf(&b, \"127.0.0.1 %s # 9router-mitm\\n\", domain)\n"
                "\tb.WriteString(\"# end 9router-mitm\\n\")\n"
                "\treturn b.String()\n"
                "}\n"
                "\n"
                "func ArgsJSON(name string, val string) string {\n"
                "\tvar b strings.Builder\n"
                "\tb.WriteString(\"{\")\n"
                "\tfmt.Fprintf(&b, \"%q:%s\", name, val)\n"
                "\tb.WriteString(\"}\")\n"
                "\treturn b.String()\n"
                "}\n"
                "\n"
                "func HasTag(raw string, needle string) bool {\n"
                "\treturn bytes.Contains([]byte(raw), []byte(needle))\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            expected = ["fmt_bytes:args_j_s_o_n", "fmt_bytes:encode_u_r_i_component", "fmt_bytes:has_tag", "fmt_bytes:hosts_entry"]
            self.assertEqual(sorted(state["units"]), expected)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), expected, report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_go_draft_exec_look_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "look.go").write_text(
                "package app\n"
                "\n"
                "import \"os/exec\"\n"
                "\n"
                "func FindTool(name string) string {\n"
                "\tif p, err := exec.LookPath(name); err == nil { return p }\n"
                "\treturn \"\"\n"
                "}\n"
                "\n"
                "func HasTool(name string) bool {\n"
                "\t_, err := exec.LookPath(name)\n"
                "\treturn err == nil\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            expected = ["look:find_tool", "look:has_tool"]
            self.assertEqual(sorted(state["units"]), expected)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(report["drafted"]), expected, report["skipped"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("javac") and shutil.which("java"), "JDK not installed")
    def test_java_builtin_arrays_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "App.java").write_text(
                "public class App {\n"
                "    public static long sum(long[] xs) {\n        long total = 0;\n        for (long x : xs) total += x;\n        return total;\n    }\n\n"
                "    public static long[] echoList(long[] xs) {\n        return xs;\n    }\n}\n"
            )
            units = ba.discover_java_units(project)
            self.assertEqual([(u["key"], u["arg_types"], u["return_type"]) for u in units],
                             [("App:sum", ["list<i64>"], "i64"), ("App:echoList", ["list<i64>"], "list<i64>")])
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            sum_unit = state["units"]["App:sum"]
            echo_unit = state["units"]["App:echoList"]
            self.assertEqual(sum_unit["arg_types"], ["list<i64>"])
            self.assertEqual(echo_unit["return_type"], "list<i64>")
            self.assertTrue(any(record["result"] == [1, 0] for record in echo_unit["records"]))

    @unittest.skipUnless(shutil.which("g++"), "g++ not installed")
    def test_cpp_builtin_vector_record_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.cpp").write_text(
                "#include <vector>\n\n"
                "std::vector<long long> echo_vec(const std::vector<long long>& xs) {\n    return xs;\n}\n"
            )
            self.assertEqual([(u["key"], u["arg_types"], u["return_type"]) for u in ba.discover_cpp_units(project)],
                             [("app:echo_vec", ["list<i64>"], "list<i64>")])
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(state["units"]["app:echo_vec"]["arg_types"], ["list<i64>"])
            self.assertEqual(state["units"]["app:echo_vec"]["return_type"], "list<i64>")
            self.assertTrue(any(record["result"] == [1, 0] for record in state["units"]["app:echo_vec"]["records"]))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:echo_vec"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("g++") and shutil.which("javac") and shutil.which("java"), "g++/JDK not installed")
    def test_cpp_and_java_range_for_list_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.cpp").write_text(
                "#include <vector>\n\nlong long sum_vec(const std::vector<long long>& xs) {\n    long long total = 0;\n    for (long long x : xs) {\n        total += x;\n    }\n    return total;\n}\n\n"
                "std::vector<long long> echo_vec(const std::vector<long long>& xs) {\n    return xs;\n}\n"
            )
            (project / "App.java").write_text(
                "public class App {\n"
                "    public static long sum(long[] xs) {\n        long total = 0;\n        for (long x : xs) {\n            total += x;\n        }\n        return total;\n    }\n\n"
                "    public static long[] echoList(long[] xs) {\n        return xs;\n    }\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["App:echoList", "App:sum", "app:echo_vec", "app:sum_vec"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("ruby"), "ruby not installed")
    def test_ruby_builtin_list_recording_and_drafting(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rb").write_text(
                "def total(xs)\n  total = 0\n  for x in xs\n    total = total + x\n  end\n  total\nend\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(state["units"]["app:total"]["arg_types"], ["list<i64>"])
            self.assertGreaterEqual(state["units"]["app:total"]["cases"], 2)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:total"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("lua") or shutil.which("lua5.4") or shutil.which("lua5.3"), "lua not installed")
    def test_lua_builtin_list_recording(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.lua").write_text(
                "function first_len(xs)\n  if #xs == 0 then\n    return 0\n  end\n  return #xs + xs[1]\nend\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            unit = state["units"]["app:first_len"]
            self.assertEqual(unit["arg_types"], ["list<i64>"])
            self.assertEqual(unit["return_type"], "i64")
            self.assertGreaterEqual(unit["cases"], 2)

    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_builtin_map_range_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\n"
                "func SumMap(m map[string]int64) int64 {\n\ttotal := int64(0)\n\tfor _, v := range m {\n\t\ttotal += v\n\t}\n\treturn total\n}\n\n"
                "func EchoMap(m map[string]int64) map[string]int64 {\n\treturn m\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(state["units"]["app:sum_map"]["arg_types"], ["map<str, i64>"])
            self.assertEqual(state["units"]["app:echo_map"]["return_type"], "map<str, i64>")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:echo_map", "app:sum_map"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("lua") or shutil.which("lua5.4") or shutil.which("lua5.3"), "lua not installed")
    def test_lua_draft_translates_one_based_indices(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.lua").write_text(
                "function first_len(xs)\n  if #xs == 0 then\n    return 0\n  end\n  return #xs + xs[1]\nend\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:first_len"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("lua") or shutil.which("lua5.4") or shutil.which("lua5.3"), "lua not installed")
    def test_lua_draft_translates_stepped_numeric_for(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.lua").write_text(
                "function sum_down(n)\n  local total = 0\n  for i = n, 1, -1 do\n    total = total + i\n  end\n  return total\nend\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:sum_down"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("perl"), "perl not installed")
    def test_perl_builtin_transfuse_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.pl").write_text(
                "sub add {\n    my ($a, $b) = @_;\n    return $a + $b;\n}\n\n"
                "sub clamp {\n    my ($x, $lo, $hi) = @_;\n    if ($x < $lo) { return $lo; }\n    elsif ($x > $hi) { return $hi; }\n    return $x;\n}\n"
            )
            self.assertEqual([u["key"] for u in ba.discover_perl_units(project)], ["app:add", "app:clamp"])
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(state["units"]["app:add"]["backend"], "perl")
            self.assertEqual(state["units"]["app:add"]["arg_types"], ["i64", "i64"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:add", "app:clamp"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_builtin_map_key_value_range_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\n"
                "func SumA(m map[string]int64) int64 {\n\ttotal := int64(0)\n\tfor k, v := range m {\n\t\tif k == \"a\" {\n\t\t\ttotal += v\n\t\t}\n\t}\n\treturn total\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:sum_a"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_language_guidance_mentions_all_builtin_backends(self):
        guidance = ba.SETUP_SKILL
        for name in ("Python", "JavaScript", "TypeScript", "Go", "C++", "Rust", "Ruby", "Java", "Bash", "Lua", "Perl"):
            self.assertIn(name, guidance)
        self.assertIn("languages --check", guidance)
        self.assertIn("status <project> --agent", guidance)
        scan_tool = next(tool for tool in ba.MCP_TOOLS if tool["name"] == "scan")
        self.assertIn("built-in languages", scan_tool["description"])
        self.assertIn("Perl", ba.EXPLAIN_TOPICS["draft"][1])

    @unittest.skipUnless(shutil.which("perl"), "perl not installed")
    def test_perl_builtin_arrayref_loop_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.pl").write_text(
                "sub sum_all {\n    my ($xs) = @_;\n    die \"not array\" unless ref($xs) eq 'ARRAY';\n"
                "    my $total = 0;\n    for my $x (@$xs) {\n        $total += $x;\n    }\n    return $total;\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(state["units"]["app:sum_all"]["arg_types"], ["list<i64>"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:sum_all"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_builtin_map_key_only_range_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\n"
                "func CountKeys(m map[string]int64) int64 {\n\ttotal := int64(0)\n\tfor k := range m {\n\t\tif k == \"a\" || k == \"b\" {\n\t\t\ttotal += 1\n\t\t}\n\t}\n\treturn total\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:count_keys"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("perl"), "perl not installed")
    def test_perl_builtin_shift_parameter_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.pl").write_text("sub inc {\n    my $x = shift;\n    return $x + 1;\n}\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(state["units"]["app:inc"]["arg_types"], ["i64"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:inc"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("perl"), "perl not installed")
    def test_perl_builtin_unless_statement_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.pl").write_text(
                "sub pos_or_zero {\n    my ($x) = @_;\n    unless ($x < 0) {\n        return $x;\n    }\n    return 0;\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:pos_or_zero"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("ruby"), "ruby not installed")
    def test_ruby_builtin_until_loop_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rb").write_text(
                "def count_down(n)\n  total = 0\n  until n <= 0\n    total += n\n    n -= 1\n  end\n  total\nend\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:count_down"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("lua") or shutil.which("lua5.4") or shutil.which("lua5.3"), "lua not installed")
    def test_lua_builtin_string_byte_length_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.lua").write_text("function str_len(s)\n  return #s\nend\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(state["units"]["app:str_len"]["arg_types"], ["str"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:str_len"])
            self.assertEqual(ba.run_gate(project, state, held_out=1), 0)

    @unittest.skipUnless(shutil.which("rustc"), "rustc not installed")
    def test_rust_builtin_string_length_methods_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rs").write_text(
                "fn bytes(s: &str) -> i64 {\n    s.len() as i64\n}\n\nfn chars(s: &str) -> i64 {\n    s.chars().count() as i64\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:bytes", "app:chars"])
            self.assertEqual(ba.run_gate(project, state, held_out=1), 0)

    @unittest.skipUnless(shutil.which("ruby"), "ruby not installed")
    def test_ruby_builtin_string_methods_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rb").write_text(
                "def up(s)\n  s.upcase\nend\n\ndef down(s)\n  s.downcase\nend\n\ndef strip(s)\n  s.strip\nend\n\ndef sw(s)\n  s.start_with?(\"a\")\nend\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:down", "app:strip", "app:sw", "app:up"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("rustc"), "rustc not installed")
    def test_rust_builtin_string_methods_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rs").write_text(
                "fn trim_it(s: &str) -> String {\n    s.trim().to_string()\n}\n\nfn shout(s: &str) -> String {\n    s.to_uppercase()\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:shout", "app:trim_it"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("ruby"), "ruby not installed")
    def test_ruby_builtin_empty_predicate_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rb").write_text("def is_empty(s)\n  s.empty?\nend\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:is_empty"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("rustc"), "rustc not installed")
    def test_rust_builtin_string_predicates_and_replace_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rs").write_text(
                "fn starts(s: &str) -> bool { s.starts_with(\"a\") }\n"
                "fn ends(s: &str) -> bool { s.ends_with(\"z\") }\n"
                "fn has(s: &str) -> bool { s.contains(\"b\") }\n"
                "fn empty(s: &str) -> bool { s.is_empty() }\n"
                "fn swap(s: &str) -> String { s.replace(\"a\", \"x\") }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:empty", "app:ends", "app:has", "app:starts", "app:swap"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("g++"), "g++ not installed")
    def test_cpp_builtin_string_length_and_empty_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.cpp").write_text(
                "#include <string>\n\nlong long slen(std::string s) {\n    return s.size();\n}\n\nbool sempty(std::string s) {\n    return s.empty();\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:sempty", "app:slen"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("javac"), "javac not installed")
    def test_java_builtin_string_length_and_empty_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "App.java").write_text(
                "public class App {\n    public static long slen(String s) {\n        return s.length();\n    }\n    public static boolean sempty(String s) {\n        return s.isEmpty();\n    }\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["App:sempty", "App:slen"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("javac"), "javac not installed")
    def test_java_builtin_string_contains_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "App.java").write_text(
                "public class App {\n    public static boolean has(String s) { return s.contains(\"b\"); }\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["App:has"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("javac"), "javac not installed")
    def test_java_builtin_string_equals_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "App.java").write_text(
                "public class App {\n    public static boolean same(String s) { return s.equals(\"a\"); }\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["App:same"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_status_agent_compact_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["status", str(project), "--agent"]), 0)
            lines = buf.getvalue().splitlines()
            self.assertEqual(len(lines), 1)
            payload = json.loads(lines[0])
            self.assertEqual(payload["summary"]["total"], 1)
            self.assertEqual(payload["summary"]["by_language"], {"python": 1})
            self.assertEqual(payload["unported"], ["calc:add"])
            self.assertTrue(payload["next"].startswith("blood-anything draft"))
            self.assertTrue(payload["paths"]["port"].endswith("blood/port.blood"))
            self.assertIn("skipped", payload)

    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_builtin_len_string_and_slice_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\nfunc slen(s string) int64 {\n\treturn int64(len(s))\n}\n\nfunc llen(xs []int64) int64 {\n\treturn int64(len(xs))\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:llen", "app:slen"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_doctor_human_toolchain_line(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            ba.main(["doctor"])
        self.assertTrue(any(line.startswith("toolchains: ") and " available" in line for line in buf.getvalue().splitlines()))

    def test_doctor_reports_toolchain_summary(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ba.main(["doctor", "--json"])
        payload = json.loads(buf.getvalue())
        summary = payload["toolchain_summary"]
        self.assertEqual(set(summary["available"]) | set(summary["missing"]), set(payload["toolchains"]))
        self.assertFalse(set(summary["available"]) & set(summary["missing"]))
        self.assertIn("python", summary["available"])
        self.assertEqual(rc, 0 if payload["compiler"]["supported"] else 1)

    @unittest.skipUnless(shutil.which("rustc"), "rustc not installed")
    def test_rust_builtin_split_whitespace_count_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rs").write_text("fn words(s: &str) -> i64 { s.split_whitespace().count() as i64 }\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:words"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_snippet_drafts_python_from_stdin(self):
        source = "def double(x: int) -> int:\n    return x * 2\n"
        old_stdin = sys.stdin
        sys.stdin = io.StringIO(source)
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["snippet", "--language", "python", "--json"]), 0)
        finally:
            sys.stdin = old_stdin
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["drafted"], ["app:double"])
        self.assertIn("pub fn app_double(x: i64) -> i64", payload["blood"])
        self.assertEqual(payload["skipped"], {})

    def test_snippet_gate_verifies_pasted_function(self):
        old_stdin = sys.stdin
        sys.stdin = io.StringIO("def double(x: int) -> int:\n    return x * 2\n")
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = ba.main(["snippet", "--language", "python", "--gate", "--json"])
        finally:
            sys.stdin = old_stdin
        self.assertEqual(rc, 0)
        payload = json.loads(buf.getvalue())
        self.assertTrue(payload["gate"]["passed"])
        self.assertIn("gate passed", payload["gate"]["output"])

    def test_mcp_snippet_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            output, failed = ba.mcp_tool_call(
                "snippet",
                {"source": "def double(x: int) -> int:\n    return x * 2\n", "language": "python"},
                Path(tmp),
            )
        self.assertFalse(failed)
        payload = json.loads(output)
        self.assertEqual(payload["drafted"], ["app:double"])
        self.assertIn("pub fn app_double", payload["blood"])

    def test_translate_stdin_alias(self):
        old_stdin = sys.stdin
        sys.stdin = io.StringIO("def double(x: int) -> int:\n    return x * 2\n")
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["translate", "-", "--language", "python", "--json"]), 0)
        finally:
            sys.stdin = old_stdin
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["drafted"], ["app:double"])
        self.assertIn("pub fn app_double", payload["blood"])

    def test_snippet_only_selects_unit(self):
        source = "def double(x: int) -> int:\n    return x * 2\n\ndef triple(x: int) -> int:\n    return x * 3\n"
        old_stdin = sys.stdin
        sys.stdin = io.StringIO(source)
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["snippet", "--language", "python", "--only", "app:double", "--json"]), 0)
        finally:
            sys.stdin = old_stdin
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["drafted"], ["app:double"])
        self.assertNotIn("triple", payload["blood"])

    @unittest.skipUnless(shutil.which("javac"), "javac not installed")
    def test_java_builtin_indexof_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "App.java").write_text("public class App {\n    public static long idx(String s) { return s.indexOf(\"b\"); }\n}\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["App:idx"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("perl"), "perl not installed")
    def test_perl_builtin_string_functions_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.pl").write_text(
                "sub shout { my ($s) = @_; return uc($s); }\n"
                "sub whisper { my ($s) = @_; return lc($s); }\n"
                "sub slen { my ($s) = @_; return length($s); }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:shout", "app:slen", "app:whisper"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_snippet_out_writes_blood_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "port.blood"
            old_stdin = sys.stdin
            sys.stdin = io.StringIO("def double(x: int) -> int:\n    return x * 2\n")
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    self.assertEqual(ba.main(["snippet", "--language", "python", "--out", str(out), "--json"]), 0)
            finally:
                sys.stdin = old_stdin
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["out"], str(out.resolve()))
            self.assertIn("pub fn app_double", out.read_text())

    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_builtin_range_over_int_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\nfunc sum_to(n int64) int64 {\n\ttotal := int64(0)\n\tfor i := range n {\n\t\ttotal += int64(i)\n\t}\n\treturn total\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:sum_to"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("perl"), "perl not installed")
    def test_perl_builtin_math_functions_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.pl").write_text(
                "sub trunc_it { my ($x) = @_; return int($x); }\nsub abs_it { my ($x) = @_; return abs($x); }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:abs_it", "app:trunc_it"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("ruby"), "ruby not installed")
    def test_ruby_builtin_abs_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rb").write_text("def abs_val(x)\n  x.abs\nend\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:abs_val"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("ruby"), "ruby not installed")
    def test_ruby_builtin_floor_ceil_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rb").write_text("def floor_it(x)\n  x.floor\nend\n\ndef ceil_it(x)\n  x.ceil\nend\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:ceil_it", "app:floor_it"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("g++"), "g++ not installed")
    def test_cpp_builtin_std_min_max_abs_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.cpp").write_text(
                "#include <algorithm>\n\nlong long clamp2(long long x, long long lo, long long hi) {\n    return std::max(lo, std::min(x, hi));\n}\n\nlong long absv(long long x) {\n    return std::abs(x);\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:absv", "app:clamp2"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("javac"), "javac not installed")
    def test_java_builtin_concat_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "App.java").write_text("public class App {\n    public static String join(String a, String b) { return a.concat(b); }\n}\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["App:join"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_builtin_cap_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text("package app\n\nfunc cap_len(xs []int64) int64 {\n\treturn int64(cap(xs))\n}\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:cap_len"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_mcp_snippet_only_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            output, failed = ba.mcp_tool_call(
                "snippet",
                {"source": "def double(x: int) -> int:\n    return x * 2\n\ndef triple(x: int) -> int:\n    return x * 3\n", "language": "python", "only": "app:double"},
                Path(tmp),
            )
        self.assertFalse(failed)
        payload = json.loads(output)
        self.assertEqual(payload["drafted"], ["app:double"])
        self.assertNotIn("triple", payload["blood"])

    @unittest.skipUnless(shutil.which("g++"), "g++ not installed")
    def test_cpp_builtin_to_string_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.cpp").write_text("#include <string>\n\nstd::string to_str(long long x) {\n    return std::to_string(x);\n}\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:to_str"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("javac"), "javac not installed")
    def test_java_builtin_string_valueof_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "App.java").write_text("public class App {\n    public static String to_str(long x) { return String.valueOf(x); }\n}\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["App:to_str"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_snippet_language_aliases(self):
        old_stdin = sys.stdin
        sys.stdin = io.StringIO("def double(x: int) -> int:\n    return x * 2\n")
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["snippet", "--language", "py", "--json"]), 0)
        finally:
            sys.stdin = old_stdin
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["language"], "python")
        self.assertEqual(payload["drafted"], ["app:double"])

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_js_builtin_split_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.js").write_text("export function parts(s) { return s.split(\",\"); }\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(state["units"]["app:parts"]["return_type"], "list<str>")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:parts"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("ruby"), "ruby not installed")
    def test_ruby_builtin_split_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rb").write_text("def parts(s)\n  s.split(\",\")\nend\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:parts"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("rustc"), "rustc not installed")
    def test_rust_builtin_iter_loops_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rs").write_text(
                "fn sum_vec(xs: Vec<i64>) -> i64 {\n    let mut total = 0;\n    for x in xs.iter() {\n        total += x;\n    }\n    total\n}\n\n"
                "fn sum_into(xs: Vec<i64>) -> i64 {\n    let mut total = 0;\n    for x in xs.into_iter() {\n        total += x;\n    }\n    total\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:sum_into", "app:sum_vec"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("rustc"), "rustc not installed")
    def test_rust_builtin_vec_new_and_push_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rs").write_text(
                "fn double_all(xs: Vec<i64>) -> Vec<i64> {\n    let mut out = Vec::new();\n    for x in xs.iter() {\n        out.push(x * 2);\n    }\n    out\n}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:double_all"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_convert_runs_transfuse_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["convert", str(project)]), 0)
            output = buf.getvalue()
            self.assertIn("prepared 1 units", output)
            self.assertIn("drafted 1 units", output)
            self.assertIn("gate passed", output)

    def test_convert_json_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["convert", str(project), "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["draft"]["drafted"], ["calc:add"])
            self.assertTrue(payload["gate"]["passed"])

    @unittest.skipUnless(shutil.which("ruby"), "ruby not installed")
    def test_ruby_builtin_gsub_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rb").write_text("def swap(s)\n  s.gsub(\"a\", \"x\")\nend\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:swap"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_mcp_convert_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            output, failed = ba.mcp_tool_call("convert", {"project": str(project)}, Path(tmp))
        self.assertFalse(failed)
        payload = json.loads(output)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["draft"]["drafted"], ["calc:add"])
        self.assertTrue(payload["gate"]["passed"])

    @unittest.skipUnless(shutil.which("lua") or shutil.which("lua5.4") or shutil.which("lua5.3"), "lua not installed")
    def test_lua_builtin_math_functions_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.lua").write_text("function absv(x)\n  return math.abs(x)\nend\n\nfunction max2(a, b)\n  return math.max(a, b)\nend\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:absv", "app:max2"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_mcp_languages_check_and_status_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            out, bad = ba.mcp_tool_call("languages", {"check": True}, Path(tmp))
            self.assertFalse(bad)
            self.assertIn("toolchain_summary", json.loads(out))
            out, bad = ba.mcp_tool_call("status", {"project": str(project)}, Path(tmp))
            self.assertFalse(bad)
            payload = json.loads(out)
            self.assertEqual(payload["summary"]["total"], 1)
            out, bad = ba.mcp_tool_call("status", {"project": str(project), "agent": True}, Path(tmp))
            self.assertFalse(bad)
            compact = json.loads(out)
            self.assertIn("next", compact)
            self.assertIn("paths", compact)
            self.assertNotIn("units", compact)

    @unittest.skipUnless(shutil.which("rustc"), "rustc not installed")
    def test_rust_builtin_clone_chain_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rs").write_text("fn clone_it(s: &str) -> String { s.to_string().clone() }\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:clone_it"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_mcp_scan_language_and_limit_filters(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            out, bad = ba.mcp_tool_call("scan", {"project": str(project), "language": "python", "limit": 1}, Path(tmp))
            self.assertFalse(bad)
            payload = json.loads(out)
            self.assertEqual(len(payload["units"]), 1)
            out, bad = ba.mcp_tool_call("scan", {"project": str(project), "language": "rust"}, Path(tmp))
            self.assertFalse(bad)
            self.assertEqual(json.loads(out)["units"], [])

    def test_report_includes_language_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                ba.main(["report", str(project)])
            self.assertIn("Languages: python: 1", buf.getvalue())

    def test_explain_topics_for_snippet_convert_and_agent_status(self):
        for topic in ("snippet", "convert", "agent_status"):
            self.assertIn(topic, ba.EXPLAIN_TOPICS)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(ba.main(["explain", "snippet"]), 0)
        self.assertIn("Pasted snippets", buf.getvalue())

    def test_context_includes_by_language(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None))
            self.assertEqual(ba.context_payload(project)["by_language"], {"python": 1})

    @unittest.skipUnless(shutil.which("ruby"), "ruby not installed")
    def test_ruby_builtin_to_s_and_to_i_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rb").write_text("def to_str(x)\n  x.to_s\nend\n\ndef to_int(x)\n  x.to_i\nend\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:to_int", "app:to_str"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_snippet_file_input_and_language_aliases(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "calc.py"
            source.write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["snippet", "--language", "python3", "--file", str(source), "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["drafted"], ["app:add"])
            self.assertEqual(payload["language"], "python")
            self.assertEqual(ba.SNIPPET_ALIASES["node"], "javascript")
            self.assertEqual(ba.SNIPPET_ALIASES["cxx"], "cpp")
            self.assertIn("golang", ba.SNIPPET_LANGUAGES)

    @unittest.skipUnless(shutil.which("rustc"), "rustc not installed")
    def test_rust_builtin_as_str_chain_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rs").write_text("fn as_s(s: &str) -> String { s.to_string().as_str().to_string() }\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:as_s"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_mcp_scan_async_include_exclude_summary_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\nasync def fetch(a: int) -> int:\n    return a\n")
            out, bad = ba.mcp_tool_call("scan", {"project": str(project), "async_only": True}, Path(tmp))
            self.assertFalse(bad)
            self.assertEqual(len(json.loads(out)["units"]), 1)
            out, bad = ba.mcp_tool_call("scan", {"project": str(project), "include": "calc:add", "exclude": "fetch"}, Path(tmp))
            self.assertFalse(bad)
            self.assertEqual([u["key"] for u in json.loads(out)["units"]], ["calc:add"])
            out, bad = ba.mcp_tool_call("scan", {"project": str(project), "summary": True}, Path(tmp))
            self.assertFalse(bad)
            payload = json.loads(out)
            self.assertNotIn("units", payload)
            self.assertEqual(payload["summary"]["total"], 2)

    @unittest.skipUnless(shutil.which("go"), "go not installed")
    def test_go_strings_join_and_split_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text('package app\n\nimport "strings"\n\nfunc joinWords(xs []string) string {\n    return strings.Join(xs, ",")\n}\n\nfunc splitWords(s string) []string {\n    return strings.Split(s, ",")\n}\n')
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(sorted(json.loads(buf.getvalue())["drafted"]), ["app:join_words", "app:split_words"])
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("go"), "go not installed")
    def test_go_strings_helpers_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text('package app\n\nimport "strings"\n\nfunc trim_it(s string) string { return strings.TrimSpace(s) }\nfunc upper_it(s string) string { return strings.ToUpper(s) }\nfunc lower_it(s string) string { return strings.ToLower(s) }\nfunc has_it(s string, sub string) bool { return strings.Contains(s, sub) }\nfunc pref_it(s string, p string) bool { return strings.HasPrefix(s, p) }\nfunc suff_it(s string, p string) bool { return strings.HasSuffix(s, p) }\nfunc repl_it(s string, old string, new string) string { return strings.ReplaceAll(s, old, new) }\n')
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["drafted"]), 7)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("go"), "go not installed")
    def test_go_math_and_strconv_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text('package app\n\nimport (\n    "math"\n    "strconv"\n)\n\nfunc absv(x float64) float64 { return math.Abs(x) }\nfunc max2(a float64, b float64) float64 { return math.Max(a, b) }\nfunc min2(a float64, b float64) float64 { return math.Min(a, b) }\nfunc floorv(x float64) float64 { return math.Floor(x) }\nfunc ceilv(x float64) float64 { return math.Ceil(x) }\nfunc to_text(x int) string { return strconv.Itoa(x) }\n')
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["drafted"]), 6)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_mcp_scan_files_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            out, bad = ba.mcp_tool_call("scan", {"project": str(project), "files": True, "summary": True}, Path(tmp))
            self.assertFalse(bad)
            payload = json.loads(out)
            self.assertEqual(payload["files"], {"calc.py": 1})
            self.assertNotIn("units", payload)

    def test_explain_languages_topic(self):
        self.assertIn("languages", ba.EXPLAIN_TOPICS)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(ba.main(["explain", "languages"]), 0)
        self.assertIn("Supported languages", buf.getvalue())

    @unittest.skipUnless(shutil.which("rustc"), "rustc not installed")
    def test_rust_to_owned_and_string_from_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rs").write_text("fn owned(s: &str) -> String { s.to_owned() }\nfn greet(s: &str) -> String { String::from(s) }\nfn literal() -> String { String::from(\"hi\") }\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["drafted"]), 3)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("javac"), "javac not installed")
    def test_java_integer_long_to_string_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "App.java").write_text('public class App {\n    public static String toStr(int x) { return Integer.toString(x); }\n    public static String toLongStr(long x) { return Long.toString(x); }\n}\n')
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["drafted"]), 2)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("go"), "go not installed")
    def test_go_fmt_sprintf_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text('package app\n\nimport "fmt"\n\nfunc label(name string, n int) string { return fmt.Sprintf("%s=%d", name, n) }\nfunc pct() string { return fmt.Sprintf("100%%") }\n')
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["drafted"]), 2)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("go"), "go not installed")
    def test_go_math_trunc_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text('package app\n\nimport "math"\n\nfunc truncv(x float64) float64 { return math.Trunc(x) }\n')
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("ruby"), "ruby not installed")
    def test_ruby_numeric_predicates_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rb").write_text("def is_zero(x)\n  x.zero?\nend\n\ndef is_pos(x)\n  x.positive?\nend\n\ndef is_neg(x)\n  x.negative?\nend\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["drafted"]), 3)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("rustc"), "rustc not installed")
    def test_rust_vec_with_capacity_and_string_new_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rs").write_text("fn empty_vec() -> Vec<i64> { Vec::with_capacity(4) }\nfn empty_str() -> String { String::new() }\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["drafted"]), 2)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("ruby"), "ruby not installed")
    def test_ruby_even_odd_predicates_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rb").write_text("def is_even(x)\n  x.even?\nend\n\ndef is_odd(x)\n  x.odd?\nend\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["drafted"]), 2)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("go") and shutil.which("rustc"), "go/rustc not installed")
    def test_go_trim_prefix_suffix_and_rust_string_capacity(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text('package app\n\nimport "strings"\n\nfunc trim_pref(s string, p string) string { return strings.TrimPrefix(s, p) }\nfunc trim_suff(s string, p string) string { return strings.TrimSuffix(s, p) }\n')
            (project / "app.rs").write_text("fn empty_cap() -> String { String::with_capacity(8) }\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["drafted"]), 3)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("go") and shutil.which("ruby") and shutil.which("perl"), "go/ruby/perl not installed")
    def test_go_trim_ruby_edges_perl_abs_and_ruby_to_f(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text('package app\n\nimport "strings"\n\nfunc trim_cut(s string, cut string) string { return strings.Trim(s, cut) }\n')
            (project / "app.rb").write_text("def ls(s)\n  s.lstrip\nend\n\ndef rs(s)\n  s.rstrip\nend\n\ndef to_flt(x)\n  x.to_f\nend\n")
            (project / "app.pl").write_text("sub absv {\n    my ($x) = @_;\n    return abs($x);\n}\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["drafted"]), 5)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_mcp_scan_sort_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "calc.py").write_text("def zeta(a: int) -> int:\n    return a\n\ndef alpha(a: int) -> int:\n    return a\n")
            out, bad = ba.mcp_tool_call("scan", {"project": str(project), "sort": "key", "summary": True}, Path(tmp))
            self.assertFalse(bad)
            out, bad = ba.mcp_tool_call("scan", {"project": str(project), "sort": "key"}, Path(tmp))
            self.assertFalse(bad)
            keys = [u["key"] for u in json.loads(out)["units"]]
            self.assertEqual(keys, sorted(keys))

    @unittest.skipUnless(shutil.which("go") and shutil.which("ruby") and shutil.which("rustc"), "go/ruby/rustc not installed")
    def test_ruby_first_last_go_count_formatint_rust_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rb").write_text("def first_elem(xs)\n  xs.first\nend\n\ndef last_elem(xs)\n  xs.last\nend\n")
            (project / "app.go").write_text('package app\n\nimport (\n "strconv"\n "strings"\n)\n\nfunc count_sub(s string, sub string) int { return strings.Count(s, sub) }\nfunc fmt_int(x int64) string { return strconv.FormatInt(x, 10) }\n')
            (project / "app.rs").write_text("fn empty_vec() -> Vec<i64> { Vec::default() }\nfn empty_str() -> String { String::default() }\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["drafted"]), 6)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_scan_cli_sort_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "calc.py").write_text("def zeta(a: int) -> int:\n    return a\n\ndef alpha(a: int) -> int:\n    return a\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["scan", str(project), "--sort", "key", "--json"]), 0)
            keys = [u["key"] for u in json.loads(buf.getvalue())["units"]]
            self.assertEqual(keys, sorted(keys))

    @unittest.skipUnless(shutil.which("javac"), "javac not installed")
    def test_java_is_blank_and_map_language_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "App.java").write_text('public class App {\n    public static boolean blank(String s) { return s.isBlank(); }\n}\n')
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["map", str(project), "--language", "java", "--json"]), 0)
            mapping = json.loads(buf.getvalue())
            self.assertEqual([row["key"] for row in mapping["units"]], ["App:blank"])
            self.assertEqual(mapping["units"][0]["backend"], "java")

    @unittest.skipUnless(shutil.which("go") and shutil.which("ruby"), "go/ruby not installed")
    def test_go_equal_fold_ruby_chomp_and_mcp_map_filters(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text('package app\n\nimport "strings"\n\nfunc same_ci(a string, b string) bool { return strings.EqualFold(a, b) }\n')
            (project / "app.rb").write_text("def strip_nl(s)\n  s.chomp\nend\n")
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)
            out, bad = ba.mcp_tool_call("map", {"project": str(project), "language": "go"}, Path(tmp))
            self.assertFalse(bad)
            self.assertEqual([row["key"] for row in json.loads(out)["units"]], ["app:same_ci"])

    @unittest.skipUnless(shutil.which("ruby"), "ruby not installed")
    def test_ruby_between_and_clamp_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rb").write_text("def in_range(x)\n  x.between?(1, 10)\nend\n\ndef clamped(x)\n  x.clamp(1, 10)\nend\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["drafted"]), 2)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("ruby") and shutil.which("javac"), "ruby/javac not installed")
    def test_ruby_delete_prefix_suffix_and_java_strip(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rb").write_text("def drop_pre(s, p)\n  s.delete_prefix(p)\nend\n\ndef drop_suf(s, p)\n  s.delete_suffix(p)\nend\n")
            (project / "App.java").write_text('public class App {\n    public static String strip_it(String s) { return s.strip(); }\n    public static String strip_l(String s) { return s.stripLeading(); }\n    public static String strip_r(String s) { return s.stripTrailing(); }\n}\n')
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["drafted"]), 5)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_snippet_file_dash_reads_stdin_and_map_sort_backend(self):
        import sys
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            old_stdin = sys.stdin
            sys.stdin = io.StringIO("def add(a: int, b: int) -> int:\n    return a + b\n")
            try:
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    self.assertEqual(ba.main(["snippet", "--language", "python", "--file", "-", "--json"]), 0)
            finally:
                sys.stdin = old_stdin
            self.assertEqual(json.loads(buf.getvalue())["language"], "python")
            with contextlib.redirect_stdout(io.StringIO()):
                ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["map", str(project), "--sort", "backend", "--json"]), 0)
            self.assertEqual([r["backend"] for r in json.loads(buf.getvalue())["units"]], ["python"])

    @unittest.skipUnless(shutil.which("go") and shutil.which("ruby") and shutil.which("rustc"), "go/ruby/rustc not installed")
    def test_rust_vec_macro_go_splitn_ruby_index_rust_ascii_case(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rs").write_text("fn nums() -> Vec<i64> { vec![1, 2, 3] }\nfn up(s: &str) -> String { s.to_ascii_uppercase() }\n")
            (project / "app.go").write_text('package app\n\nimport "strings"\n\nfunc splitn(s string) []string { return strings.SplitN(s, ",", 2) }\n')
            (project / "app.rb").write_text("def idx(s, p)\n  s.index(p)\nend\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["drafted"]), 4)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("go") and shutil.which("javac") and shutil.which("rustc"), "go/javac/rustc not installed")
    def test_final_batch_rust_array_java_join_go_repeat_and_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rs").write_text("fn nums() -> Vec<i64> { Vec::from([1, 2, 3]) }\n")
            (project / "App.java").write_text('public class App {\n    public static String joinAll(String[] xs) { return String.join(",", xs); }\n}\n')
            (project / "app.go").write_text('package app\n\nimport "strings"\n\nfunc repeat(s string, n int) string {\n    if n < 0 {\n        return ""\n    }\n    return strings.Repeat(s, n)\n}\n')
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["drafted"]), 3)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)
            coverage = ba.coverage_payload(project)
            self.assertEqual(coverage["by_language"], {"go": 1, "java": 1, "rust": 1})
            self.assertIn("go", ba.EXPLAIN_TOPICS)
            self.assertIn("rust", ba.EXPLAIN_TOPICS)

    @unittest.skipUnless(shutil.which("javac"), "javac not installed")
    def test_java_concat_and_report_coverage_language_filters(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "App.java").write_text('public class App {\n    public static String cat(String s, String t) { return s.concat(t); }\n}\n')
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["coverage", str(project), "--language", "java", "--json"]), 0)
            self.assertEqual(json.loads(buf.getvalue())["by_language"], {"java": 1})
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["report", str(project), "--language", "python", "--json"]), 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(report["summary"]["total"], 1)
            self.assertEqual(report["summary"]["by_language"], {"python": 1})
            out, bad = ba.mcp_tool_call("coverage", {"project": str(project), "language": "python"}, Path(tmp))
            self.assertFalse(bad)
            self.assertEqual(json.loads(out)["by_language"], {"python": 1})
            out, bad = ba.mcp_tool_call("coverage", {"project": str(project), "files": True}, Path(tmp))
            self.assertFalse(bad)
            self.assertIn("calc.py", json.loads(out)["files"])
            out, bad = ba.mcp_tool_call("report", {"project": str(project), "language": "java", "no_units": True}, Path(tmp))
            self.assertFalse(bad)
            payload = json.loads(out)
            self.assertNotIn("units", payload)
            self.assertEqual(payload["summary"]["total"], 1)

    def test_analyze_and_next_language_filters_cli_and_mcp(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            (project / "App.java").write_text('public class App {\n    public static String cat(String s, String t) { return s.concat(t); }\n}\n')
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["analyze", str(project), "--language", "java", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual([row["key"] for row in payload["units"]], ["App:cat"])
            out, bad = ba.mcp_tool_call("analyze", {"project": str(project), "language": "python"}, Path(tmp))
            self.assertFalse(bad)
            self.assertEqual([row["key"] for row in json.loads(out)["units"]], ["calc:add"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["next", str(project), "--language", "java", "--json"]), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["top_unit"]["language"], "java")
            out, bad = ba.mcp_tool_call("next", {"project": str(project), "language": "python", "all": True}, Path(tmp))
            self.assertFalse(bad)
            self.assertEqual(len(json.loads(out)["units"]), 1)

    def test_status_report_next_language_and_status_filters(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            (project / "app.go").write_text("package app\n\nfunc inc(x int) int { return x + 1 }\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["status", str(project), "--language", "go", "--json"]), 0)
            self.assertEqual(json.loads(buf.getvalue())["summary"]["total"], 1)
            out, bad = ba.mcp_tool_call("status", {"project": str(project), "language": "python"}, Path(tmp))
            self.assertFalse(bad)
            self.assertEqual(json.loads(out)["summary"]["total"], 1)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["report", str(project), "--status", "stub", "--json"]), 0)
            self.assertEqual(json.loads(buf.getvalue())["summary"]["total"], 2)
            out, bad = ba.mcp_tool_call("report", {"project": str(project), "status": "stub"}, Path(tmp))
            self.assertFalse(bad)
            self.assertEqual(json.loads(out)["summary"]["total"], 2)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["next", str(project), "--status", "stub", "--json"]), 0)
            self.assertIsNotNone(json.loads(buf.getvalue())["top_unit"])
            out, bad = ba.mcp_tool_call("next", {"project": str(project), "status": "stub"}, Path(tmp))
            self.assertFalse(bad)
            self.assertIsNotNone(json.loads(out)["top_unit"])

    def test_draft_and_bridge_language_filters_cli_and_mcp(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            (project / "app.go").write_text("package app\n\nfunc inc(x int) int { return x + 1 }\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["draft", str(project), "--language", "go", "--json"]), 0)
            self.assertEqual(json.loads(buf.getvalue())["drafted"], ["app:inc"])
            out, bad = ba.mcp_tool_call("draft", {"project": str(project), "language": "python"}, Path(tmp))
            self.assertFalse(bad)
            self.assertIn("calc:add", out)
            self.assertNotIn("app:inc", out)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.main(["draft", str(project), "--json"]), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["bridge", str(project), "--language", "python", "--json"]), 0)
            self.assertEqual(json.loads(buf.getvalue())["exported"], ["calc_add"])
            out, bad = ba.mcp_tool_call("bridge", {"project": str(project), "language": "go"}, Path(tmp))
            self.assertFalse(bad)
            self.assertEqual(json.loads(out)["exported"], ["app_inc"])

    @unittest.skipUnless(shutil.which("javac") and shutil.which("rustc"), "javac/rustc not installed")
    def test_rust_java_repeat_and_mcp_project_history_cases_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            project = parent / "proj"
            project.mkdir()
            (project / "app.rs").write_text("fn rep(s: &str) -> String { s.repeat(3) }\n")
            (project / "App.java").write_text('public class App {\n    public static String rep(String s) { return s.repeat(3); }\n}\n')
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["drafted"]), 3)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)
            out, bad = ba.mcp_tool_call("projects", {"folder": str(parent), "language": "rust", "summary": True}, parent)
            self.assertFalse(bad)
            payload = json.loads(out)
            self.assertEqual(payload["summary"]["projects"], 1)
            out, bad = ba.mcp_tool_call("history", {"project": str(project), "count": True}, parent)
            self.assertFalse(bad)
            self.assertEqual(json.loads(out)["count"], 1)
            out, bad = ba.mcp_tool_call("cases", {"project": str(project), "summary_only": True}, parent)
            self.assertFalse(bad)
            self.assertNotIn("units", json.loads(out))

    @unittest.skipUnless(shutil.which("go"), "go not installed")
    def test_go_formatbool_and_mcp_diff_fuzz_gate_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text('package app\n\nimport "strconv"\n\nfunc fmt_bool(b bool) string { return strconv.FormatBool(b) }\n')
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)
            out, bad = ba.mcp_tool_call("diff", {"project": str(project), "summary": True}, project)
            self.assertFalse(bad)
            self.assertIn("passed", json.loads(out))
            journal = project / "journal.jsonl"
            out, bad = ba.mcp_tool_call("fuzz", {"project": str(project), "cases": 1, "journal": str(journal)}, project)
            self.assertFalse(bad)
            self.assertTrue(journal.exists())
            out, bad = ba.mcp_tool_call("gate", {"project": str(project), "history": True}, project)
            self.assertFalse(bad)
            self.assertIn("history", json.loads(out))

    def test_mcp_status_strict_transfuse_snippet_canary_convert_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            out, bad = ba.mcp_tool_call("status", {"project": str(project), "strict": True}, project)
            self.assertTrue(bad)
            out, bad = ba.mcp_tool_call("transfuse", {"project": str(project), "refresh": True}, project)
            self.assertFalse(bad)
            source = project / "s.blood"
            out, bad = ba.mcp_tool_call("snippet", {"source": "def add(a: int, b: int) -> int:\n    return a + b\n", "language": "python", "out": str(source)}, project)
            self.assertFalse(bad)
            self.assertTrue(source.exists())
            canary = project / "canary.json"
            out, bad = ba.mcp_tool_call("canary", {"project": str(project), "out": str(canary)}, project)
            self.assertFalse(bad)
            self.assertTrue(canary.exists())
            out, bad = ba.mcp_tool_call("convert", {"project": str(project), "refresh": True}, project)
            self.assertFalse(bad)
            self.assertTrue(json.loads(out)["ok"])

    @unittest.skipUnless(shutil.which("go") and shutil.which("javac"), "go/javac not installed")
    def test_go_java_pow_and_mcp_bridge_report_coverage_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text('package app\n\nimport "math"\n\nfunc power(x float64) float64 { return math.Pow(x, 2.0) }\n')
            (project / "App.java").write_text('public class App {\n    public static double power(double x, double y) { return Math.pow(x, y); }\n}\n')
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)
            out, bad = ba.mcp_tool_call("bridge", {"project": str(project), "timeout": 60}, project)
            self.assertFalse(bad)
            out, bad = ba.mcp_tool_call("report", {"project": str(project), "no_history": True, "title": "X"}, project)
            self.assertFalse(bad)
            payload = json.loads(out)
            self.assertEqual(payload.get("title"), "X")
            self.assertNotIn("gate_history", payload)
            out, bad = ba.mcp_tool_call("coverage", {"project": str(project), "min_recorded": 99}, project)
            self.assertTrue(bad)
            out, bad = ba.mcp_tool_call("coverage", {"project": str(project), "min_recorded": 0}, project)
            self.assertFalse(bad)

    @unittest.skipUnless(shutil.which("go") and shutil.which("rustc"), "go/rustc not installed")
    def test_rust_sqrt_powf_go_fields_and_mcp_draft_scan_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rs").write_text("fn root(x: f64) -> f64 { x.sqrt() }\nfn power(x: f64, y: f64) -> f64 { x.powf(y) }\n")
            (project / "app.go").write_text('package app\n\nimport "strings"\n\nfunc fields(s string) []string { return strings.Fields(s) }\n')
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            out, bad = ba.mcp_tool_call("draft", {"project": str(project), "limit": 1}, project)
            self.assertFalse(bad)
            self.assertIn("drafted 1 units", out)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)
            scan_out = project / "scan.json"
            out, bad = ba.mcp_tool_call("scan", {"project": str(project), "out": str(scan_out)}, project)
            self.assertFalse(bad)
            self.assertTrue(scan_out.exists())
            self.assertEqual(json.loads(out)["out"], str(scan_out.resolve()))

    @unittest.skipUnless(shutil.which("rustc"), "rustc not installed")
    def test_rust_float_abs_floor_ceil_minmax_clamp(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.rs").write_text("fn absv(x: f64) -> f64 { x.abs() }\nfn floorv(x: f64) -> f64 { x.floor() }\nfn ceilv(x: f64) -> f64 { x.ceil() }\nfn maxf(x: f64, y: f64) -> f64 { x.max(y) }\nfn minf(x: f64, y: f64) -> f64 { x.min(y) }\nfn clampf(x: f64) -> f64 { x.clamp(0.0, 1.0) }\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["drafted"]), 6)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    @unittest.skipUnless(shutil.which("g++"), "g++ not installed")
    def test_cpp_std_math_and_mcp_rules_report_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.cpp").write_text("#include <cmath>\n\ndouble root(double x) { return std::sqrt(x); }\ndouble fl(double x) { return std::floor(x); }\ndouble ce(double x) { return std::ceil(x); }\ndouble power(double x, double y) { return std::pow(x, y); }\ndouble ab(double x) { return std::fabs(x); }\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)
            out, bad = ba.mcp_tool_call("rules", {"project": str(project), "add": "Use loops"}, project)
            self.assertFalse(bad)
            self.assertEqual(json.loads(out)["added"], "Use loops")
            out, bad = ba.mcp_tool_call("rules", {"project": str(project), "remove": "Use loops"}, project)
            self.assertFalse(bad)
            self.assertEqual(json.loads(out)["removed"], "Use loops")
            out, bad = ba.mcp_tool_call("rules", {"project": str(project), "clear": True}, project)
            self.assertFalse(bad)
            report = project / "report.json"
            out, bad = ba.mcp_tool_call("report", {"project": str(project), "out": str(report)}, project)
            self.assertFalse(bad)
            self.assertTrue(report.exists())

    @unittest.skipUnless(shutil.which("go") and shutil.which("lua") and shutil.which("perl"), "go/lua/perl not installed")
    def test_lua_string_helpers_perl_sprintf_go_index_mcp_ir_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.lua").write_text("function upper(s)\n    return string.upper(s)\nend\nfunction lower(s)\n    return string.lower(s)\nend\nfunction slen(s)\n    return string.len(s)\nend\nfunction to_s(n)\n    return tostring(n)\nend\n")
            (project / "app.pl").write_text('sub fmt_num {\n    my ($n) = @_;\n    return sprintf("%d", $n);\n}\n')
            (project / "app.go").write_text('package app\n\nimport "strings"\n\nfunc idx(s string, sub string) int { return strings.Index(s, sub) }\n')
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["drafted"]), 6)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)
            ir_file = project / "ir.json"
            out, bad = ba.mcp_tool_call("ir", {"project": str(project), "out": str(ir_file)}, project)
            self.assertFalse(bad)
            self.assertTrue(ir_file.exists())
            self.assertEqual(json.loads(out)["out"], str(ir_file.resolve()))

    def test_mcp_explain_context_obligations_contract_verifier_confidence_audit_log_status_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            out, bad = ba.mcp_tool_call("explain", {"search": "language", "count": True}, project)
            self.assertFalse(bad)
            self.assertGreaterEqual(json.loads(out)["count"], 1)
            ctx = project / "ctx.json"
            out, bad = ba.mcp_tool_call("context", {"project": str(project), "unit": "calc:add", "out": str(ctx)}, project)
            self.assertFalse(bad)
            self.assertEqual(list(json.loads(out)["units"]), ["calc:add"])
            self.assertTrue(ctx.exists())
            obl = project / "obl.json"
            out, bad = ba.mcp_tool_call("obligations", {"project": str(project), "out": str(obl), "filter": "add"}, project)
            self.assertFalse(bad)
            self.assertTrue(obl.exists())
            con = project / "con.json"
            out, bad = ba.mcp_tool_call("contract", {"project": str(project), "out": str(con)}, project)
            self.assertFalse(bad)
            self.assertTrue(con.exists())
            out, bad = ba.mcp_tool_call("contract", {"project": str(project), "check": str(con)}, project)
            self.assertFalse(bad)
            self.assertTrue(json.loads(out)["check"]["matches"])
            ver = project / "ver.json"
            out, bad = ba.mcp_tool_call("verifier", {"project": str(project), "out": str(ver)}, project)
            self.assertFalse(bad)
            self.assertTrue(ver.exists())
            out, bad = ba.mcp_tool_call("confidence", {"project": str(project), "units": True, "min": "unverified"}, project)
            self.assertFalse(bad)
            self.assertIn("units", json.loads(out))
            aud = project / "audit.json"
            out, bad = ba.mcp_tool_call("audit", {"project": str(project), "out": str(aud)}, project)
            self.assertIsInstance(bad, bool)
            self.assertTrue(aud.exists())
            out, bad = ba.mcp_tool_call("audit", {"project": str(project), "summary_only": True}, project)
            self.assertIn("summary", json.loads(out))
            self.assertNotIn("findings", json.loads(out))
            lg = project / "log.json"
            out, bad = ba.mcp_tool_call("log", {"project": str(project), "out": str(lg)}, project)
            self.assertFalse(bad)
            self.assertTrue(lg.exists())
            st = project / "st.json"
            out, bad = ba.mcp_tool_call("status", {"project": str(project), "unit": "calc:add", "out": str(st)}, project)
            self.assertFalse(bad)
            self.assertTrue(st.exists())
            self.assertEqual(len(json.loads(out)["units"]), 1)
            out, bad = ba.mcp_tool_call("status", {"project": str(project), "summary_only": True}, project)
            self.assertFalse(bad)
            self.assertNotIn("units", json.loads(out))

    @unittest.skipUnless(shutil.which("javac"), "javac not installed")
    def test_java_math_floor_ceil_and_mcp_map_rules_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "App.java").write_text("public class App {\n    public static double fl(double x) { return Math.floor(x); }\n    public static double ce(double x) { return Math.ceil(x); }\n}\n")
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)
            out, bad = ba.mcp_tool_call("map", {"project": str(project), "sort": "key", "cases_min": 0, "summary": True}, project)
            self.assertFalse(bad)
            self.assertIn("summary", json.loads(out))
            map_file = project / "map.json"
            out, bad = ba.mcp_tool_call("map", {"project": str(project), "sort": "key", "out": str(map_file)}, project)
            self.assertFalse(bad)
            self.assertTrue(map_file.exists())
            out, bad = ba.mcp_tool_call("rules", {"project": str(project), "add": "Rule A"}, project)
            self.assertFalse(bad)
            out, bad = ba.mcp_tool_call("rules", {"project": str(project), "count": True}, project)
            self.assertEqual(json.loads(out)["count"], 1)
            out, bad = ba.mcp_tool_call("rules", {"project": str(project), "has": "Rule A"}, project)
            self.assertFalse(bad)
            self.assertTrue(json.loads(out)["found"])
            exported = project / "rules.json"
            out, bad = ba.mcp_tool_call("rules", {"project": str(project), "export": str(exported)}, project)
            self.assertTrue(exported.exists())
            incoming = project / "incoming.json"
            incoming.write_text(json.dumps(["Rule B"]))
            out, bad = ba.mcp_tool_call("rules", {"project": str(project), "import": str(incoming)}, project)
            self.assertEqual(json.loads(out)["imported"], 1)

    @unittest.skipUnless(shutil.which("rustc") and shutil.which("lua"), "rustc/lua not installed")
    def test_lua_string_rep_rust_powi_and_mcp_bundle_setup_selftest(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.lua").write_text("function rep(s, n)\n    return string.rep(s, n)\nend\n")
            (project / "app.rs").write_text("fn square(x: f64) -> f64 { x.powi(2) }\n")
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)
            archive = project / "bundle.tar.gz"
            out, bad = ba.mcp_tool_call("bundle", {"project": str(project), "out": str(archive)}, project)
            self.assertFalse(bad)
            self.assertTrue(archive.exists())
            out, bad = ba.mcp_tool_call("bundle", {"project": str(project), "list": str(archive)}, project)
            self.assertFalse(bad)
            self.assertIn("calc.py", json.loads(out)["files"])
            out, bad = ba.mcp_tool_call("setup", {"project": str(project), "check": True}, project)
            self.assertTrue(bad)
            out, bad = ba.mcp_tool_call("setup", {"project": str(project), "write": True}, project)
            self.assertFalse(bad)
            out, bad = ba.mcp_tool_call("setup", {"project": str(project), "check": True}, project)
            self.assertFalse(bad)
            if shutil.which("blood"):
                out, bad = ba.mcp_tool_call("selftest", {}, project)
                self.assertFalse(bad)
                self.assertIn("selftest ok", out)

    @unittest.skipUnless(all(shutil.which(x) for x in ("rustc","javac","ruby","g++","lua","python3")), "language toolchains missing")
    def test_math_trig_hypot_and_mcp_diff_history_cases_analyze_coverage_bleed(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "pyapp.py").write_text("import math\n\ndef py_sin(x: float) -> float:\n    return math.sin(x)\n\ndef py_cos(x: float) -> float:\n    return math.cos(x)\n\ndef py_tan(x: float) -> float:\n    return math.tan(x)\n")
            (project / "rsapp.rs").write_text("fn rs_recip(x: f64) -> f64 { x.recip() }\nfn rs_trunc(x: f64) -> f64 { x.trunc() }\nfn rs_fract(x: f64) -> f64 { x.fract() }\nfn rs_sin(x: f64) -> f64 { x.sin() }\nfn rs_cos(x: f64) -> f64 { x.cos() }\nfn rs_tan(x: f64) -> f64 { x.tan() }\n")
            (project / "Japp.java").write_text("public class Japp {\n    public static double j_sgn(double x) { return Math.signum(x); }\n    public static double j_hyp(double x, double y) { return Math.hypot(x, y); }\n}\n")
            (project / "rbapp.rb").write_text("def rb_sin(x)\n  Math.sin(x)\nend\ndef rb_cos(x)\n  Math.cos(x)\nend\ndef rb_tan(x)\n  Math.tan(x)\nend\ndef rb_hyp(x, y)\n  Math.hypot(x, y)\nend\n")
            (project / "cppapp.cpp").write_text("#include <cmath>\ndouble cpp_sin(double x) { return std::sin(x); }\ndouble cpp_cos(double x) { return std::cos(x); }\ndouble cpp_tan(double x) { return std::tan(x); }\ndouble cpp_trunc(double x) { return std::trunc(x); }\ndouble cpp_hyp(double x, double y) { return std::hypot(x, y); }\ndouble cpp_fmax(double x, double y) { return std::fmax(x, y); }\ndouble cpp_fmin(double x, double y) { return std::fmin(x, y); }\n")
            (project / "luaapp.lua").write_text("function lua_sin(x)\n    return math.sin(x)\nend\nfunction lua_cos(x)\n    return math.cos(x)\nend\nfunction lua_tan(x)\n    return math.tan(x)\nend\n")
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(len(state["units"]), 26)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["drafted"]), 26)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)
            diff_file = project / "diff.json"
            out, bad = ba.mcp_tool_call("diff", {"project": str(project), "failures_out": str(diff_file)}, project)
            self.assertFalse(bad)
            self.assertTrue(diff_file.exists())
            hist = project / "hist.json"
            out, bad = ba.mcp_tool_call("history", {"project": str(project), "out": str(hist)}, project)
            self.assertFalse(bad)
            self.assertTrue(hist.exists())
            cases = project / "cases.json"
            out, bad = ba.mcp_tool_call("cases", {"project": str(project), "out": str(cases)}, project)
            self.assertFalse(bad)
            self.assertTrue(cases.exists())
            ana = project / "analyze.json"
            out, bad = ba.mcp_tool_call("analyze", {"project": str(project), "include": "add", "sort": "key", "out": str(ana)}, project)
            self.assertFalse(bad)
            self.assertTrue(ana.exists())
            cov = project / "cov.json"
            out, bad = ba.mcp_tool_call("coverage", {"project": str(project), "out": str(cov)}, project)
            self.assertFalse(bad)
            self.assertTrue(cov.exists())
            bproj = project / "bleedproj"
            bproj.mkdir()
            (bproj / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            (bproj / "run.py").write_text("import calc\nprint(calc.add(1, 2))\n")
            out, bad = ba.mcp_tool_call("bleed", {"project": str(bproj), "workload": ["python3", "run.py"]}, project)
            self.assertFalse(bad)
            self.assertIn("calc:add", out)

    @unittest.skipUnless(all(shutil.which(x) for x in ("rustc","ruby","g++","lua","go","python3")), "language toolchains missing")
    def test_math_exp_log_atan2_and_mcp_file_inputs_out_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "pyapp.py").write_text("import math\n\ndef py_pow(x: float) -> float:\n    return math.pow(x, 2.0)\n\ndef py_hyp(x: float, y: float) -> float:\n    return math.hypot(x, y)\n\ndef py_exp(x: float) -> float:\n    return math.exp(x)\n\ndef py_log(x: float) -> float:\n    return math.log(x * x + 1.0)\n\ndef py_log2(x: float) -> float:\n    return math.log2(x * x + 1.0)\n\ndef py_atan2(y: float, x: float) -> float:\n    return math.atan2(y, x)\n")
            (project / "rsapp.rs").write_text("fn rs_exp(x: f64) -> f64 { x.exp() }\nfn rs_ln(x: f64) -> f64 { (x * x + 1.0).ln() }\nfn rs_log2(x: f64) -> f64 { (x * x + 1.0).log2() }\nfn rs_atan2(y: f64, x: f64) -> f64 { y.atan2(x) }\n")
            (project / "rbapp.rb").write_text("def rb_exp(x)\n  Math.exp(x)\nend\ndef rb_log2(x)\n  Math.log2(x * x + 1.0)\nend\ndef rb_atan2(y, x)\n  Math.atan2(y, x)\nend\n")
            (project / "cppapp.cpp").write_text("#include <cmath>\ndouble cpp_exp(double x) { return std::exp(x); }\ndouble cpp_log(double x) { return std::log(x * x + 1.0); }\ndouble cpp_log2(double x) { return std::log2(x * x + 1.0); }\ndouble cpp_atan2(double y, double x) { return std::atan2(y, x); }\n")
            (project / "luaapp.lua").write_text("function lua_exp(x)\n    return math.exp(x)\nend\n")
            (project / "goapp.go").write_text("package goapp\n\nimport \"math\"\n\nfunc go_exp(x float64) float64 { return math.Exp(x * 0.01) }\nfunc go_log(x float64) float64 { return math.Log(x*x + 1.0) }\nfunc go_log2(x float64) float64 { return math.Log2(x*x + 1.0) }\n")
            (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(len(state["units"]), 22)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            self.assertEqual(len(json.loads(buf.getvalue())["drafted"]), 22)
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)
            src = project / "src.py"
            src.write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            out, bad = ba.mcp_tool_call("snippet", {"file": str(src), "language": "python"}, project)
            self.assertFalse(bad)
            self.assertIn("app_add", json.loads(out)["blood"])
            pfile = project / "projects.json"
            out, bad = ba.mcp_tool_call("projects", {"folder": str(project), "out": str(pfile)}, project)
            self.assertFalse(bad)
            self.assertTrue(pfile.exists())
            nfile = project / "next.json"
            out, bad = ba.mcp_tool_call("next", {"project": str(project), "out": str(nfile)}, project)
            self.assertFalse(bad)
            self.assertTrue(nfile.exists())
            cproj = project / "conv"
            cproj.mkdir()
            (cproj / "c.py").write_text("def mul(a: int, b: int) -> int:\n    return a * b\n")
            (cproj / "inputs.json").write_text(json.dumps({"c:mul": [[2, 3], [4, 5]]}))
            out, bad = ba.mcp_tool_call("convert", {"project": str(cproj), "inputs": str(cproj / "inputs.json")}, project)
            self.assertFalse(bad)
            self.assertTrue(json.loads(out)["gate"]["passed"])

    @unittest.skipUnless(shutil.which("blood") or (Path.home() / ".local/blood/blood").exists(), "blood compiler missing")
    @unittest.skipIf(__import__("sys").platform == "darwin", "Blood wasm target builds are unsupported on macOS")
    def test_wasm_target_checks_in_gate_and_upgrade(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            checks = ba.wasm_target_checks(project, 60)
            self.assertTrue(checks["wasm32-unknown"]["ok"])
            self.assertTrue(checks["wasm32-wasi"]["ok"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.run_gate(project, ba.load_state(project), timeout=60, held_out=0, seed=0, as_json=True, wasm=True)
            self.assertEqual(code, 0)
            report = json.loads(buf.getvalue())
            self.assertTrue(report["wasm"]["wasm32-unknown"]["ok"])
            self.assertTrue(report["wasm"]["wasm32-wasi"]["ok"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                up_code = ba.cmd_upgrade(argparse.Namespace(project=str(project), repair=False, json=True, timeout=60, held_out=0, seed=0, wasm=True))
            self.assertEqual(up_code, 0)
            up = json.loads(buf.getvalue())
            self.assertTrue(up["wasm"]["wasm32-wasi"]["ok"])

    def test_integration_recipes_are_valid(self):
        root_dir = Path(__file__).resolve().parent.parent
        for name in ("vscode-tasks.json", "mcp.json"):
            data = json.loads((root_dir / "examples/integrations" / name).read_text())
            self.assertIsInstance(data, dict)
        mcp = json.loads((root_dir / "examples/integrations/mcp.json").read_text())
        self.assertEqual(mcp["mcpServers"]["blood-anything"]["args"], ["mcp"])
        tasks = json.loads((root_dir / "examples/integrations/vscode-tasks.json").read_text())
        commands = " ".join(task["command"] for task in tasks["tasks"])
        self.assertIn("status", commands)
        self.assertIn("--agent", commands)
        self.assertIn("snippet", commands)
        docs = (root_dir / "docs/integrations.md").read_text()
        for term in ("status", "--agent", "snippet", "mcp"):
            self.assertIn(term, docs)

    @unittest.skipUnless(all(shutil.which(x) for x in ("rustc", "go", "cc")), "rust/go/c toolchains missing")
    def test_bridge_generates_rust_and_go_bindings(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\ndef scale(x: float) -> float:\n    return x * 2.0\n")
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a: i64, b: i64) -> i64 {\n    a + b\n}\n\npub fn app_scale(x: f64) -> f64 {\n    x * 2.0\n}\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_bridge(argparse.Namespace(project=str(project), json=True, timeout=120, unit=None)), 0, buf.getvalue())
            report = json.loads(buf.getvalue())
            rust_path = Path(report["rust"])
            go_path = Path(report["go"])
            library_name = Path(report["library"]).name
            self.assertTrue(rust_path.exists() and go_path.exists())
            self.assertIn("pub fn app_add", rust_path.read_text())
            self.assertIn("func AppAdd", go_path.read_text())
            (project / "main.rs").write_text('#[path=".blood-anything/bridge.rs"] mod bridge;\nfn main(){ println!("{} {}", bridge::app_add(2,3), bridge::app_scale(1.5)); }\n')
            build = subprocess.run(["rustc", "--edition", "2021", "main.rs", "-L", "native=.blood-anything", "-o", "rustbin"], cwd=project, capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            env = dict(__import__("os").environ, LD_LIBRARY_PATH=str(project / ".blood-anything"), DYLD_LIBRARY_PATH=str(project / ".blood-anything"))
            run = subprocess.run([str(project / "rustbin")], cwd=project, capture_output=True, text=True, env=env)
            self.assertEqual(run.stdout.strip(), "5 3")
            gopath = project / "gohost"
            (gopath / "bridge").mkdir(parents=True)
            (gopath / "bridge/bridge.go").write_text(go_path.read_text())
            (gopath / "bridge/bridge.h").write_text((project / ".blood-anything/bridge.h").read_text())
            shutil.copy2(project / ".blood-anything" / library_name, gopath / "bridge" / library_name)
            (gopath / "go.mod").write_text("module gohost\n\ngo 1.20\n")
            (gopath / "main.go").write_text("package main\n\nimport (\n    \"fmt\"\n    \"gohost/bridge\"\n)\n\nfunc main() { fmt.Println(bridge.AppAdd(2, 3), bridge.AppScale(1.5)) }\n")
            go_env = dict(__import__("os").environ, LD_LIBRARY_PATH=str(project / ".blood-anything"), DYLD_LIBRARY_PATH=str(project / ".blood-anything"))
            go_run = subprocess.run(["go", "run", "."], cwd=gopath, capture_output=True, text=True, env=go_env)
            self.assertEqual(go_run.returncode, 0, go_run.stderr)
            self.assertEqual(go_run.stdout.strip(), "5 3")

    def test_packaging_manifests_and_npm_wrapper(self):
        root_dir = Path(__file__).resolve().parent.parent
        package = json.loads((root_dir / "packaging/npm/package.json").read_text())
        self.assertEqual(package["bin"]["blood-anything"], "bin/blood-anything.js")
        self.assertTrue((root_dir / "packaging/npm" / package["bin"]["blood-anything"]).exists())
        workflow = (root_dir / ".github/workflows/publish.yml").read_text()
        self.assertIn("pypi-publish", workflow)
        formula = (root_dir / "packaging/homebrew/blood-anything.rb").read_text()
        self.assertIn("class BloodAnything < Formula", formula)
        self.assertIn("sha256", formula)
        node = shutil.which("node")
        if node:
            env = dict(__import__("os").environ, PYTHONPATH=str(root_dir), BLOOD_ANYTHING_PYTHON=sys.executable)
            run = subprocess.run([node, str(root_dir / "packaging/npm/bin/blood-anything.js"), "--version"], cwd=root_dir, capture_output=True, text=True, env=env)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn(f"blood-anything {ba.__version__}", run.stdout)

    def test_python_variadic_kwargs_and_default_omitted_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def app_count(*nums: int) -> int:\n    return len(nums)\n\n"
                "def app_add(a: int, b: int = 10) -> int:\n    return a + b\n\n"
                "def app_kw(**values: int) -> int:\n    return values.get(\"a\", 0) + values.get(\"b\", 0)\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(reasons, {})
            count = infos["app:app_count"]
            self.assertEqual(count["arg_types"], ["list<i64>"])
            self.assertTrue(any(len(record["args"][0]) == 0 for record in count["records"]))
            self.assertTrue(any(len(record["args"][0]) > 0 for record in count["records"]))
            add = infos["app:app_add"]
            self.assertEqual(add["param_defaults"], {"b": 10})
            omitted = [record for record in add["records"] if len(record["args"]) == 1]
            self.assertTrue(omitted)
            self.assertEqual(omitted[0]["result"], omitted[0]["args"][0] + 10)
            kw = infos["app:app_kw"]
            self.assertEqual(kw["arg_types"], ["map<str, i64>"])
            self.assertTrue(any(record["args"] == [{}] for record in kw["records"]))
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            self.assertIn("b: i64 = 10", state["units"]["app:app_add"]["stub"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
            draft_report = json.loads(buf.getvalue())
            self.assertIn("app:app_add", draft_report["drafted"])
            self.assertIn("app:app_count", draft_report["skipped"])
            port = (project / "blood/port.blood").read_text()
            self.assertIn("b: i64 = 10", port)
            replacements = {
                "app:app_count": "pub fn app_app_count(nums: Vec<i64>) -> i64 {\n    nums.len().to_i64()\n}",
                "app:app_kw": "pub fn app_app_kw(values: Map<str, i64>) -> i64 {\n    (values.get(\"a\") ?? 0) + (values.get(\"b\") ?? 0)\n}",
            }
            for key, manual in replacements.items():
                block = ba.extract_function(port, state["units"][key]["blood_fn"])
                self.assertIsNotNone(block)
                port = port.replace(block, manual, 1)
            (project / "blood/port.blood").write_text(port)
            self.assertEqual(ba.run_gate(project, state, timeout=60, held_out=0, seed=0), 0)
            self.assertEqual(ba.run_gate(project, state, timeout=60, held_out=4, seed=1), 0)

    def test_python_class_constructor_args_and_state_transitions(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "counter.py").write_text(
                "class Counter:\n"
                "    def __init__(self, start: int):\n"
                "        self.total = start\n\n"
                "    def add(self, amount: int) -> int:\n"
                "        self.total = self.total + amount\n"
                "        return self.total\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(reasons, {})
            info = infos["counter:Counter.add"]
            self.assertEqual(info["params"], ["start", "amount"])
            self.assertEqual(info["arg_types"], ["i64", "i64"])
            self.assertTrue(info["state_transitions"])
            transition = info["state_transitions"][0]
            self.assertEqual(transition["before"], {"total": transition["args"][0]})
            self.assertEqual(transition["after"], {"total": transition["args"][0] + transition["args"][1]})
            self.assertEqual(info["records"][0]["result"], info["records"][0]["args"][0] + info["records"][0]["args"][1])
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            fn = state["units"]["counter:Counter.add"]["blood_fn"]
            self.assertIn("start: i64, amount: i64", state["units"]["counter:Counter.add"]["stub"])
            (project / "blood/port.blood").write_text(
                f"namespace blood_port\n\npub fn {fn}(start: i64, amount: i64) -> i64 {{\n    start + amount\n}}\n"
            )
            self.assertEqual(ba.run_gate(project, state, timeout=60, held_out=4, seed=1), 0)

    def test_python_file_side_effects_are_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "from pathlib import Path\n\n"
                "def write_report(value: int) -> int:\n"
                "    Path(\"out.txt\").write_text(str(value))\n"
                "    return value\n\n"
                "def pure_add(a: int, b: int) -> int:\n"
                "    return a + b\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(reasons, {})
            effects = infos["app:write_report"]["file_effects"]
            self.assertTrue(effects)
            self.assertEqual(effects[0]["effects"], [{"path": "out.txt", "action": "created"}])
            self.assertTrue(any(item["action"] == "modified" for entry in effects for item in entry["effects"]))
            self.assertEqual(infos["app:pure_add"]["file_effects"], [])
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            self.assertTrue(state["units"]["app:write_report"]["file_effects"])
            self.assertTrue((project / "out.txt").exists())

    @unittest.skipUnless(shutil.which("awk") or shutil.which("gawk") or shutil.which("mawk"), "awk missing")
    def test_awk_backend_records_and_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.awk").write_text(
                "function add(a, b) {\n    return a + b\n}\n\n"
                "function greet(name) {\n    return \"hi \" name\n}\n"
            )
            discovered = ba.discover_awk_units(project)
            self.assertEqual(sorted(unit["key"] for unit in discovered), ["app:add", "app:greet"])
            self.assertEqual(sorted(unit["key"] for unit in ba.scan_awk_units(project)), ["app:add", "app:greet"])
            self.assertIn("awk", ba.SNIPPET_FILES)
            self.assertIn("awk", [row["name"] for row in ba.languages_payload()["builtin"]])
            state = ba.new_state("transfuse")
            infos, reasons = ba.record_awk_units(project, {}, 60)
            self.assertEqual(reasons, {})
            self.assertEqual(infos["app:add"]["arg_types"], ["i64", "i64"])
            self.assertEqual(infos["app:add"]["return_type"], "i64")
            self.assertEqual(infos["app:greet"]["arg_types"], ["str"])
            self.assertEqual(infos["app:greet"]["return_type"], "str")
            for unit in discovered:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            port = state["units"]
            (project / "blood/port.blood").write_text(
                f"namespace blood_port\n\n"
                f"pub fn {port['app:add']['blood_fn']}(a: i64, b: i64) -> i64 {{\n    a + b\n}}\n\n"
                f"pub fn {port['app:greet']['blood_fn']}(name: str) -> str {{\n    \"hi ${{name}}\"\n}}\n"
            )
            self.assertEqual(ba.run_gate(project, state, timeout=60, held_out=0, seed=0), 0)
            self.assertEqual(ba.run_gate(project, state, timeout=60, held_out=2, seed=1), 0)

    @unittest.skipUnless(all(shutil.which(x) for x in ("go","javac","g++","rustc","ruby","lua","perl")), "draft toolchains missing")
    def test_final_draft_coverage_summary_go_java_cpp_rust_ruby_lua_perl(self):
        cases = {
            "go": ("app.go", "package app\n\nimport \"strings\"\n\nfunc title(s string) string {\n    return strings.ToTitle(s)\n}\n", "app:title"),
            "java": ("App.java", "public class App {\n    public static boolean same(String a, String b) {\n        return a.equalsIgnoreCase(b);\n    }\n}\n", "App:same"),
            "cpp": ("app.cpp", "#include <vector>\n\nlong long first(const std::vector<long long>& xs) {\n    if (xs.empty()) {\n        return -1;\n    }\n    return xs.front();\n}\n", "app:first"),
            "rust": ("app.rs", "fn csv(xs: Vec<String>, sep: &str) -> String {\n    xs.join(sep)\n}\n", "app:csv"),
            "ruby": ("app.rb", "def rev_pair(a, b)\n  return [a, b].reverse\nend\n", "app:rev_pair"),
            "lua": ("app.lua", "function joined(xs)\n    return table.concat(xs, \",\")\nend\n", "app:joined"),
            "perl": ("app.pl", "sub sum_until {\n    my ($n) = @_;\n    my $total = 0;\n    my $i = 0;\n    until ($i > $n) {\n        $total = $total + $i;\n        $i = $i + 1;\n    }\n    return $total;\n}\n", "app:sum_until"),
        }
        for language, (filename, source, unit) in cases.items():
            with self.subTest(language=language), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp)
                (project / filename).write_text(source)
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=60, only=None)), 0)
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), json=True)), 0)
                report = json.loads(buf.getvalue())
                self.assertEqual(report["drafted"], [unit], report)
                self.assertEqual(ba.run_gate(project, ba.load_state(project), timeout=60, held_out=0, seed=0), 0)

    def test_coverage_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            unit = ba.discover_units(project)[0]
            infos, _ = ba.record_python_units(project, [unit], {}, 30)
            state = ba.new_state("transfuse")
            ba.prepare(project, state, unit, infos[unit["key"]])
            state["skipped"] = {"app:weird": "variadic parameters"}
            ba.save_state(project, state)
            payload = ba.coverage_payload(project)
            self.assertEqual(payload["tool_version"], ba.__version__)
            self.assertEqual(payload["discovered"], 1)
            self.assertEqual(payload["recorded_in_scan"], 1)
            self.assertEqual(payload["percent"], 100.0)
            self.assertEqual(payload["schema"], ba.SCHEMA)
            self.assertEqual(payload["stale"], [])
            self.assertIn("app:weird", payload["skipped"])
            state["schema"] = 1
            ba.save_state(project, state)
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                ba.cmd_coverage(argparse.Namespace(project=str(project), json=False, fail_under=None))
            self.assertIn("warning: state schema 1 is old", err.getvalue())

    def test_mcp_returns_error_instead_of_exiting(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            result = ba.mcp_handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "context", "arguments": {"project": str(project)}}}, project)
            self.assertIsNotNone(result)
            self.assertTrue(result["result"]["isError"])
            self.assertIn("state.json", result["result"]["content"][0]["text"])
            result = ba.mcp_handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "nope", "arguments": {"project": str(project)}}}, project)
            self.assertTrue(result["result"]["isError"])

    def test_mcp_mutate_timeout_argument(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None))
            port = project / "blood/port.blood"
            info = ba.load_state(project)["units"]["app:add"]
            port.write_text(port.read_text().replace(info["stub"], f"pub fn {info['blood_fn']}(a0: i64, a1: i64) -> i64 {{\n    a0 + a1\n}}"))
            tools = ba.mcp_handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, project)
            mutate = next(tool for tool in tools["result"]["tools"] if tool["name"] == "mutate")
            self.assertIn("timeout", mutate["inputSchema"]["properties"])
            result = ba.mcp_handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "mutate", "arguments": {"project": str(project), "limit": 1, "timeout": 0.001}}}, project)
            self.assertIn("timed out", result["result"]["content"][0]["text"])
            self.assertTrue(result["result"]["isError"])

    def test_mcp_coverage_fail_under(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None))
            tools = ba.mcp_handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, project)
            coverage = next(tool for tool in tools["result"]["tools"] if tool["name"] == "coverage")
            self.assertIn("fail_under", coverage["inputSchema"]["properties"])
            result = ba.mcp_handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "coverage", "arguments": {"project": str(project), "fail_under": 101}}}, project)
            payload = json.loads(result["result"]["content"][0]["text"])
            self.assertEqual(payload["percent"], 100.0)
            self.assertTrue(result["result"]["isError"])

    def test_mcp_audit_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            text, failed = ba.mcp_tool_call("audit", {"project": str(project)}, project)
            self.assertFalse(failed)
            payload = json.loads(text)
            self.assertIn("unrecorded", [item["code"] for item in payload["findings"]])

    def test_mcp_obligations_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / ".blood-anything").mkdir()
            (project / ".blood-anything/contracts.json").write_text(json.dumps({"app:f": {"requires": ["x >= 0"]}}))
            text, failed = ba.mcp_tool_call("obligations", {"project": str(project)}, project)
            self.assertFalse(failed)
            self.assertEqual(json.loads(text)["obligations"][0]["requires"], ["x >= 0"])

    def test_mcp_log_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            text, failed = ba.mcp_tool_call("log", {"project": str(project), "limit": 5}, project)
            self.assertFalse(failed)
            self.assertIn("entries", json.loads(text))

    def test_mcp_confidence_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            text, failed = ba.mcp_tool_call("confidence", {"project": str(project)}, project)
            self.assertFalse(failed)
            payload = json.loads(text)
            self.assertEqual(payload["level"], "unverified")
            self.assertGreater(payload["evidence"]["records"], 0)

    def test_mcp_rules_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            text, failed = ba.mcp_tool_call("rules", {"project": str(project), "add": "empty input returns 0"}, project)
            self.assertFalse(failed)
            payload = json.loads(text)
            self.assertEqual(payload["rules"], ["empty input returns 0"])
            text, failed = ba.mcp_tool_call("rules", {"project": str(project)}, project)
            self.assertFalse(failed)
            self.assertEqual(json.loads(text)["rules"], ["empty input returns 0"])

    def test_mcp_diff_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a0: i64, a1: i64) -> i64 {\n    a0 + a1\n}\n")
            text, failed = ba.mcp_tool_call("diff", {"project": str(project)}, project)
            self.assertFalse(failed)
            payload = json.loads(text)
            self.assertTrue(payload["passed"])

    def test_mcp_map_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            text, failed = ba.mcp_tool_call("map", {"project": str(project)}, project)
            self.assertFalse(failed)
            payload = json.loads(text)
            self.assertEqual(payload["units"][0]["blood_fn"], "app_add")

    def test_mcp_next_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            text, failed = ba.mcp_tool_call("next", {"project": str(project)}, project)
            self.assertFalse(failed)
            payload = json.loads(text)
            self.assertIn("transfuse", payload["next_step"])
            self.assertEqual(payload["top_unit"]["key"], "app:add")

    def test_mcp_explain_tool(self):
        text, failed = ba.mcp_tool_call("explain", {"topic": "ownership"}, Path.cwd())
        self.assertFalse(failed)
        payload = json.loads(text)
        self.assertEqual(payload["topic"], "ownership")
        self.assertIn("Clone", payload["text"])
        text, failed = ba.mcp_tool_call("explain", {}, Path.cwd())
        self.assertFalse(failed)
        self.assertIn("stale_recordings", json.loads(text)["topics"])

    def test_mcp_contract_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            text, failed = ba.mcp_tool_call("contract", {"project": str(project)}, project)
            self.assertFalse(failed)
            payload = json.loads(text)
            self.assertEqual(len(payload["digest"]), 64)

    def test_mcp_cases_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            text, failed = ba.mcp_tool_call("cases", {"project": str(project), "unit": "app:add"}, project)
            self.assertFalse(failed)
            payload = json.loads(text)
            self.assertGreater(payload["summary"]["records"], 0)
            self.assertIn("app:add", payload["units"])

    def test_mcp_drift_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            text, failed = ba.mcp_tool_call("drift", {"project": str(project)}, project)
            self.assertFalse(failed)
            payload = json.loads(text)
            self.assertFalse(payload["changed"])

    def test_mcp_history_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None)), 0)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a: i64, b: i64) -> i64 {\n    a + b\n}\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.run_gate(project, ba.load_state(project), held_out=0), 0)
            text, failed = ba.mcp_tool_call("history", {"project": str(project)}, project)
            self.assertFalse(failed)
            payload = json.loads(text)
            self.assertEqual(len(payload["history"]), 1)

    def test_mcp_setup_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            text, failed = ba.mcp_tool_call("setup", {"project": str(project), "write": True}, project)
            self.assertFalse(failed)
            self.assertTrue((project / ".agents/skills/blood-anything/SKILL.md").exists())
            self.assertTrue((project / ".mcp.json").exists())

    def test_mcp_languages_tool(self):
        text, failed = ba.mcp_tool_call("languages", {}, Path.cwd())
        self.assertFalse(failed)
        payload = json.loads(text)
        self.assertEqual([row["name"] for row in payload["builtin"]], ["python", "javascript", "typescript", "go", "c", "rust", "ruby", "cpp", "java", "bash", "lua", "perl", "awk", "php", "csharp", "kotlin", "swift", "powershell"])

    def test_mcp_ci_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            text, failed = ba.mcp_tool_call("ci", {"project": str(project)}, project)
            self.assertFalse(failed)
            self.assertIn("blood-anything gate .", text)
            text, failed = ba.mcp_tool_call("ci", {"project": str(project), "write": True}, project)
            self.assertFalse(failed)
            self.assertTrue((project / ".github/workflows/blood-anything.yml").exists())

    def test_mcp_projects_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "alpha").mkdir()
            (folder / "alpha/app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            text, failed = ba.mcp_tool_call("projects", {"folder": str(folder)}, folder)
            self.assertFalse(failed)
            payload = json.loads(text)
            self.assertEqual(payload["projects"][0]["name"], "alpha")
            self.assertEqual(payload["projects"][0]["units"], 1)

    def test_mcp_report_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None))
            text, failed = ba.mcp_tool_call("report", {"project": str(project)}, project)
            self.assertFalse(failed)
            payload = json.loads(text)
            self.assertEqual(payload["summary"]["stubs"], 1)
            self.assertEqual(payload["coverage"]["percent"], 100.0)

    def test_mcp_worth_it_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def slow(x: int) -> int:\n    total = 0\n    for _ in range(30000):\n        total += x\n    return x * 3\n")
            (project / "run.py").write_text("import app\nprint(app.slow(2))\n")
            text, failed = ba.mcp_tool_call("worth_it", {"project": str(project), "workload": ["python3", "run.py"], "target": 1.0}, project)
            self.assertFalse(failed)
            payload = json.loads(text)
            self.assertEqual(payload["hot_unit"], "app:slow")
            self.assertTrue(payload["meets_target"])

    def test_mcp_profile_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def slow(x: int) -> int:\n    total = 0\n    for _ in range(30000):\n        total += x\n    return x * 3\n")
            (project / "run.py").write_text("import app\nprint(app.slow(2))\n")
            text, failed = ba.mcp_tool_call("profile", {"project": str(project), "workload": ["python3", "run.py"]}, project)
            self.assertFalse(failed)
            payload = json.loads(text)
            self.assertEqual(payload["units"][0]["key"], "app:slow")

    def test_mcp_analyze_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            text, failed = ba.mcp_tool_call("analyze", {"project": str(project)}, project)
            self.assertFalse(failed)
            payload = json.loads(text)
            self.assertEqual(payload["summary"]["unrecorded"], 1)
            self.assertEqual(payload["units"][0]["key"], "app:add")

    def test_mcp_doctor_tool(self):
        tools = ba.mcp_handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, Path("."))
        names = {tool["name"] for tool in tools["result"]["tools"]}
        self.assertIn("doctor", names)
        result = ba.mcp_handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "doctor", "arguments": {}}}, Path("."))
        payload = json.loads(result["result"]["content"][0]["text"])
        self.assertIn("compiler", payload)
        self.assertFalse(result["result"]["isError"])

    def test_mcp_bridge_unit_argument(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None))
            tools = ba.mcp_handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, project)
            bridge = next(tool for tool in tools["result"]["tools"] if tool["name"] == "bridge")
            self.assertIn("unit", bridge["inputSchema"]["properties"])
            result = ba.mcp_handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "bridge", "arguments": {"project": str(project), "unit": "app:missing"}}}, project)
            self.assertIn("unknown unit", result["result"]["content"][0]["text"])
            self.assertTrue(result["result"]["isError"])

    def test_mcp_bench_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None))
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\npub fn app_add(a: i64, b: i64) -> i64 {\n    a + b\n}\n"
            )
            tools = ba.mcp_handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, project)
            names = {tool["name"] for tool in tools["result"]["tools"]}
            self.assertIn("bench", names)
            result = ba.mcp_handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "bench", "arguments": {"project": str(project), "unit": "app:add", "runs": 1, "timeout": 60}}}, project)
            payload = json.loads(result["result"]["content"][0]["text"])
            self.assertEqual(payload["unit"], "app:add")
            self.assertFalse(result["result"]["isError"])

    def test_mcp_upgrade_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            with contextlib.redirect_stdout(io.StringIO()):
                ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None))
            tools = ba.mcp_handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, project)
            names = {tool["name"] for tool in tools["result"]["tools"]}
            self.assertIn("upgrade", names)
            result = ba.mcp_handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "upgrade", "arguments": {"project": str(project), "held_out": 2, "seed": 1}}}, project)
            payload = json.loads(result["result"]["content"][0]["text"])
            self.assertIn("compiler", payload)
            self.assertEqual(payload["behavior"].get("reason"), "unported_units")
            self.assertTrue(result["result"]["isError"])

    def test_mcp_ir_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=False, timeout=30, only=None))
            tools = ba.mcp_handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, project)
            names = {tool["name"] for tool in tools["result"]["tools"]}
            self.assertIn("ir", names)
            result = ba.mcp_handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "ir", "arguments": {"project": str(project)}}}, project)
            payload = json.loads(result["result"]["content"][0]["text"])
            self.assertFalse(result["result"]["isError"])
            self.assertEqual(payload["ir_version"], 1)
            self.assertEqual(payload["units"][0]["key"], "app:add")
            self.assertIn("skipped", payload)

    def test_mcp_handle_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            init = ba.mcp_handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"}, project)
            assert init is not None
            self.assertEqual(init["result"]["serverInfo"]["name"], "blood-anything")
            tools = ba.mcp_handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, project)
            assert tools is not None
            names = {tool["name"] for tool in tools["result"]["tools"]}
            self.assertTrue({"scan", "context", "gate", "draft", "mutate", "coverage", "bridge", "contracts", "fuzz"} <= names)
            result = ba.mcp_handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "scan", "arguments": {"project": str(project)}}}, project)
            assert result is not None
            payload = json.loads(result["result"]["content"][0]["text"])
            self.assertEqual(payload["units"][0]["key"], "app:add")
            self.assertFalse(result["result"]["isError"])
            self.assertIsNone(ba.mcp_handle({"jsonrpc": "2.0", "method": "notifications/initialized"}, project))

    def test_init_command_writes_skill_and_mcp_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.main(["init", str(project)]), 0)
            self.assertTrue((project / ".agents/skills/blood-anything/SKILL.md").exists())
            config = json.loads((project / ".mcp.json").read_text())
            self.assertIn("blood-anything", config["mcpServers"])
            skill_text = (project / ".agents/skills/blood-anything/SKILL.md").read_text()
            self.assertIn("analyze", skill_text)
            self.assertIn("worth-it", skill_text)
            self.assertIn("report", skill_text)
            self.assertIn("wrote", buf.getvalue())

    def test_setup_writes_skill_and_mcp_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ba.cmd_setup(argparse.Namespace(project=str(project), write=True)), 0)
            self.assertIn("blood-anything", (project / ".agents/skills/blood-anything/SKILL.md").read_text())
            self.assertIn("draft <project> --dry-run", (project / ".agents/skills/blood-anything/SKILL.md").read_text())
            self.assertIn("`ir`", (project / ".agents/skills/blood-anything/SKILL.md").read_text())
            self.assertIn("`upgrade --json`", (project / ".agents/skills/blood-anything/SKILL.md").read_text())
            self.assertIn("transfuse --only", (project / ".agents/skills/blood-anything/SKILL.md").read_text())
            config = json.loads((project / ".mcp.json").read_text())
            self.assertEqual(config["mcpServers"]["blood-anything"]["args"], ["mcp"])

    def test_mutate_candidates_include_arithmetic_operators(self):
        labels = [label for label, _ in ba.mutation_candidates("let x = a * b % c / d")]
        self.assertEqual(len(labels), 3)
        self.assertTrue(any("-> /" in label for label in labels))
        self.assertTrue(any("-> *" in label for label in labels))

    def test_mutate_candidates_skip_strings_and_comments(self):
        text = 'let msg = "a + b"\n// x == y\nlet v = a + b\n'
        labels = [label for label, _ in ba.mutation_candidates(text)]
        self.assertEqual(len(labels), 1)
        self.assertIn("line 3", labels[0])
        other = 'let s = "a + b"\nlet t = a - b\n'
        mask = ba.mutable_positions(other)
        self.assertFalse(mask[other.index('"')])
        self.assertTrue(mask[other.index("a - b")])

    def test_mutate_kills_arithmetic_mutants(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def mul(a: int, b: int) -> int:\n    return a * b\n")
            state = ba.new_state("transfuse")
            unit = ba.discover_units(project)[0]
            infos, _ = ba.record_python_units(project, [unit], {}, 30)
            ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\npub fn app_mul(a: i64, b: i64) -> i64 {\n    a * b\n}\n"
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.cmd_mutate(argparse.Namespace(project=str(project), limit=2, timeout=60, json=True))
            report = json.loads(buf.getvalue())
            self.assertEqual(report["mutants"], 1)
            self.assertEqual(report["killed"], 1)
            self.assertEqual(report["survived"], 0)
            self.assertEqual(code, 0)

    def test_mutate_and_fuzz_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            state = ba.new_state("transfuse")
            unit = ba.discover_units(project)[0]
            infos, _ = ba.record_python_units(project, [unit], {}, 30)
            ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a: i64, b: i64) -> i64 {\n    a + b\n}\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.cmd_mutate(argparse.Namespace(project=str(project), limit=1, timeout=60, json=True))
            report = json.loads(buf.getvalue())
            self.assertEqual(report["mutants"], 1)
            self.assertEqual(report["tool_version"], ba.__version__)
            self.assertIn(code, (0, 1))
            self.assertEqual(report["passed"], report["survived"] == 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.cmd_fuzz(argparse.Namespace(project=str(project), cases=4, seed=1, timeout=60, json=True))
            self.assertEqual(code, 0)
            self.assertTrue(json.loads(buf.getvalue())["passed"])

    def test_bench_all_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\ndef sub(a: int, b: int) -> int:\n    return a - b\n")
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            for unit in units:
                ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\npub fn app_add(a0: i64, a1: i64) -> i64 {\n    a0 + a1\n}\n\n"
                "pub fn app_sub(a0: i64, a1: i64) -> i64 {\n    a0 - a1\n}\n"
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.cmd_bench(argparse.Namespace(project=str(project), unit=None, runs=1, timeout=60, json=True, all=True))
            self.assertEqual(code, 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(sorted(item["unit"] for item in report), ["app:add", "app:sub"])
            self.assertTrue(all(item["tool_version"] == ba.__version__ for item in report))

    def test_bench_python(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
            state = ba.new_state("transfuse")
            unit = ba.discover_units(project)[0]
            infos, _ = ba.record_python_units(project, [unit], {}, 30)
            ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            (project / "blood/port.blood").write_text("namespace blood_port\n\npub fn app_add(a: i64, b: i64) -> i64 {\n    a + b\n}\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.cmd_bench(argparse.Namespace(project=str(project), unit="app:add", runs=1, timeout=60, json=True))
            self.assertEqual(code, 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(report["unit"], "app:add")
            self.assertGreater(report["original_ms"], 0)
            self.assertGreater(report["blood_ms"], 0)
            self.assertGreater(report["original_startup_ms"], 0)

    def test_bench_line_names_startup(self):
        report = {"unit": "app:add", "original_ms": 31.0, "original_startup_ms": 30.5, "blood_ms": 1.2, "build_ms": 300.0, "speedup": 25.83}
        self.assertIn("startup alone 30.5 ms", ba.bench_line(report))
        self.assertIn("25.83x including startup", ba.bench_line(report))
        self.assertIn("process startup included", ba.bench_line({**report, "original_startup_ms": None}))


if __name__ == "__main__":
    unittest.main()


class RoadmapEvidenceBatchTests(unittest.TestCase):
    def cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = ba.main(list(args))
        return code, out.getvalue()

    def inc_project(self, tmp):
        project = Path(tmp) / "p"
        project.mkdir()
        (project / "app.py").write_text("def inc(a: int) -> int:\n    return a + 1\n")
        self.assertEqual(self.cli("transfuse", str(project))[0], 0)
        self.assertEqual(self.cli("draft", str(project))[0], 0)
        return project

    def test_contracts_infer_accept_gate_known_failures_and_base(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = self.inc_project(tmp)
            self.assertEqual(self.cli("gate", str(project), "--held-out", "0")[0], 0)
            code, output = self.cli("contracts", str(project), "--infer", "--json")
            self.assertEqual(code, 0)
            proposals = json.loads(output)["proposals"]
            self.assertIn("app:inc", proposals)
            self.assertEqual(self.cli("contracts", str(project), "--accept")[0], 0)
            port = project / "blood/port.blood"
            self.assertIn("requires a >= -1", port.read_text())
            self.assertEqual(self.cli("gate", str(project), "--held-out", "0")[0], 0)
            with_contracts = port.read_text()
            port.write_text(with_contracts.replace("requires a >= -1\n", "").replace("requires a <= 100\n", "").replace("ensures { r => r >= 0 && r <= 101 }\n", ""))
            code, output = self.cli("gate", str(project), "--held-out", "0", "--json")
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(output)["reason"], "contracts_failed")
            port.write_text(with_contracts.replace("a + 1", "a + 2"))
            code, output = self.cli("gate", str(project), "--held-out", "0", "--accept-known-failures", "10", "--json")
            self.assertEqual(code, 0)
            known = json.loads(output)
            self.assertEqual(known["reason"], "known_failures")
            self.assertEqual(self.cli("gate", str(project), "--held-out", "0")[0], 0)
            baseline = project / "baseline.json"
            baseline.write_text(json.dumps({"units": 99, "cases": 999, "clauses": 0}))
            code, output = self.cli("gate", str(project), "--held-out", "0", "--base", str(baseline), "--json")
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(output)["reason"], "base_weaker")

    def test_prove_bounded_arithmetic(self):
        code, output = self.cli("prove", "--claim", "a + b == b + a", "--vars", "a,b", "--range", "2", "--json")
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(output)["passed"])
        code, output = self.cli("prove", "--claim", "a * 2 == a + 1", "--vars", "a", "--range", "2", "--json")
        self.assertEqual(code, 1)
        self.assertIsNotNone(json.loads(output)["counterexample"])

    def test_sync_preserves_hand_edit_and_drafts_new_unit(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = self.inc_project(tmp)
            port = project / "blood/port.blood"
            port.write_text(port.read_text().replace("a + 1", "// hand edit\n    let x = a + 1\n    x"))
            (project / "app.py").write_text("def inc(a: int) -> int:\n    return a + 1\n\ndef twice(a: int) -> int:\n    return a * 2\n")
            code, output = self.cli("sync", str(project), "--json")
            self.assertEqual(code, 0)
            result = json.loads(output)
            self.assertIn("app:inc", result["preserved"])
            self.assertIn("app:twice", result["drafted"])
            text = port.read_text()
            self.assertIn("// hand edit", text)
            self.assertIn("fn app_twice", text)

    def test_spec_first_requires_red_examples_then_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "specproj"
            examples = Path(tmp) / "examples.json"
            examples.write_text(json.dumps([{"args": [1, 2], "result": 3}, {"args": [-2, 5], "result": 3}]))
            code, _ = self.cli("new", str(project), "--name", "demo", "--fn", "add", "--params", "a:i64,b:i64", "--returns", "i64", "--examples", str(examples), "--rule", "returns the sum")
            self.assertEqual(code, 0)
            self.assertEqual(self.cli("spec", "check", str(project))[0], 1)
            self.assertEqual(self.cli("gate", str(project), "--held-out", "0")[0], 1)
            self.assertEqual(self.cli("spec", "approve", str(project), "--json")[0], 0)
            port = project / "blood/port.blood"
            port.write_text(port.read_text().replace("// stub\n    0", "a + b"))
            self.assertEqual(self.cli("gate", str(project), "--held-out", "0")[0], 0)

    def test_result_pr_card_equiv_and_gate_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = self.inc_project(tmp)
            junit = Path(tmp) / "junit.xml"
            sarif = Path(tmp) / "gate.sarif"
            self.assertEqual(self.cli("gate", str(project), "--held-out", "0", "--junit", str(junit), "--sarif", str(sarif))[0], 0)
            self.assertIn("<testsuite", junit.read_text())
            self.assertEqual(json.loads(sarif.read_text())["version"], "2.1.0")
            self.assertEqual(self.cli("result", str(project), "--limit", "2", "--json")[0], 0)
            card = Path(tmp) / "card.md"
            self.assertEqual(self.cli("pr-card", str(project), "--out", str(card))[0], 0)
            self.assertIn("## Blood Anything review card", card.read_text())
            good = Path(tmp) / "good.blood"
            good.write_text((project / "blood/port.blood").read_text())
            bad = Path(tmp) / "bad.blood"
            bad.write_text(good.read_text().replace("a + 1", "a + 2"))
            self.assertEqual(self.cli("equiv", str(project), "--left", str(good), "--right", str(good), "--json")[0], 0)
            self.assertEqual(self.cli("equiv", str(project), "--left", str(good), "--right", str(bad), "--json")[0], 1)

    def test_jsonl_compare_and_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            cases = Path(tmp) / "cases.jsonl"
            cases.write_text('{"id": 1, "args": ["ok"]}\n')
            good = Path(tmp) / "good.sh"
            bad = Path(tmp) / "bad.sh"
            good.write_text("#!/bin/sh\nprintf 'ok\\n'\n")
            bad.write_text("#!/bin/sh\nexit 1\n")
            good.chmod(0o755); bad.chmod(0o755)
            self.assertEqual(self.cli("jsonl-compare", str(cases), "--left", str(good), "--right", str(good), "--json")[0], 0)
            self.assertEqual(self.cli("jsonl-compare", str(cases), "--left", str(good), "--right", str(bad))[0], 1)
            project = self.inc_project(tmp)
            out = Path(tmp) / "export"
            code, output = self.cli("export", str(project), "--out", str(out), "--json")
            self.assertEqual(code, 0)
            self.assertTrue((out / "libbridge.so").exists() or (out / "libbridge.dylib").exists())
            self.assertTrue((out / "export-manifest.json").exists())

    def test_mcp_resources_prompts_and_initialize(self):
        init = ba.mcp_handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"}, Path("."))
        caps = init["result"]["capabilities"]
        self.assertIn("resources", caps)
        self.assertIn("prompts", caps)
        resources = ba.mcp_handle({"jsonrpc": "2.0", "id": 2, "method": "resources/list"}, Path("."))
        self.assertTrue(resources["result"]["resources"])
        prompts = ba.mcp_handle({"jsonrpc": "2.0", "id": 3, "method": "prompts/get", "params": {"name": "migrate_project", "arguments": {"project": "."}}}, Path("."))
        self.assertIn("gate", prompts["result"]["messages"][0]["content"]["text"])


class RoadmapAppBatchTests(unittest.TestCase):
    def cli(self, *args, env=None):
        out = io.StringIO()
        old = os.environ.copy() if False else None
        with contextlib.redirect_stdout(out):
            code = ba.main(list(args))
        return code, out.getvalue()

    def test_app_cli_record_replay_fallback_redaction_and_lift(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "p"
            project.mkdir()
            (project / "app.py").write_text(
                "import os, sys, time\nfrom pathlib import Path\n"
                "text = Path('data.txt').read_text() if Path('data.txt').exists() else 'none'\n"
                "if len(sys.argv) > 1 and sys.argv[1] == 'files':\n    Path('out.txt').write_text('wrote:' + text)\n"
                "print(os.environ.get('API_TOKEN', ''), int(time.time()), text, sys.argv[1:])\n"
            )
            cases = Path(tmp) / "cases.json"
            cases.write_text(json.dumps([
                {"id": "one", "args": ["files"], "files": {"data.txt": "fixture"}},
                {"id": "two", "args": ["plain"]},
            ]))
            code, _ = self.cli("app", "record", str(project), "--command", f"{sys.executable} app.py", "--cases", str(cases), "--pin-clock", "--redact", "supersecret", "--env", "API_TOKEN=supersecret", "--json")
            self.assertEqual(code, 0)
            doc = json.loads((project / ".blood-anything/app.json").read_text())
            self.assertEqual(len(doc["cases"]), 2)
            self.assertNotIn("supersecret", json.dumps(doc))
            self.assertIn("out.txt", doc["cases"][0]["files_after_b64"])
            self.assertIn("1704067200", ba._app_unb64(doc["cases"][0]["stdout_b64"]).decode())
            code, output = self.cli("app", "replay", str(project), "--candidate", f"{sys.executable} app.py", "--pin-clock", "--redact", "supersecret", "--env", "API_TOKEN=supersecret", "--json")
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(output)["passed_cases"], 2)
            (project / "front.py").write_text("import sys\nsys.exit(86)\n")
            code, output = self.cli("app", "replay", str(project), "--front-door", f"{sys.executable} front.py", "--fallback", f"{sys.executable} app.py", "--pin-clock", "--redact", "supersecret", "--env", "API_TOKEN=supersecret", "--json")
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(output)["fallback_rate"], 1.0)
            # lift a tiny standalone Blood app
            lift_proj = Path(tmp) / "liftp"
            (lift_proj / "blood").mkdir(parents=True)
            (lift_proj / "app.py").write_text("print('hello')\n")
            (lift_proj / "blood/package.blood").write_text('Package {\n    name: "app_demo"\n    version: "0.1.0"\n    entry: "app.main"\n}\n')
            (lift_proj / "blood/app.blood").write_text('namespace app\n\npub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {\n    std.sys.Stdio.write_out("hello\\n")?\n}\n')
            self.assertEqual(self.cli("app", "record", str(lift_proj), "--command", f"{sys.executable} app.py")[0], 0)
            out_bin = Path(tmp) / "lifted"
            code, output = self.cli("app", "lift", str(lift_proj), "--out", str(out_bin), "--json")
            self.assertEqual(code, 0)
            self.assertTrue(out_bin.exists())
            self.assertTrue(json.loads(output)["verification"]["passed"])

    def test_app_http_record_replay(self):
        import http.server
        import threading
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                return
            def do_GET(self):
                body = ("path=" + self.path).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp) / "p"
                project.mkdir()
                base = f"http://127.0.0.1:{server.server_address[1]}"
                cases = Path(tmp) / "cases.json"
                cases.write_text(json.dumps([{"id": "one", "method": "GET", "path": "/hello"}, {"id": "two", "method": "GET", "path": "/world"}]))
                code, _ = self.cli("app", "record", str(project), "--http", base, "--cases", str(cases), "--json")
                self.assertEqual(code, 0)
                code, output = self.cli("app", "replay", str(project), "--http-base", base, "--json")
                self.assertEqual(code, 0)
                payload = json.loads(output)
                self.assertEqual(payload["passed_cases"], 2)
                self.assertEqual(payload["fallback_rate"], 0.0)
        finally:
            server.shutdown()
            server.server_close()

    def test_from_tests_python_js_pin_quarantine_and_file_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "p"
            project.mkdir()
            (project / "app.py").write_text(
                "import os, time\n"
                "def add(a: int, b: int) -> int:\n    return a + b\n"
                "def flaky() -> int:\n    return os.getpid()\n"
                "def clock_plus(x: int) -> int:\n    return int(time.time()) + x\n"
            )
            (project / "test_capture.py").write_text(
                "import app\nassert app.add(2, 3) == 5\nassert app.add(-1, 4) == 3\n"
                "assert app.flaky() > 0\nassert app.clock_plus(5) == 1704067205\n"
            )
            code, output = self.cli("transfuse", str(project), "--from-tests", "--pin-clock", "--seed", "7", "--json", "--", sys.executable, "test_capture.py")
            self.assertEqual(code, 0)
            payload = json.loads(output)
            capture = payload["test_capture"]
            self.assertEqual(capture["quarantined"], 1)
            self.assertGreaterEqual(capture["stable"], 2)
            self.assertTrue((project / ".blood-anything/quarantine.json").exists())
            # rich file fixture input
            fixture_project = Path(tmp) / "fixture"
            fixture_project.mkdir()
            (fixture_project / "fixture_app.py").write_text("from pathlib import Path\ndef read_len() -> int:\n    return len(Path('data.txt').read_text())\n")
            inputs = Path(tmp) / "inputs.json"
            inputs.write_text(json.dumps({"fixture_app:read_len": [{"args": [], "files": {"data.txt": "hello"}}]}))
            code, _ = self.cli("transfuse", str(fixture_project), "--inputs", str(inputs), "--json")
            self.assertEqual(code, 0)
            state = ba.load_state(fixture_project)
            self.assertIn(5, [record["result"] for record in state["units"]["fixture_app:read_len"]["records"]])
        node = shutil.which("node")
        if node:
            with tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp) / "js"
                project.mkdir()
                (project / "package.json").write_text('{"type":"module"}\n')
                (project / "app.js").write_text("export function add(a, b) {\n  return a + b;\n}\n")
                (project / "test_app.mjs").write_text("import { add } from './app.js';\nif (add(2, 3) !== 5) process.exit(1);\nif (add(-1, 4) !== 3) process.exit(1);\n")
                code, output = self.cli("transfuse", str(project), "--from-tests", "--json", "--", "node", "test_app.mjs")
                self.assertEqual(code, 0)
                capture = json.loads(output)["test_capture"]
                self.assertEqual(capture["stable"], 2)
                self.assertEqual(capture["units"], ["app:add"])
                self.assertEqual(self.cli("draft", str(project))[0], 0)
                self.assertEqual(self.cli("gate", str(project), "--held-out", "0")[0], 0)

    def test_rollout_shadow_proxy_and_standin(self):
        import http.server
        import socket
        import threading
        import time
        import urllib.request
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "p"
            project.mkdir()
            code, output = self.cli("rollout", str(project), "--route", "/hello", "--disable", "--share", "0.25", "--json")
            self.assertEqual(code, 0)
            cfg = json.loads((project / ".blood-anything/rollout.json").read_text())
            self.assertEqual(cfg["routes"]["/hello"], {"enabled": False, "share": 0.25})
            # standin servers
            env = os.environ.copy(); env["API_TOKEN"] = "topsecret"
            port_file = project / "standin-ports.json"
            script = str(Path(ba.__file__).resolve())
            proc = subprocess.Popen([sys.executable, script, "standin", str(project), "--port-file", str(port_file)], cwd=str(project), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            try:
                for _ in range(300):
                    if port_file.exists() or proc.poll() is not None:
                        break
                    time.sleep(0.1)
                if not port_file.exists():
                    detail = proc.stderr.read() if proc.poll() is not None else "standin did not write port file within 30s"
                    self.fail(f"standin failed: {detail}")
                ports = json.loads(port_file.read_text())
                request = urllib.request.Request(f"http://127.0.0.1:{ports['http']}/effect", data=b"topsecret", headers={"Content-Type": "text/plain"})
                with urllib.request.urlopen(request, timeout=5) as response:
                    self.assertEqual(response.status, 200)
                with socket.create_connection(("127.0.0.1", ports["smtp"]), timeout=5) as conn:
                    stream = conn.makefile("rb")
                    stream.readline()
                    for line in (b"EHLO test\r\n", b"MAIL FROM:<a@example.com>\r\n", b"RCPT TO:<b@example.com>\r\n", b"DATA\r\n"):
                        conn.sendall(line); stream.readline()
                    conn.sendall(b"Subject: hi\r\n\r\ntopsecret\r\n.\r\n"); stream.readline()
                    conn.sendall(b"QUIT\r\n"); stream.readline()
                effects = (project / ".blood-anything/effects.jsonl").read_text()
                self.assertIn('"kind": "http"', effects)
                self.assertIn('"kind": "smtp"', effects)
                self.assertNotIn("topsecret", effects)
                self.assertIn("[REDACTED]", effects)
            finally:
                proc.terminate()
                proc.wait(timeout=10)

            class Handler(http.server.BaseHTTPRequestHandler):
                def log_message(self, *a):
                    return
                def do_GET(self):
                    body = ("path=" + self.path).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/plain")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
            server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_address[1]}"
                proxy_port_file = project / "proxy-port.txt"
                proc = subprocess.Popen([sys.executable, script, "shadow-proxy", str(project), "--original", base, "--candidate", base, "--mode", "shadow", "--port-file", str(proxy_port_file)], cwd=str(project), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                try:
                    for _ in range(100):
                        if proxy_port_file.exists():
                            break
                        time.sleep(0.05)
                    proxy_port = proxy_port_file.read_text().strip()
                    with urllib.request.urlopen(f"http://127.0.0.1:{proxy_port}/hello", timeout=5) as response:
                        self.assertEqual(response.status, 200)
                    stats = json.loads((project / ".blood-anything/shadow-stats.json").read_text())
                    self.assertGreaterEqual(stats["requests"], 1)
                    self.assertEqual(stats["fallback_rate"], 0.0)
                finally:
                    proc.terminate()
                    proc.wait(timeout=10)
            finally:
                server.shutdown()
                server.server_close()


class RoadmapStructuredBatchTests(unittest.TestCase):
    def test_python_dependency_closure_and_unresolved_diagnostic(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "p"; project.mkdir()
            (project / "app.py").write_text(
                "OFFSET = 5\n\n"
                "def helper(x: int) -> int:\n    return x * 2\n\n"
                "def _hidden(x: int) -> int:\n    return x + 3\n\n"
                "def target(x: int) -> int:\n    return helper(x) + OFFSET + _hidden(x)\n"
            )
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(ba.main(["transfuse", str(project), "--json"]), 0)
                self.assertEqual(ba.main(["draft", str(project)]), 0)
            port = (project / "blood/port.blood").read_text()
            self.assertIn("dep_hidden(x)", port)
            self.assertIn("app_helper(x) + 5", port)
            self.assertEqual(ba.main(["gate", str(project), "--held-out", "0"]), 0)
            missing_project = Path(tmp) / "missing"; missing_project.mkdir()
            (missing_project / "app.py").write_text("def missing(x: int) -> int:\n    if x == 123456:\n        return external_helper(x)\n    return x\n")
            infos, reasons = ba.record_python_units(missing_project, ba.discover_units(missing_project), {}, 30)
            self.assertTrue(infos, reasons)
            state = ba.new_state("transfuse")
            for unit in ba.discover_units(missing_project):
                if unit["key"] in infos:
                    ba.prepare(missing_project, state, unit, infos[unit["key"]])
            code, reason = ba.draft_unit(missing_project, state["units"]["app:missing"])
            self.assertIsNone(code)
            self.assertIn("unresolved dependency: external_helper", reason)

    def test_python_structured_types_record_normalize_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "p"; project.mkdir()
            (project / "app.py").write_text(
                "from dataclasses import dataclass\n"
                "@dataclass\nclass Pair:\n    a: int\n    b: int\n\n"
                "def make_pair(n: int) -> Pair:\n    return Pair(n, n + 1)\n\n"
                "def make_bytes() -> bytes:\n    return bytes([0, 255])\n\n"
                "def constant_set() -> set[int]:\n    return {3, 1, 2}\n"
            )
            infos, reasons = ba.record_python_units(project, ba.discover_units(project), {}, 30)
            self.assertTrue(infos, reasons)
            self.assertEqual(infos["app:make_pair"]["return_type"], "map<str, i64>")
            self.assertEqual(infos["app:make_bytes"]["return_type"], "list<i64>")
            self.assertEqual(infos["app:constant_set"]["return_type"], "list<i64>")
            self.assertEqual(infos["app:constant_set"]["records"][0]["result"], [1, 2, 3])
            state = ba.new_state("transfuse")
            for unit in ba.discover_units(project):
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\n"
                "pub fn app_make_pair(n: i64) -> Map<str, i64> {\n    let out = Map.new<str, i64>()\n    out.insert(\"a\", n)\n    out.insert(\"b\", n + 1)\n    out\n}\n\n"
                "pub fn app_make_bytes() -> Vec<i64> {\n    [0, 255]\n}\n\n"
                "pub fn app_constant_set() -> Vec<i64> {\n    [1, 2, 3]\n}\n"
            )
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)

    def test_capability_matrix_and_status_generation(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(ba.main(["matrix", "--json"]), 0)
        payload = json.loads(out.getvalue())
        names = {row["language"] for row in payload["rows"]}
        self.assertIn("python", names)
        self.assertIn("javascript", names)
        self.assertGreaterEqual(payload["count"], 13)
        status = Path(tempfile.mkdtemp()) / "STATUS.md"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ba.main(["matrix", "--out", str(status)]), 0)
        self.assertIn("| python |", status.read_text())


class RoadmapBackendBatchTests(unittest.TestCase):
    def test_curated_backends_discovery_snippets_doctor_and_gate(self):
        samples = {
            "php": ("app.php", "<?php\nfunction double(int $x): int {\n    return $x * 2;\n}\n"),
            "csharp": ("App.cs", "public static int Double(int x) {\n    return x * 2;\n}\n"),
            "kotlin": ("App.kt", "fun double(x: Int): Int {\n    return x * 2\n}\n"),
            "swift": ("App.swift", "func double(x: Int) -> Int {\n    return x * 2\n}\n"),
            "powershell": ("App.ps1", "function Double($x) {\n    return $x * 2\n}\n"),
        }
        names = {row["name"] for row in ba.languages_payload()["builtin"]}
        self.assertTrue(set(samples) <= names)
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            for lang, (filename, source) in samples.items():
                (project / filename).write_text(source)
                payload = ba.snippet_payload(lang, source)
                if lang == "powershell":
                    self.assertEqual(payload["drafted"], ["powershell:Double"])
                else:
                    self.assertIn("pub fn", payload["blood"])
                    self.assertIn(lang, payload["blood"])
            keys = {u["key"] for u in ba.scan_units(project)}
            self.assertTrue({"app:double", "App:Double"}.issubset(keys) or len(keys) >= 5)
            php = project / "gatephp"; php.mkdir()
            (php / "app.php").write_text(samples["php"][1])
            unit = ba.discover_curated_units(php, "php")[0]
            state = ba.new_state("transfuse")
            info = {"params": ["x"], "arg_types": ["i64"], "return_type": "i64", "param_defaults": {}, "state_transitions": [], "file_effects": [], "records": [{"args": [2], "result": 4}, {"args": [-3], "result": -6}], "errors": [], "skipped": 0, "backend": "php"}
            ba.prepare(php, state, unit, info)
            (php / "blood/port.blood").write_text(f"namespace blood_port\n\npub fn {state['units'][unit['key']]['blood_fn']}(x: i64) -> i64 {{\n    x * 2\n}}\n")
            self.assertEqual(ba.run_gate(php, state, held_out=0), 0)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(ba.main(["doctor", "--json"]), 0)
        toolchains = json.loads(out.getvalue())["toolchains"]
        self.assertTrue(set(samples) <= set(toolchains))

    def test_python_async_and_generator_recording_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "p"; project.mkdir()
            (project / "app.py").write_text(
                "import asyncio\nfrom typing import Iterator\n"
                "async def twice(x: int) -> int:\n    await asyncio.sleep(0)\n    return x * 2\n\n"
                "def pair() -> Iterator[int]:\n    yield 1\n    yield 2\n"
            )
            infos, reasons = ba.record_python_units(project, ba.discover_units(project), {}, 30)
            self.assertTrue(infos, reasons)
            self.assertEqual(infos["app:pair"]["return_type"], "list<i64>")
            self.assertEqual(infos["app:pair"]["records"][0]["result"], [1, 2])
            state = ba.new_state("transfuse")
            for unit in ba.discover_units(project):
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\n"
                f"pub fn {state['units']['app:twice']['blood_fn']}(x: i64) -> i64 {{\n    x * 2\n}}\n\n"
                f"pub fn {state['units']['app:pair']['blood_fn']}() -> Vec<i64> {{\n    [1, 2]\n}}\n"
            )
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)


class GoGroupedNamedReturnsTests(unittest.TestCase):
    def test_go_return_type_supports_grouped_named_results(self):
        self.assertEqual(ba.go_return_blood_type("(agent, root string)"), "tuple<str, str>")
        self.assertEqual(ba.go_return_blood_type("(first int, second bool)"), "tuple<i64, bool>")
        self.assertEqual(ba.go_return_blood_type("(updated, skipped []string)"), "tuple<list<str>, list<str>>")
        self.assertIsNone(ba.go_return_blood_type("(agent, root string, err error)"))

    def test_go_return_type_still_handles_unnamed_results(self):
        self.assertEqual(ba.go_return_blood_type("(string, bool)"), "tuple<str, bool>")
        self.assertEqual(ba.go_return_blood_type("[]byte"), "bytes")


class GoEmbedPlaceholderTests(unittest.TestCase):
    def test_go_recorder_satisfies_missing_embed_globs(self):
        from blood_anything_lib.recorders.go import _satisfy_go_embeds

        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "web").mkdir()
            (project / "web" / "embed.go").write_text("//go:embed dist/*\nvar fs embed.FS\n")
            _satisfy_go_embeds(project)
            created = project / "web" / "dist" / "placeholder"
            self.assertTrue(created.is_file())


class GoNilCollectionResultsTests(unittest.TestCase):
    def test_go_nil_slices_and_maps_normalize_to_empty_collections(self):
        self.assertEqual(ba.normalize_go_result("list<str>", None), [])
        self.assertEqual(ba.normalize_go_result("map<str, str>", None), {})
        self.assertEqual(ba.normalize_go_result("tuple<list<str>, bool>", [None, True]), [[], True])
        self.assertIsNone(ba.normalize_go_result("str", None))


class GoRecorderCallTimeoutTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_recorder_times_out_hung_call_without_blocking_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.go").write_text(
                "package app\n\n"
                "func Spin() int {\n\tfor {\n\t}\n}\n\n"
                "func Double(x int64) int64 {\n\treturn x * 2\n}\n"
            )
            infos, reasons = ba.record_go_units(project, {}, timeout=60)
            self.assertIn("app:double", infos, reasons)
            self.assertIn("app:spin", reasons)


class GoDeferredCleanupTests(unittest.TestCase):
    def test_go_draft_skips_defer_and_mutex_lock_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "a.go").write_text(
                "package app\n\n"
                "func Read(x int) int {\n"
                "\tmu.Lock()\n"
                "\tdefer mu.Unlock()\n"
                "\tdefer cleanup(x)\n"
                "\treturn x * 2\n"
                "}\n"
            )
            info = {
                "key": "app:read", "module": "app", "func": "read", "go_name": "Read",
                "file": "a.go", "line": 3, "params": ["x"], "arg_types": ["i64"],
                "return_type": "i64", "backend": "go", "blood_fn": "app_read",
            }
            code, error = ba.draft_unit(project, info)
            self.assertIsNone(error)
            self.assertIn("let _ = 0i64", code)
            self.assertIn("(x * 2)", code)
            self.assertNotIn("Unlock", code)
            self.assertNotIn("cleanup", code)


class GoTimeDraftTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_time_parse_format_truncate_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module timeprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\n"
                "import \"time\"\n\n"
                "func ValidReactiveTime(v string) bool {\n"
                "\tif v == \"\" { return false }\n"
                "\t_, err := time.Parse(time.RFC3339Nano, v)\n"
                "\treturn err == nil\n"
                "}\n\n"
                "func NormalizeResetKey(resetAt string) string {\n"
                "\tt, err := time.Parse(time.RFC3339, resetAt)\n"
                "\tif err != nil { return resetAt }\n"
                "\treturn t.Truncate(time.Minute).UTC().Format(time.RFC3339)\n"
                "}\n\n"
                "func SpamTimestamp(micros int64) string {\n"
                "\tif micros <= 0 { return \"\" }\n"
                "\treturn time.UnixMicro(micros).UTC().Format(time.RFC3339)\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoJsonStructDraftTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_json_struct_unmarshal_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module jsonprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\n"
                "import (\n\t\"encoding/json\"\n\t\"strings\"\n)\n\n"
                "func CodeFromArgs(raw string) string {\n"
                "\tvar payload struct {\n"
                "\t\tCode string `json:\"code\"`\n"
                "\t}\n"
                "\tif json.Unmarshal([]byte(raw), &payload) != nil {\n"
                "\t\treturn \"\"\n"
                "\t}\n"
                "\treturn payload.Code\n"
                "}\n\n"
                "func CopilotToken(data string) string {\n"
                "\tvar conn struct {\n"
                "\t\tAccessToken          string `json:\"accessToken\"`\n"
                "\t\tProviderSpecificData struct {\n"
                "\t\t\tCopilotToken string `json:\"copilotToken\"`\n"
                "\t\t} `json:\"providerSpecificData\"`\n"
                "\t}\n"
                "\tif err := json.Unmarshal([]byte(data), &conn); err != nil {\n"
                "\t\treturn \"\"\n"
                "\t}\n"
                "\treturn strings.TrimSpace(conn.ProviderSpecificData.CopilotToken) + strings.TrimSpace(conn.AccessToken)\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoJsonMapDraftTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_json_map_reads_and_type_assertions_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module jsonmapprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\n"
                "import \"encoding/json\"\n\n"
                "func CustomModelValueAlias(value string) string {\n"
                "\tvar decoded map[string]any\n"
                "\tif err := json.Unmarshal([]byte(value), &decoded); err != nil { return \"\" }\n"
                "\talias, _ := decoded[\"providerAlias\"].(string)\n"
                "\treturn alias\n"
                "}\n\n"
                "func ExtractCustomToolInput(argumentsText string) string {\n"
                "\tvar parsed map[string]any\n"
                "\tif err := json.Unmarshal([]byte(argumentsText), &parsed); err != nil { return argumentsText }\n"
                "\tif input, ok := parsed[\"input\"].(string); ok { return input }\n"
                "\treturn argumentsText\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoJsonMutationDraftTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_json_map_mutation_marshal_and_nil_map_args(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module jsonmutprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\n"
                "import \"encoding/json\"\n\n"
                "func RewriteCustomModelValue(value, oldID, newID string) (string, bool) {\n"
                "\tvar decoded map[string]any\n"
                "\tif err := json.Unmarshal([]byte(value), &decoded); err != nil { return value, false }\n"
                "\talias, _ := decoded[\"providerAlias\"].(string)\n"
                "\tif alias != oldID { return value, false }\n"
                "\tdecoded[\"providerAlias\"] = newID\n"
                "\tb, err := json.Marshal(decoded)\n"
                "\tif err != nil { return value, false }\n"
                "\treturn string(b), true\n"
                "}\n\n"
                "func UpdateUcCookieHeader(connData, nextCookie string) string {\n"
                "\tif connData == \"\" { return \"\" }\n"
                "\tvar m map[string]any\n"
                "\tif json.Unmarshal([]byte(connData), &m) != nil || m == nil { return \"\" }\n"
                "\tm[\"apiKey\"] = nextCookie\n"
                "\tout, err := json.Marshal(m)\n"
                "\tif err != nil { return \"\" }\n"
                "\treturn string(out)\n"
                "}\n\n"
                "func IsAllowed(model string, hard []string) bool { return helper(model, hard, nil) }\n\n"
                "func helper(model string, hard []string, prefix map[string]string) bool {\n"
                "\treturn model != \"\" && len(hard) > 0 && len(prefix) == 0\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoJsonPointerFieldTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_json_pointer_fields_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module jsonptrprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\n"
                "import (\n\t\"encoding/json\"\n\t\"fmt\"\n)\n\n"
                "func ExtractError(body string, status int) string {\n"
                "\tvar payload struct {\n"
                "\t\tError *struct {\n"
                "\t\t\tMessage string `json:\"message\"`\n"
                "\t\t} `json:\"error\"`\n"
                "\t\tMessage string `json:\"message\"`\n"
                "\t}\n"
                "\tif json.Unmarshal([]byte(body), &payload) == nil {\n"
                "\t\tif payload.Error != nil && payload.Error.Message != \"\" { return payload.Error.Message }\n"
                "\t\tif payload.Message != \"\" { return payload.Message }\n"
                "\t}\n"
                "\treturn fmt.Sprintf(\"HTTP %d\", status)\n"
                "}\n\n"
                "func TokenSplitExtras(raw string) (int, int) {\n"
                "\tif raw == \"\" { return 0, 0 }\n"
                "\tvar tokens struct {\n"
                "\t\tCacheCreation *float64 `json:\"cache_creation_input_tokens\"`\n"
                "\t\tReasoning     *float64 `json:\"reasoning_tokens\"`\n"
                "\t}\n"
                "\tif json.Unmarshal([]byte(raw), &tokens) != nil { return 0, 0 }\n"
                "\tcacheCreation, reasoning := 0, 0\n"
                "\tif tokens.CacheCreation != nil && *tokens.CacheCreation > 0 { cacheCreation = int(*tokens.CacheCreation) }\n"
                "\tif tokens.Reasoning != nil && *tokens.Reasoning > 0 { reasoning = int(*tokens.Reasoning) }\n"
                "\treturn cacheCreation, reasoning\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoNamedStructDraftTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_named_package_struct_json_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module namedstructprobe\n\ngo 1.22\n")
            (project / "types.go").write_text(
                "package app\n\n"
                "type Custom struct {\n"
                "\tProviderAlias string `json:\"providerAlias\"`\n"
                "\tID string `json:\"id\"`\n"
                "}\n"
            )
            (project / "app.go").write_text(
                "package app\n\n"
                "import \"encoding/json\"\n\n"
                "func Check(value, provider string) bool {\n"
                "\tvar cm Custom\n"
                "\tif err := json.Unmarshal([]byte(value), &cm); err != nil { return false }\n"
                "\treturn cm.ProviderAlias == provider\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoTupleFloatReturnTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_tuple_return_coerces_integer_constant_to_float(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module floatprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\n"
                "import (\n\t\"math\"\n\t\"strconv\"\n\t\"strings\"\n)\n\n"
                "func isNaNOrInf(f float64) bool { return math.IsNaN(f) || math.IsInf(f, 0) }\n\n"
                "func ParseFloatStrict(s string) (float64, bool) {\n"
                "\tf, err := strconv.ParseFloat(strings.TrimSpace(s), 64)\n"
                "\tif err != nil || isNaNOrInf(f) { return 0, false }\n"
                "\treturn f, true\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoJsonMapRangeKeysTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_json_map_range_keys_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module jsonkeysprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\n"
                "import \"encoding/json\"\n\n"
                "func ListKeys(data string) []string {\n"
                "\tvar raw map[string]any\n"
                "\tif err := json.Unmarshal([]byte(data), &raw); err != nil { return nil }\n"
                "\tvar keys []string\n"
                "\tfor k := range raw {\n"
                "\t\tif len(k) > 5 && k[:5] == \"model\" { keys = append(keys, k) }\n"
                "\t}\n"
                "\treturn keys\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoPackageFuncAliasTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_package_var_function_aliases_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module aliasprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\n"
                "import (\n\t\"os\"\n\t\"os/exec\"\n\t\"path/filepath\"\n)\n\n"
                "var (\n"
                "\tuserHomeDir = os.UserHomeDir\n"
                "\tgeteuid     = os.Geteuid\n"
                "\tgetenv      = os.Getenv\n"
                "\tlookPath    = func(name string) string {\n"
                "\t\tpath, err := exec.LookPath(name)\n"
                "\t\tif err != nil { return \"\" }\n"
                "\t\treturn path\n"
                "\t}\n"
                "\tisDir = func(path string) bool {\n"
                "\t\tst, err := os.Stat(path)\n"
                "\t\treturn err == nil && st.IsDir()\n"
                "\t}\n"
                ")\n\n"
                "func UnitPath() string {\n"
                "\thome, err := userHomeDir()\n"
                "\tif err != nil { return \"\" }\n"
                "\treturn filepath.Join(home, \".config\", \"app\")\n"
                "}\n\n"
                "func HasShell() bool { return lookPath(\"sh\") != \"\" }\n"
                "func IsRoot() bool { return geteuid() == 0 }\n"
                "func Disable() bool { return getenv(\"NOPE_X\") == \"1\" }\n"
                "func HasDir() bool { return isDir(\"/\") }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoJsonListAndTypeSwitchTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_json_struct_slice_unmarshal_and_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module jsonlistprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\n"
                "import (\n\t\"encoding/json\"\n\t\"strings\"\n)\n\n"
                "func ExpandCookieJSON(raw string) (string, bool) {\n"
                "\tvar entries []struct {\n"
                "\t\tName  string `json:\"name\"`\n"
                "\t\tValue string `json:\"value\"`\n"
                "\t}\n"
                "\tif err := json.Unmarshal([]byte(raw), &entries); err != nil || len(entries) == 0 { return \"\", false }\n"
                "\tparts := make([]string, 0, len(entries))\n"
                "\tfor _, entry := range entries {\n"
                "\t\tif entry.Name == \"\" { continue }\n"
                "\t\tparts = append(parts, entry.Name+\"=\"+entry.Value)\n"
                "\t}\n"
                "\tif len(parts) == 0 { return \"\", false }\n"
                "\treturn strings.Join(parts, \"; \"), true\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)

    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_json_map_type_switch_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module typeswitchprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\n"
                "import (\n\t\"encoding/json\"\n\t\"strconv\"\n)\n\n"
                "func ExportTokensField(tokensJSON, field string) string {\n"
                "\tif tokensJSON == \"\" { return \"0\" }\n"
                "\tvar tokens map[string]any\n"
                "\tif err := json.Unmarshal([]byte(tokensJSON), &tokens); err != nil { return \"0\" }\n"
                "\tswitch v := tokens[field].(type) {\n"
                "\tcase float64:\n"
                "\t\treturn strconv.FormatInt(int64(v), 10)\n"
                "\tcase string:\n"
                "\t\treturn v\n"
                "\tdefault:\n"
                "\t\treturn \"0\"\n"
                "\t}\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoTimeNowAndFmtHexTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_time_now_since_until_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module timeprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\nimport \"time\"\n\n"
                "func IsExpired(unixSec int64) bool { return time.Now().Unix() > unixSec }\n"
                "func WithinTen(unixSec int64) bool { return time.Since(time.Unix(unixSec, 0)) < 10*time.Second }\n"
                "func IsFuture(unixSec int64) bool { return time.Until(time.Unix(unixSec, 0)) > 0 }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)

    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_fmt_hex_block_in_string_concat(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module hexstrprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\nimport (\n\t\"crypto/sha256\"\n\t\"encoding/hex\"\n)\n\n"
                "func AdID(raw string) string {\n"
                "\tsum := sha256.Sum256([]byte(raw))\n"
                "\treturn \"fb-ad-\" + hex.EncodeToString(sum[:8])\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoLexicalScopeTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_block_scoped_declarations_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module scopeprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\n"
                "func Services(raw string) []string {\n"
                "\tbrowser := \"\"\n"
                "\tfor i := 0; i < len(raw); i++ {\n"
                "\t\tif raw[i] == ':' { browser = raw[i+1:] }\n"
                "\t}\n"
                "\tservices := map[string]string{\"chrome\": \"Chrome Safe Storage\", \"brave\": \"Brave Safe Storage\"}\n"
                "\tif service, ok := services[browser]; ok {\n"
                "\t\treturn []string{service}\n"
                "\t}\n"
                "\tout := make([]string, 0)\n"
                "\tfor _, browser := range []string{\"chrome\", \"brave\"} {\n"
                "\t\tservice, ok := services[browser]\n"
                "\t\tif ok { out = append(out, service) }\n"
                "\t}\n"
                "\treturn out\n"
                "}\n\n"
                "func ConfigURL(name string) string {\n"
                "\tif name == \"cn\" {\n"
                "\t\tv := \"cn-url\"\n"
                "\t\tif v != \"\" { return v }\n"
                "\t\treturn \"none\"\n"
                "\t}\n"
                "\tif name == \"intl\" {\n"
                "\t\tv := \"intl-url\"\n"
                "\t\tif v != \"\" { return v }\n"
                "\t}\n"
                "\treturn \"\"\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoSwitchCaseScopeTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_switch_cases_declare_independent_block_locals(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module switchscope\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\nimport \"os\"\n\n"
                "func Config(provider string) string {\n"
                "\tswitch provider {\n"
                "\tcase \"a\":\n"
                "\t\tif v := os.Getenv(\"A\"); v != \"\" { return v }\n"
                "\t\treturn \"fallbackA\"\n"
                "\tcase \"b\":\n"
                "\t\tif v := os.Getenv(\"B\"); v != \"\" { return v }\n"
                "\t\treturn \"fallbackB\"\n"
                "\t}\n"
                "\treturn \"\"\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoForInitScopeTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_non_simple_for_init_variable_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module forscope\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\nimport \"strings\"\n\n"
                "func IndexFold(s, sub string) int {\n"
                "\tfor i := 0; i+len(sub) <= len(s); i++ {\n"
                "\t\tif strings.EqualFold(s[i:i+len(sub)], sub) { return i }\n"
                "\t}\n"
                "\treturn -1\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoTimeMethodTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_duration_seconds_and_zone_offset(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module durprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\nimport \"time\"\n\n"
                "func UntilSeconds(unixSec int64) int {\n"
                "\tsecs := int(time.Until(time.Unix(unixSec, 0)).Seconds())\n"
                "\tif secs < 1 { secs = 1 }\n"
                "\treturn secs\n"
                "}\n\n"
                "func ZoneOffset() int {\n"
                "\t_, offset := time.Now().Zone()\n"
                "\treturn offset\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoUuidTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_uuid_sha1_and_parse_draft_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text(
                "module uuidprobe\n\ngo 1.22\n\nrequire github.com/google/uuid v1.6.0\n"
            )
            (project / "go.sum").write_text(
                "github.com/google/uuid v1.6.0 h1:NIvaJDMOsjHA8n1jAhLSgzrAzy1Hgr+hNrb57e+94F0=\n"
                "github.com/google/uuid v1.6.0/go.mod h1:TIyPZe4MgqvfeYDBFedMoGGpEw/LqOeaOT+nhxU+yHo=\n"
            )
            (project / "app.go").write_text(
                "package app\n\nimport \"github.com/google/uuid\"\n\n"
                "var ns = uuid.MustParse(\"6f70656e-7069-2d66-7265-6570692d7365\")\n\n"
                "func AccountID(name string) string { return uuid.NewSHA1(ns, []byte(name)).String() }\n\n"
                "func IsGeneratedSuffix(suffix string) bool {\n"
                "\tparsed, err := uuid.Parse(suffix)\n"
                "\treturn err == nil && parsed.String() == suffix\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoCompoundAssignmentTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_compound_map_and_slice_assignment(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module compoundprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\n"
                "func CountA(s string) int {\n"
                "\tcounts := make(map[string]int)\n"
                "\tcounts[s]++\n"
                "\tcounts[\"a\"] += 2\n"
                "\tnums := []int{1, 2, 3}\n"
                "\tnums[1]++\n"
                "\treturn counts[\"a\"] + counts[s] + nums[1]\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoNamedResultTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_named_result_variables_declared_and_returned(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module namedret\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\n"
                "func Split(raw string) (a, b int, label string) {\n"
                "\ta = len(raw)\n"
                "\tb = a + 1\n"
                "\tlabel = raw\n"
                "\treturn a, b, label\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoPointerAndMapAliasTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_pointer_locals_and_named_map_literal(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module ptrmapprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\nimport (\n\t\"encoding/json\"\n\t\"strings\"\n)\n\n"
                "type cookieJar map[string]string\n\n"
                "func ParseJar(header string) cookieJar {\n"
                "\tjar := cookieJar{}\n"
                "\tfor _, part := range strings.Split(header, \";\") {\n"
                "\t\teq := strings.IndexByte(part, '=')\n"
                "\t\tif eq < 0 { continue }\n"
                "\t\tname := strings.TrimSpace(part[:eq])\n"
                "\t\tif name != \"\" { jar[name] = strings.TrimSpace(part[eq+1:]) }\n"
                "\t}\n"
                "\treturn jar\n"
                "}\n\n"
                "func Cached(raw string) int {\n"
                "\tvar parsed struct {\n"
                "\t\tTokens *float64 `json:\"tokens\"`\n"
                "\t}\n"
                "\tif json.Unmarshal([]byte(raw), &parsed) != nil { return 0 }\n"
                "\tvar v *float64\n"
                "\tif parsed.Tokens != nil { v = parsed.Tokens }\n"
                "\tif v == nil { return 0 }\n"
                "\treturn int(*v)\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoPointerSliceTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_pointer_slice_literal_and_deref(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module ptrslice\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\nimport \"encoding/json\"\n\n"
                "func FirstNonNil(raw string) int {\n"
                "\tvar parsed struct {\n"
                "\t\tA *float64 `json:\"a\"`\n"
                "\t\tB *float64 `json:\"b\"`\n"
                "\t}\n"
                "\tif json.Unmarshal([]byte(raw), &parsed) != nil { return 0 }\n"
                "\tfor _, candidate := range []*float64{parsed.A, parsed.B} {\n"
                "\t\tif candidate != nil && *candidate >= 0 { return int(*candidate) }\n"
                "\t}\n"
                "\treturn 0\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoLoHelpersTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_lo_index_of_and_uniq(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text(
                "module loprobe\n\ngo 1.26.0\n\nrequire github.com/samber/lo v1.53.0\n\n"
                "require golang.org/x/text v0.45.0 // indirect\n"
            )
            (project / "go.sum").write_text(
                "github.com/samber/lo v1.53.0 h1:t975lj2py4kJPQ6haz1QMgtId2gtmfktACxIXArw3HM=\n"
                "github.com/samber/lo v1.53.0/go.mod h1:4+MXEGsJzbKGaUEQFKBq2xtfuznW9oz/WrgyzMzRoM0=\n"
                "golang.org/x/text v0.45.0 h1:cld7bVBlRl50y3P0xk8sJHwwJGrV9w1Nl2dBJV9SHvs=\n"
                "golang.org/x/text v0.45.0/go.mod h1:HyjXI45nxFL2/k49Jgo8aVuS9htpab6JRFtRaNntmaU=\n"
            )
            (project / "app.go").write_text(
                "package app\n\nimport \"github.com/samber/lo\"\n\n"
                "func Lookup(order []string, entry string) int { return lo.IndexOf(order, entry) }\n\n"
                "func UniqueNames(tokens []string) []string { return lo.Uniq(tokens) }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoStructSetMapTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_map_string_struct_set_literal(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module setprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\nimport \"strings\"\n\n"
                "func Names(names string) []string {\n"
                "\tseen := map[string]struct{}{}\n"
                "\tout := []string{}\n"
                "\tfor _, name := range strings.Split(names, \",\") {\n"
                "\t\tname = strings.TrimSpace(name)\n"
                "\t\tif name == \"\" { continue }\n"
                "\t\tif _, ok := seen[name]; ok { continue }\n"
                "\t\tseen[name] = struct{}{}\n"
                "\t\tout = append(out, name)\n"
                "\t}\n"
                "\treturn out\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoBuiltinBatchTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_minmax_bytes_slices_parseuint_json_list_and_lo_contains(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text(
                "module builtinsprobe\n\ngo 1.26.0\n\nrequire github.com/samber/lo v1.53.0\n\n"
                "require golang.org/x/text v0.45.0 // indirect\n"
            )
            (project / "go.sum").write_text(
                "github.com/samber/lo v1.53.0 h1:t975lj2py4kJPQ6haz1QMgtId2gtmfktACxIXArw3HM=\n"
                "github.com/samber/lo v1.53.0/go.mod h1:4+MXEGsJzbKGaUEQFKBq2xtfuznW9oz/WrgyzMzRoM0=\n"
                "golang.org/x/text v0.45.0 h1:cld7bVBlRl50y3P0xk8sJHwwJGrV9w1Nl2dBJV9SHvs=\n"
                "golang.org/x/text v0.45.0/go.mod h1:HyjXI45nxFL2/k49Jgo8aVuS9htpab6JRFtRaNntmaU=\n"
            )
            (project / "app.go").write_text(
                "package app\n\nimport (\n\t\"bytes\"\n\t\"encoding/json\"\n\t\"maps\"\n\t\"math\"\n"
                "\t\"slices\"\n\t\"strconv\"\n\t\"strings\"\n\n\t\"github.com/samber/lo\"\n)\n\n"
                "const limit = 100\n\n"
                "func Clamp(v float64) float64 { return math.Max(0, math.Min(limit, v)) }\n"
                "func FindByte(data string, c int) int { return bytes.IndexByte([]byte(data), byte(c)) }\n"
                "func SortedJoin(xs map[string]int) string { return strings.Join(slices.Sorted(maps.Keys(xs)), \",\") }\n"
                "func ClipAppend(xs []string, ys []string) []string { return append(slices.Clip(xs), ys...) }\n"
                "func ParseKB(s string) (uint64, bool) { n, err := strconv.ParseUint(s, 10, 64); if err != nil { return 0, false }; return n * 1024, true }\n"
                "func Encode(codes []int) (string, bool) { b, err := json.Marshal(codes); if err != nil { return \"\", false }; return string(b), true }\n"
                "func Has(xs []string, x string) bool { return lo.Contains(xs, x) }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoUtf8ConstAndMapLiteralArgTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_utf8_constants_and_map_literal_expression_argument(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module mapprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\nimport \"unicode/utf8\"\n\n"
                "func IsInvalidRune(r rune) bool { return r == utf8.RuneError }\n"
                "func HeaderCount(key string) int { return len(map[string]string{\"Accept\": \"application/json\", \"Authorization\": \"Bearer \" + key}) }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoNamedStringSliceLiteralTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_named_string_slice_literal(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module levelprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\n"
                "type Level string\n\n"
                "const (\n\tLevelQuick Level = \"quick\"\n\tLevelStandard Level = \"standard\"\n\tLevelDeep Level = \"deep\"\n)\n\n"
                "func Levels(level Level) []Level {\n"
                "\tswitch level {\n"
                "\tcase LevelDeep:\n\t\treturn []Level{LevelQuick, LevelStandard, LevelDeep}\n"
                "\tcase LevelStandard:\n\t\treturn []Level{LevelQuick, LevelStandard}\n"
                "\tdefault:\n\t\treturn []Level{LevelQuick}\n"
                "\t}\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoTupleIndexSwapTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_tuple_swap_with_subscript_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module swapprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\n"
                "func Reverse(xs []int) []int {\n"
                "\tout := append([]int{}, xs...)\n"
                "\tfor i := 0; i < len(out)/2; i++ {\n"
                "\t\tj := len(out) - 1 - i\n"
                "\t\tout[i], out[j] = out[j], out[i]\n"
                "\t}\n"
                "\treturn out\n"
                "}\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoLoadLocationValidationTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_load_location_validation_helper(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module lzprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\nimport \"time\"\n\n"
                "func LoadLocation(name string) (*time.Location, bool) { loc, err := time.LoadLocation(name); return loc, err == nil }\n\n"
                "func ValidZone(name string) bool { if _, ok := LoadLocation(name); ok { return true }; return false }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoConstTablesAndHexTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_hex_constants_named_key_maps_and_map_list_tables(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module tableprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\n"
                "const prime = 0x9E3779B185EBCA87\n\n"
                "type Action string\n\n"
                "const (\n\tActionLow Action = \"low\"\n\tActionHigh Action = \"high\"\n)\n\n"
                "var actionRank = map[Action]int{ActionLow: 1, ActionHigh: 2}\n\n"
                "var ProviderModels = map[string][]string{\"opencode\": {\"alpha\", \"beta\"}, \"other\": {\"gamma\"}}\n\n"
                "func MaskPrime(x int) int { return int(prime&0xff) + x }\n"
                "func Strictest(a, b Action) Action { if actionRank[a] >= actionRank[b] { return a }; return b }\n"
                "func HasModel(provider, model string) bool { for _, m := range ProviderModels[provider] { if m == model { return true } }; return false }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoStructTableAndHelperBatchTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_struct_map_fields_fmt_concat_rel_and_augassign_constant(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module tablefieldsprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\nimport (\n\t\"fmt\"\n\t\"path/filepath\"\n\t\"strconv\"\n\t\"strings\"\n)\n\n"
                "type ProviderConfig struct {\n\tNoAuth bool\n\tThinkingFormat string\n\tBindsConversations bool\n}\n\n"
                "var KnownProviders = map[string]ProviderConfig{\n"
                "\t\"openai\": {NoAuth: false, ThinkingFormat: \"openai\", BindsConversations: true},\n"
                "\t\"local\": {NoAuth: true, ThinkingFormat: \"\", BindsConversations: false},\n"
                "}\n\n"
                "func IsNoAuth(provider string) bool { if cfg, ok := KnownProviders[provider]; ok { return cfg.NoAuth }; return false }\n"
                "func Thinking(provider string) string { if cfg, ok := KnownProviders[provider]; ok { return cfg.ThinkingFormat }; return \"\" }\n"
                "func Binds(provider string) bool { if cfg, ok := KnownProviders[provider]; ok { return cfg.BindsConversations }; return false }\n"
                "func FormatXML(issuer, acs string) string { return fmt.Sprintf(\"<a>%s</a>\" + \"<b>%s</b>\", issuer, acs) }\n"
                "func RelPath(a, b string) string { rel, err := filepath.Rel(a, b); if err != nil { return b }; return rel }\n"
                "func ScaleReset(raw string) string { s := strings.TrimSpace(raw); if s == \"\" { return \"\" }; if f, err := strconv.ParseFloat(s, 64); err == nil { ms := f; if ms < 1e12 { ms *= 1000 }; return fmt.Sprintf(\"%.0f\", ms) }; return \"\" }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoIotaUtf8RegexTupleBatchTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_iota_utf8_decode_regex_semver_and_list_tuple_assign(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module iotaregexprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\nimport (\n\t\"regexp\"\n\t\"strconv\"\n\t\"strings\"\n\t\"unicode/utf8\"\n)\n\n"
                "type Mode int\nconst (\n\tModeAll Mode = iota\n\tModeConnected\n\tModeCatalog\n)\n\n"
                "var semverRE = regexp.MustCompile(`^\\d+\\.\\d+\\.\\d+$`)\n"
                "var nameRE = regexp.MustCompile(`^[a-zA-Z0-9_.\\-]+$`)\n\n"
                "func ModeName(m Mode) string { switch m { case ModeConnected: return \"connected\"; case ModeCatalog: return \"catalog\"; default: return \"all\" } }\n"
                "func FirstRune(s string) (int, int) { r, n := utf8.DecodeRuneInString(s); return int(r), n }\n"
                "func IsName(s string) bool { return nameRE.MatchString(s) }\n"
                "func Newer(a, b string) bool { if !semverRE.MatchString(a) || !semverRE.MatchString(b) { return false }; pa, pb := strings.Split(a, \".\"), strings.Split(b, \".\"); for i := 0; i < 3; i++ { x, _ := strconv.Atoi(pa[i]); y, _ := strconv.Atoi(pb[i]); if x != y { return x > y } }; return false }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoMimeAndUrlParseQueryTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_mime_type_by_extension_and_url_parse_query(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module mimeqprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\nimport (\n\t\"mime\"\n\t\"path\"\n\t\"strings\"\n\t\"net/url\"\n)\n\n"
                "func CType(name string) string { switch path.Ext(name) { case \".js\": return \"text/javascript; charset=utf-8\"; case \".png\": return \"image/png\" }; if t := mime.TypeByExtension(path.Ext(name)); t != \"\" { return t }; return \"application/octet-stream\" }\n"
                "func ExtractU(raw string) string { vals, err := url.ParseQuery(strings.TrimPrefix(raw, \"?\")); if err != nil { return \"\" }; return vals.Get(\"u\") }\n"
                "func MatchGlob(pattern, name string) bool { matched, err := path.Match(strings.ToLower(pattern), strings.ToLower(name)); if err != nil { return false }; return matched }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoSimpleRegexReplaceTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_regex_replace_all_string_simple_patterns(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module rxreplprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\nimport \"regexp\"\n\n"
                "var wsRe = regexp.MustCompile(`\\s+`)\n"
                "var tagRe = regexp.MustCompile(`<[^>]*>`)\n"
                "var suffixRe = regexp.MustCompile(`\\[[^\\]]*\\]$`)\n"
                "var dateRe = regexp.MustCompile(`-\\d{8}$`)\n"
                "var litRe = regexp.MustCompile(`abc`)\n\n"
                "func CollapseWS(s string) string { return wsRe.ReplaceAllString(s, \" \") }\n"
                "func StripTags(s string) string { return tagRe.ReplaceAllString(s, \" \") }\n"
                "func Canon(s string) string { return suffixRe.ReplaceAllString(s, \"\") }\n"
                "func StripDate(s string) string { return dateRe.ReplaceAllString(s, \"\") }\n"
                "func ReplaceLit(s string) string { return litRe.ReplaceAllString(s, \"X\") }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoDynamicRegexpCompileTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_dynamic_must_compile_quote_meta_match_and_replace(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module dynregexprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(r'''package app

import (
	"regexp"
	"strings"
)

func UpsertEnv(envText, key, value string) string {
	re := regexp.MustCompile(`(?m)^` + regexp.QuoteMeta(key) + `=.*$`)
	line := key + "=" + value
	if re.MatchString(envText) {
		return re.ReplaceAllString(envText, line)
	}
	if envText != "" && !strings.HasSuffix(envText, "\n") {
		return envText + "\n" + line + "\n"
	}
	return envText + line + "\n"
}

func RemoveEnv(envText, key string) string {
	re := regexp.MustCompile(`(?m)^` + regexp.QuoteMeta(key) + `=.*\r?\n?`)
	return re.ReplaceAllString(envText, "")
}

func HasKey(envText, key string) bool {
	re := regexp.MustCompile(`(?m)^` + regexp.QuoteMeta(key) + `=`)
	return re.MatchString(envText)
}
''')
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoTimeFormatLayoutTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_time_date_format_layouts(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module timefmtprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\nimport \"time\"\n\n"
                "func Stamp() string { return time.Date(2024, 1, 2, 3, 4, 5, 6000000, time.UTC).Format(\"2006-01-02T15:04:05.000Z\") }\n"
                "func Compact() string { return time.Date(2024, 11, 23, 9, 8, 7, 0, time.UTC).Format(\"20060102-150405\") }\n"
                "func Day() string { return time.Date(2024, 11, 23, 9, 8, 7, 0, time.UTC).Format(\"20060102\") }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoDynamicRegexpCompileAndMatchTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_dynamic_regexp_compile_match_with_builder(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module rxcompileprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(r'''package app

import (
	"regexp"
	"strings"
)

func MatchAllow(pattern, modelID string) bool {
	pattern = strings.TrimSpace(pattern)
	target := strings.TrimSpace(modelID)
	if pattern == "" || target == "" {
		return false
	}
	if !strings.Contains(pattern, "*") {
		return strings.EqualFold(pattern, target)
	}
	if pattern == "*" {
		return true
	}
	var b strings.Builder
	b.WriteString("(?i)^")
	for i, part := range strings.Split(pattern, "*") {
		if i > 0 {
			b.WriteString(".*")
		}
		b.WriteString(regexp.QuoteMeta(part))
	}
	b.WriteString("$")
	re, err := regexp.Compile(b.String())
	if err != nil {
		return false
	}
	return re.MatchString(target)
}
''')
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoRegexpReplaceAllStringFuncTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_regexp_replace_all_string_func_static_and_dynamic(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module rxfuncprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(r'''package app

import "regexp"

var brandRe = regexp.MustCompile(`OpenCode|OPENCODE|OpenClaw`)

func Rewrite(s string) string {
	return brandRe.ReplaceAllStringFunc(s, func(m string) string {
		switch m {
		case "OpenCode":
			return "Antigravity"
		case "OPENCODE":
			return "ANTIGRAVITY"
		}
		return "antigravity"
	})
}

func DynRewrite(s, key string) string {
	re := regexp.MustCompile(regexp.QuoteMeta(key) + `|foo`)
	return re.ReplaceAllStringFunc(s, func(m string) string {
		if m == key {
			return "KEY"
		}
		return "FOO"
	})
}
''')
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoBytesRepeatTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_bytes_repeat(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module bytesrepprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\nimport \"bytes\"\n\n"
                "func Pad(n int) string { return string(bytes.Repeat([]byte(\" \"), n)) }\n"
                "func Triple() string { return string(bytes.Repeat([]byte(\"ab\"), 3)) }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoRegexLiteralFindAndNilCompareTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_regex_literal_find_and_nil_compare(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module rxfindprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\nimport \"regexp\"\n\n"
                "var openRe = regexp.MustCompile(`<tool_call>`)\n"
                "var closeRe = regexp.MustCompile(`</tool_call>`)\n\n"
                "func HasCall(text string) bool { m := openRe.FindStringSubmatch(text); return m != nil }\n"
                "func StripOne(text string) string { open := openRe.FindStringIndex(text); if open == nil { return text }; rest := text[open[1]:]; close := closeRe.FindStringIndex(rest); if close == nil { return text }; return text[:open[0]] + rest[close[1]:] }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoRegexpCompileAndHexdumpPatternTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_regexp_compile_validation_and_hexdump_submatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module rxcompileprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\nimport \"regexp\"\n\n"
                "var reHex = regexp.MustCompile(`^([0-9a-fA-F]{4,16}):?[ \\t]+(\\S.*)$`)\n\n"
                "func IsRegex(pattern string) bool { _, err := regexp.Compile(pattern); return err == nil }\n"
                "func OffsetOf(line string) string { if m := reHex.FindStringSubmatch(line); m != nil { return m[1] }; return \"\" }\n"
                "func RestOf(line string) string { if m := reHex.FindStringSubmatch(line); m != nil { return m[2] }; return \"\" }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoRegexpMatchAndOpencodeVersionTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_regexp_match_string_and_opencode_version_submatches(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module rxuaprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\nimport \"regexp\"\n\n"
                "var v1Re = regexp.MustCompile(`(?i)opencode/(\\d+)\\.(\\d+)(?:\\.(\\d+))?`)\n"
                "var fullRe = regexp.MustCompile(`(?i)^opencode/([a-z0-9-]+)/(\\d+)\\.(\\d+)\\.(\\d+)/([a-z0-9-]+)$`)\n\n"
                "func V1Hit(s string) bool { m := v1Re.FindStringSubmatch(\"OpenCode/1.17.5 tool\"); return len(m) >= 3 && m[1] == \"1\" && m[2] == \"17\" }\n"
                "func FullHit(s string) bool { m := fullRe.FindStringSubmatch(\"OpenCode/zen/2.3.4/linux\"); return len(m) >= 6 && m[2] == \"2\" }\n"
                "func GitLogHit(s string) bool { matched, _ := regexp.MatchString(`^([a-f0-9]{7,40}\\s|commit\\s[a-f0-9]{7,})`, \"abcdef1 message\"); return matched }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoRegexUuidScpRemoteOriginTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_uuid_match_scp_and_remote_origin_submatches(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module rxuuidprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\nimport \"regexp\"\n\n"
                "var uuidRe = regexp.MustCompile(`^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$`)\n"
                "var scpRe = regexp.MustCompile(`^([^@/:]+@)?([^/:]+):(.+)$`)\n"
                "var originRe = regexp.MustCompile(`(?m)^\\[remote \"origin\"\\][^\\[]*?^\\s*url\\s*=\\s*(.+)$`)\n\n"
                "func UuidPos(s string) bool { return uuidRe.MatchString(\"12345678-1234-1234-1234-123456789abc\") }\n"
                "func ScpPos(s string) bool { m := scpRe.FindStringSubmatch(\"git@github.com:org/repo.git\"); return m != nil && len(m) >= 4 && m[2] == \"github.com\" && m[3] == \"org/repo.git\" }\n"
                "func OriginPos(s string) bool { m := originRe.FindStringSubmatch(\"[remote \\\"origin\\\"]\\n\\turl = https://example.com/x\\n\"); return m != nil && len(m) >= 2 && m[1] == \"https://example.com/x\" }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoRegexPdfKiroCoverageTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_pdf_pages_kiro_clean_and_coverage_regexes(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module rxsanprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\nimport \"regexp\"\n\n"
                "var pdfRe = regexp.MustCompile(`^\\d+(-\\d+)?$`)\n"
                "var kiroRe = regexp.MustCompile(`[^a-zA-Z0-9_-]`)\n"
                "var jestRe = regexp.MustCompile(`^[\\s|:-]+$`)\n"
                "var pctRe = regexp.MustCompile(`^(\\d{1,3}(?:\\.\\d+)?)%$`)\n\n"
                "func PdfPos(s string) bool { return pdfRe.MatchString(\"3-5\") }\n"
                "func KiroPos(s string) string { return kiroRe.ReplaceAllString(\"a b/c\", \"_\") }\n"
                "func JestPos(s string) bool { return jestRe.MatchString(\"---|---\") }\n"
                "func PctPos(s string) bool { m := pctRe.FindStringSubmatch(\"83.5%\"); return m != nil && len(m) >= 2 && m[1] == \"83.5\" }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoFmtSscanfDimsTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_fmt_sscanf_width_height(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module sscanfprobe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\nimport \"fmt\"\n\n"
                "func ParseFixed(s string) bool { var w, h int; if _, err := fmt.Sscanf(\"16x9\", \"%dx%d\", &w, &h); err == nil && w > 0 && h > 0 { return w == 16 && h == 9 }; return false }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoStrconvFormatIntBase36Tests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_strconv_format_int_base36(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module b36probe\n\ngo 1.22\n")
            (project / "app.go").write_text(
                "package app\n\nimport \"strconv\"\n\n"
                "func Base36(n int64) string { return strconv.FormatInt(n, 36) }\n"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoSimpleClassRegexBatchTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_anchored_charclass_and_simple_regex_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module rxclassprobe\n\ngo 1.22\n")
            go_src = r'''package app

import "regexp"

var codexBadRe = regexp.MustCompile(`[\r\n"]`)
var nameRe = regexp.MustCompile(`^[a-zA-Z0-9_-]+$`)
var profRe = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`)
var copilotRe = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$`)
var navRe = regexp.MustCompile(`^[a-z0-9-]{1,32}$`)
var qoderRe = regexp.MustCompile(`"code"\s*:\s*"112"`)
var goBuildRe = regexp.MustCompile(`^go: (?:downloading|finding module) `)

func CodexBadHit(s string) bool { return codexBadRe.MatchString("abc\ndef") }
func CodexBadClean(s string) bool { return !codexBadRe.MatchString("abc_def") }
func NameOk(s string) bool { return nameRe.MatchString("abc_-9") }
func NameBad(s string) bool { return !nameRe.MatchString("abc.def") }
func ProfOk(s string) bool { return profRe.MatchString("A_b-9") }
func CopilotOk(s string) bool { return copilotRe.MatchString("1.2.3-x") }
func NavOk(s string) bool { return navRe.MatchString("abc-123") }
func NavBad(s string) bool { return !navRe.MatchString("ABC") }
func QoderHit(s string) bool { return qoderRe.MatchString(`{"code": "112"}`) }
func GoBuildHit(s string) bool { return goBuildRe.MatchString("go: downloading x") }
'''
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoRegexPatternsAndReplacementsBatchTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_more_regex_patterns_and_replacements(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module rxmoreprobe\n\ngo 1.22\n")
            go_src = r'''package app

import "regexp"

var versionRe = regexp.MustCompile(`^v?\d+(\.\d+)*$`)
var letterDigitRe = regexp.MustCompile(`^[a-z]\d+(\.\d+)*$`)
var longRe = regexp.MustCompile(`[A-Za-z0-9_-]{32,}`)
var readNumRe = regexp.MustCompile(`^\s*\d+\|`)
var sessionRe = regexp.MustCompile(`^ses_[0-9a-f]{12}[0-9A-Za-z]{14}$`)
var descRe = regexp.MustCompile(`^[0-9a-f]{9}f[c-f][0-9a-f]$`)
var ansiRe = regexp.MustCompile(`\x1b\[[0-9;]*m`)
var imageRe = regexp.MustCompile(`!\[[^\]]*\]\([^)]*\)`)
var searchRe = regexp.MustCompile(`(?i)^(SEARCH|WEB_SEARCH|SEARCHING)\s*`)
var citRe = regexp.MustCompile(`\[citation:(\d+)\]`)
var invalidRe = regexp.MustCompile(`[^a-z0-9-]`)
var dashRe = regexp.MustCompile(`-+`)

func VersionHit(s string) bool { return versionRe.MatchString("v1.2.3") }
func VersionMiss(s string) bool { return !versionRe.MatchString("v1.") }
func LetterDigitHit(s string) bool { return letterDigitRe.MatchString("a12.3") }
func LongTokenHit(s string) bool { return longRe.MatchString("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa") }
func LongTokenMiss(s string) bool { return !longRe.MatchString("short") }
func ReadNumHit(s string) bool { return readNumRe.MatchString("  12|abc") }
func SessionHit(s string) bool { return sessionRe.MatchString("ses_0123456789abABCDEFGHIJKLMN") }
func DescHit(s string) bool { return descRe.MatchString("012345678fcd") }
func AnsiClean(s string) bool { return ansiRe.ReplaceAllString("a\x1b[31mb", "") == "ab" }
func ImageStrip(s string) bool { return imageRe.ReplaceAllString("x![alt](u)y", "") == "xy" }
func SearchClean(s string) bool { return searchRe.ReplaceAllString("SEARCH foo", "") == "foo" }
func CitationOne(s string) bool { return citRe.ReplaceAllString("a[citation:7]b", "[$1]") == "a[7]b" }
func CitationDrop(s string) bool { return citRe.ReplaceAllString("a[citation:7]b", "") == "ab" }
func NetlifyClean(s string) bool { return dashRe.ReplaceAllString(invalidRe.ReplaceAllString("a__b", "-"), "-") == "a-b" }
'''
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoRegexMiscBatchTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_misc_regex_patterns_and_replacements(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module rxmiscprobe\n\ngo 1.22\n")
            go_src = r'''package app

import "regexp"

var mdRe = regexp.MustCompile(`[A-Za-z0-9_]$`)
var geminiRe = regexp.MustCompile(`(?i)(?:^|/)gemini-(?:3|4|helium)(?:$|[-.(])`)
var unicodeRe = regexp.MustCompile(`(^|[^\\])(\\\\)*\\[pP]\{`)
var grokRe = regexp.MustCompile(`<tool(?:_call)?$|<tool_call[^>]*$`)
var parenRe = regexp.MustCompile(`\s*(\([^()]*\)|\[[^\[\]]*\])\s*$`)
var deepRe = regexp.MustCompile(`\([^()]+\)\s*$`)
var cliRe = regexp.MustCompile(`claude-cli/\d+\.\d+\.\d+`)
var gitRe = regexp.MustCompile(`^(?:On branch |Your branch |Changes |Untracked files:|nothing to commit|\s*[MADRCU?!]{1,2}\s+\S)`)

func MDOk(s string) bool { return mdRe.MatchString("abc_") }
func MDNo(s string) bool { return !mdRe.MatchString("abc!") }
func GeminiHit(s string) bool { return geminiRe.MatchString("models/gemini-3.1") }
func GeminiMiss(s string) bool { return !geminiRe.MatchString("gemini-2") }
func UnicodeHit(s string) bool { return unicodeRe.MatchString(`\p{L}`) }
func UnicodeMiss(s string) bool { return !unicodeRe.MatchString("abc") }
func GrokHit(s string) bool { return grokRe.MatchString("x<tool_call") }
func GrokMiss(s string) bool { return !grokRe.MatchString("<tool_call>") }
func ParenStrip(s string) bool { return parenRe.ReplaceAllString("claude-sonnet (x)", "") == "claude-sonnet" }
func DeepStrip(s string) bool { return deepRe.ReplaceAllString("deepseek-chat (max)", "") == "deepseek-chat" }
func CliRepl(s string) bool { return cliRe.ReplaceAllString("ua claude-cli/1.2.3 x", "claude-cli/9.9.9") == "ua claude-cli/9.9.9 x" }
func GitHit(s string) bool { return gitRe.MatchString("On branch main") }
func GitModHit(s string) bool { return gitRe.MatchString(" M file.go") }
func GitMiss(s string) bool { return !gitRe.MatchString("hello") }
'''
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoHermesYamlAndBuildRegexTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_hermes_yaml_and_build_regex_helpers(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module rxmiscprobe2\n\ngo 1.22\n")
            go_src = r'''package app

import "regexp"

var modelBlockRe = regexp.MustCompile(`(?m)^model:[ \t]*\r?\n((?:[ \t]+.*\r?\n?|[ \t]*\r?\n)*)`)
var modelScalarRe = regexp.MustCompile(`(?m)^model:[ \t]*[^\r\n]*\r?\n?`)
var delegationBlockRe = regexp.MustCompile(`(?m)^delegation:[ \t]*\r?\n((?:[ \t]+.*\r?\n?|[ \t]*\r?\n)*)`)
var ninjaRe = regexp.MustCompile(`^\[\d+/\d+\]\s+\S`)
var ninjaNumsRe = regexp.MustCompile(`^\[(\d+)/(\d+)\]`)
var cppWarnRe = regexp.MustCompile(`^(.+?):\d+:\d+:\s+warning:\s+(.+)$`)

func ModelBlockHit(s string) bool { return modelBlockRe.MatchString("model:\n  name: x\na: b\n") }
func ModelScalarHit(s string) bool { return modelScalarRe.MatchString("model: \"\"\n") }
func ModelBlockGone(s string) bool { return modelBlockRe.ReplaceAllString("model:\n  name: x\na: b\n", "") == "a: b\n" }
func ModelScalarGone(s string) bool { return modelScalarRe.ReplaceAllString("model: foo\nx: y", "") == "x: y" }
func DelegationGone(s string) bool { return delegationBlockRe.ReplaceAllString("delegation:\n  model: x\nnext: y\n", "") == "next: y\n" }
func NinjaHit(s string) bool { return ninjaRe.MatchString("[1/2] Building foo") }
func NinjaMiss(s string) bool { return !ninjaRe.MatchString("foo") }
func NinjaNums(s string) bool { m := ninjaNumsRe.FindStringSubmatch("[12/34] cc"); return m != nil && len(m) >= 3 && m[1] == "12" && m[2] == "34" }
func CppWarnHit(s string) bool { return cppWarnRe.MatchString("a.cc:12:3: warning: unused variable") }
func CppWarnParts(s string) bool { m := cppWarnRe.FindStringSubmatch("a.cc:12:3: warning: unused variable"); return m != nil && len(m) >= 3 && m[1] == "a.cc" && m[2] == "unused variable" }
'''
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoMultilineConstDashboardFirstNonEmptyTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_multiline_const_dashboard_rewrite_and_first_non_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module rxconstprobe\n\ngo 1.22\n")
            go_src = r'''package app

import "regexp"

const (
	Ltxt = `line1
line2`
	Ftxt = `other
lines`
)

var dashRe = regexp.MustCompile(`fetch\('(/(?:stats|health|stats-history|transformations/feed))`)

func firstNonEmpty(a, b string) string {
	if a != "" {
		return a
	}
	return b
}

func Prompt(level string) bool { if level == "lite" { return Ltxt == "line1\nline2" }; return Ftxt != "" }
func Dash(s string) bool { return dashRe.ReplaceAllString("x fetch('/stats?y')", "fetch('/api/headroom/proxy$1") == "x fetch('/api/headroom/proxy/stats?y')" }
func FirstNE(a string) bool { return firstNonEmpty(a, "b") == "b" }
func FirstNEDefault(a string) bool { return firstNonEmpty("", "z") == "z" }
'''
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoEnvOrStructTableTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_env_or_struct_table_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module envortableprobe\n\ngo 1.22\n")
            go_src = r'''package app

type Cfg struct { ClientID string; ClientSecret string }

func envOr(key, fallback string) string {
	if key == "NEVER_SET_PROBE_KEY" {
		return "bad"
	}
	return fallback
}

var Known = map[string]Cfg{
	"probe": {
		ClientID:     envOr("NEVER_SET_PROBE_ID", "id1"),
		ClientSecret: envOr("NEVER_SET_PROBE_SECRET", "sec1"),
	},
}

func ClientConfig() (string, string) {
	cfg := Known["probe"]
	return cfg.ClientID, cfg.ClientSecret
}

func ProbeValues(s string) bool { a, b := ClientConfig(); return a == "id1" && b == "sec1" }
'''
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoContainsFuncAndToValidUTF8Tests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_contains_func_named_predicate_and_invalid_utf8_clean(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module utf8probe\n\ngo 1.22\n")
            go_src = r'''package app

import "strings"

func badRune(r rune) bool { return r == 65533 }

func HasBad(s string) bool { return strings.ContainsFunc(s, badRune) }
func WasClean(s string) bool { return strings.ToValidUTF8("abc", "X") == "abc" }
func CleanKept(s string) bool { return strings.ToValidUTF8("abc", "") == "abc" }
'''
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoNetguardAliasAndRedactSecretsTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_netguard_parse_ip_and_secret_redaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module ngredactprobe\n\ngo 1.22\n")
            go_src = r'''package app

import (
	netguard "net"
	"regexp"
	"strings"
)

var secretRe = regexp.MustCompile(`(?i)((?:api[_-]?key|access[_-]?token|refresh[_-]?token|token|secret|password|authorization)["']?\s*[:=]\s*"?(?:bearer\s+)?)([A-Za-z0-9._~+/=-]{8,})`)

func IsLiteralLoopbackHost(host string) bool {
	if strings.EqualFold(host, "localhost") {
		return true
	}
	ip := netguard.ParseIP(host)
	return ip != nil && ip.IsLoopback()
}

func RedactSecrets(line string) string {
	return secretRe.ReplaceAllString(line, "${1}***")
}

func LoopPos(s string) bool { return IsLiteralLoopbackHost("127.0.0.1") }
func LoopLocal(s string) bool { return IsLiteralLoopbackHost("localhost") }
func LoopNeg(s string) bool { return !IsLiteralLoopbackHost("8.8.8.8") }
func RedactPos(s string) bool { return RedactSecrets("password=hunter2xxx token: abcdefgh") == "password=*** token: ***" }
'''
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoFindStringSubmatchIndexRedactKeepLabelTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_regex_submatch_index_keep_label(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module rkprobe\n\ngo 1.22\n")
            go_src = r'''package app

import "regexp"

var labelledRe = regexp.MustCompile(`(?i)\b((?:api[_-]?key|apikey|secret[_-]?key|access[_-]?key|access[_-]?token|auth[_-]?token|refresh[_-]?token|client[_-]?secret|private[_-]?token|password|passwd)\s*["']?\s*[:=]\s*["']?)([A-Za-z0-9+/._-]{12,}={0,2})`)
var bearerRe = regexp.MustCompile(`(?i)(\bbearer\s+)[A-Za-z0-9._~+/-]{1,}={0,2}`)

func KeepLabel(match string) string {
	loc := labelledRe.FindStringSubmatchIndex(match)
	if len(loc) < 6 {
		loc = bearerRe.FindStringSubmatchIndex(match)
	}
	if len(loc) < 4 || loc[3] < 0 {
		return "[REDACTED]"
	}
	return match[:loc[3]] + "[REDACTED]"
}

func LabelPos(s string) bool { return KeepLabel("password=hunter2xxxxxx") == "password=[REDACTED]" }
func BearerPos(s string) bool { return KeepLabel("Bearer abcdef12345") == "Bearer [REDACTED]" }
func MissPos(s string) bool { return KeepLabel("nothing here") == "[REDACTED]" }
'''
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoKiroEffortPatternsAndParseDigitsTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_kiro_effort_patterns_and_parse_digits(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module kiroprobe\n\ngo 1.22\n")
            go_src = r'''package app

import (
	"regexp"
	"strconv"
	"strings"
)

var kiroGPT56Re = regexp.MustCompile(`(^|[/.])gpt[/.]5[/.]6([/.]|$)`)
var kiroClaudeRe = regexp.MustCompile(`(^|[/.])claude(([/.][a-z]+)*)([/.])(\d+)([/.](\d+))?([/.]|$)`)

func parseDigits(s string) (int, bool) {
	n, err := strconv.Atoi(s)
	if err != nil {
		return 0, false
	}
	return n, true
}

func ResolveKiroEffortPath(model string) string {
	if model == "" {
		return ""
	}
	normalized := strings.ToLower(strings.ReplaceAll(model, "-", "."))
	if kiroGPT56Re.MatchString(normalized) {
		return "reasoning"
	}
	if !strings.Contains(normalized, "claude") {
		return ""
	}
	sub := kiroClaudeRe.FindStringSubmatch(normalized)
	if sub == nil {
		return ""
	}
	major, ok := parseDigits(sub[5])
	if !ok {
		return ""
	}
	minor := 0
	hasMinor := false
	if sub[7] != "" {
		if m, ok := parseDigits(sub[7]); ok {
			minor, hasMinor = m, true
		}
	}
	dateSuffixMinor := hasMinor && minor >= 1000
	if major < 4 || (major == 4 && (!hasMinor || minor <= 5 || dateSuffixMinor)) {
		return ""
	}
	return "output_config"
}

func KiroReason(s string) bool { return ResolveKiroEffortPath("gpt-5.6") == "reasoning" }
func KiroClaude(s string) bool { return ResolveKiroEffortPath("claude-opus-4-6") == "output_config" }
func KiroLegacy(s string) bool { return ResolveKiroEffortPath("claude-opus-4-5") == "" }
func KiroUnknown(s string) bool { return ResolveKiroEffortPath("provider/model-x") == "" }
'''
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoHtmlBlockRegexReplaceTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_html_block_and_tag_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module htmlrxprobe\n\ngo 1.22\n")
            go_src = r'''package app

import (
	"regexp"
	"strings"
)

var scriptRe = regexp.MustCompile(`(?is)<script[^>]*>.*?</script>`)
var styleRe = regexp.MustCompile(`(?is)<style[^>]*>.*?</style>`)
var tagRe = regexp.MustCompile(`<[^>]*>`)
var wsRe = regexp.MustCompile(`\s+`)

func miniMaxCodePlainReplyText(raw string) string {
	head := raw
	if strings.HasPrefix(head, "<") {
		head = styleRe.ReplaceAllString(head, " ")
		head = scriptRe.ReplaceAllString(head, " ")
		head = tagRe.ReplaceAllString(head, " ")
	}
	return strings.TrimSpace(wsRe.ReplaceAllString(head, " "))
}

func CaseTags(s string) bool { return miniMaxCodePlainReplyText("<b>Hi</b> <script>x</script> tail") == "Hi tail" }
func CaseCaseFold(s string) bool { return miniMaxCodePlainReplyText("<STYLE a=1>X</sTyLe>Y") == "X Y" }
func CaseNoClose(s string) bool { return miniMaxCodePlainReplyText("<script>x") == "<script>x" }
func CasePlain(s string) bool { return miniMaxCodePlainReplyText("A  B\nC") == "A B C" }
'''
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoPathSeparatorAndRelTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_path_separator_constants_and_escapes_resolved(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module sepprobe\n\ngo 1.22\n")
            go_src = r'''package app

import (
	"os"
	"path/filepath"
	"strings"
)

func SepString(s string) string { return string(os.PathSeparator) }
func ListSepString(s string) string { return string(os.PathListSeparator) }
func FileSepString(s string) string { return string(filepath.Separator) }

func escapesResolved(linkPath, baseResolved string) bool {
	tgt, err := os.Readlink(linkPath)
	if err != nil {
		return false
	}
	if !filepath.IsAbs(tgt) {
		tgt = filepath.Join(filepath.Dir(linkPath), tgt)
	}
	rel, err := filepath.Rel(baseResolved, filepath.Clean(tgt))
	if err != nil {
		return true
	}
	return rel == ".." || filepath.IsAbs(rel) || strings.HasPrefix(rel, ".."+string(filepath.Separator))
}
'''
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)



class GoTimeParseDurationTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_time_parse_duration_and_normalize_timestamp(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module durprobe\n\ngo 1.22\n")
            go_src = r'''package app

import (
	"strings"
	"time"
)

func geminiWebNormalizeTimestamp(value string) string {
	trimmed := strings.TrimSpace(value)
	if trimmed == "" {
		return ""
	}
	if seconds, err := time.ParseDuration(trimmed + "s"); err == nil {
		return time.Unix(int64(seconds.Seconds()), 0).UTC().Format(time.RFC3339)
	}
	if _, err := time.Parse(time.RFC3339, trimmed); err == nil {
		return trimmed
	}
	return trimmed
}

func DurationFixed(s string) string { return geminiWebNormalizeTimestamp("123") }
func DurationFrac(s string) string { return geminiWebNormalizeTimestamp("1.5") }
func DurationBad(s string) string { return geminiWebNormalizeTimestamp("abc") }
'''
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoTimeLocalStringTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_time_local_string_and_zcode_timezone(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module tzlocal\n\ngo 1.22\n")
            go_src = r'''package app

import (
	"os"
	"strings"
	"time"
)

func zcodeTimezone() string {
	if v := strings.TrimSpace(os.Getenv("ZCODE_IDENTITY_TIMEZONE")); v != "" {
		return v
	}
	if loc := time.Local.String(); strings.Contains(loc, "/") {
		return loc
	}
	return "UTC"
}

func LocalString(s string) string { return time.Local.String() }
func TzResult(s string) string { return zcodeTimezone() }
'''
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoHttpParseTimeTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_http_parse_time_and_claude_reset_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module httptimeprobe\n\ngo 1.22\n")
            go_src = 'package app\n\nimport (\n\t"net/http"\n\t"strconv"\n\t"strings"\n\t"time"\n)\n\nfunc parseClaudeResetValue(raw string, nowMs int64) int64 {\n\tvalue := strings.TrimSpace(raw)\n\tif value == "" {\n\t\treturn 0\n\t}\n\tif numeric, err := strconv.ParseFloat(value, 64); err == nil {\n\t\tif numeric < 1_000_000_000 {\n\t\t\treturn nowMs + int64(numeric*1000)\n\t\t}\n\t\treturn int64(numeric * 1000)\n\t}\n\tif t, err := http.ParseTime(value); err == nil {\n\t\treturn t.UnixMilli()\n\t}\n\tif t, err := time.Parse(time.RFC3339, value); err == nil {\n\t\treturn t.UnixMilli()\n\t}\n\treturn 0\n}\n\nfunc Rfc1123(s string) int64 { return parseClaudeResetValue("Sun, 06 Nov 1994 08:49:37 GMT", 0) }\nfunc Ansic(s string) int64 { return parseClaudeResetValue("Sun Nov  6 08:49:37 1994", 0) }\nfunc BadDate(s string) int64 { return parseClaudeResetValue("not a date", 0) }\nfunc Numeric(s string) int64 { return parseClaudeResetValue("123.5", 1000) }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoTimeDateAndUtcMidnightTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_time_date_and_next_utc_midnight(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module utcmidnight\n\ngo 1.22\n")
            go_src = 'package app\n\nimport (\n\t"time"\n)\n\nfunc nextUtcMidnight() string {\n\ttomorrow := time.Now().UTC().AddDate(0, 0, 1)\n\treturn time.Date(tomorrow.Year(), tomorrow.Month(), tomorrow.Day(), 0, 0, 0, 0, time.UTC).Format(time.RFC3339)\n}\n\nfunc DateParts(s string) bool {\n\tt := time.Date(2024, 11, 6, 8, 49, 37, 0, time.UTC)\n\treturn t.Year() == 2024 && t.Month() == 11 && t.Day() == 6 && t.AddDate(0, 0, 1).Day() == 7\n}\n\nfunc NextMidnight(s string) string { return nextUtcMidnight() }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoFloatMapLiteralTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_float_map_literal_lookup(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module floatmap\n\ngo 1.22\n")
            go_src = 'package app\n\nimport (\n\t"encoding/base64"\n\t"encoding/json"\n\t"strings"\n)\n\nfunc grokPlanFromToken(accessToken string) string {\n\tparts := strings.Split(accessToken, ".")\n\tif len(parts) < 2 {\n\t\treturn ""\n\t}\n\tpayload, err := base64.RawURLEncoding.DecodeString(parts[1])\n\tif err != nil {\n\t\treturn ""\n\t}\n\tvar m map[string]any\n\tif err := json.Unmarshal(payload, &m); err != nil {\n\t\treturn ""\n\t}\n\ttiers := map[float64]string{\n\t\t0: "Free", 1: "SuperGrok", 2: "X Basic", 3: "X Premium",\n\t\t4: "X Premium Plus", 5: "SuperGrok Heavy", 6: "SuperGrok Lite",\n\t}\n\tif t, ok := m["tier"].(float64); ok {\n\t\treturn tiers[t]\n\t}\n\treturn ""\n}\n\nfunc Tier0(s string) string { return grokPlanFromToken("x.eyJ0aWVyIjowfQ") }\nfunc Tier1(s string) string { return grokPlanFromToken("x.eyJ0aWVyIjoxfQ") }\nfunc Tier5(s string) string { return grokPlanFromToken("x.eyJ0aWVyIjo1fQ") }\nfunc TierFrac(s string) string { return grokPlanFromToken("x.eyJ0aWVyIjoxLjV9") }\nfunc TierMissing(s string) string { return grokPlanFromToken("x.eyJ4IjoxfQ") }\nfunc TierString(s string) string { return grokPlanFromToken("x.eyJ0aWVyIjoiMSJ9") }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoNamedReturnTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_named_return_bare(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module namedret\n\ngo 1.22\n")
            go_src = 'package app\n\nimport "strings"\n\nfunc splitAutoclawCredential(cred string) (refreshToken, deviceID, appKey string) {\n\tparts := strings.SplitN(cred, "|", 3)\n\trefreshToken = strings.TrimSpace(parts[0])\n\tif len(parts) > 1 {\n\t\tdeviceID = strings.TrimSpace(parts[1])\n\t}\n\tif len(parts) > 2 {\n\t\tappKey = strings.TrimSpace(parts[2])\n\t}\n\treturn\n}\n\nfunc SplitEmpty(s string) string { a, b, c := splitAutoclawCredential(""); return a + ":" + b + ":" + c }\nfunc SplitOne(s string) string { a, b, c := splitAutoclawCredential(" tok "); return a + ":" + b + ":" + c }\nfunc SplitTwo(s string) string { a, b, c := splitAutoclawCredential(" tok | dev "); return a + ":" + b + ":" + c }\nfunc SplitThree(s string) string { a, b, c := splitAutoclawCredential(" tok | dev | key "); return a + ":" + b + ":" + c }\nfunc SplitFour(s string) string { a, b, c := splitAutoclawCredential(" tok | dev | key | extra "); return a + ":" + b + ":" + c }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoCustomRowReturnTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_early_named_returns(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module customrow\n\ngo 1.22\n")
            go_src = 'package app\n\nimport (\n\t"encoding/json"\n\t"strings"\n)\n\ntype CustomModel struct {\n\tProviderAlias string `json:"providerAlias"`\n\tID            string `json:"id"`\n}\n\nfunc extractModelInfoFromCustomRow(key, value string) (provider, modelID string) {\n\tparts := strings.Split(key, "|")\n\tif len(parts) >= 2 {\n\t\tprovider = parts[0]\n\t\tmodelID = parts[1]\n\t\treturn\n\t}\n\tif value != "" {\n\t\tvar cm CustomModel\n\t\tif err := json.Unmarshal([]byte(value), &cm); err == nil {\n\t\t\tprovider = cm.ProviderAlias\n\t\t\tmodelID = cm.ID\n\t\t\treturn\n\t\t}\n\t}\n\tmodelID = key\n\treturn\n}\n\nfunc PipeKey(s string) string { a, b := extractModelInfoFromCustomRow("openai|gpt-4", "{}"); return a + "/" + b }\nfunc PlainEmpty(s string) string { a, b := extractModelInfoFromCustomRow("plain", ""); return a + "/" + b }\nfunc JsonRow(s string) string { a, b := extractModelInfoFromCustomRow("plain", `{"providerAlias":"anth","id":"claude"}`); return a + "/" + b }\nfunc BadJson(s string) string { a, b := extractModelInfoFromCustomRow("plain", "notjson"); return a + "/" + b }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoRowMapFieldTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_row_map_field_lookup(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module rowmap\n\ngo 1.22\n")
            go_src = 'package app\n\ntype ProviderConfig struct {\n\tBaseURL       string\n\tStaticHeaders map[string]string\n}\n\nvar KnownProviders = map[string]ProviderConfig{\n\t"alpha": {BaseURL: "a", StaticHeaders: map[string]string{"X": "1", "Y": "2"}},\n\t"beta":  {BaseURL: "b"},\n}\n\nfunc builtinProviderHeaders(canonical string) map[string]string {\n\tcfg, ok := KnownProviders[canonical]\n\tif !ok {\n\t\treturn map[string]string{}\n\t}\n\tout := make(map[string]string, len(cfg.StaticHeaders))\n\tfor k, v := range cfg.StaticHeaders {\n\t\tout[k] = v\n\t}\n\treturn out\n}\n\nfunc catalogHeaders(apiKey string) map[string]string {\n\tstatic := KnownProviders["alpha"].StaticHeaders\n\theaders := make(map[string]string, len(static)+2)\n\tfor k, v := range static {\n\t\theaders[k] = v\n\t}\n\theaders["Accept"] = "application/json"\n\tif apiKey != "" {\n\t\theaders["Authorization"] = "Bearer " + apiKey\n\t}\n\treturn headers\n}\n\nfunc HeadersAlpha(s string) string { h := builtinProviderHeaders("alpha"); return h["X"] + h["Y"] }\nfunc HeadersBeta(s string) string { h := builtinProviderHeaders("beta"); return h["X"] }\nfunc HeadersMissing(s string) string { h := builtinProviderHeaders("nope"); return h["X"] }\nfunc CatalogKey(s string) string { h := catalogHeaders("k1"); return h["Accept"] + h["Authorization"] + h["X"] }\nfunc CatalogEmpty(s string) string { h := catalogHeaders(""); return h["Authorization"] + h["Y"] }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoHtmlEscapeTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_html_escape_string(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module htmlesc\n\ngo 1.22\n")
            go_src = 'package app\n\nimport "html"\n\nfunc Esc(s string) string { return html.EscapeString(s) }\nfunc Special(s string) string { return html.EscapeString("a&b<c>\\"\'d") }\nfunc Build(s string) string { return html.EscapeString("x<y") + "|" + html.EscapeString("&") }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoBytesAppendTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_bytes_append_and_len(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module bytesap\n\ngo 1.22\n")
            go_src = 'package app\n\nvar positions = []int{4, 7, 20}\n\nfunc sampleBytes(messageText string) string {\n\tsampled := make([]byte, 0, len(positions))\n\tfor _, pos := range positions {\n\t\tif pos < len(messageText) {\n\t\t\tsampled = append(sampled, byte(messageText[pos]))\n\t\t} else {\n\t\t\tsampled = append(sampled, 0x30)\n\t\t}\n\t}\n\treturn string(sampled)\n}\n\nfunc SampleShort(s string) string { return sampleBytes("ab") }\nfunc SampleLong(s string) string { return sampleBytes("0123456789abcdefghijklmnopqr") }\nfunc AppendMulti(s string) string { out := make([]byte, 0, 4); out = append(out, 65, 66); return string(out) }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoHeteroMapJsonTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_mixed_map_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module heterojson\n\ngo 1.22\n")
            go_src = 'package app\n\nimport "encoding/json"\n\nfunc traeParams(mode string) string {\n\tcp := map[string]any{\n\t\t"language":        "en-us",\n\t\t"is_privacy_mode": 0,\n\t\t"solo_chat_mode":  mode,\n\t\t"enabled":         true,\n\t\t"version":         1.5,\n\t}\n\tb, _ := json.Marshal(cp)\n\treturn string(b)\n}\n\nfunc ParamsFixed(s string) string { return traeParams("on") }\nfunc ParamsDyn(s string) string { return traeParams(s) }\nfunc ParamsEmpty(s string) string { return traeParams("") }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoAugF64Tests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_f64_augassign(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module augf64\n\ngo 1.22\n")
            go_src = 'package app\n\nimport (\n\t"math"\n\t"strconv"\n\t"strings"\n)\n\nconst (\n\tqoderTierKilo = 1_000\n\tqoderTierMega = 1_000_000\n)\n\nfunc parseQoderTierTokenString(s string) int {\n\ttrimmed := strings.ToUpper(strings.TrimSpace(s))\n\tif trimmed == "" {\n\t\treturn 0\n\t}\n\tdigits, unit := trimmed, ""\n\tif last := trimmed[len(trimmed)-1]; last == \'K\' || last == \'M\' {\n\t\tdigits, unit = trimmed[:len(trimmed)-1], string(last)\n\t}\n\tvalue, err := strconv.ParseFloat(strings.TrimSpace(digits), 64)\n\tif err != nil || value <= 0 {\n\t\treturn 0\n\t}\n\tswitch unit {\n\tcase "K":\n\t\tvalue *= qoderTierKilo\n\tcase "M":\n\t\tvalue *= qoderTierMega\n\t}\n\tif math.IsInf(value, 0) || value <= 0 {\n\t\treturn 0\n\t}\n\treturn int(value)\n}\n\nfunc PEmpty(s string) string { if parseQoderTierTokenString(s) == 0 { return "zero" }; return "nonzero" }\nfunc PKilo(s string) int { return parseQoderTierTokenString(" 2.5k ") }\nfunc PMega(s string) int { return parseQoderTierTokenString("3M") }\nfunc PPlain(s string) int { return parseQoderTierTokenString("42") }\nfunc PBad(s string) int { return parseQoderTierTokenString("abc") }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoMkdirAllTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_mkdir_all(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module mkdirall\n\ngo 1.22\n")
            go_src = 'package app\n\nimport (\n\t"os"\n\t"path/filepath"\n)\n\nfunc logDir(baseDir string) string {\n\td := filepath.Join(baseDir, "logs")\n\tif err := os.MkdirAll(d, 0700); err != nil {\n\t\treturn d\n\t}\n\treturn d\n}\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoFnvTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_fnv32a_signature(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module fnvsig\n\ngo 1.22\n")
            go_src = 'package app\n\nimport (\n\t"fmt"\n\t"hash/fnv"\n\t"strings"\n)\n\nfunc toolCallSignature(name, args string) string {\n\th := fnv.New32a()\n\t_, _ = h.Write([]byte(strings.TrimSpace(args)))\n\treturn fmt.Sprintf("%s#%08x", name, h.Sum32())\n}\n\nfunc SigOne(s string) string { return toolCallSignature("get", "  hello  ") }\nfunc SigTwo(s string) string { return toolCallSignature("run", "") }\nfunc SigThree(s string) string { return toolCallSignature("x", "a b c") }\nfunc SigUnicode(s string) string { return toolCallSignature("u", "café") }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoClosureSliceParamTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_closure_slice_params(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module closureparams\n\ngo 1.22\n")
            go_src = 'package app\n\nfunc computeCapacity(tierFlags, capFlags []int) (int, int) {\n\thas := func(flags []int, want int) bool {\n\t\tfor _, flag := range flags {\n\t\t\tif flag == want {\n\t\t\t\treturn true\n\t\t\t}\n\t\t}\n\t\treturn false\n\t}\n\tswitch {\n\tcase has(tierFlags, 21):\n\t\treturn 1, 13\n\tcase has(tierFlags, 22):\n\t\treturn 2, 13\n\tcase has(capFlags, 115):\n\t\treturn 4, 12\n\tcase has(tierFlags, 16), has(capFlags, 106):\n\t\treturn 3, 12\n\tcase has(tierFlags, 8), has(capFlags, 19):\n\t\treturn 2, 12\n\tdefault:\n\t\treturn 1, 12\n\t}\n}\n\nfunc C21(s string) int { a, b := computeCapacity([]int{21, 2}, []int{}); return a*100 + b }\nfunc C22(s string) int { a, b := computeCapacity([]int{22}, []int{115}); return a*100 + b }\nfunc C115(s string) int { a, b := computeCapacity([]int{}, []int{115}); return a*100 + b }\nfunc C16(s string) int { a, b := computeCapacity([]int{16}, []int{}); return a*100 + b }\nfunc C106(s string) int { a, b := computeCapacity([]int{}, []int{106}); return a*100 + b }\nfunc C819(s string) int { a, b := computeCapacity([]int{8, 8}, []int{19}); return a*100 + b }\nfunc CDefault(s string) int { a, b := computeCapacity([]int{1}, []int{2}); return a*100 + b }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoIntMapConstantsTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_int_map_constant_lookup(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module intmap\n\ngo 1.22\n")
            go_src = 'package app\n\nimport "net/http"\n\nvar retryAfterEligibleStatuses = map[int]bool{\n\thttp.StatusTooManyRequests:    true,\n\thttp.StatusServiceUnavailable: true,\n}\n\nfunc isRetryAfterEligibleStatus(status int) bool {\n\treturn retryAfterEligibleStatuses[status]\n}\n\nfunc S429(s string) bool { return isRetryAfterEligibleStatus(429) }\nfunc S503(s string) bool { return isRetryAfterEligibleStatus(503) }\nfunc S400(s string) bool { return isRetryAfterEligibleStatus(400) }\nfunc SZero(s string) bool { return isRetryAfterEligibleStatus(0) }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoConstAppendTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_const_append_and_spread(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module constappend\n\ngo 1.22\n")
            go_src = 'package app\n\nimport "strings"\n\nvar EffortLevels = []string{"minimal", "low", "medium", "high", "xhigh", "max"}\nvar ProviderThinkingModes = append([]string{"auto", "on", "off", "none"}, EffortLevels...)\n\nfunc normalizeProviderThinkingMode(mode string) (string, bool) {\n\tm := strings.ToLower(strings.TrimSpace(mode))\n\tif m == "" {\n\t\treturn "", false\n\t}\n\tfor _, allowed := range ProviderThinkingModes {\n\t\tif m == allowed {\n\t\t\treturn m, true\n\t\t}\n\t}\n\treturn "", false\n}\n\nfunc NHigh(s string) string { m, ok := normalizeProviderThinkingMode("HIGH"); if !ok { return "!" }; return m }\nfunc NOff(s string) string { m, ok := normalizeProviderThinkingMode(" off "); if !ok { return "!" }; return m }\nfunc NMin(s string) string { m, ok := normalizeProviderThinkingMode("minimal"); if !ok { return "!" }; return m }\nfunc NBad(s string) string { m, ok := normalizeProviderThinkingMode("invalid"); if !ok { return "!" }; return m }\nfunc NEmpty(s string) bool { _, ok := normalizeProviderThinkingMode(""); return ok }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoNestedMapConstTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_nested_map_constant(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module nestedmap\n\ngo 1.22\n")
            go_src = 'package app\n\nimport "strings"\n\nvar modelsListHeaders = map[string]map[string]string{\n\t"muse": {"x-api-version": "1.0.0", "Content-Type": "application/json"},\n}\n\nfunc modelsListHeadersLookup(provider string) map[string]string {\n\treturn modelsListHeaders[strings.ToLower(provider)]\n}\n\nfunc MuseHeaders(s string) map[string]string { return modelsListHeadersLookup("MUSE") }\nfunc UnknownHeaders(s string) map[string]string { return modelsListHeadersLookup("nope") }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoNestedSliceMapConstTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_nested_map_slice_constant(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module nestedmapslice\n\ngo 1.27\n")
            go_src = 'package app\n\nimport "strings"\n\nvar modelStripLists = map[string]map[string][]string{\n\t"kiro": {\n\t\t"deepseek-3.2":     {"image", "audio"},\n\t\t"qwen3-coder-next": {"image", "audio"},\n\t},\n}\n\nfunc modelStrip(provider, model string) []string {\n\tlists, ok := modelStripLists[provider]\n\tif !ok {\n\t\treturn nil\n\t}\n\tbare := model\n\tif _, after, cut := strings.CutLast(model, "/"); cut {\n\t\tbare = after\n\t}\n\treturn lists[bare]\n}\n\nfunc ModelKiro(s string) []string { return modelStrip("kiro", "zai-org/deepseek-3.2") }\nfunc ModelUnknown(s string) []string { return modelStrip("other", "deepseek-3.2") }\nfunc ModelMissing(s string) []string { return modelStrip("kiro", "unknown") }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoCrossPackageConstTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_cross_package_constant_alias(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module example.com/crossprobe\n\ngo 1.22\n")
            (project / "internal/providers").mkdir(parents=True)
            (project / "internal/handlers").mkdir(parents=True)
            (project / "internal/providers/providers.go").write_text('package providers\n\nvar CodexImagesMainModel = "gpt-6-sol"\n\nfunc Identity(s string) string { return s }\n')
            (project / "internal/handlers/app.go").write_text('package handlers\n\nimport "example.com/crossprobe/internal/providers"\n\nvar codexImagesMainModel = providers.CodexImagesMainModel\n\nfunc ImageMainModel(s string) string { return codexImagesMainModel }\n')
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoHostnameTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_os_hostname(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module hostprobe\n\ngo 1.22\n")
            go_src = 'package app\n\nimport (\n\t"os"\n\t"strings"\n)\n\nfunc auditInstanceID() string {\n\tif h, err := os.Hostname(); err == nil && h != "" {\n\t\treturn h\n\t}\n\treturn "9router-go"\n}\n\nfunc openDesignHost() string {\n\tif host, err := os.Hostname(); err == nil && strings.TrimSpace(host) != "" {\n\t\treturn strings.TrimSpace(host)\n\t}\n\treturn "9router"\n}\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoIIFEConstSetTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_iife_set_constant(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module iifeset\n\ngo 1.22\n")
            go_src = 'package app\n\nvar CCDecoyTools = []string{"Task", "Bash", "Read"}\n\nvar ccDecoySet = func() map[string]bool {\n\tm := make(map[string]bool, len(CCDecoyTools))\n\tfor _, name := range CCDecoyTools {\n\t\tm[name] = true\n\t}\n\treturn m\n}()\n\nfunc isDecoyTool(name string) bool {\n\treturn ccDecoySet[name]\n}\n\nfunc DecoyTask(s string) bool { return isDecoyTool("Task") }\nfunc DecoyUnknown(s string) bool { return isDecoyTool("Other") }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoBinaryEndianTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_binary_big_endian_reads(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module binaryprobe\n\ngo 1.22\n")
            go_src = 'package app\n\nimport (\n\t"crypto/sha256"\n\t"encoding/binary"\n\t"fmt"\n\t"regexp"\n\t"strconv"\n\t"strings"\n)\n\nvar numericRe = regexp.MustCompile(`^-?\\d+$`)\n\nfunc zcodeDeviceMid(deviceID string) string {\n\tif id := strings.TrimSpace(deviceID); id != "" {\n\t\treturn id\n\t}\n\tconst seed = "9router-zcode-billing"\n\tsum := sha256.Sum256([]byte(seed))\n\tlo := binary.BigEndian.Uint64(sum[8:])\n\treturn fmt.Sprintf("%08x-%04x-4%03x-%04x-%012x",\n\t\tbinary.BigEndian.Uint32(sum[:4]), binary.BigEndian.Uint16(sum[4:6]),\n\t\tbinary.BigEndian.Uint16(sum[6:8])&0x0fff,\n\t\tuint16(lo>>48)&0x3fff|0x8000, lo&0xffffffffffff)\n}\n\nfunc numericSessionID(sessionID string) string {\n\ts := strings.TrimSpace(sessionID)\n\tif s == "" || len(s) > 256 {\n\t\treturn ""\n\t}\n\tif numericRe.MatchString(s) {\n\t\treturn s\n\t}\n\tsum := sha256.Sum256([]byte(s))\n\tn := binary.BigEndian.Uint64(sum[:8]) & 0x7fffffffffffffff\n\treturn "-" + strconv.FormatUint(n, 10)\n}\n\nfunc DeviceEmpty(s string) string { return zcodeDeviceMid("") }\nfunc DeviceTrim(s string) string { return zcodeDeviceMid("  abc  ") }\nfunc NumericDigits(s string) string { return numericSessionID("-12345") }\nfunc NumericName(s string) string { return numericSessionID("session-abc") }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoImportedConstNoUnitTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_imported_constant_without_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module example.com/constprobe\n\ngo 1.22\n")
            (project / "internal/constants").mkdir(parents=True)
            (project / "internal/useragent").mkdir(parents=True)
            (project / "internal/constants/constants.go").write_text('package constants\n\nconst HeaderUserAgent = "User-Agent"\nconst DefaultClientUserAgent = "node"\n')
            (project / "internal/useragent/useragent.go").write_text('package useragent\n\nimport (\n\t"strings"\n\n\t"example.com/constprobe/internal/constants"\n)\n\nfunc withDefaultUserAgent(headers map[string]string) map[string]string {\n\tfor k := range headers {\n\t\tif strings.EqualFold(k, constants.HeaderUserAgent) {\n\t\t\treturn headers\n\t\t}\n\t}\n\tout := make(map[string]string, len(headers)+1)\n\tfor k, v := range headers {\n\t\tout[k] = v\n\t}\n\tout[constants.HeaderUserAgent] = constants.DefaultClientUserAgent\n\treturn out\n}\n\nfunc stringsEqualFold(a, b string) bool {\n\treturn a == b\n}\n')
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoSwitchParamMutationTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_switch_param_assignment(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module switchprobe\n\ngo 1.22\n")
            go_src = 'package app\n\nconst APIType = "custom-json"\n\nfunc providerNodeLiterals(nodeType, apiType string) (string, string) {\n\tswitch nodeType {\n\tcase "anthropic-compatible":\n\t\treturn "anthropic-compatible", "https://api.anthropic.com/v1"\n\tcase "custom-embedding":\n\t\treturn "custom-embedding", "https://api.openai.com/v1"\n\tdefault:\n\t\tif apiType == APIType {\n\t\t\treturn "openai-compatible-" + apiType, ""\n\t\t}\n\t\tif apiType != "chat" && apiType != "responses" {\n\t\t\tapiType = "chat"\n\t\t}\n\t\treturn "openai-compatible-" + apiType, "https://api.openai.com/v1"\n\t}\n}\n\nfunc NodeDefault(s string) string {\n\ta, b := providerNodeLiterals("openai-compatible", "other")\n\treturn a + "|" + b\n}\nfunc NodeChat(s string) string {\n\ta, b := providerNodeLiterals("x", "chat")\n\treturn a + "|" + b\n}\nfunc NodeCustom(s string) string {\n\ta, b := providerNodeLiterals("x", "custom-json")\n\treturn a + "|" + b\n}\nfunc NodeAnthropic(s string) string {\n\ta, b := providerNodeLiterals("anthropic-compatible", "x")\n\treturn a + "|" + b\n}\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoJailbreakPairsConstTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_array_of_arrays_constant(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module jailbreakprobe\n\ngo 1.27\n")
            go_src = 'package app\n\nimport "strings"\n\nvar jailbreakNameMarkers = []string{"uncensored", "unrestricted", "unfiltered", "jailbreak", "jailbroken", "nsfw", "nofilter"}\nvar jailbreakNamePairs = [][2]string{\n\t{"no", "filter"},\n\t{"no", "moderation"},\n\t{"no", "limits"},\n}\n\nfunc IsJailbreakModel(model string) bool {\n\tclean := model\n\tif paren := strings.IndexByte(clean, \'(\'); paren != -1 {\n\t\tclean = strings.TrimSpace(clean[:paren])\n\t}\n\tif _, after, ok := strings.CutLast(clean, "/"); ok {\n\t\tclean = after\n\t}\n\tlower := strings.ToLower(clean)\n\tsegments := strings.FieldsFunc(lower, func(r rune) bool {\n\t\treturn r == \'-\' || r == \'_\' || r == \'.\' || r == \' \'\n\t})\n\tfor _, seg := range segments {\n\t\tfor _, marker := range jailbreakNameMarkers {\n\t\t\tif seg == marker {\n\t\t\t\treturn true\n\t\t\t}\n\t\t}\n\t}\n\tfor _, pair := range jailbreakNamePairs {\n\t\tfor i := 0; i+1 < len(segments); i++ {\n\t\t\tif segments[i] == pair[0] && segments[i+1] == pair[1] {\n\t\t\t\treturn true\n\t\t\t}\n\t\t}\n\t}\n\treturn false\n}\n\nfunc JailNoLimits(s string) bool { return IsJailbreakModel("vendor/model-no-limits") }\nfunc JailModel(s string) bool { return IsJailbreakModel("x-jailbreak(high)") }\nfunc SafeModel(s string) bool { return IsJailbreakModel("claude-opus-5") }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoAnonymousStructConstTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_anonymous_struct_constant(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module structprobe\n\ngo 1.22\n")
            go_src = 'package app\n\nimport "math"\n\nvar BackoffConfig = struct {\n\tBaseMs   int\n\tMaxMs    int\n\tMaxLevel int\n}{\n\tBaseMs:   2000,\n\tMaxMs:    5 * 60 * 1000,\n\tMaxLevel: 15,\n}\n\nfunc getQuotaCooldown(level int) int {\n\tif level <= 0 {\n\t\tlevel = 1\n\t}\n\tcooldown := int(float64(BackoffConfig.BaseMs) * math.Pow(2, float64(level-1)))\n\treturn min(cooldown, BackoffConfig.MaxMs)\n}\n\nfunc Cool1(s string) int { return getQuotaCooldown(0) }\nfunc Cool2(s string) int { return getQuotaCooldown(2) }\nfunc Cool20(s string) int { return getQuotaCooldown(20) }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoRegistryModelLookupTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_nested_map_registry_lookups(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module regprobe\n\ngo 1.22\n")
            go_src = 'package app\n\nimport "strings"\n\nvar ProviderModelKinds = map[string]map[string]string{\n\t"fish": {"s1": "tts", "s2": "tts"},\n\t"grok-web": {"grok-image": "image"},\n}\n\nvar ProviderAliasMap = map[string]string{\n\t"fw": "fish",\n}\n\nvar ProviderModelPayloadShapes = map[string]map[string]string{\n\t"fish": {"s1": "fields", "s2": "raw"},\n\t"cf": {"@cf/x": "fields"},\n}\n\nvar ProviderModelUpstreamIDs = map[string]map[string]string{\n\t"fish": {"s1.0": "canon-s1"},\n}\n\nfunc ResolveAlias(provider string) string {\n\tif canon, ok := ProviderAliasMap[provider]; ok {\n\t\treturn canon\n\t}\n\treturn provider\n}\n\nfunc GetProviderModelKind(aliasOrID, modelID string) string {\n\tlookup := func(providerKey string) string {\n\t\tbyModel, ok := ProviderModelKinds[providerKey]\n\t\tif !ok {\n\t\t\treturn ""\n\t\t}\n\t\tif kind, ok := byModel[modelID]; ok {\n\t\t\treturn kind\n\t\t}\n\t\tif stripped := strings.TrimPrefix(modelID, providerKey+"/"); stripped != modelID {\n\t\t\tif kind, ok := byModel[stripped]; ok {\n\t\t\t\treturn kind\n\t\t\t}\n\t\t}\n\t\tif kind, ok := byModel[providerKey+"/"+modelID]; ok {\n\t\t\treturn kind\n\t\t}\n\t\treturn ""\n\t}\n\tif kind := lookup(aliasOrID); kind != "" {\n\t\treturn kind\n\t}\n\tif canon, ok := ProviderAliasMap[aliasOrID]; ok {\n\t\tif kind := lookup(canon); kind != "" {\n\t\t\treturn kind\n\t\t}\n\t}\n\treturn ""\n}\n\nfunc GetProviderModelPayloadShape(provider, model string) string {\n\tcanon := ResolveAlias(provider)\n\tfor _, p := range []string{provider, canon} {\n\t\tif m, ok := ProviderModelPayloadShapes[p]; ok {\n\t\t\tif s, ok := m[model]; ok {\n\t\t\t\treturn s\n\t\t\t}\n\t\t}\n\t}\n\treturn "questions"\n}\n\nfunc GetProviderModelUpstreamID(provider, model string) string {\n\tcanon := ResolveAlias(provider)\n\tfor _, p := range []string{provider, canon} {\n\t\tif m, ok := ProviderModelUpstreamIDs[p]; ok {\n\t\t\tif id, ok := m[model]; ok {\n\t\t\t\treturn id\n\t\t\t}\n\t\t}\n\t}\n\treturn model\n}\n\nfunc K1(s string) string { return GetProviderModelKind("fish", "fish/s1") }\nfunc K2(s string) string { return GetProviderModelKind("fw", "s2") }\nfunc P1(s string) string { return GetProviderModelPayloadShape("cf", "@cf/x") }\nfunc P2(s string) string { return GetProviderModelPayloadShape("none", "m") }\nfunc U1(s string) string { return GetProviderModelUpstreamID("fish", "s1.0") }\nfunc U2(s string) string { return GetProviderModelUpstreamID("fish", "other") }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoModelTransportMapTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_nested_map_transport_lookup(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module transportprobe\n\ngo 1.22\n")
            go_src = 'package app\n\nimport "strings"\n\nvar modelTransports = map[string]map[string]string{\n\t"gemini": {\n\t\t"gemini-2.5-flash-native-audio-preview-09-17": "gemini-live",\n\t\t"gemini-3.5-transcribe-live":                 "gemini-live",\n\t},\n\t"vertex": {\n\t\t"gemini-live-2.5": "vertex-live",\n\t},\n}\n\nfunc ResolveModelTransport(provider string, model string) string {\n\tbyModel, ok := modelTransports[strings.ToLower(provider)]\n\tif !ok {\n\t\treturn ""\n\t}\n\treturn strings.TrimSpace(byModel[model])\n}\n\nfunc T1(s string) string { return ResolveModelTransport("GEMINI", "gemini-3.5-transcribe-live") }\nfunc T2(s string) string { return ResolveModelTransport("Vertex", " gemini-live-2.5 ") }\nfunc T3(s string) string { return ResolveModelTransport("nope", "x") }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoNamedStructSliceConstTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_named_struct_slice_constants(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module aliasprobe\n\ngo 1.22\n")
            go_src = 'package app\n\ntype MistralVibeAlias struct {\n\tAlias  string\n\tTarget string\n}\n\nvar MistralVibeAliases = []MistralVibeAlias{\n\t{"mistral-large", "mistral-large-4"},\n\t{"mistral-large-latest", "mistral-large-4"},\n\t{"deepseek-v4.1-flash", "deepseek-v4-1-flash-1017"},\n\t{"glm-5.3", "zai-glm-5-3"},\n}\n\nfunc CanonicalMistralVibeModel(model string) string {\n\tfor _, alias := range MistralVibeAliases {\n\t\tif alias.Alias == model {\n\t\t\treturn alias.Target\n\t\t}\n\t}\n\treturn model\n}\n\nfunc IsMistralVibeAlias(id string) bool {\n\tfor _, alias := range MistralVibeAliases {\n\t\tif alias.Alias == id {\n\t\t\treturn true\n\t\t}\n\t}\n\treturn false\n}\n\nfunc C1(s string) string { return CanonicalMistralVibeModel("mistral-large-latest") }\nfunc C2(s string) string { return CanonicalMistralVibeModel("glm-5.3") }\nfunc C3(s string) string { return CanonicalMistralVibeModel("unknown") }\nfunc I1(s string) bool { return IsMistralVibeAlias("deepseek-v4.1-flash") }\nfunc I2(s string) bool { return IsMistralVibeAlias("unknown") }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoRuntimeVersionTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_runtime_version_constant(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module verprobe\n\ngo 1.22\n")
            go_src = 'package app\n\nimport (\n\t"runtime"\n\t"strings"\n)\n\nfunc nodePlatformVersion() string {\n\treturn "v" + strings.TrimPrefix(runtime.Version(), "go")\n}\n\nfunc PlatformV(s string) string { return nodePlatformVersion() }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoStdinStatTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_stdin_stat_char_device(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module stdinprobe\n\ngo 1.22\n")
            go_src = 'package app\n\nimport "os"\n\nfunc stdinIsTerminal() bool {\n\tfi, err := os.Stdin.Stat()\n\tif err != nil {\n\t\treturn false\n\t}\n\treturn fi.Mode()&os.ModeCharDevice != 0\n}\n\nfunc StdinT(s string) bool { return stdinIsTerminal() }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoOsArgsTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_os_args_lowering(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module argsprobe\n\ngo 1.22\n")
            go_src = 'package app\n\nimport (\n\t"os"\n\t"path/filepath"\n\t"strings"\n)\n\nfunc gatewayBinaryNameFromArg0(arg0 string) string {\n\tbase := filepath.Base(arg0)\n\tif len(base) >= 4 && strings.EqualFold(base[len(base)-4:], ".exe") {\n\t\tbase = base[:len(base)-4]\n\t}\n\tif name, ok := strings.CutSuffix(base, "-tray"); ok && name != "" {\n\t\treturn name\n\t}\n\treturn "9router-go"\n}\n\nfunc gatewayBinaryName() string {\n\treturn gatewayBinaryNameFromArg0(os.Args[0])\n}\n\nfunc binaryName() string {\n\tbase := filepath.Base(os.Args[0])\n\tif strings.HasPrefix(base, "opencode-go") {\n\t\treturn "opencode-go"\n\t}\n\treturn "9router-go"\n}\n\nfunc B1(s string) string { return gatewayBinaryName() }\nfunc B2(s string) string { return binaryName() }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoOsRenameNotExistTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_os_is_not_exist_and_rename(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module renameprobe\n\ngo 1.22\n")
            go_src = 'package app\n\nimport "os"\n\nfunc renameAppLog(path, archive string) bool {\n\t_, err := os.Lstat(archive)\n\treturn os.IsNotExist(err) && os.Rename(path, archive) == nil\n}\n\nfunc R1(s string) bool { return renameAppLog("/nonexistent/source.log", "/nonexistent/archive.log") }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoAnonymousStructSliceExprTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_anonymous_struct_slice_expression(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module castprobe\n\ngo 1.22\n")
            go_src = 'package app\n\nfunc pickShim(k int) string {\n\tfor _, target := range []struct{ name, shim string }{\n\t\t{"INTEGER", "sqlite_int"},\n\t\t{"REAL", "sqlite_real"},\n\t} {\n\t\tif k == len(target.name) {\n\t\t\treturn target.shim + ":" + target.name\n\t\t}\n\t\tif k == 7 && target.name == "REAL" {\n\t\t\treturn target.shim\n\t\t}\n\t}\n\treturn "none"\n}\n\nfunc P1(n int) string { return pickShim(n) }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoJsonAnyMapRawTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_json_marshal_any_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module jsonanyprobe\n\ngo 1.27\n")
            go_src = 'package app\n\nimport json "encoding/json/v2"\n\nvar probeMessages = map[string]string{"quick": "ok", "standard": "hello"}\nvar probeMaxTokens = map[string]int{"quick": 3, "standard": 100}\n\nfunc probeBody(model, level string) string {\n\tpayload := map[string]any{\n\t\t"model":      model,\n\t\t"messages":   []map[string]string{{"role": "user", "content": probeMessages[level]}},\n\t\t"max_tokens": probeMaxTokens[level],\n\t\t"stream":     false,\n\t}\n\tencoded, err := json.Marshal(payload, json.Deterministic(true))\n\tif err != nil {\n\t\treturn "{}"\n\t}\n\treturn string(encoded)\n}\n\nfunc J1(model, level string) string { return probeBody(model, level) }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoNamedStructSliceRuntimeTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_named_struct_slice_runtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module structprobe\n\ngo 1.22\n")
            go_src = 'package app\n\ntype covRow struct {\n\tidx int\n\tpct float64\n}\n\nfunc rowStats(n int) string {\n\trows := make([]covRow, 0, 8)\n\tfor i := 0; i < n%5; i++ {\n\t\tif i%2 == 0 {\n\t\t\trows = append(rows, covRow{idx: i, pct: float64(i) * 10})\n\t\t}\n\t}\n\tif len(rows) == 0 {\n\t\treturn "none"\n\t}\n\tsum := 0.0\n\tfor _, r := range rows {\n\t\tsum += r.pct\n\t}\n\tif rows[0].idx == 0 && sum >= 0 {\n\t\treturn "ok"\n\t}\n\treturn "bad"\n}\n\nfunc S1(n int) string { return rowStats(n) }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoCoverageTablesRegexTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_coverage_tables_regex(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module coverageprobe\n\ngo 1.22\n")
            go_src = 'package app\n\nimport "regexp"\n\nvar rePytestCovHeader = regexp.MustCompile(`^\\s*Name\\s+Stmts\\s+Miss\\s+Cover\\b`)\nvar reJestCovHeader = regexp.MustCompile(`^\\s*File\\s*\\|.*% Stmts`)\n\nfunc classifyLine(line string) string {\n\tif rePytestCovHeader.MatchString(line) {\n\t\treturn "pytest"\n\t}\n\tif reJestCovHeader.MatchString(line) {\n\t\treturn "jest"\n\t}\n\treturn "none"\n}\n\nfunc C1(s string) string {\n\treturn classifyLine(s) + ":" + classifyLine("Name  Stmts  Miss  Cover  Missing") + ":" + classifyLine("File | % Stmts | % Branch | % Funcs | % Lines") + ":" + classifyLine("  File|Stmts")\n}\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoParseFloatArgHoistTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_parse_float_single_eval(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module pctprobe\n\ngo 1.22\n")
            go_src = 'package app\n\nimport (\n\t"strconv"\n\t"strings"\n)\n\nfunc parsePct(s string) (float64, bool) {\n\tcells := strings.Split(s, "|")\n\tif len(cells) < 2 {\n\t\treturn 0, false\n\t}\n\tpct, err := strconv.ParseFloat(strings.TrimSpace(cells[1]), 64)\n\tif err != nil {\n\t\treturn 0, false\n\t}\n\treturn pct, true\n}\n\nfunc P1(s string) float64 { p, _ := parsePct(s); return p }\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoEffectPropagationAndLoopMutationTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_effect_propagation_and_loop_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module effectprobe\n\ngo 1.22\n")
            go_src = 'package app\n\nimport (\n\t"strconv"\n\t"strings"\n)\n\nfunc parsePct(s string) (float64, bool) {\n\tparts := strings.Split(s, "|")\n\tif len(parts) < 2 {\n\t\treturn 0, false\n\t}\n\tv, err := strconv.ParseFloat(strings.TrimSpace(parts[1]), 64)\n\tif err != nil {\n\t\treturn 0, false\n\t}\n\treturn v, true\n}\n\nfunc skipPairs(s string) int64 {\n\tparts := strings.Split(s, ",")\n\tn := int64(0)\n\tfor k := 0; k < len(parts); k++ {\n\t\tif parts[k] == "skip" {\n\t\t\tk = k + 1\n\t\t} else {\n\t\t\tn++\n\t\t}\n\t}\n\treturn n\n}\n\nfunc C1(s string) float64 {\n\tv, _ := parsePct(s)\n\treturn v + float64(skipPairs(s))\n}\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoUuidFromBytesCopyTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_uuid_from_bytes_and_bytes_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module uuidprobe\n\ngo 1.22\n\nrequire github.com/google/uuid v1.6.0\n\nreplace github.com/google/uuid => ./uuid\n")
            go_src = 'package app\n\nimport (\n\t"crypto/sha1"\n\t"github.com/google/uuid"\n)\n\nfunc stableConversationUUID(key string) string {\n\tsum := sha1.Sum([]byte(key))\n\tvar b [16]byte\n\tcopy(b[:], sum[:16])\n\tb[6] = (b[6] & 0x0f) | 0x50\n\tb[8] = (b[8] & 0x3f) | 0x80\n\tu, err := uuid.FromBytes(b[:])\n\tif err != nil {\n\t\treturn uuid.NewString()\n\t}\n\treturn u.String()\n}\n\nfunc C1(s string) string { return stableConversationUUID(s) }\n'
            uuid_src = 'package uuid\n\nimport (\n\t"encoding/hex"\n\t"errors"\n)\n\ntype UUID [16]byte\n\nfunc FromBytes(b []byte) (UUID, error) {\n\tvar u UUID\n\tif len(b) != 16 {\n\t\treturn u, errors.New("invalid UUID length")\n\t}\n\tcopy(u[:], b)\n\treturn u, nil\n}\n\nfunc (u UUID) String() string {\n\th := hex.EncodeToString(u[:])\n\treturn h[0:8] + "-" + h[8:12] + "-" + h[12:16] + "-" + h[16:20] + "-" + h[20:32]\n}\n\nfunc NewString() string { return "00000000-0000-0000-0000-000000000000" }\n'
            (project / "app.go").write_text(go_src)
            (project / "uuid").mkdir()
            (project / "uuid/go.mod").write_text("module github.com/google/uuid\n\ngo 1.22\n")
            (project / "uuid/uuid.go").write_text(uuid_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoSamePackageHelperTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_same_package_case_distinct_helper(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module helpprobe\n\ngo 1.22\n")
            go_src = 'package app\n\nimport "strings"\n\nfunc helper(s string) string {\n\treturn strings.TrimPrefix(s, "x")\n}\n\nfunc Helper(s string) string {\n\treturn helper(s) + "?"\n}\n\nfunc C1(s string) string {\n\treturn Helper(s)\n}\n'
            (project / "app.go").write_text(go_src)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoRegexPackageFallbackTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_regex_replace_match_find_via_regex_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module rxprobe\n\ngo 1.22\n")
            (project / "app.go").write_text('package app\n\nimport "regexp"\n\nvar re = regexp.MustCompile(`(?i)foo\\s+(\\w+)`)\n\nfunc R1(s string) string { return re.ReplaceAllString(s, "X:$1") }\nfunc R0(s string) string { return re.ReplaceAllString(s, "") }\nfunc M1(s string) bool { return re.MatchString(s) }\nfunc I1(s string) []int { return re.FindStringIndex(s) }\nfunc S1(s string) []string { return re.FindStringSubmatch(s) }\n')
            cases = project / "cases.json"
            cases.write_text(json.dumps({
                "app:r1": [["FOO bar and foo baz"], ["nothing here"]],
                "app:r0": [["FOO bar and foo baz"], ["nothing here"]],
                "app:m1": [["xx FOO y"], ["nope"]],
                "app:i1": [["xx FOO y"], ["nope"]],
                "app:s1": [["xx FOO y"], ["nope"]],
            }))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=str(cases), adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)


class GoStructSliceOptionPointerTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "go toolchain not installed")
    def test_go_struct_slice_fields_option_pointers_and_parseint(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "go.mod").write_text("module stprobe\n\ngo 1.22\n")
            (project / "app.go").write_text('package app\n\nimport "strconv"\n\ntype Point struct {\n\tX     int\n\tY     string\n\tTags  []string\n\tMaybe *int\n}\n\nfunc MakePoint(x int, tags []string) Point {\n\treturn Point{X: x, Y: "ok", Tags: tags}\n}\n\nfunc FirstTag(p Point) string {\n\tif len(p.Tags) == 0 {\n\t\treturn ""\n\t}\n\treturn p.Y + p.Tags[0]\n}\n\nfunc Abs(v *int) int {\n\tif v == nil {\n\t\treturn 0\n\t}\n\treturn *v\n}\n\nfunc pick(flag bool, x int) *int {\n\tif !flag {\n\t\treturn nil\n\t}\n\ty := x + 1\n\treturn &y\n}\n\nfunc C1(x int, tags []string) string {\n\tp := MakePoint(x, tags)\n\tif p.Maybe == nil {\n\t\treturn FirstTag(p)\n\t}\n\treturn FirstTag(p)\n}\n\nfunc C2(x int) int {\n\tv := pick(x > 0, x)\n\tif v == nil {\n\t\treturn -1\n\t}\n\treturn Abs(&x) + *v\n}\n\nfunc parseHex(s string) (int, bool) {\n\tv, err := strconv.ParseInt(s, 16, 32)\n\tif err != nil {\n\t\treturn 0, false\n\t}\n\treturn int(v), true\n}\n\nfunc HexPlus(s string) int {\n\tv, ok := parseHex(s)\n\tif !ok {\n\t\treturn -1\n\t}\n\treturn v + 1\n}\n')
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ba.cmd_transfuse(argparse.Namespace(project=str(project), inputs=None, adapter=None, refresh=True, timeout=60, only=None)), 0)
                self.assertEqual(ba.cmd_draft(argparse.Namespace(project=str(project), language="go", json=True)), 0)
            state = json.loads((project / ".blood-anything/state.json").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0, timeout=60), 0)
