### improvement: bridge C ABI string-keyed map arguments

- `bridge` now accepts `map<str, i64>`, `map<str, f64>` and `map<str, bool>` arguments: the C ABI receives flat UTF-8 key bytes, a `u64` key-length slice and a value slice, and the wrapper inserts each entry into a Blood `Map`; the Python ctypes wrapper packs dict items in order.
- Covered by a bridged `get_price(prices: dict[str, int], key: str, default: int)` called from Python with hits, misses and an empty-string key.
