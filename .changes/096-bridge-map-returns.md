### improvement: bridge C ABI string-keyed map returns

- `bridge` now exports functions returning `map<str, i64>`, `map<str, f64>` and `map<str, bool>`: the wrapper iterates `Map.entries()` into caller-supplied key-byte, key-length and value buffers, returning the entry count or the negated combined requirement for retry.
- Covered by a bridged `add_fee(prices: dict[str, int], fee: int) -> dict[str, int]` with hits, empty maps, empty keys and a 300-byte key.
