### improvement: draft empty dict local initialisation

- `d = {}` followed by inserts now drafts as `let d = Map.new<str, T>()` when the function returns a `map<str, T>`, mirroring the existing empty-list rule.
- Covered by a drafted and gated `build(k, v)` function that fills `d` and returns it.
