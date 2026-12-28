### feat: Blood contracts command

- Added `contracts`: reads `.blood-anything/contracts.json`, applies `requires` and `ensures` clauses to ported function signatures in `blood/port.blood`, skips units with recorded exceptions, and is safe to rerun.
- `extract_function` now skips contract `ensures { ... }` braces when locating function bodies, so ports with contracts still pass stubs, drafts and gates.
