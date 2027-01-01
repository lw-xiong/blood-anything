### fix: track Go block lexical scopes when declaring translated locals
- Snapshot declared variables and types around nested statement blocks.
- Declare locals with `let` when first assigned in a sibling or inner block, and reopen new block-scoped variables instead of emitting assignments to unavailable outer names.

