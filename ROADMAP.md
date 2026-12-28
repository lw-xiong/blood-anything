# Roadmap

Blood Anything covers Python, JavaScript, TypeScript, Go, Rust and C adapter functions with scalar arguments and returns, one-level homogeneous Python scalar lists (`Vec<T>`) and string-keyed scalar dicts (`Map<str, T>`), recorded exceptions, held-out gate checks, mutation testing, drafts and a C ABI bridge with a Python ctypes wrapper.

## Next

- Record class constructors with arguments and capture instance state transitions.
- Support optional values, default parameters, nested collections and non-string map keys.
- Record variadic parameters and test default values as omitted calls.
- Bridge map and string list signatures; add generated bindings for more host languages.
- Record state mutations and file side effects for functions that are not pure.
- Expand the permanent regression corpus and add generated host bindings beyond C/C++.

## Later

- Built-in adapters for Go and Rust.
- Drafts for string APIs and complex control flow.
- WebAssembly target checks.
- Package-manager distribution (PyPI).

Have a use case that is not listed? Open an issue and describe the project.
