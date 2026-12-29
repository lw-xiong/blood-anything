### improvement: draft Python enumerate loops

- Python drafts translate `for i, x in enumerate(xs)` into an index loop over `0..xs.len()` that binds `i` and the element (cloning string elements) before the body statements.
- Covered by drafted and gated `weighted_total` (list of ints) and `indexed_names` (list of strings) functions.
