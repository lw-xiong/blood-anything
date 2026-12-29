### improvement: accept unit selection in the MCP bridge tool

- The MCP `bridge` tool schema now exposes optional `unit`, forwarded to `bridge --unit` like the CLI (previously the handler ignored unit selection entirely).
- Covered by listing the tool schema and calling `bridge` with an unknown unit, asserting the `unknown unit` error.
