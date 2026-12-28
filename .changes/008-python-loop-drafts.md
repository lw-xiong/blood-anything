### feat: Python loop drafts

- `draft` now translates Python `for` loops over `range(...)` and scalar Python lists, assignment/augmented-assignment and `if`/`else` bodies inside loops, `break`/`continue`, list `len()`, and loop-local typing.
- Shared translator types are restored after each loop body; list parameters and returns emit Blood `Vec<T>` signatures.
