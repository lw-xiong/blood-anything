# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.14] - 2026-12-29

### fix: validate the --inputs cases file shape

- `load_extra` now exits with a clear message instead of a traceback when the file is not valid JSON, is not a JSON object, or maps a key to something other than a list of argument lists.
- Covered by a unit test for the three malformed shapes plus a valid round trip.

### improvement: context units report their backend

- `context` and its MCP tool now list each unit's `backend`, and the CLI prints the shared `context_payload` result instead of a duplicate builder.
- Covered by a test asserting the backend field and CLI/API payload equality.

### improvement: expose the migration IR over MCP

- The MCP server now lists an `ir` tool returning the same JSON as `blood-anything ir`; docs and tool lists mention it, and the MCP section also names the previously omitted bridge, contracts and fuzz tools.
- Covered by a test that transfuses a project, lists tools, calls `ir` and checks the payload.

### improvement: support scalar tuple arguments and returns in adapters

- `generic_type_supported` accepts `tuple<...>` of scalar elements, adapter responses that are JSON arrays are read as tuples when the declared return type is a tuple, and generated stubs and tests render tuple arguments and tuple equality.
- Covered by an adapter exposing `app:swap(pair: tuple<i64, str>) -> tuple<i64, str>` that records and gates.

### improvement: draft Python list membership tests

- Python drafts translate `x in xs` and `x not in xs` for `list<T>` arguments into Blood `.contains(x)` calls (negated for `not in`), cloning string elements for `list<str>`.
- Element type mismatches and unsupported containers report a reason and stay manual stubs.

### improvement: draft JavaScript and TypeScript array includes

- The JS/TS parser maps `xs.includes(x)` to a list `.contains(x)` call, which the translator lowers to Blood `.contains(...)` (cloning string elements for `list<str>`).
- Covered by drafted and gated TypeScript `has` and negated `missing` functions over `number[]` and `Array<string>`.

### fix: remove accidental probe directory from the repository

- Release's `git add -A` had picked up a local `.probe/` Blood package; the directory is deleted and `.probe/` is ignored so stray probes never re-enter the tree.

### fix: report corrupt state files with a clear error

- `load_state` now exits with the file path when `state.json` is not valid JSON or is not a JSON object, instead of raising a traceback from `json.loads`.
- Covered by a test with a truncated file and an array-shaped state file.

### fix: reject integers outside the i64 range during type detection

- `type_name` now returns no type for integers outside `[-2**63, 2**63)`, so custom inputs or literals that would not compile as Blood `i64` values are skipped instead of producing invalid tests.
- Covered by boundary assertions for the largest and smallest signed 64-bit integers.

### fix: validate adapter request arguments against declared types

- `record_generic` now skips `--inputs` cases whose arguments do not match the declared parameter types (with JSON arrays read as tuples), and skips non-serializable argument values, instead of forwarding mismatched calls that produced unusable records.
- Covered by a tuple adapter test that includes a good tuple case and a wrong-type case.

### improvement: count adapter units in coverage reports

- `coverage` now adds recorded and skipped adapter units from state as discovered rows with the `adapter` language, so adapter projects no longer report 100% regardless of skipped signatures and `--fail-under` reflects them.
- Covered by a two-unit adapter where one unit records and one is skipped, expecting 50% coverage.

### improvement: draft chained method calls on strings and collections

- `PyTranslator.call` now evaluates any attribute receiver expression instead of only a bare parameter name, so `text.strip().lower()` and `text.upper().replace("A", "B")` draft into nested Blood method calls.
- Covered by drafted and gated `clean` and `tag` functions.

### improvement: draft Python functions with default parameters

- `draft_unit` no longer rejects functions whose parameters have default values; the drafted Blood signature lists every parameter and recorded cases pass all values explicitly, so the gate checks the default-sampled cases too.
- Covered by drafted and gated functions with integer and string defaults.

### improvement: record Optional-annotated Python parameters as their inner type

- `type_from_annotation` unwraps `typing.Optional[T]`, `Union[T, None]` and `T | None` to `T`, so functions with optional annotations record, draft and gate on the non-None values they are likely to see.
- Runtime `None` values remain skipped; docs state the limit.

### improvement: draft Python string augmented assignment

