### feat: draft Python list literal concatenation with a list value

- `[head] + xs` where the right side is a list name now drafts as `let out = Vec.new<T>()`, one push per literal element (cloning non-constant strings), a loop over the right list pushing each item, and `out`.
- Covered by drafted and gated `prepend` and `wrap_names` functions.
