### improvement: draft Python sorted() with reverse keyword

- `sorted(xs)` return drafts now accept `reverse=True` (clone, sort, reverse) and `reverse=False` (clone, sort), while other keywords keep skipping the unit.
- Covered by drafted and gated `descending` (reverse) and `ascending` (explicit false) functions.
