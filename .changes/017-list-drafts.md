### feat: Python list builder drafts

- `draft` supports Python functions returning `list<T>`, list literals, `list.append(...)`, list indexing with `i64` indices, and clones borrowed `str`/`Vec<T>` parameters on return.
- Empty list initializers use the function's declared return list type.
