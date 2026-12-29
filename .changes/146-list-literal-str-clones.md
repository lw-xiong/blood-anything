### fix: clone string elements in drafted Python list literals

- Drafted list literals kept string references bare, so `out = [s, "x"]` with a `str` parameter was rejected with `moved_read_param: cannot move out of read parameter`; non-constant string elements now emit `.clone()` just like tuple and dict literals.
- Covered by a drafted and gated `wrap(s)` returning `[s.clone(), "x"]`.
