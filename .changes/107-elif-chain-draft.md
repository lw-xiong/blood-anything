### improvement: draft Python elif chains with a final return

- Python drafts previously failed on `if/elif` chains without an `else` followed by a final `return` ("unsupported loop statement"); the block builder now folds the trailing `if`/`return`/`raise` statements into the `else` branch when the existing `else` does not terminate.
- Covered by a drafted and gated `band(n)` function with `n < 0` / `n == 0` branches and a fallback `return 1`.
