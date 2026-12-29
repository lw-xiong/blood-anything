### improvement: bridge C ABI string-list arguments

- `bridge` now accepts `list<str>` arguments: the C ABI receives a flat UTF-8 `[u8]` slice plus a `[u64]` length slice per string, and the generated wrapper rebuilds a `Vec<str>`; the Python ctypes wrapper joins and splits the buffers for callers.
- String-list returns, maps and recorded errors remain skipped with reasons. Covered by a gated `total_len(parts: list[str])` bridge called from Python for normal, empty and empty-string inputs.
