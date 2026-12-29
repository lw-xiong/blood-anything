### feat: add diff command for recorded-case replay

- `blood-anything diff <project> [--json]` replays only recorded cases against the port, reports failures and diagnostics, exits 1 on differences and restores the original state file so gate history is not changed.
