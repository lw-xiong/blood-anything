### improvement: draft Go condition-only for loops

- Go's `for i <= n { ... }` form failed with `unsupported Go for loop` because only `for i := start; cond; post` was parsed; after a non-`:=` first token the parser rewinds and translates `for cond { ... }` as a Blood `while` loop.
- Covered by a drafted and gated `SumTo` adapter unit using a condition-only loop.