- Python drafts translate `out += suffix` on string locals by rebuilding the local with Blood string interpolation (`"${out}${suffix}"`), with literal suffixes folded as escaped text.
- Covered by a drafted and gated `wrap` builder that appends two parameters and literals.

### fix: locate function bodies past fails and needs clauses

- `function_body_index` only skipped `ensures { ... }` clauses before the opening brace, so functions typed `fails { PortError }` (or `needs { ... }`) were extracted as just their signature header; stub detection, drafting, contracts and diagnostics then misread them.
- Now all braced signature clauses (`ensures`, `fails`, `needs`) are skipped. Covered by a test extracting a failing function and a needing function.

### improvement: draft Python functions with explicit raise statements

- `PyTranslator` now renders `fail PortError.Failed { kind: "Kind" }` for `raise Kind(...)` statements, adds `fails { PortError }` to drafted headers when the unit recorded errors, and `draft_unit` only accepts exception-bearing functions when every recorded kind appears in an explicit raise.
- Covered by a drafted and gated `classify` function raising `ValueError` and `ZeroDivisionError`.

### fix: list ir, upgrade, transfuse --only and doctor in the generated setup skill

- The agent skill written by `setup` still stopped at the old command list; it now tells agents to inspect IR, run `upgrade`, record one unit with `transfuse --only` and check `doctor`.
- Covered by assertions on the generated SKILL.md.

### improvement: draft JavaScript Math.floor, Math.ceil and Math.sqrt

- JavaScript and TypeScript drafts translate `Math.floor(x)` and `Math.ceil(x)` to Blood `.floor()`/`.ceil()` with `.to_i64()` (integers pass through), and `Math.sqrt(x)` to `.sqrt()`, converting integer inputs with `.to_f64()`.
- Covered by drafted and gated `floorDiv` (integer result) and `root` (float result) TypeScript functions.

### improvement: status JSON reports project and toolchain metadata

- `status --json` now includes `project`, `tool_version`, `backend_version` and the recorded `compiler` blocks alongside `schema`, `stale` and `units`.
- Covered by extended assertions in the status JSON test.

### fix: MCP tool failures return error results instead of exiting the server

- `tools/call` now catches `SystemExit` and unexpected exceptions from `mcp_tool_call`, returning an `isError` result with the message so one failing call (for example `context` on a project with no state) no longer terminates the stdio server.
- Covered by a test calling `context` without state and an unknown tool name.

### improvement: include compiler and last gate provenance in the IR

- The `ir.json` envelope now carries the recorded `compiler` block and the `last_gate` summary (seed, held-out count, compiler, tool and backend versions, test summary), so IR consumers can see freshness and provenance without reading state separately.
- Covered by a gate run followed by IR assertions on the saved compiler and gate fields.

### fix: fail clearly when transfuse --only matches no unit

- `transfuse --only module:func` with an unknown key used to print "prepared 0 units" and exit 0; it now exits with `no recordable unit matched --only <key>` unless the unit is already recorded.
- Covered by an assertion in the transfuse --only test.

### fix: skip signatures with needs or fails clauses when bridging

- A ported function declaring `needs { ... }` or `fails { ... }` compiled into a bridge wrapper that could not satisfy the clause, failing the whole library build; `bridge` now skips such units with a reason.
- Covered by a test bridging a `needs`-declaring function and checking the JSON skipped reason.

### improvement: report state schema in coverage and warn when it is old

- `coverage --json` now carries the state `schema`, and human-readable coverage prints a warning telling users to run `transfuse --refresh` when the schema is not current.
- Covered by assertions on the payload schema and the stderr warning for a schema-1 state file.


## [0.2.13] - 2026-12-29

### fix: doctor exits non-zero for unsupported Blood compilers

- `doctor` now returns status 1 and prints the unsupported compiler diagnostic instead of reporting success.
- Coverage verifies the failure path with a fake old compiler.

### fix: write compatibility report when upgrade finds an unsupported compiler

- `upgrade` now routes the unsupported-compiler failure through report finalization, writing `.blood-anything/compatibility-report.json` and including the compiler error.
- Covered the failure path in the compiler compatibility test.

### fix: refresh cached Blood version when compiler binary changes

- Cache Blood version by binary path, mtime and size so an in-place compiler upgrade is detected by the same process.
- Covered rewriting the compiler binary at the same path with a newer version string.

### feat: support Blood 0.0.26

