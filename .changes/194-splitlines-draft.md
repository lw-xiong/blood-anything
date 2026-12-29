### feat: draft Python str.splitlines calls

- `text.splitlines()` now drafts as `std.text.lines(text)` returning `list<str>`, including trailing-newline, empty-string, lone-newline and CRLF cases verified by the gate.
- Covered by drafted and gated `lines_of` and `count_lines` functions.
