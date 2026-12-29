### feat: draft Python sorted() assignments

- `ys = sorted(xs)` on `list<i64>`/`list<str>` now drafts as a cloned sorted list; assigning onto an existing variable sorts a temporary then assigns it back.
- Covered by drafted and gated `sort_into` and `sort_rewrite` functions.
