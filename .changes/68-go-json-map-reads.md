### improvement: draft Go JSON map reads and type assertions
- Support `map[string]any` JSON values, map subscript reads, two-value map lookups, and `.(string)`, `.(bool)`, `.(float64)`, `.(int64)`, `.(map[string]any)` type assertions.
- Translate to `std.json.Value.get` plus `as_*`/`is_*` checks so Go `(value, ok)` tuples preserve assertion success.
- Unlocks read-only JSON map functions; map mutation and serialization remain unsupported.

