### improvement: draft JavaScript and TypeScript String() and Number() casts

- The JS/TS parser now lowers `String(n)` to `str(n)` (draftable for integer values, including inside string concatenation) and `Number(x)` to its numeric argument (identity for numeric inputs; non-numeric return mismatches stay skipped).
- Covered by drafted and gated `tag(n)` and `id(x)` functions.
