### improvement: draft JavaScript Math.floor, Math.ceil and Math.sqrt

- JavaScript and TypeScript drafts translate `Math.floor(x)` and `Math.ceil(x)` to Blood `.floor()`/`.ceil()` with `.to_i64()` (integers pass through), and `Math.sqrt(x)` to `.sqrt()`, converting integer inputs with `.to_f64()`.
- Covered by drafted and gated `floorDiv` (integer result) and `root` (float result) TypeScript functions.
