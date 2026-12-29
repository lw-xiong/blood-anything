### improvement: draft Go break and continue statements

- The Go parser rejected `break` and `continue` inside loops (`unsupported Go statement`); they now parse as Blood loop `break`/`continue`, matching the JavaScript/TypeScript and Python draft translators.
- Covered by a drafted and gated `FirstPos` adapter unit using both `continue` and `break`.
