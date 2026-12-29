### improvement: draft Rust inclusive range loops

- Rust `for i in a..=b` now tokenizes `..=` and drafts as a `range(a, b + 1)` loop; previously only the exclusive `..` form was accepted.
- Covered by a drafted and gated `sum_to` adapter unit iterating `1..=n`.
