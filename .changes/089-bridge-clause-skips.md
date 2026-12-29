### fix: skip signatures with needs or fails clauses when bridging

- A ported function declaring `needs { ... }` or `fails { ... }` compiled into a bridge wrapper that could not satisfy the clause, failing the whole library build; `bridge` now skips such units with a reason.
- Covered by a test bridging a `needs`-declaring function and checking the JSON skipped reason.
