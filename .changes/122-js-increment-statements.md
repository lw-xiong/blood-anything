### improvement: draft JavaScript and TypeScript increment and decrement statements

- The JS/TS statement parser now accepts `i++;` and `i--;` as `+= 1`/`-= 1`, so `while` loops that advance a counter inline draft and gate instead of failing with "unsupported JS statement".
- Covered by drafted and gated `countWhile` and `countDown` functions.
