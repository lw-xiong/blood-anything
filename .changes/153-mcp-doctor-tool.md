### improvement: expose doctor over MCP

- The MCP server lists a `doctor` tool that returns the same JSON report as `blood-anything doctor --json` without requiring a project argument; the tool dispatch handles it before the shared project check.
- Covered by listing the tool and calling it with empty arguments, parsing the compiler report.
