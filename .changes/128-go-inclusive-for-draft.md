### improvement: draft Go C-style for loops with `<=`

- The Go parser accepted only `i < stop` in `for i := ...; i < stop; i++`; `<=` now drafts with a `stop + 1` range bound, matching the JavaScript/TypeScript fix.
- Covered by a drafted and gated `SumTo` adapter unit with recorded cases.
