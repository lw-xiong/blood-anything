### feat: draft Python str.split calls

- `text.split(sep)` on a string now drafts as `std.text.split(text, sep)` returning `list<str>`, usable in returns, `len(...)` and loops.
- Covered by drafted and gated `parts` and `count_parts` functions.
