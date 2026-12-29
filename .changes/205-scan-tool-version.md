### feat: include tool_version in scan JSON

- `blood-anything scan --json` now emits `tool_version` alongside `project`, `units` and `adapter` so callers can pair scan output with the CLI release that produced it.
