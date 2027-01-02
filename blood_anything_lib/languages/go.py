"""Generated module: languages.go (split from blood_anything.py)."""
import ast
import copy
import re
import subprocess
from pathlib import Path
from blood_anything_lib.languages.go_types import (go_blood_type, parse_go_params)
from blood_anything_lib.languages.js import (unescape_js_string)
from blood_anything_lib.languages.py_common import (UnsupportedDraft, signed_int_literal)
from blood_anything_lib.languages.go_common import (GO_HTTP_CONSTANTS, GO_KEYWORDS, GO_TOKEN_RE, find_go_function, go_named_result_decls, go_project_func_aliases, go_project_map_aliases, go_project_struct_defs, go_toolchain_version, parse_go_param_names, tokenize_go)
from blood_anything_lib.languages.go_parser_core import GoParserCoreMixin
from blood_anything_lib.languages.go_parser_expr import GoParserExprMixin
from blood_anything_lib.languages.go_parser_primary import GoParserPrimaryMixin


class GoParser(GoParserCoreMixin, GoParserExprMixin, GoParserPrimaryMixin):
    pass
