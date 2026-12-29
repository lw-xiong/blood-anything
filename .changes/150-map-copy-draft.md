### improvement: draft Python dict.copy calls

- `m.copy()` on a map expression now drafts as `m.clone()` with the same map type, so copies of `map<str, i64>` and `map<str, str>` locals draft.
- Covered by drafted and gated `dup_map` and `dup_names` functions.
