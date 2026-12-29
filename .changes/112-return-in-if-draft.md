### improvement: draft Python return statements inside loop and if branches

- Python drafts rejected `return` inside a loop or statement `if` body ("unsupported loop statement"/"unsupported return placement"), so early-exit search functions were skipped; `stmt_lines` now translates `return <value>` with the return-type and ownership checks used by final returns.
- Covered by drafted and gated `any_positive` and `first_found` functions.
