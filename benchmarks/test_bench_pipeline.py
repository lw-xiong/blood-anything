import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import blood_anything as ba

TEXTKIT = ROOT / "benchmarks/fixtures/textkit"
EXAMPLES = ROOT / "examples"


def offline_state():
    return {
        "schema": ba.SCHEMA,
        "tool_version": ba.__version__,
        "backend_version": ba.BLOOD_BACKEND_VERSION,
        "compiler": {"name": "blood", "version": None, "backend_version": ba.BLOOD_BACKEND_VERSION, "stdlib_profile": ba.BLOOD_BACKEND_VERSION},
        "mode": "transfuse",
        "adapter": None,
        "units": {},
        "skipped": {},
    }


def record_all(project, units):
    infos = {}
    for unit in units:
        info, _reason = ba.record_unit(project, unit, {})
        if info is not None:
            infos[unit["key"]] = info
    return infos


def draft_all(project, state):
    # Start cold each round, like one `draft` command, so the parse cache does not hide the parse.
    ba.py_function_index.cache_clear()
    return {key: ba.draft_unit(project, state["units"][key]) for key in sorted(state["units"])}


@pytest.fixture(scope="module")
def textkit(tmp_path_factory):
    project = tmp_path_factory.mktemp("bench") / "textkit"
    shutil.copytree(TEXTKIT, project)
    units = ba.discover_units(project)
    state = offline_state()
    for unit in units:
        info, _reason = ba.record_unit(project, unit, {})
        if info is not None:
            ba.prepare(project, state, unit, info)
    port = f"namespace {ba.NAMESPACE}\n\n" + "\n\n".join(
        code or state["units"][key]["stub"] for key, (code, _reason) in draft_all(project, state).items()
    ) + "\n"
    return {"project": project, "units": units, "state": state, "port": port}


@pytest.fixture(scope="module")
def mixed_project(tmp_path_factory):
    project = tmp_path_factory.mktemp("bench") / "mixed"
    shutil.copytree(TEXTKIT, project / "textkit")
    for name in ("demo", "jsdemo", "tsdemo"):
        shutil.copytree(EXAMPLES / name, project / name, ignore=shutil.ignore_patterns(".blood-anything", "blood"))
    shutil.copytree(ROOT / "corpus", project / "corpus", ignore=shutil.ignore_patterns("blood"))
    return project


def test_scan_units(benchmark, mixed_project):
    units = benchmark(ba.scan_units, mixed_project)
    assert len(units) > 30


def test_record_python_units(benchmark, textkit):
    infos = benchmark(record_all, textkit["project"], textkit["units"])
    assert len(infos) == len(textkit["units"])


def test_draft_python(benchmark, textkit):
    drafts = benchmark(draft_all, textkit["project"], textkit["state"])
    assert sum(code is not None for code, _reason in drafts.values()) >= 15


@pytest.mark.parametrize("example", ["jsdemo", "tsdemo", "godemo"])
def test_draft_example(benchmark, example):
    project = EXAMPLES / example
    state = ba.load_state(project)
    drafts = benchmark(draft_all, project, state)
    assert sum(code is not None for code, _reason in drafts.values()) >= 2


def test_generate_blood_tests(benchmark, textkit):
    text = benchmark(ba.tests_text, textkit["state"])
    assert text.count("\ntest ") > 100


def test_unported_units(benchmark, textkit):
    pending = benchmark(ba.unported_units, textkit["port"], textkit["state"])
    assert [key for key, _reason in pending] == ["app:slugify"]


def test_mutation_candidates(benchmark, textkit):
    candidates = benchmark(ba.mutation_candidates, textkit["port"])
    assert len(candidates) > 20
