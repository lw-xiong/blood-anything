### improvement: expose upgrade over MCP

- The MCP server lists an `upgrade` tool wrapping `blood-anything upgrade --json`, accepting optional `repair`, `timeout`, `held_out` and `seed` arguments and returning the compatibility report.
- Covered by a test listing the tool and calling it on a stub migration, checking the JSON report and error flag.
