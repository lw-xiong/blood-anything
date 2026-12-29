### feat: draft Go indexed range loops

- Go `for i, x := range xs` now drafts as an enumerated loop over the slice and `for i := range xs` as an index loop over `len(xs)`; the existing discard form `for _, x := range xs` is unchanged.
- Covered by drafted and gated `IndexSum` and `IndexOnly` adapter units with recorded cases.
