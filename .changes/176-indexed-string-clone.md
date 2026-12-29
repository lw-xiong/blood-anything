### fix: clone indexed string elements in Python drafts

- `parts[0]` on a `list<str>` drafted as a bare index expression, which Blood rejected with `view_escapes: borrowed view` when returned or kept; list subscripting with a string element type now emits `(list[idx].clone())`.
- Covered by drafted and gated `first_word` and guarded `second` functions.
