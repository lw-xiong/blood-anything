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
