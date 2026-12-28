### improvement: support scalar tuple arguments and returns in adapters

- `generic_type_supported` accepts `tuple<...>` of scalar elements, adapter responses that are JSON arrays are read as tuples when the declared return type is a tuple, and generated stubs and tests render tuple arguments and tuple equality.
- Covered by an adapter exposing `app:swap(pair: tuple<i64, str>) -> tuple<i64, str>` that records and gates.