- Backend version and versioned stdlib profile cover Blood 0.0.26; compatibility check reports tested versions through 0.0.26.
- CI and scheduled compatibility matrices now test Blood 0.0.26 (latest) and 0.0.25 (previous).
- Full suite passes locally against Blood 0.0.26 and 0.0.25.

### feat: generic adapters support list and map signatures

- Adapter protocol now accepts one-level scalar `list<T>` and `map<str, T>` argument/return types, normalizing empty collection results against declared return types.
- Added an end-to-end generic adapter test with `list<i64>` and `map<str, i64>` units through preparation, recording, held-out checks and gate.

### improvement: diagnostics carry original source mapping

- Structured diagnostics now include the original source file and function alongside the unit key and generated Blood function.
- Compiler version gate and upgrade paths share the mapping.

### fix: prevent bridge wrapper locals from colliding with parameter names

- Generated ctypes wrappers now prefix helper locals (`_ba_data`, `_ba_buffer`, `_ba_size`, `_ba_result`) and lengthen the prefix if a parameter already uses it.
- Covered string and integer parameter names such as `data0`, `size` and `result` that previously corrupted bridge arguments.

### improvement: infer unannotated Python map parameters

- Fallback recording now tries scalar, list and map types, including mixed two-argument combinations, so unannotated functions taking dictionaries can be recorded and gated.
- Type inference keeps searching until at least two successful cases, avoiding false picks from trivial one-shot outputs.

### improvement: record tuple arguments for Python functions

- Python functions with scalar tuple parameters (`tuple[int, str]`, `tuple[int, int]`, and similar) now record and gate as Blood tuple arguments; samples, held-out inputs, generated replay tests and benchmark setup all render tuple literals.
- Unannotated collection inference keeps tuple argument types from recorded state during held-out checks, and the "tuple arguments are not supported" skip is gone.

### improvement: draft Python tuple argument indexing

- Python drafts translate constant-index access on scalar tuple parameters (`pair[0]`, `pair[1]`) into Blood tuple field access with string cloning, and reject non-constant indexes, out-of-range indexes and non-parameter bases.
- Drafted tuple-argument functions compile and pass the gate with recorded and held-out cases.

### improvement: sample Python default parameter values

- Recording adds explicit cases for each scalar default parameter value (keeping up to four value combinations per default), so generated Blood tests and held-out gates check the default behavior too.
- Non-representable defaults such as `None` are skipped without dropping the unit.

### fix: escape dollar signs in generated Blood string literals

- Recorded strings containing `$` were emitted verbatim, so Blood treated `$5` or `${x}` as interpolation in generated tests and expected values. `blood_literal` now escapes `$` as `$$`.
- Covered by a unit assertion and a gated `echo` unit fed `$`-containing inputs.

### improvement: draft Python f-strings as Blood string interpolation

- Python drafts translate f-strings whose fields are scalar expressions (`int`, `float`, `str`, `bool`) into Blood string literals with `$name`/`${expr}` interpolation; literal text escapes `$` as `$$`, quotes and control characters.
- Format specs, conversions other than `!s`, and complex interpolated expressions stay unsupported and report a reason.

### improvement: draft Python string concatenation

- Python drafts translate `str + str` chains (including literal separators) into Blood string interpolation literals, sharing the f-string chunk builder so `$`, quotes and control characters stay escaped.
- Non-string operands and interpolated expressions containing braces or quotes stay unsupported and report a reason.

### improvement: cover maps and class methods in the regression corpus

- `corpus/maps` gates string-keyed map lookup, membership and length; `corpus/classes` gates instance, static and class methods through the installed Blood compiler.
- `tests/test_corpus.py` discovers and gates every fixture directory, now four cases.

### improvement: draft Python map membership tests

- Python drafts translate `key in m` and `key not in m` for `Map<str, T>` arguments into Blood `.contains(key)` calls (negated for `not in`).
- Non-string keys and other membership shapes report an unsupported reason and stay manual stubs.

### improvement: mutate multiplicative and modulo operators

- `mutate` now also flips `*` to `/`, `/` to `*` and `%` to `*` alongside the existing comparison, logical and additive pairs.
- Covered by a candidate-listing test and a gated multiply unit whose mutant is killed.

### improvement: draft JavaScript and TypeScript template literals

