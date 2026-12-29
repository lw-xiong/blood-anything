### improvement: draft Python math.trunc calls

- `math.trunc(x)` now drafts as identity for integer arguments and `.to_i64()` for float arguments, matching the JavaScript/TypeScript `Math.trunc` path.
- Covered by a drafted and gated `cut(x)` function.
