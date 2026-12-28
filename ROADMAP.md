# Roadmap

Blood Anything 0.2.0 covers Python and JavaScript functions with scalar arguments and scalar return values, including recorded exceptions and held-out gate checks.

## Next

- Record class methods and constructors.
- Support lists, maps, tuples, and optional values as arguments and returns.
- Record keyword-only and variadic parameters; test default values as omitted calls.
- Generate a C ABI or subprocess wrapper so the Blood port can replace the original function in place.
- Record state mutations and file side effects for functions that are not pure.

## Later

- Built-in adapters for TypeScript, Go and Rust.
- Drafts for more source languages and complex functions.
- MCP server over `context`, `scan`, and `gate --json`.
- Benchmarks and WebAssembly target checks.
- Package-manager distribution (PyPI).

Have a use case that is not listed? Open an issue and describe the project.
