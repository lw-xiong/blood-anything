### improvement: draft Python dict keys() and values() calls

- Map method calls now translate `m.keys()` to a `list<str>` and `m.values()` to `list<T>` for scalar `T`, so `for v in m.values()` and `for k in m.keys()` loops draft; order-sensitive accumulations still rely on the gate since Blood map order is unspecified.
- Covered by drafted and gated `long_keys` and `sum_values` functions.
