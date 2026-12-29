### fix: record zero-argument JavaScript functions

- `record_js_units` treated an empty recorded argument-type list as missing (`not raw_types`), rejecting every zero-argument function as "mixed argument types"; it now only rejects `None`, so `export function answer() { return 42; }` records and gates.
- Covered by a zero-argument JavaScript function recording and gating through a handwritten Blood port.
