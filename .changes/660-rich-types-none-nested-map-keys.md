### feat: support None, nested collections and non-string map keys

- Python recorder/type renderer handle `Option<T>`, nested `Vec`/`Map`, and `map<i64/bool, T>` with typed literals and held-out generation.
