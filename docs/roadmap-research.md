# Roadmap research

Snapshot: December 2026. This note records what Blood Anything already covers, what comparable migration tools ship that we do not, and the reasoning behind the new [ROADMAP.md](../ROADMAP.md). Feature claims below come from the repositories' own READMEs and from this repository's code and tests.

## Baseline: what we already have

- **13 built-in record/gate backends**: Python, JavaScript, TypeScript, Go, C, C++, Rust, Ruby, Java, Bash, Lua, Perl and AWK.
- **11 draft backends**: all of the above except Bash and AWK.
- **44 CLI subcommands** and **43 MCP tools**, including `bleed`/`transfuse`/`draft`/`gate`/`diff`/`drift`/`fuzz`/`mutate`/`bench`/`bridge`/`contract`/`contracts`/`obligations`/`report`/`bundle`/`upgrade`/`selftest`.
- **524 passing tests** in the local full suite, including a permanent `corpus/` and a selftest that plants wrong ports.
- **Python depth**: `Option`/runtime `None`, nested collections, non-string map keys, tuples, variadics, defaults, required constructors, `state_transitions` and `file_effects`.
- **Verification beyond replay**: held-out inputs, stale-source hashes, exception cases, mutation testing, seeded fuzzing, coverage/confidence, Wasm target checks, contracts (`requires`/`ensures`), and reviewable reports.
- **Delivery**: PyPI trusted publishing, Homebrew formula, npm wrapper, GitHub Pages, CI, integration recipes and an agent skill.

Strengths to protect: zero runtime dependencies, offline deterministic core, broad backend count for a young tool, freshness-checked recordings, and strong agent ergonomics (compact JSON, MCP parity).

Documentation drift found while auditing this baseline:

- `README.md` Limits, `docs/reference.md` "Not yet", and `docs/how-it-works.md` "Limits in 0.2.x" still described constructors, runtime `None`, nested collections and other shipped features as unsupported.
- `docs/reference.md` listed AWK under the draft translator, while `languages_payload()` reports `draft: false` for AWK and no AWK draft parser exists.
- The GitHub repository description still says "Port any code", which overclaims relative to the scoped README tagline.

The first three local inconsistencies are corrected in the same docs commit. A generated capability matrix is part of the new roadmap so this does not recur.

## Competitor snapshot

Observed from repository READMEs, not from benchmarks. Adoption numbers are approximate indicators from `gh` metadata at snapshot time.

