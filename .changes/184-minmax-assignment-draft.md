### feat: draft Python min/max assignments

- `best = max(xs)` and `best = min(xs)` on non-empty `list<i64>`/`list<f64>`/`list<str>` now draft as an initial `xs[0]` (cloned for strings) with a `for` loop comparing each item; reassigning an existing local uses a temporary then assigns.
- Covered by drafted and gated `largest` and `smallest_name` functions.
