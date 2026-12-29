### improvement: draft Python parallel scalar tuple assignments

- Python drafts now translate `a, b = expr1, expr2` for scalar local or parameter targets by evaluating each right side into a unique temporary, then assigning targets in order (so `a, b = b, a` swaps correctly); reassigned parameters are detected through tuple targets and receive `let` shadows.
- Covered by drafted and gated `swap_add` and `swap_pair` functions.
