### feat: structured Python values, dependency-aware drafting and capability matrix

- Normalize dataclasses, sets/frozensets, bytes, enums and NewType annotations to Blood maps/lists; extend `type_from_annotation`.
- Draft Python dependencies: inline private helper functions, call public helper Blood functions, substitute scalar module constants, and report exact unresolved dependencies.
- Add `matrix` command, `scripts/generate_status.py`, `docs/STATUS.md`, JS corpus fixture and corpus test; gate corpus in CI.
- Add structured/dependency/capability tests and roadmap updates.
