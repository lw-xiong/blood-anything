### improvement: draft Python dict items() iteration

- `for k, v in m.items():` over a `map<str, T>` now drafts as a loop over `m.entries()` binding `k = entry.0` and `v = entry.1` with the recorded key/value types.
- Covered by drafted and gated `sum_pairs` and `count_long` functions.
