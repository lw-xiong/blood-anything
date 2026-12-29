### improvement: draft JavaScript and TypeScript else-if chains

- The JS/TS parser handled only a single `else` block (`else if` failed expecting `{`); `if` parsing moved into an `if_statement` helper that recurses for `else if`, so chains of any length draft as nested Blood `if` expressions.
- Covered by a drafted and gated `grade(n)` function with two `else if` branches and an `else`.
