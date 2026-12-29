### fix: check string ports against non-ASCII text

- Default `str` samples now include `Hello World` and `Café`, and held-out and fuzz strings include a few non-ASCII letters. Previously every generated string was ASCII, so an ASCII-only port could pass `gate` and `fuzz` while disagreeing with the original.
- Drafted Python `len(text)`, `text.count("")`, `text.find(needle)` and `text.index(needle)`, and JavaScript/TypeScript `text.length`, now count characters with `std.text.char_count` instead of UTF-8 bytes.
- `examples/demo` had this problem: its `slugify` port turned `Café Crème` into `caf-cr-me` where Python returns `café-crème`. The port now handles Unicode letters.
- Covered by drafted and gated `size`, `gaps`, `where` and `at` functions, and a gate test that rejects an ASCII-only `upper` port.
