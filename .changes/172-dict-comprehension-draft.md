### feat: draft Python dict comprehensions

- A returned `{key: value for item in iterable if ...}` now drafts as `let out = Map.new<str, T>()`, a loop with an optional `if` filter inserting `comp_key`/`comp_value`, and `out`; string names are cloned, keys must be `str` and values must match the return map type.
- Covered by drafted and gated `lengths` and `positive` functions.
