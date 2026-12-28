### feat: record Python keyword-only parameters

- Python recorder now accepts keyword-only parameters, calling originals with keyword arguments while storing positional cases for Blood replay.
- Held-out type inference reuses stored list/map argument types when a generated case contains an empty collection.
