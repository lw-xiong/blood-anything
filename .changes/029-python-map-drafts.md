### feat: draft Python map operations

- Python drafts now translate `dict[str, int|float|bool]` literals on return into `Map.new<str, T>()` plus `insert` statements, including empty map returns from the recorded type.
- Python drafts translate `m.get(key, default)` on map arguments into Blood `Map.get` with `?? default`.
- Drafted map lookups, builders and empty-map units gate against recordings and held-out cases.
