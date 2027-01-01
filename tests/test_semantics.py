import argparse
import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import blood_anything as ba


class SemanticEdgeTests(unittest.TestCase):
    def test_integer_boundaries_and_float_scaling_match_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "edge.py").write_text(
                "def edge(value: int) -> int:\n"
                "    if value < -100:\n"
                "        return -1\n"
                "    if value > 100:\n"
                "        return 1\n"
                "    return value\n\n"
                "def mix_float(x: float) -> float:\n"
                "    return x * 2.5\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["edge:edge", "edge:mix_float"], reasons)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\n"
                "pub fn edge_edge(value: i64) -> i64 {\n"
                "    if value < -100 {\n"
                "        -1\n"
                "    } else if value > 100 {\n"
                "        1\n"
                "    } else {\n"
                "        value\n"
                "    }\n"
                "}\n\n"
                "pub fn edge_mix_float(x: f64) -> f64 {\n"
                "    x * 2.5\n"
                "}\n"
            )
            self.assertEqual(ba.run_gate(project, state, held_out=8, seed=11), 0)

    def test_string_lists_and_string_maps_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def trim_items(items: list[str]) -> list[str]:\n"
                "    return [item.strip() for item in items]\n\n"
                "def swap_pair(a: str, b: str) -> dict[str, str]:\n"
                "    return {a: b, b: a}\n\n"
                "def pick_default(m: dict[str, str], key: str) -> str:\n"
                "    return m.get(key, 'missing')\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:pick_default", "app:swap_pair", "app:trim_items"], reasons)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\n"
                "pub fn app_trim_items(items: Vec<str>) -> Vec<str> {\n"
                "    let out = Vec.new<str>()\n"
                "    for item in items {\n"
                "        out.push(item.trim().clone())\n"
                "    }\n"
                "    out\n"
                "}\n\n"
                "pub fn app_swap_pair(a: str, b: str) -> Map<str, str> {\n"
                "    let out = Map.new<str, str>()\n"
                "    out.insert(a.clone(), b.clone())\n"
                "    out.insert(b.clone(), a.clone())\n"
                "    out\n"
                "}\n\n"
                "pub fn app_pick_default(m: Map<str, str>, key: str) -> str {\n"
                "    m.get(key) ?? \"missing\".clone()\n"
                "}\n"
            )
            self.assertEqual(ba.run_gate(project, state, held_out=6, seed=5), 0)

    def test_unannotated_python_map_can_be_inferred(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def lookup(m, key):\n"
                "    return m.get(key.strip(), -1)\n\n"
                "def total(xs):\n"
                "    return sum(xs)\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, reasons = ba.record_python_units(project, units, {}, 30)
            self.assertEqual(sorted(infos), ["app:lookup", "app:total"], reasons)
            self.assertEqual(infos["app:lookup"]["arg_types"][0], "map<str, i64>")
            self.assertEqual(infos["app:total"]["arg_types"], ["list<i64>"])
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            lookup_fn = state["units"]["app:lookup"]["blood_fn"]
            total_fn = state["units"]["app:total"]["blood_fn"]
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\n"
                f"pub fn {lookup_fn}(m: Map<str, i64>, key: str) -> i64 {{\n"
                "    m.get(key) ?? (-1)\n}\n\n"
                f"pub fn {total_fn}(xs: Vec<i64>) -> i64 {{\n"
                "    let total = 0\n    for x in xs {\n        total = total + x\n    }\n    total\n}\n"
            )
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=3), 0)

    def test_bridge_wrapper_locals_do_not_collide_with_parameters(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "app.py").write_text(
                "def echo(text: str, data0: int, size: int) -> str:\n"
                "    return text.strip() + '|' + str(data0) + '|' + str(size)\n"
            )
            state = ba.new_state("transfuse")
            units = ba.discover_units(project)
            infos, _ = ba.record_python_units(project, units, {}, 30)
            ba.prepare(project, state, units[0], infos[units[0]["key"]])
            ba.save_state(project, state)
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\n"
                "pub fn app_echo(text: str, data0: i64, size: i64) -> str {\n"
                "    let out = text.trim().clone()\n"
                "    out.push(\"|\")\n"
                "    std.text.push_i64(mut out, data0)\n"
                "    out.push(\"|\")\n"
                "    std.text.push_i64(mut out, size)\n"
                "    out\n"
                "}\n"
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = ba.cmd_bridge(argparse.Namespace(project=str(project), json=True, timeout=120, unit=None))
            self.assertEqual(code, 0, buf.getvalue())
            report = json.loads(buf.getvalue())
            spec = importlib.util.spec_from_file_location("bridge_collision", report["module"])
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.assertEqual(module.app_echo(" hi ", 7, 9), "hi|7|9")

    def test_generic_adapter_supports_list_and_map_signatures(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            adapter = project / ".blood-anything/adapter"
            adapter.parent.mkdir(parents=True, exist_ok=True)
            adapter.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "mode = sys.argv[1] if len(sys.argv) > 1 else ''\n"
                "if mode == 'list':\n"
                "    print(json.dumps({'units': [\n"
                "        {'key': 'calc:total', 'params': [{'name': 'xs', 'type': 'list<i64>'}], 'returns': 'i64'},\n"
                "        {'key': 'calc:pick', 'params': [{'name': 'm', 'type': 'map<str, i64>'}, {'name': 'key', 'type': 'str'}], 'returns': 'i64'},\n"
                "    ]}))\n"
                "else:\n"
                "    for line in sys.stdin:\n"
                "        if not line.strip(): continue\n"
                "        req = json.loads(line); args = req['args']\n"
                "        value = sum(args[0]) if req['key'] == 'calc:total' else args[0].get(args[1], -1)\n"
                "        print(json.dumps({'id': req['id'], 'ok': True, 'value': value}))\n"
            )
            adapter.chmod(0o755)
            command = ba.adapter_command(project)
            state = ba.new_state("transfuse")
            units = ba.generic_units(project, command, 30)
            infos, reasons = ba.record_generic(project, command, {}, timeout=30)
            self.assertEqual(sorted(infos), ["calc:pick", "calc:total"], reasons)
            ba.record_adapter_meta(project, state, command)
            for unit in units:
                if unit["key"] in infos:
                    ba.prepare(project, state, unit, infos[unit["key"]])
            ba.save_state(project, state)
            total_fn = state["units"]["calc:total"]["blood_fn"]
            pick_fn = state["units"]["calc:pick"]["blood_fn"]
            (project / "blood/port.blood").write_text(
                "namespace blood_port\n\n"
                f"pub fn {total_fn}(xs: Vec<i64>) -> i64 {{\n"
                "    let total = 0\n    for x in xs {\n        total = total + x\n    }\n    total\n}\n\n"
                f"pub fn {pick_fn}(m: Map<str, i64>, key: str) -> i64 {{\n"
                "    m.get(key) ?? (-1)\n}\n"
            )
            self.assertEqual(ba.run_gate(project, state, held_out=4, seed=9), 0)

    def test_blood_0_0_26_stdlib_profile_is_registered(self):
        self.assertEqual(ba.BLOOD_BACKEND_VERSION, "0.0.30")
        self.assertIn("0.0.30", ba.STDLIB_PROFILES)
        self.assertEqual(ba.STDLIB_PROFILES["0.0.30"]["text_push_i64"], "std.text.push_i64")
        self.assertEqual(ba.stdlib_changes("0.0.27", "0.0.28"), [])
        self.assertEqual(ba.stdlib_changes("0.0.29", "0.0.30"), [])

    def test_blood_version_cache_detects_compiler_upgrade_at_same_path(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "blood"
            fake.write_text("#!/bin/sh\necho 'blood 0.0.24'\n")
            fake.chmod(0o755)
            old_bin = ba.blood_bin
            ba.blood_bin = lambda: str(fake)
            ba._BLOOD_VERSION_CACHE.clear()
            try:
                self.assertEqual(ba.blood_version(), "0.0.24")
                fake.write_text("#!/bin/sh\necho 'blood 0.0.25'\n")
                stat = fake.stat()
                os.utime(fake, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))
                self.assertEqual(ba.blood_version(), "0.0.25")
            finally:
                ba.blood_bin = old_bin
                ba._BLOOD_VERSION_CACHE.clear()

    def test_doctor_fails_when_blood_compiler_is_unsupported(self):
        import argparse
        import contextlib
        import io
        import shutil
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "oldblood"
            fake.write_text("#!/bin/sh\necho 'blood 0.0.23'\n")
            fake.chmod(0o755)
            old_bin = ba.blood_bin
            old_which = shutil.which
            ba.blood_bin = lambda: str(fake)
            ba._BLOOD_VERSION_CACHE.clear()
            try:
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code = ba.cmd_doctor(argparse.Namespace())
                self.assertEqual(code, 1)
                self.assertIn("unsupported", buf.getvalue())
                self.assertIn("compiler check", buf.getvalue())
            finally:
                ba.blood_bin = old_bin
                ba._BLOOD_VERSION_CACHE.clear()
