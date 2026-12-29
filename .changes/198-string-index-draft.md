### feat: draft guarded Python str.index calls

- `text.index(needle)` now drafts as `(std.text.find(text, needle) ?? 0u64).to_i64()`, with the fallback unreachable when the source function guards the needle with `in`; unguarded functions keep their recorded `ValueError` and are skipped.
- Covered by a drafted and gated `index_or_neg` function.
