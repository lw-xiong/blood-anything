### fix: show process startup in bench results

- `bench` compares whole processes, so for small functions the speedup mostly reflects interpreter startup. Only the JSON output said so. The text output now says the speedup includes startup.
- Python and Node benchmarks also time a run that loads the module without calling the function, reported as `original_startup_ms` (`null` for adapters). `speedup` is calculated as before.
- Covered by tests for the text output and the new JSON field.
