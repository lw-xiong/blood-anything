### feat: draft string-valued Python maps

- Python drafts now handle `dict[str, str]` returns, including empty maps and string keys/values cloned when needed, plus `m.get(key, default)` with string defaults.
- Covered string map lookups, builders and empty returns through draft and gate.
