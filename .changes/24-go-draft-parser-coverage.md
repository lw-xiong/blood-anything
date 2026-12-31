### feat: expand Go draft parser coverage
- Parse postfix selectors, calls and indexes, so nested calls, receiver methods and in-module function calls draft instead of stopping at the first unsupported token.
- Translate `switch` statements (tag and tagless), `if`/`switch` init statements, multi-target assignments and swaps, `for range n`, and nested slice literals (`[]T{...}`).
- Map `slices.Contains`/`Sort`/`Clone`, whitespace `strings.TrimRight`/`TrimLeft`, and accept hex, exponent and underscore numeric literals plus newlines inside calls and brackets.
- Resolve in-module recorded function calls and literal `const`/`var` values from the same package directory when drafting.
