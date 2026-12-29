### improvement: draft Rust break and continue statements

- `RustParser` rejected `break;` and `continue;` inside loops (`unsupported Rust statement`); they now parse as Blood loop `break`/`continue`, matching the Go, JavaScript/TypeScript and Python translators.
- Covered by a drafted and gated `first_pos` adapter unit using both `continue` and `break`.
