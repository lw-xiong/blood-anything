### fix: draft Python parameter reassignment through a local shadow copy

- Python drafts that reassigned a scalar parameter emitted `n = n - 1` against the read-borrow parameter, which Blood rejected with `cannot_mutate_immutable_borrow`; the draft now prepends `let n = n` for reassigned scalar parameters and skips functions that reassign non-scalar parameters.
- Covered by a drafted and gated `count_down(n)` and an assertion that reassigning a `str` parameter raises `UnsupportedDraft`.
