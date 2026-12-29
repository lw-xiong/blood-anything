### improvement: draft Python list.copy calls

- `xs.copy()` on a list expression now drafts as `xs.clone()` with the same list type, for integer and string lists.
- Covered by drafted and gated `dup` and `dup_names` functions.
