### feat: draft Python sorted(reverse=True) assignments

- `ys = sorted(xs, reverse=True)` and reassigning an existing local now draft with `reverse=True`/`reverse=False` keywords, emitting `.reverse()` after the sort; other keywords raise an unsupported draft.
- Covered by drafted and gated `sort_desc` and `rewrite_desc` functions.
