### improvement: draft Python string membership tests

- Python drafts now translate `needle in text` and `needle not in text` for string operands into Blood `text.contains(needle)` (negated for `not in`).
- Covered by drafted and gated `has_text` and `lacks_z` functions.
