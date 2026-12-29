### feat: draft Python list value concatenation returns

- `return a + b` where both sides are `list<T>` values now drafts as `let out = a.clone()`, a `for` loop pushing each item from `b` (cloning strings), and `out`; literal-side concatenation keeps its existing paths.
- Covered by drafted and gated `concat` and `concat_names` functions.
