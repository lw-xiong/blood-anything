# Roadmap

Blood Anything supports twelve built-in backends — Python, JavaScript, TypeScript, Go, C, C++, Rust, Ruby, Java, Bash, Lua and Perl — plus a JSON adapter protocol for other languages. It records functions with edge-case inputs and exceptions, regenerates replay tests, runs held-out gates, drafts supported functions into Blood, and bridges scalar and selected list/map signatures to Python and C/C++ hosts.

## Next

- [x] Record class constructors with required arguments and capture instance state transitions.
- [x] Support runtime `None` values and `None` defaults, nested collections and non-string map keys.
- [x] Record variadic parameters and test default values as omitted calls (`*args`, `**kwargs`, Blood default params).
- [x] Bridge map and string-list signatures; generated Python, C, Rust and Go host bindings.
- [x] Record state mutations and file side effects for functions that are not pure (`state_transitions`, `file_effects`).
- Extend drafts for string APIs, collection operations and control flow across Go, Java, C++, Rust, Ruby, Lua and Perl.

## Later

- [x] WebAssembly target checks in `gate` and `upgrade` (`--wasm`, MCP `wasm`).
- [x] Package-manager distribution manifests: PyPI publish workflow, Homebrew formula and npm wrapper (`packaging/`, `docs/packaging.md`).
- More built-in language backends where a reliable recording harness can be verified in CI.
- [x] Richer CI recipes and editor/agent integrations built on `status --agent`, `snippet` and MCP (`docs/integrations.md`, `examples/integrations/`).

Have a use case that is not listed? Open an issue and describe the project.
