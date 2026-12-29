### improvement: draft Python functions with explicit raise statements

- `PyTranslator` now renders `fail PortError.Failed { kind: "Kind" }` for `raise Kind(...)` statements, adds `fails { PortError }` to drafted headers when the unit recorded errors, and `draft_unit` only accepts exception-bearing functions when every recorded kind appears in an explicit raise.
- Covered by a drafted and gated `classify` function raising `ValueError` and `ZeroDivisionError`.
