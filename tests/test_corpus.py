import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import blood_anything as ba

CORPUS = Path(__file__).resolve().parents[1] / "corpus"


class CorpusTests(unittest.TestCase):
    def test_regression_corpus_gates_on_installed_compiler(self):
        if not shutil.which("blood") and not (Path.home() / ".local/blood/blood").exists():
            self.skipTest("Blood compiler not installed")
        projects = sorted(path for path in CORPUS.iterdir() if path.is_dir() and (path / "app.py").is_file())
        self.assertGreaterEqual(len(projects), 2)
        for source in projects:
            with self.subTest(project=source.name):
                with tempfile.TemporaryDirectory() as tmp:
                    project = Path(tmp) / source.name
                    shutil.copytree(source, project)
                    state = ba.new_state("transfuse")
                    units = ba.discover_units(project)
                    infos, reasons = ba.record_python_units(project, units, {}, 30)
                    self.assertTrue(infos, reasons)
                    for unit in units:
                        if unit["key"] in infos:
                            ba.prepare(project, state, unit, infos[unit["key"]])
                    ba.save_state(project, state)
                    port = (source / "blood/port.blood").read_text()
                    (project / "blood/port.blood").write_text(port)
                    self.assertEqual(ba.run_gate(project, state, held_out=4, seed=7), 0)


    def test_js_corpus_gates_on_node(self):
        import os
        if not shutil.which("node"):
            self.skipTest("node not installed")
        if not shutil.which("blood") and not (Path.home() / ".local/blood/blood").exists():
            self.skipTest("Blood compiler not installed")
        source = CORPUS / "js_math"
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "js_math"
            shutil.copytree(source, project)
            state = ba.new_state("transfuse")
            infos, reasons = ba.record_js_units(project, {}, 30)
            self.assertTrue(infos, reasons)
            for info in infos.values():
                ba.prepare(project, state, {"key": info["key"], "module": info.get("module", "app"), "func": info.get("func", ""), "file": info.get("file", "app.js")}, info)
            ba.save_state(project, state)
            (project / "blood/port.blood").write_text((source / "blood/port.blood").read_text())
            self.assertEqual(ba.run_gate(project, state, held_out=0), 0)
