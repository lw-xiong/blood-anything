### improvement: draft Go `map[string]struct{}` set literals
- Parse `struct{}` map value types and empty struct sentinel values as `map[str, bool]` sets, including empty set initialization.

