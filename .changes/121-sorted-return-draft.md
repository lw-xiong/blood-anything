### improvement: draft Python sorted() returns over integer and string lists

- A returned `sorted(xs)` for a `list<i64>`/`list<str>` return type now drafts as `let out = xs.clone()`, `out.sort()`, and `out`, matching Python's ascending order for the recorded cases.
- Covered by drafted and gated `sorted_ints` and `sorted_names` functions.
