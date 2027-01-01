### refactor: table-drive regex match and replace handlers
- Extract shared anchored character-class regex compiler into `languages/go_regex.py`.
- Move per-pattern match/replace handlers to a registry in `languages/go_regex_handlers.py`; translator dispatch is now data-driven.

