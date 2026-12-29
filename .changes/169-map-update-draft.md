### feat: draft Python dict update calls

- `out.update({"x": 1, "y": v})` on a local `map<str, T>` now drafts as one `out.insert(...)` per entry with non-literal string keys/values cloned; other update shapes remain skipped.
- Covered by drafted and gated `merge` and `label` functions.
