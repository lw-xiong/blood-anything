### improvement: draft Go struct JSON decoding reads
- Parse inline Go `struct { ... }` declarations with `json` tags, including nested structs, and translate them to `std.json.Value` values.
- Support `json.Unmarshal` into local struct/map/any variables and rewrite struct field reads through `std.json.Value.get` / `as_str` / `as_bool` / `as_i64` / `as_f64` with Go zero defaults.
- Unlocks flat and nested JSON-reading units; pointer fields, map mutation and type assertions remain unsupported.

