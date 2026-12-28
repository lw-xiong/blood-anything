import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import blood_anything as ba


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
        self.assertEqual(ba.blood_literal(True), "true")
        self.assertEqual(ba.blood_literal(3), "3")
        self.assertEqual(ba.blood_literal(1.5), "1.5")

    def test_type_name(self):
        self.assertEqual(ba.type_name(True), "bool")
        self.assertEqual(ba.type_name(1), "i64")
        self.assertEqual(ba.type_name(1.0), "f64")
        self.assertEqual(ba.type_name("x"), "str")
        self.assertIsNone(ba.type_name([1]))
        self.assertIsNone(ba.type_name(float("inf")))

    def test_discover_units_skips_hidden_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\ndef _priv() -> int:\n    return 1\n")
            (project / ".venv").mkdir()
            (project / ".venv/x.py").write_text("def hidden() -> int:\n    return 1\n")
            units = ba.discover_units(project)
            self.assertEqual([u["key"] for u in units], ["app:add"])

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


if __name__ == "__main__":
    unittest.main()
