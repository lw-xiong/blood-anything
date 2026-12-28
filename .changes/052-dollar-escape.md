### fix: escape dollar signs in generated Blood string literals

- Recorded strings containing `$` were emitted verbatim, so Blood treated `$5` or `${x}` as interpolation in generated tests and expected values. `blood_literal` now escapes `$` as `$$`.
- Covered by a unit assertion and a gated `echo` unit fed `$`-containing inputs.
