### improvement: map TypeScript list annotations to sampling hints

- `ts_type_hints` now maps `number[]`, `string[]`, `boolean[]`, `Array<T>` and `ReadonlyArray<T>` to the matching `list<T>` hint, so typed TypeScript list parameters get typed samples and mixed list/scalar signatures are inferred correctly.
- Covered by a TypeScript module with `number[]`/`Array<string>` parameters that records, drafts and gates.
