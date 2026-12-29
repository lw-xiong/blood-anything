### improvement: coverage fail_under over MCP

- The MCP `coverage` tool schema now exposes optional `fail_under` (percent) and forwards it to `cmd_coverage`, so a below-threshold report returns an error result like the CLI.
- Covered by calling coverage through MCP with `fail_under: 101` and checking the parsed report and error flag.
