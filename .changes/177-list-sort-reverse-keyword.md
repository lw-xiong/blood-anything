### feat: draft Python list.sort(reverse=True)

- `out.sort(reverse=True)` now drafts as `out.sort()` followed by `out.reverse()` for `i64` and `str` element lists; `reverse=False` keeps a single sort and other keywords stay skipped.
- Covered by a drafted and gated `desc_inplace` function.
