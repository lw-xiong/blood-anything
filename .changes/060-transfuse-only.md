### improvement: transfuse --only records a single unit

- `transfuse --only module:func` limits recording to one unit key across Python, JavaScript/TypeScript and adapters, and never prunes other recorded units.
- Covered by a test that records one of two functions, refreshes with `--only`, then records the rest without dropping state.
