### improvement: draft Python map key iteration

- `for k in m:` over a `map<str, T>` now drafts as `for k in m.keys()`, so key-only loops and `m.get(k, default)` bodies translate.
- Covered by drafted and gated `key_total` and `key_count` functions.
