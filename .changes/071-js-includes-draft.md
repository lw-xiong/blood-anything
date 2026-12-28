### improvement: draft JavaScript and TypeScript array includes

- The JS/TS parser maps `xs.includes(x)` to a list `.contains(x)` call, which the translator lowers to Blood `.contains(...)` (cloning string elements for `list<str>`).
- Covered by drafted and gated TypeScript `has` and negated `missing` functions over `number[]` and `Array<string>`.
