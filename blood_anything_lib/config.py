"""Generated module: config (split from blood_anything.py)."""
from pathlib import Path


__version__ = "0.3.2"


SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "blood", "build", "dist", ".blood-anything"}


SCALARS = (bool, int, float, str)


NAMESPACE = "blood_port"


STATE_DIR = ".blood-anything"


STATE_FILE = "state.json"


SCHEMA = 2


BLOOD_BACKEND_VERSION = "0.0.30"


MIN_BLOOD_VERSION = (0, 0, 24)


SUPPORTED_BLOOD_SERIES = (0, 0)


STDLIB_PROFILES = {
    "0.0.24": {
        "text_push_i64": "std.text.push_i64",
        "text_push_str": "std.bytes.push_str",
        "text_from_utf8": "std.text.from_utf8_slice",
    },
    "0.0.25": {
        "text_push_i64": "std.text.push_i64",
        "text_push_str": "std.bytes.push_str",
        "text_from_utf8": "std.text.from_utf8_slice",
    },
    "0.0.26": {
        "text_push_i64": "std.text.push_i64",
        "text_push_str": "std.bytes.push_str",
        "text_from_utf8": "std.text.from_utf8_slice",
    },
    "0.0.27": {
        "text_push_i64": "std.text.push_i64",
        "text_push_str": "std.bytes.push_str",
        "text_from_utf8": "std.text.from_utf8_slice",
    },
    "0.0.28": {
        "text_push_i64": "std.text.push_i64",
        "text_push_str": "std.bytes.push_str",
        "text_from_utf8": "std.text.from_utf8_slice",
    },
    "0.0.29": {
        "text_push_i64": "std.text.push_i64",
        "text_push_str": "std.bytes.push_str",
        "text_from_utf8": "std.text.from_utf8_slice",
    },
    "0.0.30": {
        "text_push_i64": "std.text.push_i64",
        "text_push_str": "std.bytes.push_str",
        "text_from_utf8": "std.text.from_utf8_slice",
    },
}


KNOWN_LIMITATIONS = [
    "Blood compiler is pre-alpha; generated C ABI and FFI behavior are tested only for documented scalar, string and supported list signatures.",
    "Python recording covers scalar values, one-level lists/maps, scalar tuple arguments and returns, keyword-only parameters and selected class methods.",
    "Held-out tests exercise recorded types with seeded safe values; they do not prove equivalence for arbitrary inputs or side effects.",
    "Bridge wrappers cover Python ctypes and C/C++ header consumers only; other host bindings are not generated.",
]


SAFE_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -_@./éÀñЖ日"


PORT_ERROR = """@derive(Discard)
pub enum PortError {
    Failed { kind: str }
}
"""


BLOOD_KEYWORDS = {
    "fn", "let", "pub", "priv", "test", "namespace", "struct", "enum", "impl", "trait",
    "type", "match", "if", "else", "for", "while", "loop", "return", "break", "continue",
    "fail", "defer", "errdefer", "try", "catch", "provide", "needs", "fails", "true",
    "false", "self", "use", "view", "where", "as", "is", "in", "and", "or", "not",
}


REPO_ROOT = Path(__file__).resolve().parent.parent
