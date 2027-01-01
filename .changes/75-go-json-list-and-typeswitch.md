### improvement: draft Go JSON struct slices and type switches
- Parse inline `[]struct { ... }` JSON variables and range over JSON arrays with element struct field access.
- Support `switch v := jsonValue.(type)` on strings, booleans, numbers and JSON objects/arrays, lowering cases to typed value extraction and tests.
- Add JSON `len` support for array-sized allocations and guards.

