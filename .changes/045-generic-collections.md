### feat: generic adapters support list and map signatures

- Adapter protocol now accepts one-level scalar `list<T>` and `map<str, T>` argument/return types, normalizing empty collection results against declared return types.
- Added an end-to-end generic adapter test with `list<i64>` and `map<str, i64>` units through preparation, recording, held-out checks and gate.
