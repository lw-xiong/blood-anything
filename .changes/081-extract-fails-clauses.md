### fix: locate function bodies past fails and needs clauses

- `function_body_index` only skipped `ensures { ... }` clauses before the opening brace, so functions typed `fails { PortError }` (or `needs { ... }`) were extracted as just their signature header; stub detection, drafting, contracts and diagnostics then misread them.
- Now all braced signature clauses (`ensures`, `fails`, `needs`) are skipped. Covered by a test extracting a failing function and a needing function.
