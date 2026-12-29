### feat: draft Python str.split with maxsplit

- `text.split(sep, maxsplit)` now drafts using `std.text.splitn(text, sep, maxsplit + 1)` for constant non-negative maxsplit, `std.text.split` for constant negative maxsplit, and a runtime `if maxsplit < 0` branch for `i64` variables.
- Covered by drafted and gated `head_two`, `unlimited` and `limited` functions.
