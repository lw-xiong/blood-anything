### improvement: draft Go range loops over JSON object keys
- Translate `for k := range m` on Go JSON map values into iteration over object keys via `std.json.Value.Object` matching.
- Keeps key filtering and accumulation logic working for model-lock key listings.

