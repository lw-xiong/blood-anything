### improvement: draft JavaScript and TypeScript Math.trunc

- `Math.trunc(x)` now drafts as identity for integer arguments and `.to_i64()` for float arguments (toward zero, saturating), matching the Python `int(f64)` mapping.
- Covered by a drafted and gated `cut(x)` function plus a direct translator assertion for the float path.
