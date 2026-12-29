### feat: include tool_version in doctor JSON

- `blood-anything doctor --json` now emits the CLI's own `tool_version` alongside the Blood compiler `version`, so agent callers can record which blood-anything produced a state file.
