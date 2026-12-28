### improvement: infer unannotated Python map parameters

- Fallback recording now tries scalar, list and map types, including mixed two-argument combinations, so unannotated functions taking dictionaries can be recorded and gated.
- Type inference keeps searching until at least two successful cases, avoiding false picks from trivial one-shot outputs.
