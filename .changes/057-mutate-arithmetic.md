### improvement: mutate multiplicative and modulo operators

- `mutate` now also flips `*` to `/`, `/` to `*` and `%` to `*` alongside the existing comparison, logical and additive pairs.
- Covered by a candidate-listing test and a gated multiply unit whose mutant is killed.
