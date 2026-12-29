### feat: draft Python list(reversed(list)) returns

- Returning `list(reversed(xs))` for `list<i64>`/`list<str>` now drafts as a cloned list followed by `.reverse()`; argument and keyword variants stay skipped.
- Covered by drafted and gated `flipped` and `flipped_names` functions.
