### feat: support Go closure early returns and nested map constant lookups
- Rewrite closure early returns in conditionals to result assignment.
- Distinguish nested map constants from struct tables and fix nested map fallback types.
- Preserve return statements in terminal single-branch if blocks.

