### improvement: draft JavaScript array literals, indexing and push

- The JS/TS draft parser accepts `[...]` array literals, `xs[i]` indexing and `xs.push(x)` statements (and `.push` in expression position), lowering them to Blood list literals, typed index access and `.push(...)`.
- Constant list indexes now emit `0u64`-style literals instead of `.to_u64()` on an untyped literal, which Blood rejected.
- Covered by drafted and gated `doubled` (loop builder) and `head` (index) functions; the Python list-builder test still passes.
