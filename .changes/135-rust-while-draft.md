### improvement: draft Rust while loops

- `RustParser` rejected every `while` statement (`unsupported Rust statement`); it now parses `while cond { ... }` into a draftable loop, matching Go/C and Python/JS `while` support.
- Covered by a drafted and gated `sum_to` adapter unit using a `while i <= n` loop.
