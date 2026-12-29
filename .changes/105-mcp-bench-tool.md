### improvement: expose bench over MCP

- The MCP server lists a `bench` tool wrapping `blood-anything bench --json` with optional `unit`, `runs`, `timeout` and `all` arguments.
- Covered by a test benching a ported unit through the MCP handler.
