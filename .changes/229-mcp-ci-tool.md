### feat: expose ci through the MCP server

- The MCP server now advertises a `ci` tool returning the GitHub Actions workflow text or writing `.github/workflows/blood-anything.yml` when `write` is true (`force` overwrites).
