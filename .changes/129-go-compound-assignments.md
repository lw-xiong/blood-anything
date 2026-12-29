### improvement: draft Go compound assignment statements

- The Go tokenizer did not emit `+=`, `-=`, `*=` and the statement parser rejected them (`unsupported Go statement`); they now draft as augmented assignments, including inside loop bodies.
- Covered by a drafted and gated `SumTo` adapter unit using `total += i`.
