### improvement: split monolith into the blood_anything_lib package
- Move constants, compiler, state, discovery, language parsers/translators, recorders, gate, command handlers, and CLI into focused modules under `blood_anything_lib/`.
- Keep `blood_anything.py` as a thin compatibility facade and CLI entry, preserving test imports and `blood_anything.blood_bin` monkeypatching.
- Move shared Go type helpers, scratch utilities, and gate contract helpers into lower-level modules to remove import cycles.
- Update standalone zipapp build, packaging metadata, CI compileall path, and release version source; full suite green on the split package.

