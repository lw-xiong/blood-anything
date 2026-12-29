### fix: keep non-returning Python if statements separate from a trailing return

- The `elif`-chain folding rule folded any trailing `if` followed by `return` into an `else` expression branch, so `if total > 100: total = 0` followed by `return total` failed with "unsupported branch body"; folding now requires the `if` body to terminate (return or raise).
- Covered by a drafted and gated `capped(xs)` function with a mid-function assignment `if`.
