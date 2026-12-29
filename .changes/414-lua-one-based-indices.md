### fix: translate Lua one-based indices in drafts

- Lua drafts shift `xs[1]`/`xs[N]` indices to zero-based Blood list indices (`xs[0]`/`xs[N-1]`), so list functions with first-element access draft and gate.
