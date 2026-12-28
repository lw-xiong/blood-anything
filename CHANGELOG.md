# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.5] - 2026-12-29

### feat: Blood contracts command

- Added `contracts`: reads `.blood-anything/contracts.json`, applies `requires` and `ensures` clauses to ported function signatures in `blood/port.blood`, skips units with recorded exceptions, and is safe to rerun.
- `extract_function` now skips contract `ensures { ... }` braces when locating function bodies, so ports with contracts still pass stubs, drafts and gates.


## [0.2.4] - 2026-12-29

### feat: mixed JavaScript/TypeScript argument types

- JavaScript recording now supports mixed argument types per position, tries mixed-type sample groups when homogeneous types fail, and promotes mixed int/float numeric returns to `f64`.
- TypeScript parameter annotations (number/string/boolean) are parsed as sampling hints before generic sampling.
- `bleed --unit` and `doctor` handle TypeScript files and report native type-stripping support.


## [0.2.3] - 2026-12-29

### feat: C ABI bridge and TypeScript support

- Added `bridge`: collects ported scalar and boolean functions, writes `blood/bridge.blood` with `@export` C ABI wrappers, updates `package.blood` `ffi.symbols`, builds a shared library with `blood build --emit cdylib --emit-header`, and writes `.blood-anything/bridge.py` (ctypes wrapper raising `BloodTrapError` on traps). Exposed as an MCP tool too.
- TypeScript `.ts` and `.mts` modules are discovered, scanned, recorded, drafted and gated through the JavaScript backend using Node native type stripping; draft parsing strips TypeScript parameter and return annotations.

### feat: Python list recording, Go drafts and stub markers

- Python one-level homogeneous scalar lists (`list[int]`, `list[str]`, `list[bool]`, `list[float]`) record, replay, fuzz and gate as Blood `Vec<T>`, with empty-list type resolution from annotations.
- `draft` translates simple Go adapter functions (`func Name(a, b int64) int64` with arithmetic, comparisons, booleans, local variables and early-return `if` blocks) using a Go parser feeding the shared translator.
- Generated stubs carry a `// stub` marker so constant implementations matching the placeholder value are treated as ported; stub detection and docs updated.
- Fixed held-out recording backend detection for `.ts` and `.mts` units.

### feat: Rust and C drafts

- `draft` translates simple Rust adapter functions (`pub fn ... -> T { ... }`, tail expressions, `let`, early-return `if`/`else if` blocks) and C adapter functions (`long name(long a)`, local declarations, `return`, `if`/`else`, ternary) to Blood through the shared translator.
- Documented all draft languages: Python, JavaScript, TypeScript, Go, Rust and C.


## [0.2.2] - 2026-12-29

### feat: JavaScript drafts and setup-agent alias

- `draft` now translates simple JavaScript functions (function and arrow exports, arithmetic, comparisons, booleans, locals, early-return ifs, ternaries, string methods, Math.abs/min/max) to Blood, verified by the gate.
- `setup` accepts the `setup-agent` alias.


## [0.2.1] - 2026-12-29

### feat: surpass combined migration features

- Added auto-drafted Python-to-Blood translation (`draft`), mutation testing (`mutate`), seeded fuzzing through `fuzz`, coverage reporting (`coverage`), a dependency-free MCP stdio server (`mcp`), and agent setup (`setup`).
- Added `.changes/` fragment workflow and release script so PRs never edit `CHANGELOG.md`.
- Verified with the unit test suite, the built-in selftest, and the Python, JavaScript and Go demo gates.


## [0.2.0] - 2026-12-29

### Added

- Recording provenance: state schema v2 stores source file hashes, adapter hashes, tool version, records and exception cases; `gate` fails when source or adapter changed.
- Authoritative replay tests: `gate` regenerates `blood/port_tests.blood` from recorded state before running `blood test`.
- Exception replay: recorded raised exceptions become Blood tests asserting `PortError.Failed { kind }`; affected ports declare `fails { PortError }`.
- Held-out verification: `gate --held-out N --seed S` records fresh inputs from the live original and adds them to the gate; `--json` prints a structured report.
- Stub detection now compares normalized function bodies, resistant to whitespace edits; generated function names are sanitized and collision-safe; test names are escaped.
- Safe execution: Python recording runs in a subprocess worker; every external command (adapter, Node, workload, Blood) has a timeout (`--timeout`); temp harness files are removed after use.
- `scan` command: static candidate listing for Python and JavaScript without executing code (`--json` supported).
- `transfuse --refresh` / `--inputs` re-record existing units while preserving `blood/port.blood`; `bleed --refresh` does the same for one unit.
- Coverage and stale information in `context` and `status`; skip reasons stored in state.

### Changed

- State schema v2. Old state files are refused with an instruction to run `transfuse --refresh`.
- Generated port tests use `?` when a port function declares `fails`.
- Error output from `gate` shows more failing cases; `gate --json` returns failures for agents.

## [0.1.0] - 2026-12-29

### Added

- `bleed` mode: profile a Python workload, pick the hottest function, record behavior, and write Blood stubs and replay tests.
- `transfuse` mode: prepare every recordable Python, JavaScript, and adapter-provided function in a project.
- JavaScript backend: record ES module exports (`.js`, `.mjs`) with a Node.js harness.
- Generic adapter protocol (`.blood-anything/adapter` with `list` and `call` JSON commands) so any programming language can use Blood Anything; Go demo in `examples/godemo`.
- `context` command that prints JSON state for coding agents.
- Generated `blood/AGENTS.md` in every prepared project.
- `gate`, `status`, and `selftest` commands.
- Demo projects in `examples/demo` (Python), `examples/jsdemo` (JavaScript), and `examples/godemo` (Go) with passing Blood ports.
- CI on Linux and macOS, release artifacts, GitHub Pages site, and agent skill.
- Community files: contributing guide, code of conduct, security policy, issue and PR templates, support guide, roadmap, citation file.

[Unreleased]: https://github.com/lw-xiong/blood-anything/compare/v0.2.5...HEAD
[0.2.0]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.0
[0.1.0]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.1.0
[0.2.1]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.1
[0.2.2]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.2
[0.2.3]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.3
[0.2.4]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.4
[0.2.5]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.5
