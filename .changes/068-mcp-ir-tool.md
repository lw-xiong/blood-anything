### improvement: expose the migration IR over MCP

- The MCP server now lists an `ir` tool returning the same JSON as `blood-anything ir`; docs and tool lists mention it, and the MCP section also names the previously omitted bridge, contracts and fuzz tools.
- Covered by a test that transfuses a project, lists tools, calls `ir` and checks the payload.