- The JS tokenizer accepts backtick template literals and the parser converts literal text and `${...}` fields into the shared string interpolation builder, which escapes `$`, quotes and control characters.
- Plain templates, scalar interpolation, escapes (`\n`, `\t`, `` \` ``, `\$`) and nested expressions are covered by a drafted and gated example.

### improvement: draft string case methods

- Python drafts translate `s.upper()` and `s.lower()`; JavaScript and TypeScript drafts translate `s.toUpperCase()` and `s.toLowerCase()`, mapped to Blood `std.text.upper`/`lower` methods.
- Covered by drafted and gated Python and JavaScript examples.

### improvement: transfuse --only records a single unit

- `transfuse --only module:func` limits recording to one unit key across Python, JavaScript/TypeScript and adapters, and never prunes other recorded units.
- Covered by a test that records one of two functions, refreshes with `--only`, then records the rest without dropping state.

### improvement: include skipped units in the migration IR

- `ir.json` and `blood-anything ir` now carry the `skipped` map (unit key to skip reason) alongside `units`, so the IR is self-contained about what was discovered but not recorded.
- Covered by a test asserting a variadic function's skip reason appears in both state and IR.

### improvement: record and gate scalar lists in JavaScript and TypeScript

- The Node recorder now samples `list<i64>`, `list<str>`, `list<bool>` and `list<f64>` arguments, classifies homogeneous array results and resolves empty arrays against non-empty cases; type inference requires two successful cases before settling on a signature.
- Held-out collection passes stored argument types into the JS recorder so empty held-out lists keep their recorded element type.
- Covered by a recorded, hand-ported and gated `doubled` list function with held-out cases.

### improvement: draft JavaScript array literals, indexing and push

- The JS/TS draft parser accepts `[...]` array literals, `xs[i]` indexing and `xs.push(x)` statements (and `.push` in expression position), lowering them to Blood list literals, typed index access and `.push(...)`.
- Constant list indexes now emit `0u64`-style literals instead of `.to_u64()` on an untyped literal, which Blood rejected.
- Covered by drafted and gated `doubled` (loop builder) and `head` (index) functions; the Python list-builder test still passes.

### improvement: map TypeScript list annotations to sampling hints

- `ts_type_hints` now maps `number[]`, `string[]`, `boolean[]`, `Array<T>` and `ReadonlyArray<T>` to the matching `list<T>` hint, so typed TypeScript list parameters get typed samples and mixed list/scalar signatures are inferred correctly.
- Covered by a TypeScript module with `number[]`/`Array<string>` parameters that records, drafts and gates.

### fix: skip string literals and comments when generating mutants

- Operator text inside quoted strings or `//` comments produced identical-semantics mutants that always survived; `mutable_positions` text now masks both before scanning operator pairs.
- Covered by a unit test with operators inside a string and a comment plus one real operator in code.


## [0.2.12] - 2026-12-29

### feat: migration IR, stdlib change reporting and wider semantic checks

- State writes `.blood-anything/ir.json` with normalized unit source metadata, signatures, cases, errors and backend/stdlib profile; `blood-anything ir <project>` prints it.
- `upgrade` reports versioned stdlib mapping changes between recorded and current compilers; docs describe compiler compatibility, IR and provenance.
- Semantic tests now cover string list transformation and string map lookup/swap round trips in addition to numeric boundaries and floats.


## [0.2.11] - 2026-12-29

### test/ci: regression corpus, semantic edges and compiler diagnostics

- Added permanent `corpus/` migration fixtures (arithmetic, tuples, lists and recorded exceptions) gated against the installed Blood compiler by `tests/test_corpus.py`.
- Added semantic boundary tests for negative/positive integer thresholds and floating-point scaling.
- `doctor` now reports compiler compatibility and the active versioned stdlib profile.
- `upgrade` dispatch from the CLI is covered by tests; CI matrix runs 0.0.25 and 0.0.24 with `BLOOD_TOOLCHAIN=local`; scheduled compatibility workflow runs both versions daily.


## [0.2.10] - 2026-12-29

### feat: bridge boolean list arguments and returns

- `bridge` exports ported `list<bool>` signatures as C `bool` pointer/size slices and caller-buffer returns, matching numeric list protocol.
- Covered boolean list conversions, empty lists and Python ctypes round trips.

### feat: compiler compatibility, upgrade checks and structured diagnostics

- Every gate checks the installed Blood compiler version against the supported range and fails clearly when unsupported; state records compiler, backend and stdlib provenance and passing gates save `last_gate` plus a `last-good` snapshot.
- Added `upgrade`: compile checks, structured diagnostics mapped to units and generated functions, categorized failures, compatibility report file, bounded `--repair` loop that keeps repairs only after behavioral gate passes, and full restoration of previous files on failure.
- CI matrix now runs Blood 0.0.25 and 0.0.24; added scheduled/manual compatibility workflow; `doctor` reports the C compiler.


## [0.2.9] - 2026-12-29

### feat: draft Python static and class methods

- Python drafts now resolve class methods from source; `@staticmethod` and `@classmethod` methods drop the implicit first parameter and translate supported bodies.
- Instance methods draft when the body does not touch instance state; `self` attribute access reports a skip reason and remains manual.

### feat: draft Python tuple returns

- Python drafts translate scalar tuple literals on return (`tuple<i64, i64, bool>`, `tuple<i64, str>`, and similar), cloning string parameter elements when needed.


## [0.2.8] - 2026-12-29

### feat: benchmark map units

- `bench` now builds map arguments with `Map.new` + `insert` in its temporary `main` instead of rejecting `Map` signatures; `--all` includes map units.

### feat: draft JavaScript and TypeScript while loops

- JavaScript and TypeScript drafts translate `while` loops plus `break` and `continue` statements through the shared parser.
- Covered a while loop with augmented assignments, an inner if and a break.

### feat: draft Python map operations

- Python drafts now translate `dict[str, int|float|bool]` literals on return into `Map.new<str, T>()` plus `insert` statements, including empty map returns from the recorded type.
- Python drafts translate `m.get(key, default)` on map arguments into Blood `Map.get` with `?? default`.
- Drafted map lookups, builders and empty-map units gate against recordings and held-out cases.

### feat: record Python class methods

- Python discovery now includes non-private class methods: `@staticmethod`, `@classmethod`, and instance methods on classes with a no-argument constructor. Each instance call runs on a fresh instance.
- Class method metadata flows through state, provenance, held-out recording, benchmark previews and static scan output; drafting skips class methods with an explicit reason.
- Unconstructible classes are reported as skipped with `constructor failed`.

### feat: draft string-valued Python maps

- Python drafts now handle `dict[str, str]` returns, including empty maps and string keys/values cloned when needed, plus `m.get(key, default)` with string defaults.
- Covered string map lookups, builders and empty returns through draft and gate.

### feat: verified C host bridge example

- Added a C host compile-and-run test using the generated `bridge.h` and `libbridge.so` for scalar and string exports.
- Added `examples/cbridge` with `app.py`, hand-written `blood/port.blood`, `host.c` and `build.sh` that prints `c-host-ok`.
- Ignored generated bridge artifacts in examples and documented C/C++ host usage.

### feat: record and gate Python tuple returns

- Python functions returning tuples of scalar values (`int`, `float`, `str`, `bool`) record as Blood tuple return types and gate by tuple equality.
- Tuple metadata flows through stubs, annotations, generic inference and generated replay tests; tuple arguments remain unsupported and are skipped.


## [0.2.7] - 2026-12-29

### feat: record Python keyword-only parameters

- Python recorder now accepts keyword-only parameters, calling originals with keyword arguments while storing positional cases for Blood replay.
- Held-out type inference reuses stored list/map argument types when a generated case contains an empty collection.

### feat: draft Python keyword-only parameters

- `draft` translates Python functions with required keyword-only parameters, emitting ordinary Blood positional parameters and matching the recorded parameter order.

### feat: bridge string arguments and string returns

- `bridge` exports ported `str` arguments as C `[u8]` slices decoded via `std.text.from_utf8_slice` and returns strings through a caller-supplied `mut out: [u8]` buffer with length-or-negative-needed protocol.
- Generated Python ctypes wrappers encode UTF-8 inputs, grow the output buffer when needed and decode returned bytes.
- Covered mixed `str` plus `i64` parameters, empty strings and long returns in tests.

### feat: bridge numeric list arguments and returns

- `bridge` exports ported `list<i64>` and `list<f64>` signatures: inputs cross as C pointer/size slices copied into `Vec`, returns use the caller-buffer length-or-negative-needed protocol.
- Generated Python wrappers convert Python lists to typed ctypes arrays, retry small return buffers and return Python lists.
- Covered empty lists, scalar plus list signatures and long list returns that trigger buffer retry.

### feat: draft Python while loops

- Python drafts translate `while` loops with scalar or boolean conditions, assignments, augmented assignments, nested statements and `break`/`continue`; loop-local declarations stay scoped to the loop.
- `while ... else` is rejected and reported as unsupported.

### feat: draft Python list comprehensions

- Python drafts translate `return` of single-generator list comprehensions over scalar lists or `range`, including optional `if` filters, into a typed `Vec` loop.
- Multiple generators, async comprehensions and map comprehensions stay unsupported and are reported.


## [0.2.6] - 2026-12-29

### feat: Python loop drafts

- `draft` now translates Python `for` loops over `range(...)` and scalar Python lists, assignment/augmented-assignment and `if`/`else` bodies inside loops, `break`/`continue`, list `len()`, and loop-local typing.
- Shared translator types are restored after each loop body; list parameters and returns emit Blood `Vec<T>` signatures.

### feat: Go loop drafts

- Go draft parser now translates `for i := 0; i < n; i++` range loops and `for _, x := range xs` list loops through the shared Python AST translator.
- Go function discovery matches CamelCase names against snake_case adapter keys (`SumTo` matches `sum_to`).

### feat: JavaScript and TypeScript loop drafts

- JS/TS draft parser supports `for (let i = 0; i < n; i++)` and `for (const x of xs)` loops, assignment, `+=`/`-=`/`*=` statements, and loop-body ifs through the shared translator.

### feat: draft dry-run

- `draft --dry-run` previews which stubs would be drafted and which would be skipped without writing `blood/port.blood`; JSON output includes `dry_run`.

### feat: coverage threshold

- `coverage --fail-under N` exits 1 with a stderr message when recorded coverage percentage is below N; JSON output still prints the payload.

### feat: bench all units

- `bench --all` benchmarks every ported success-only unit in one command, printing a summary or a JSON array with per-unit timing, build time and speedup.

### test: C loop drafts

- Added coverage for C `for (long i = 0; i < n; i++)` and accumulator assignment drafts through the JS-compatible parser and shared translator.

### feat: Rust loop drafts

- Rust draft parser supports `for i in 0..n` and `for x in xs` loops, `+=`/`-=`/`*=` assignments, and `let mut` bindings through the shared translator.

### feat: status JSON output

- `status --json` prints `{schema, stale, units}` with per-unit status, case count, error count and return type.

### feat: Python list builder drafts

- `draft` supports Python functions returning `list<T>`, list literals, `list.append(...)`, list indexing with `i64` indices, and clones borrowed `str`/`Vec<T>` parameters on return.
- Empty list initializers use the function's declared return list type.

### feat: MCP contracts/fuzz tools and fresh setup skill

- MCP stdio server now exposes `contracts` and `fuzz` tools.
- `setup --write` installs an updated skill describing scan, transfuse, dry-run drafting, gate, coverage, fuzz, mutate, bench, bridge and contracts.

### feat: bridge unit filter and scalar coverage

- `bridge --unit module:func` exports a single ported function instead of all eligible units.
- Added end-to-end coverage for `i64`, `f64` and `bool` bridge exports through generated ctypes wrappers.

### feat: Python map support

- Python string-keyed homogeneous scalar dicts record, replay, fuzz and gate as Blood `Map<str, T>`.
- Generated tests build map arguments with `Map.new<str, T>()` plus `insert`, compare returned maps by length and `get` per key, and support empty dict results via annotations.
- `draft`, `bench` and `bridge` explicitly skip map signatures with clear reasons.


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

[Unreleased]: https://github.com/lw-xiong/blood-anything/compare/v0.2.14...HEAD
[0.2.0]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.0
[0.1.0]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.1.0
[0.2.1]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.1
[0.2.2]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.2
[0.2.3]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.3
[0.2.4]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.4
[0.2.5]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.5
[0.2.6]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.6
[0.2.7]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.7
[0.2.8]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.8
[0.2.9]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.9
[0.2.10]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.10
[0.2.11]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.11
[0.2.12]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.12
[0.2.13]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.13
[0.2.14]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.14
