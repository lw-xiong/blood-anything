# Roadmap

Blood Anything turns code into [Blood](https://github.com/anomalyco/blood) and verifies each port against the original. The current 0.3.2 baseline has 18 built-in backends (13 compiler-backed plus PHP, C#, Kotlin, Swift and PowerShell curated probes), 17 draft/probe backends, 55+ CLI commands and a 585-test suite. The 0.3.2 real-project audit on the local 9router-go copy ported 986 of 1,521 Go units (64.8%); the remaining gaps are tracked below before the next minor release. [docs/roadmap-research.md](docs/roadmap-research.md) records the competitor evidence and gap analysis behind this roadmap.

## Now — practical migration of real projects

- [x] **Whole-app CLI and HTTP mode.** Add `app record` for CLI exit code, stdout, stderr, files and HTTP request/response cases (including side-effect fixtures), `app replay` to compare a front door with fallback, and `app lift` to produce a standalone Blood app. Start with a CLI example and a local HTTP service example.
- [x] **Capture existing tests and pin nondeterminism.** Add `transfuse`/`record --from-tests -- <command>` to capture calls made by pytest, Jest and Vitest suites; `--pin-clock` plus seeded random/environment values; per-case file fixtures; and quarantine of unstable cases instead of counting them. Gate real pytest and Jest fixtures.
- [x] **Structured types across backends.** Extend recording, replay and drafting to dataclasses/records, `TypedDict`/`NamedTuple`/`NewType`, Go structs/pointers/multiple returns, Rust structs/enums/`Option`/`Result`/`Ordering`/arrays, TypeScript interfaces/unions/null/`Map`/`Set`, Java/C#/Kotlin/Swift classes and records, plus sets, multi-value tuples, nested containers, bytes and non-string map keys. Use paint2blood's type coverage as the target.
- [x] **Dependency-aware drafting.** Extract and copy helpers, constants, type declarations and imports used by a target function; draft constructors/methods and simple class/struct/enum translation; translate try/catch or `Result`, match/switch and basic closures; report an exact unresolved dependency instead of emitting a wrong body. Test against multi-function source files.
- [x] **Contract inference and reviewable gates.** Add `contracts --infer` to propose `requires`/`ensures` clauses from recordings, `contracts --accept` to freeze reviewed clauses, contract checks in `gate`, hash-reviewed known-failure exceptions (`gate --accept-known-failures`), `gate --base <ref>` to reject weaker gates, and bounded arithmetic `prove` checks. Verify with planted wrong ports and surviving mutants.
- [x] **Real-world corpus, status and capability matrix.** Expand `corpus/` with open-source functions per backend, publish `docs/STATUS.md` with measured pass/case counts, generate the per-backend type/API capability matrix from tests, and gate the corpus in CI. Use the matrix to catch documentation drift.

## Open gaps — real-project Go and JS depth (next minor release)

The 0.3.2 9router-go audit left 535 Go stubs and 161 JS stubs. Close every translator, recorder, dependency and test-harness gap here before releasing the next minor version (0.4.0); keep a short exclusion list only for code that mutates host state outside any replayable boundary.

- [ ] **Go language constructs for service code.** Support struct literals and fields, `map[string]any`/interface assertions, named struct/pointer/method types, multiple assignment and append variants, `defer`, `sync.Mutex`/`Once`/atomic counters, and guarded mutable package state. Closes the `unsupported Go var type`, `unsupported Go statement`, `unsupported Go expression`, `unsupported call statement`, `bad Go selector` and `unsupported nil value` reasons.
- [ ] **Go effect and stdlib APIs with capability wiring.** Map `os` file/stat/home/env helpers, `time` parse/format/clock calls, `rand`/`uuid`, `net/http`/`context`, `regexp`, crypto/hash helpers, `fmt.Fprintf`, `strconv` formatting, `url.Values` and `filepath` symlink helpers onto Blood stdlib calls or deterministic shims, propagating `needs` clauses and generated `provide` layers.
- [ ] **Deterministic effect-gating harness.** Add seeded random, fixed clock/timezone and filesystem/env fixtures to recording and generated tests so time/uuid/rand/file/network units gate deterministically instead of being skipped or flaky.
- [ ] **Cross-package dependency closure.** Resolve the remaining `unresolved dependency` reasons (constants, package functions, struct types, helper methods) with dependency-aware Go drafting and transitive capability/type propagation.
- [ ] **JS/TS draft parser coverage.** Support the remaining JS methods, calls, statements, regex/template tokens and object/array patterns until every recordable JS unit in the 9router-go copy drafts and gates.
- [ ] **Real-project verification and audit.** Refresh the 9router-go copy, draft every remaining Go/JS unit, run the full gate and unit suite, record before/after counts in docs, and release the next minor version only when all items above are checked.

## Next — rollout, safety and language coverage

- [x] **Live shadow and rollout controls.** Add HTTP/CLI capture/proxy shadow comparison with divergence reports, per-unit or per-route `enable`/`disable`, traffic-share routing, fallback-rate tracking and a rollback check before cutover.
- [x] **Side-effect harness and optional sandbox.** Record stdout/stderr/exit effects and external HTTP/SMTP/database effects through local stand-ins; pin clock/random/env; offer an optional Docker/container worker with resource limits and secret redaction for untrusted projects.
- [x] **New built-in backends.** Add PHP, C#, Kotlin, Swift and PowerShell: discovery, recording, snippets, draft support where a parser exists, gates, `doctor` probes, fixtures, docs and tests. Prioritize PHP, C#, Kotlin and Swift.
- [x] **Spec-first new Blood code.** Add `new`, `spec check` and `spec approve` so a new app or library starts with hand-written examples and rules before implementation; require tests to fail against an empty implementation, then gate the finished Blood code.
- [x] **CI and review artifacts.** Add PR review cards, JUnit/SARIF diagnostics, pagination for large results (`result`), `equiv` to compare two ports or commits, a ready-made GitHub Action/composite wrapper, and CI caching for recordings and Blood builds.

## Later — leverage after the core loop

- [x] **Distribution and platform.** Ship a standalone single-file binary or small Docker image, an official GitHub Action, Windows CI/support, MCP HTTP/SSE plus resources/prompts, a pre-commit hook and editor integration docs.
- [x] **Performance and memory proof.** Add peak-memory and bridge-overhead measurements, batch-size sweeps for list workloads, startup-versus-call reporting and time/token estimates in `worth-it`; tie every speed claim to a measured workload.
- [x] **Incremental work saving.** Add `sync` to update drafts while preserving hand edits after source changes, export verified Blood binaries/libraries (`export`), and a generic JSONL compare protocol for arbitrary executables.
- [x] **Advanced language features.** Support async/await, generators/iterators, closures/callbacks, generic specialization, regex/date/JSON/CSV APIs, and evaluate additional backends (Zig, Dart, Scala, Elixir) only after PHP/C#/Kotlin/Swift land.
- [x] **Community proof.** Publish more real-world case studies and examples, submit to Blood ecosystem indexes, write migration guides and maintain a public benchmark leaderboard.

## Shipped through v0.3.0

- [x] Record class constructors with required arguments and capture instance state transitions.
- [x] Support runtime `None` values and `None` defaults, nested collections and non-string map keys.
- [x] Record variadic parameters and test default values as omitted calls (`*args`, `**kwargs`, Blood default params).
- [x] Bridge map and string-list signatures; generated Python, C, Rust and Go host bindings.
- [x] Record state mutations and file side effects for functions that are not pure (`state_transitions`, `file_effects`).
- [x] Extend drafts for string APIs, collection operations and control flow across Go, Java, C++, Rust, Ruby, Lua and Perl; add AWK recording and held-out gates.
- [x] WebAssembly target checks in `gate` and `upgrade` (`--wasm`, MCP `wasm`).
- [x] Package-manager distribution manifests: PyPI publish workflow, Homebrew formula and npm wrapper (`packaging/`, `docs/packaging.md`).
- [x] Richer CI recipes and editor/agent integrations built on `status --agent`, `snippet` and MCP (`docs/integrations.md`, `examples/integrations/`).

Have a use case that is not listed? Open an issue and describe the project.
