### fix: MCP tool failures return error results instead of exiting the server

- `tools/call` now catches `SystemExit` and unexpected exceptions from `mcp_tool_call`, returning an `isError` result with the message so one failing call (for example `context` on a project with no state) no longer terminates the stdio server.
- Covered by a test calling `context` without state and an unknown tool name.
