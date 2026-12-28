### feat: Python list recording, Go drafts and stub markers

- Python one-level homogeneous scalar lists (`list[int]`, `list[str]`, `list[bool]`, `list[float]`) record, replay, fuzz and gate as Blood `Vec<T>`, with empty-list type resolution from annotations.
- `draft` translates simple Go adapter functions (`func Name(a, b int64) int64` with arithmetic, comparisons, booleans, local variables and early-return `if` blocks) using a Go parser feeding the shared translator.
- Generated stubs carry a `// stub` marker so constant implementations matching the placeholder value are treated as ported; stub detection and docs updated.
- Fixed held-out recording backend detection for `.ts` and `.mts` units.
