### feat: draft Python dict.update(other) calls

- `out.update(other)` where `other` is a map of the same type now drafts as a loop over `other.entries()`, inserting cloned keys (and cloned values for `str` maps); dict-literal updates and mismatched types keep prior behavior.
- Covered by drafted and gated `merged` and `merged_names` functions.
