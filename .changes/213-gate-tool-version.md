### feat: include tool_version in gate JSON report

- `gate --json` (and `fuzz --json`, which reuses the gate report) now emits `tool_version` alongside pass status, schema, stale/unported lists, seed and test counts.
