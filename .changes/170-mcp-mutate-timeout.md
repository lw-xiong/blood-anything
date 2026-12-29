### fix: forward timeout in the MCP mutate tool

- The MCP `mutate` schema now exposes `timeout` and the handler passes it to `cmd_mutate`; previously the tool always used the CLI default 120s and could not shorten or extend mutation runs.
- Covered by calling `mutate` with `timeout: 0.001` and checking the timed-out error result plus the schema property.
