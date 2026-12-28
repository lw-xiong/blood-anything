### fix: report corrupt state files with a clear error

- `load_state` now exits with the file path when `state.json` is not valid JSON or is not a JSON object, instead of raising a traceback from `json.loads`.
- Covered by a test with a truncated file and an array-shaped state file.
