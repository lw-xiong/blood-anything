### feat: draft unlimited Python str.rsplit calls

- `text.rsplit(sep)` and no-arg `text.rsplit()` now draft as `std.text.split`/`std.text.split_whitespace`, matching Python when no maxsplit is given; rsplit with maxsplit stays skipped.
- Covered by drafted and gated `rparts` and `rwords` functions.
