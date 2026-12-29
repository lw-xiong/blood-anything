### improvement: draft Python map item assignments

- `out[k] = v` on a local `map<str, T>` now drafts as `out.insert(k, v)` with non-literal string keys and values cloned; previously it failed as an unsupported assignment.
- Covered by drafted and gated `add_item` and `touch` functions.
