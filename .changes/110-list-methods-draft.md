### improvement: draft Python list sort, reverse and clear plus string element pushes

- Python drafts translate `xs.sort()` (for `i64` and `str` element lists), `xs.reverse()` and `xs.clear()` on local lists into Blood `Vec` calls.
- Appending a `str` value now emits `.push(value.clone())` because `Vec.push` takes ownership and loop variables are read borrows.
- Covered by drafted and gated `sorted_desc` and `cleared` functions.
