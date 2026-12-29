### improvement: draft JavaScript C-style for loops with `<=`

- The JS/TS parser accepted only `i < stop` in `for (let i = ...; i < stop; i++)`; `<=` now drafts with a `stop + 1` range bound.
- Covered by a drafted and gated `sumTo(n)` function.
