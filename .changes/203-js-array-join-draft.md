### feat: draft JavaScript array join calls

- `parts.join(sep)` in JavaScript/TypeScript now translates to the string-join draft path (`std.text.join(parts, sep)`), accepting one separator argument; other arities stay skipped.
- Covered by drafted and gated `joinWords` and `joinComma` TypeScript functions.
