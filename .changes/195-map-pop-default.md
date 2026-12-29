### feat: draft Python dict.pop(k, default)

- Local `out.pop(k, default)` on `map<str, T>` now drafts as `out.take_or(k, default)` returning `T` while removing the key, cloning non-constant string defaults; map parameters and single-argument `pop` stay skipped.
- Covered by drafted and gated `pop_default` and `pop_str` functions.
