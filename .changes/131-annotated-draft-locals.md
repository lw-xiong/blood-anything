### fix: annotate new draft locals with their Blood type

- Draft locals such as `unused = 0` emitted `let unused = 0`; Blood left the integer literal's type variable open when the local was never used (`untyped_literal`). New locals now emit `let unused: i64 = 0` using the translator's inferred type.
- Covered by a drafted and gated `keep(a)` function declaring unused integer and string locals.
