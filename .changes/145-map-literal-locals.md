### improvement: draft Python dict literal assignments to locals

- `d = {"a": x, "b": 2}` in a Python draft failed (`unsupported expression Dict`); local dict literals now emit `let d = Map.new<str, T>()` plus `d.insert(...)` lines with the same key/value type checks and string cloning as returned dict literals.
- Covered by drafted and gated `build` and `named` functions returning the local map.
