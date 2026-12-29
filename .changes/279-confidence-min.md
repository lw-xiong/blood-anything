### feat: enforce minimum confidence with --min

- `confidence --min unverified|partial|gated` adds `required_level`/`meets_minimum` to JSON output and exits 1 when the project is below the requirement.