| Tool | What its README emphasizes | Gap for Blood Anything |
| --- | --- | --- |
| [rust-anything](https://github.com/erkamyaman/rust-anything) (~18.8k stars) | Whole-app CLI/HTTP migration: `record --from-tests`, `--pin-clock`, `app record`/`capture`/`front-door`/`wire`/`replay`/`lift`/`shadow`, `enable`/`disable`, `obligations --check`, `explore`, batch bench, live shadow traffic, 11 source languages including PHP/C#/Kotlin/Swift/PowerShell | Whole-app mode, test-suite capture, clock pinning, live shadow/rollout, language breadth, published real-world fixtures |
| [go-anything](https://github.com/boracomet/go-anything) (~587 stars) | Same app story, side-effect fixtures (HTTP/SMTP/DB dump), `--from-tests` with file fixtures, `--pin-clock`, `deps`, `gate --base` and reviewable known failures, real-world fixture counts | App-level effects, deterministic external effects, gate baselines/reviewed exceptions |
| [fast-anything](https://github.com/EL4CTEO/fast-anything) (~8.6k stars) | Hotspot selection through private-copy A/B trials, diff, timing and memory cost; agent plugin | Memory-aware performance proof and batch/bridge sizing; our `bench` reports time and startup only |
| [paint2blood](https://github.com/haalp/paint2blood) (~22 stars) | 9,425 open-source functions tested, 7,689 auto-ported; typed coverage for Python dataclasses/TypedDict/NamedTuple/NewType/unions, Go structs/pointers/multiple results/generics, TS classes/unions/Map/Set, Rust structs/enums/Option/Result/Ordering/slices; domain-aware inputs and hang handling | Structured types, real-world corpus/status, class-state input generation, source-informed fuzzing |
| [QromaDigital/blood-anything](https://github.com/QromaDigital/blood-anything) (~7 stars) | rust-anything-style command list for Blood: `app`, `new`/`spec`, `enable`/`disable`, `equiv`, `shadow`, `all MCP tools`, PHP/C#/Kotlin/Swift/PowerShell among its languages | Feature-complete Blood equivalent of the app/rollout/spec workflow |
| [srsjony/blood-anything](https://github.com/srsjony/blood-anything) | Contract mining: `infer` proposes `requires`/`ensures`, `accept` freezes them, gate enforces accepted clauses; `compare` arbitrary executables over JSONL; PR report card; worker simulation | Contract inference/freeze workflow, generic JSONL compare protocol |
| [nazeeh111/blood-anything](https://github.com/nazeeh111/blood-anything) (~23 stars) | `sync` draft updates after source edits, `export` verified binary/library, bounded arithmetic `prove`, memory benchmarking, offline demo, wasm/native evidence | Draft resync preserving edits, artifact export, proof and memory evidence |
| [0xCydral/blood-anything](https://github.com/0xCydral/blood-anything) | New-code mode with examples/rules written before code, anti-tautology check, 51 planted cheats, unstable-case classification, Windows support, exhaustive small-domain inputs | Spec-first mode, stronger cheat checks, Windows, unstable-case quarantine |
| [ShreyasBhatarai/bloodify-anything](https://github.com/ShreyasBhatarai/bloodify-anything) | CLI-app porting with Docker isolation, file fixtures, unstable cases reported, SHA-checked standalone Blood binaries | CLI app lift, sandboxed execution, standalone packaging |
| [vincentkoc/blood-anything](https://github.com/vincentkoc/blood-anything) (~145 stars) | Small TypeScript/JavaScript/Python/Ruby/Go/Rust CLI apps assembled under a Blood entry point; `--props` property cases; manual bridge | Multi-language app assembly, property-case inputs |
| [absolutely-anything](https://github.com/agnogad/absolutely-anything) (~16 stars) | Single static Rust binary, MCP stdio + HTTP, evidence receipts, consolidation of many tools | Runtime-free distribution and MCP HTTP transport; its unrelated RE/game/UI scope is not a target |
| [Anomaly Blood](https://github.com/anomalyco/blood) | Native/Wasm compiler, effects (`needs`/`provide`), property tests, refinement types, model checking, derive macros, no GC | Blood-native capabilities the port can eventually leverage instead of plain expression translation |

Other Blood tools worth tracking: [cmdr-chara/blood-anything](https://github.com/cmdr-chara/blood-anything) (Rust FFI/agent skill), [madewithblood/anything-blood](https://github.com/madewithblood/anything-blood) (community index), and the [Awesome Blood](https://github.com/anomalyco/blood) ecosystem.

## Missing capabilities, ranked

### P0 — blockers for migrating real projects

1. **Whole-app migration.** We record functions and generate a C-ABI bridge, but cannot record a CLI or HTTP service (exit code, stdout/stderr, files, requests/responses, side effects), run a Blood front door with fallback for unported routes, or lift to a standalone Blood app. rust-anything, go-anything, Qroma and bloodify all make app-level migration their headline.
2. **Cases from existing tests plus deterministic inputs.** Generated type samples miss real branches. `record --from-tests -- <runner>` (pytest/Jest/Vitest) captures calls from real suites; `--pin-clock`/seed/env fixes time and randomness; per-case file fixtures prevent false failures; unstable cases should be quarantined, not counted.
3. **Structured types across backends.** Only Python records rich types today. Real code uses dataclasses/structs, `TypedDict`/`NamedTuple`/`NewType`, enums/unions, `Option`/`Result`, sets, multi-return tuples, bytes, nested containers and non-string map keys. paint2blood's broad type table and 9,425-function corpus show this is what unlocks automatic coverage. Extending JS/TS/Go/Rust/Java/C#/Kotlin/Swift/C++/PHP is the largest draft-coverage multiplier.
4. **Dependency-aware drafting.** Drafting a function body alone fails when it calls helpers, imports constants/types or uses class methods. Drafts need a dependency closure (extract/copy helpers, constants, type declarations, imports), class/constructor/method translation, try/catch or `Result`, match/switch, and honest diagnostics when a dependency cannot be resolved.
5. **Reviewable trust gates.** `contracts` is user-authored only; srsjony's `infer`/`accept` workflow is the missing step. `gate` also has no `--base` protection against weakening checks, no hash-reviewed known-failure exceptions, and no bounded arithmetic proof (`prove`) or evidence-linked obligations. `selftest` exists but should grow a planted-cheat suite.

### P1 — coverage, safety and team workflow

6. **Live shadow and rollout controls.** `shadow` is currently only an alias of static `drift`. Real cutover needs traffic capture/proxy comparison, per-unit/route `enable`/`disable`, divergence reporting and rollback checks (front-door fallback rate → 0).
7. **Side-effect and nondeterminism harness.** Record stdout/stderr/exits and external HTTP/SMTP/DB effects with local stand-ins; pin clock/random/env; optionally run untrusted code in a Docker/container worker with resource limits and secret redaction.
8. **Source-language breadth.** PHP, C#, Kotlin, Swift and PowerShell are covered by rust-anything/go-anything/Qroma; we have none of them. Prioritize PHP, C#, Kotlin and Swift for backend parity, then PowerShell.
9. **Real-world corpus and public status.** `corpus/` has four small fixtures and `examples/` has small demos. paint2blood reports thousands of real open-source functions; go-anything/Qroma publish per-language verified/tested tables. Add representative open-source fixtures per backend, a `docs/STATUS.md` with pass/case counts, and a generated capability matrix used by docs and tests.
10. **CI and review artifacts.** Add PR review cards, JUnit/SARIF diagnostics, pagination for large results (`result`), `equiv` to compare two ports/commits, and a ready-made GitHub Action/composite wrapper. Current `report` is Markdown/JSON only and `gate` history is local.

### P2 — leverage after the core loop

11. **Spec-first new Blood code.** 0xCydral/Qroma support writing examples/rules before code, approving a spec and rejecting tautological tests. This is a natural extension of our `contracts`/gate model and opens a second audience (new Blood apps), not only migrations.
12. **Distribution and platform.** A standalone binary (or small Docker image), official GitHub Action, Windows CI/support, MCP HTTP/SSE plus resources/prompts, pre-commit hook and editor docs. Today `pip`/`uv`/npm wrapper + stdio MCP is our only path; 0xCydral and bloodify ship Windows and standalone binaries.
13. **Performance and memory proof.** `bench` measures wall time and startup; add peak memory, bridge overhead breakdown, batch-size sweeps for list workloads (N-API/FFI amortization), and token/time estimates in `worth-it`. fast-anything makes memory cost part of its pitch.
14. **Incremental work saving.** `sync` draft updates that preserve hand edits after upstream changes, exporting verified libraries/binaries, and a generic JSONL executable comparator protocol (srsjony/nazeeh). Our `bundle` moves project state, not a finished artifact.
15. **Async, generators and advanced language features.** Async functions are currently skipped everywhere; generators/iterators, closures/callbacks, generic specialization, regex/date/JSON/CSV APIs remain unsupported. Add only after structured types and app mode prove the pipeline.

## Proposed roadmap

The roadmap is split into three horizons in [ROADMAP.md](../ROADMAP.md):

- **Now (v0.4 themes)**: whole-app CLI/HTTP mode; existing-test capture + determinism; structured types across backends; dependency-aware drafting; contract inference + stronger gates; real-world corpus/status/capability matrix.
- **Next**: live shadow/rollout; side-effect harness and optional sandbox; PHP/C#/Kotlin/Swift/PowerShell backends; spec-first new code; CI/review artifacts.
- **Later**: standalone binary/Windows/Docker/GitHub Action/MCP HTTP; memory and batch performance; draft sync/artifact export/JSONL compare protocol; async/generators/more APIs and languages; case studies/community proof.

Each item's acceptance test should be a real fixture or planted failure, not a docs claim. First probes:

- App mode: a small CLI and a local HTTP service with one unported route; `app record` → `app replay` → `app lift` passes with fallback rate reaching zero.
- `--from-tests`: real pytest and Jest fixtures with calls captured, plus one time/random case pinned deterministically.
- Structured types: one fixture per backend exercising records/structs/enums/`Option`/`Result`/sets/nested maps; gate passes on real exported functions.
- Dependency drafting: a multi-function source file where the target calls a helper and uses a constant/type; draft resolves or reports the exact unresolved name.
- Contract inference: infer a clause from recordings, accept it, then a mutant port fails the gate; `gate --base` rejects a weakened port.
- Corpus/status: `docs/STATUS.md` regenerated from test output and CI gates the corpus.

## Guardrails and non-goals

- Keep the core deterministic, offline and dependency-light. Do not embed an LLM or make network calls in `record`/`gate`.
- Never present sampled gates, inferred contracts or mutation runs as proofs. Report what was tried and what remains untested.
- Do not copy unrelated reverse-engineering, UI/game or broad multi-tool features from `absolutely-anything`; stay focused on Blood migration.
- Do not add a backend without discovery, recording, snippet/draft path (or an explicit no-draft statement), doctor probe, tests and docs.
- Fix documentation drift as part of each capability change; the capability matrix and `docs/STATUS.md` should be generated or test-checked.
