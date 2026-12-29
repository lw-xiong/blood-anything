### feat: draft Python no-argument str.split

- `text.split()` now drafts as `std.text.split_whitespace(text)`, matching Python's whitespace-collapsing split for the recorded cases.
- Covered by drafted and gated `words` and `word_count` functions.
