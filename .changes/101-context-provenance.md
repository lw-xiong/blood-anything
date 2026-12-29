### improvement: expose compiler and last gate provenance in context

- `context` (CLI and MCP) now includes the recorded `compiler` block and `last_gate` summary next to schema, mode and units so agents can see migration freshness without opening state.
- Covered by key assertions in the context payload test.
