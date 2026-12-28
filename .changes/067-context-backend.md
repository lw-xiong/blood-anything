### improvement: context units report their backend

- `context` and its MCP tool now list each unit's `backend`, and the CLI prints the shared `context_payload` result instead of a duplicate builder.
- Covered by a test asserting the backend field and CLI/API payload equality.
