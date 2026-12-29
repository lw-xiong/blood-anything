### improvement: record Optional-annotated Python parameters as their inner type

- `type_from_annotation` unwraps `typing.Optional[T]`, `Union[T, None]` and `T | None` to `T`, so functions with optional annotations record, draft and gate on the non-None values they are likely to see.
- Runtime `None` values remain skipped; docs state the limit.
