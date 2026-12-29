### feat: record variadic parameters and default omitted calls

- Python recorder captures `*args` as `Vec<T>` and `**kwargs` as `Map<str, T>`.
- Defaulted parameters emit omitted-argument cases; Blood stubs and drafts preserve default values.
