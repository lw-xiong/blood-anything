### fix: record nil Go slice and map results as empty collections
- Normalize Go `null` results for `list<T>` / `map<str, T>` return types to empty collections so functions returning nil slices/maps can be recorded and gated.
- Keeps scalar nil handling unchanged (still rejected).

