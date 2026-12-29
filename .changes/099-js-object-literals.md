### improvement: draft JavaScript and TypeScript object-literal map returns

- The JS/TS parser accepts `{ key: value }` object literals and lowers returns of them to Blood `Map.new<str, T>()` plus `out.insert(...)` entries, with string or identifier keys.
- Covered by a drafted and gated `wrap(n): Record<string, number>` returning `{ value: n }`.
