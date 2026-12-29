### improvement: draft Python min and max list returns for string lists

- `min(xs)`/`max(xs)` return drafts now also cover `list<str>` returning `str`, initializing the best value with `.clone()` and cloning updates.
- Covered by drafted and gated guarded `longest` and `shortest` functions.
