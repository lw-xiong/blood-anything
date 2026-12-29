### improvement: draft Python list concatenation returns

- A returned `xs + [e1, e2]` for a `list<T>` return type now drafts as `let out = xs.clone()` with `out.push(...)` per element (`str` elements are cloned) and `out` as the result.
- Covered by drafted and gated `with_one` and `tagged` functions.
