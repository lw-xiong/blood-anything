"""Generated module: state (split from blood_anything.py)."""
from pathlib import Path
import hashlib
import json
from blood_anything_lib.compiler import (compiler_metadata, write_ir)
from blood_anything_lib.config import (BLOOD_BACKEND_VERSION, SCHEMA, STATE_DIR, STATE_FILE, __version__)


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def file_sha(project, rel):
    if not rel:
        return None
    path = project / rel
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def new_state(mode):
    return {
        "schema": SCHEMA,
        "tool_version": __version__,
        "backend_version": BLOOD_BACKEND_VERSION,
        "compiler": compiler_metadata(),
        "mode": mode,
        "adapter": None,
        "units": {},
        "skipped": {},
    }


def ensure_state(state):
    state.setdefault("schema", SCHEMA)
    state.setdefault("tool_version", __version__)
    state.setdefault("backend_version", BLOOD_BACKEND_VERSION)
    if "compiler" not in state:
        state["compiler"] = compiler_metadata()
    state.setdefault("units", {})
    state.setdefault("skipped", {})
    state.setdefault("adapter", None)
    return state


def load_state(project):
    path = project / STATE_DIR / STATE_FILE
    if not path.exists():
        raise SystemExit(f"no {STATE_DIR}/{STATE_FILE} in {project}. Run bleed or transfuse first")
    try:
        state = json.loads(path.read_text())
    except json.JSONDecodeError as error:
        raise SystemExit(f"state file is not valid JSON: {path}: {error}")
    if not isinstance(state, dict):
        raise SystemExit(f"state file must contain a JSON object: {path}")
    return state


def save_state(project, state):
    write_text(project / STATE_DIR / STATE_FILE, json.dumps(state, indent=2, sort_keys=True) + "\n")
    write_ir(project, state)


def load_extra(project, inputs):
    if not inputs:
        return {}
    path = Path(inputs)
    if not path.is_absolute():
        path = project / path
    if not path.exists():
        raise SystemExit(f"inputs file not found: {path}")
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as error:
        raise SystemExit(f"inputs file is not valid JSON: {path}: {error}")
    if not isinstance(data, dict):
        raise SystemExit(f"inputs file must be a JSON object mapping unit keys to case lists: {path}")
    for key, cases in data.items():
        if not isinstance(key, str) or not isinstance(cases, list):
            raise SystemExit(f"inputs file entries must map unit keys to lists of argument lists: {key!r} in {path}")
        for case in cases:
            if isinstance(case, list):
                continue
            if isinstance(case, dict) and isinstance(case.get("args"), list) and isinstance(case.get("files", {}), dict):
                continue
            raise SystemExit(f"inputs file entries must be argument lists or {{args, files}} objects: {key!r} in {path}")
    return data
