### fix: skip negative constant list indexes in Python drafts

- `xs[-1]` drafted as an unsigned index conversion that would trap at runtime; constant negative list indexes (literal `-N` or unary minus on a literal) now skip the unit with reason `negative list index` instead of emitting a trapping draft.
- Covered by a drafted guard function that indexes `xs[-1]` only when non-empty.
