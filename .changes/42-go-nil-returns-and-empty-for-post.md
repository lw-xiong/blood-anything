### feat: draft nil returns in non-tail branches and Go for loops with empty post
- Lower `return nil` for list/map return types inside imperative if/loop bodies (`stmt_lines`), matching the existing tail-return path; `Vec.new<T>()` / `Map.new<str, T>()` are emitted.
- Draft C-style `for init; cond; { ... }` loops with an omitted post statement as init + `while cond` (safe for `continue` since the empty post is a no-op).
