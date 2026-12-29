### improvement: draft Python enumerate with a start offset

- Python drafts now translate `enumerate(xs, start)` and `enumerate(xs, start=base)` by binding the start once before the loop and adding it to the loop index; non-`i64` starts are rejected.
- Covered by drafted and gated `positions` (keyword start parameter) and `offset` (literal positional start) functions.
