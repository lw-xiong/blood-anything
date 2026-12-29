### improvement: draft --only module:func and MCP draft arguments

- `draft` accepts `--only KEY` to draft a single unit and fails clearly on an unknown key; the MCP `draft` tool accepts `only` and `dry_run`.
- README FAQ bridge answer now lists the full bridged type set.
- Covered by a test drafting one of two functions in dry-run mode and checking the unknown-key error.
