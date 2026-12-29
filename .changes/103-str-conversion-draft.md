### improvement: draft Python str(i64) conversion

- Python drafts translate `str(n)` for integer values into Blood interpolation (`"${n}"`), both standalone and inside string concatenation or f-string chunks.
- Non-integer `str()` arguments (floats and booleans format differently) report an unsupported reason. Covered by drafted and gated `label` and `plain` functions.
