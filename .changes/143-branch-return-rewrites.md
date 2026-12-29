### fix: reuse block return rewrites inside if/else branches

- `PyTranslator.branch` translated a branch `return` through `expr` directly, so guarded returns like `if len(xs) == 0: return 0; return sum(xs)` failed with `unsupported call sum` even though top-level returns drafted; branch returns now go through `block`, joining statement lines when the rewrite emits multiple statements.
- Covered by a drafted and gated `sum_or_zero` function whose fallback return is `sum(xs)`.
