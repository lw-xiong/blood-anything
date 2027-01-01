# Reference

Detailed command, backend, and workflow reference. The README stays short; this page keeps the full list.

## Built for AI agents

Blood was made for AI agents, and Blood Anything keeps that spirit: the tool does the deterministic work, and an agent does the writing and fixing.

- `blood-anything context <project>` prints JSON with signatures, cases, coverage, stale units, and stubs remaining.
- `blood-anything gate --json` returns failures, held-out count, and stale list for retry loops.
- `blood-anything doctor --json` reports `tool_version` alongside Blood, Python, Node and compiler paths/versions; `draft --json` includes `tool_version` with `drafted`/`skipped`/`dry_run`.
- `blood-anything diff <project> [--json]` replays only recorded cases against the port and reports failures/diagnostics without changing state or gate history (exit 1 on differences).
- `blood-anything drift <project> [--json]` re-asks the original for every recorded input and reports changed results/errors (exit 1 when behavior drifted) plus stale sources.
- `blood-anything cases <project> [--unit KEY] [--show] [--json]` lists recorded cases/errors with counts and result types, optionally printing each case.
- `blood-anything contract <project> [--json]` prints a SHA-256 digest and manifest over state, port, tests, recorded sources and adapter for cross-machine checks.
- `blood-anything map <project> [--json]` lists every unit with status, readiness, Blood function name, location and case counts.
- `blood-anything next <project> [--json]` prints the recommended next command and top-ranked unit.
- `blood-anything confidence <project> [--json]` summarizes evidence (`unverified`/`partial`/`gated`) from units, records, coverage and gate history.
- `blood-anything rules <project> [--add TEXT] [--json]` lists or adds behavior rules in `.blood-anything/rules.json`.
- `blood-anything explain [topic] [--json]` shows offline guidance for stale recordings, unported units, failing tests, ownership, types, exceptions, held-out inputs, drift, coverage and drafting.
- `blood-anything history <project> [--limit N] [--json]` lists passing gate history recorded in state (seed, held-out, tool version, test summary).
- `blood-anything languages [--json]` lists built-in Python/JavaScript/TypeScript/Go/C/C++/Rust/Ruby/Java/Bash/Lua/Perl/AWK backends and the JSON adapter protocol for any other language; `--check` reports installed toolchains and availability.
- `blood-anything doctor [--json]` checks Blood, compiler support, and each built-in language toolchain (Go, C/C++, Rust, Java, Ruby, Bash, Node/Python).
- `blood-anything worth-it <project> [--target 1.5] [--json] -- <python workload>` estimates the speedup ceiling if the hottest project function became free, and whether it meets the target.
- `blood-anything projects <folder> [--json]` lists child projects with unit counts, languages, recorded/skipped counts and mode without executing code.
- `blood-anything report <project> [--json] [--out PATH]` prints a Markdown migration report (status table, coverage, last gate, skipped reasons) or JSON and can write it to a file for CI artifacts.
- `blood-anything ci <project> [--write]` prints or writes `.github/workflows/blood-anything.yml` that installs Blood + blood-anything and runs `gate` in CI.
- `blood-anything profile <project> [--limit N] [--json] -- <python workload>` runs the workload under cProfile and ranks the hottest project functions with time and percentage; `bleed` uses the same profiler to pick its first unit.
- `blood-anything analyze <project> [--json]` ranks candidates into a migration plan with status, readiness, case/error counts and skipped reasons without executing code.
- `blood-anything scan --json` lists candidates and `tool_version` without executing the project.
- `blood-anything bundle <project> --out PATH [--json]` writes a portable tar.gz of state, port, tests, rules, contracts, sources and adapter; `bundle --list PATH` lists members.
- `blood-anything canary <project> [--unit KEY] [--strict] [--out PATH] [--json]` flags units with no cases, errors-only or single-result weak cases; `audit <project> [--strict] [--out PATH] [--summary-only]` reports findings; `obligations <project> [--check/--filter]` lists/validates contracts; `log <project> [--event/--out]` prints events; `verifier <project> [--json]` checks state, port and test integrity.
- Command aliases: `plan` → `analyze`, `record` → `transfuse`, `translate` → `draft`, `verify` → `gate`, `compare` → `diff`, `shadow` → `drift`.
- Workflow filters and checks: `analyze --include/--exclude/--limit/--ready/--status/--blocked/--sort`, `scan --include/--exclude/--summary/--limit/--language/--async-only/--files`, `map --status/--ready/--sort/--errors/--cases-min/--limit/--open/--search/--summary`, `rules --remove/--clear/--export/--import/--has`, `cases --errors/--limit/--search/--sort/--result-type`, `contract --out/--check/--diff`, `confidence --min/--units`, `next --all/--limit/--quiet`, `explain --search`, `status --strict/--unit/--sort/--stale-only`, `projects --filter/--sort/--limit/--language/--min-units`, `history --reverse/--out/--count`, `gate --history --limit`, `coverage --stale/--missing/--skipped/--files/--recorded/--min-recorded/--max-skipped`, `diff --unit/--summary/--failures-out/--category/--write-known-failures/--known-failures/--prune-known-failures`, `fuzz --journal`, `context --unit/--summary/--out`, `report --no-units/--title/--no-history`, `draft --limit`, `ci --check`, `obligations --filter/--out`, `log --event`, `setup --check`, `audit --summary-only`, `doctor --out`, `explain --count`, `history --latest/--count`, `rules --count/--has`, `projects --summary/--out`, `analyze/cases/status --summary-only/--out`, `canary/verifier/next/map/scan/coverage --out`.
- `blood-anything mcp` serves `doctor`, `scan`, `analyze`, `profile`, `worth_it`, `report`, `projects`, `ci`, `languages`, `setup`, `history`, `drift`, `cases`, `contract`, `explain`, `next`, `map`, `diff`, `rules`, `confidence`, `ir`, `upgrade`, `bench`, `context`, `gate`, `status`, `coverage`, `draft`, `mutate`, `bridge`, `contracts` and `fuzz` over MCP stdio with zero dependencies.
- `blood-anything init <project>` (alias of `setup --write`) installs the agent skill under `.agents/skills/blood-anything/` and writes `.mcp.json`; `setup <project>` prints config without writing.
- Every generated project gets `blood/AGENTS.md` with the exact agent loop.
- `docs/agents.md` explains the loop; `docs/adapters.md` explains how to add a language.
- This repository ships `AGENTS.md` and an agent skill at `skills/blood-anything/SKILL.md`.

## Supported today

- **Python 3.10+**: top-level functions plus class methods (`@staticmethod`, `@classmethod` and instance methods). Supported values cover scalars (`int` → `i64`, `float` → `f64`, `str`, `bool`), `Option`/`None`, tuples, nested collections, non-string map keys, variadics and defaults; required constructors initialize each fresh instance, and mutating calls record `state_transitions` and `file_effects`. Async functions are skipped. Type annotations guide recording; unannotated arguments are inferred.
- **JavaScript**: ES module exports (`.js`, `.mjs`) with scalar arguments and scalar return values, plus one-level homogeneous scalar lists (`Vec<T>`) and string-keyed homogeneous scalar objects (`Map<str, T>`) as arguments and returns. Types are inferred from recorded values.
- **Any other language**: place an adapter at `.blood-anything/adapter` (or pass `--adapter "<command>"`). The adapter answers `list` and `call` with JSON, and Blood Anything records, generates, and gates the same way. See [adapters.md](adapters.md) and the Go example.
- **Exceptions**: raised exceptions become Blood tests asserting `PortError.Failed { kind }`.
- **Provenance**: source and adapter SHA-256 hashes, tool version, records, and exceptions live in schema 2 state.
- **Python collections**: one-level homogeneous Python lists (`list[int]`, `list[str]`, `list[bool]`, `list[float]`) record and replay as Blood `Vec<T>`; string-keyed homogeneous dicts (`dict[str, int]`, and similar) record and replay as `Map<str, T>`. Tests build map arguments with `Map.new` and compare returned maps by length and keyed `get`.
- **Stub marker**: generated stubs contain a `// stub` marker so a real constant implementation such as returning `0` is not mistaken for an untouched stub.
- **Isolation and limits**: Python recording runs in a subprocess worker with a per-unit `--timeout` alarm; a unit that blocks is skipped with `recorder timed out after Ns` instead of aborting the run; every external command has `--timeout`; temp files are removed.
- **Draft dry run**: `draft --dry-run` reports which stubs would be drafted and which would be skipped without writing `blood/port.blood`.
- **Draft translator**: `draft` translates simple Python, JavaScript, TypeScript, Go, C, C++, Rust, Ruby, Java, Lua and Perl functions (plus adapter functions) to Blood (arithmetic, booleans, comparisons, membership tests on lists, maps and strings, `for k in dict` key iteration, `dict.keys()`/`values()`/`copy()` calls and `for k, v in dict.items()` loops, `sum(list[, start])` returns and assignments (with optional start), `min(list)`/`max(list)` (non-empty, numeric or string lists) and `sorted(list, reverse=True/False)` returns and assignments, `list(reversed(list))` returns and assignments, parallel scalar tuple assignments and tuple unpacking (`a, b = b, a`, `a, b = pair`), dict literals returned or assigned to locals as `Map<str, T>` (empty `{}` locals take their type from the return annotation), dict item assignment `m[k] = v`, `m.update({...})`/`m.update(other)` as `insert`, `m.clear()` and local `m.pop(k, default)` as `take_or`, local assignments (new locals carry explicit Blood type annotations), scalar/string/list/map parameter reassignment via a local shadow copy, early-return ifs (including `elif` chains whose tail returns, and `return` inside loop or if-statement branches), ternary `?:`, `range` (including positive and negative constant steps) and list `for` loops plus `while` loops and filtered list and dict comprehensions in Python, list literals (string elements cloned), `list.append` (string elements cloned), `list.extend` (string elements cloned), `list += [elements]` or another list (string elements cloned), `list.copy()`, `list.sort` (with `reverse=True`)/`reverse`/`clear`, list indexing (clones string elements), `xs + [elements]`, `[elements] + xs` and `xs + ys` concatenation returns/assignments and cloning returns, `for i, x in enumerate(xs)` loops (with optional `start`), `for`/`for..of` (C-style headers with `<` or `<=`) and `while` loops with `break`/`continue`, `else if` chains, array literals, indexing, `.push`, `.includes`, object literals returned as `Map<str, T>` and template literals in JavaScript and TypeScript, `join(sep)` array calls in JavaScript/TypeScript, `for`/`range` loops in Go (C-style `<` or `<=`, condition-only `for cond { }`, `for i, x := range xs` and `for i := range xs`, `+=`/`-=`/`*=` statements, `break`/`continue`, `switch` statements, `if`/`switch` init statements, `for range n`, `make([]T, 0[, cap])`, `make([]T, n)` zero fill, `make(map[string]T[, size])`, zero-value `var` declarations, bitwise/shift expressions, descending `i--` loops, `for { }` loops, rune string range loops, `nil` returns for slice/map types, list slicing via `.to_vec()`, single-character `strings.TrimRight`/`TrimLeft`, multi-target swaps, slice literals, string slicing, `map[K]V{...}` literals, string indexing and map subscript reads, `append` statements, `strings.Builder` (`std.bytes.Bytes`) with `WriteString`/`WriteByte`/`WriteRune`/`String`/`Len`/`Grow`/`Reset`, tuple assignments inside loop bodies, postfix selectors/calls/indexes, `strings.Cut`/`CutPrefix`/`CutSuffix` tuple returns, `strings.IndexByte`, `strings.LastIndex`/`LastIndexByte`, `strings.ContainsAny`, `strings.CutLast`, `strings.IndexAny`, `strings.ContainsRune`, multi-rune `strings.TrimRight`/`TrimLeft` cutsets, `strings.Replace(..., -1)`, parallel declarations of new locals, map comma-ok reads (`v, ok := m[k]`), general C-style `for` conditions, Go integer `/` division, untyped integer return constants in float functions, grouped local `const (...)` blocks, nil returns in non-tail branches, C-style `for init; cond; {` loops with an empty post statement, multi-name `var a, b int` declarations, `[]rune(s)` codepoint lists and `string([]rune)` conversions, `strconv.ParseInt(..., 10, 64)`, `strings.Replace(..., 1)`, `strings.SplitAfter`, `slices.Index`, variable-byte `strings.IndexByte`, `strings.NewReplacer`/`Replace` single-pass replacement, `for i, r := range s` string loops with byte index, `sort.Strings`/`sort.Ints`, `byte(...)`/`rune(...)` conversions, `strings.Map` with simple `if`/`switch` rune callbacks, trailing commas in call arguments, `strconv.Atoi` as an `(i64, bool)` tuple with nil-error checks, list element assignment (`xs[i] = x`), multi-statement tail-if branches, nested quoted string interpolations, local `const` declarations, package-level slice/map literal constants and simple string/number/arithmetic constant expressions, `math.Round`/`IsNaN`/`IsInf`, `math.MaxInt64`/`MinInt64` constants, multi-line case lists, `slices.Contains`/`Sort`/`Clone`, and in-module function calls with literal `const`/`var` values), C and Rust (including `..=` inclusive ranges, `while` loops and `break`/`continue`), loop-body ifs and `+=`/`-=`/`*=` plus `++`/`--` statements in JavaScript/TypeScript, variadic `min`/`max`, `Math.floor`/`Math.ceil`/`Math.sqrt`/`Math.trunc`, `math.floor`/`math.ceil`/`math.sqrt`/`math.trunc`/`math.fabs`, `len` (including constant `len(tuple)`), string case methods (`upper`/`lower`, `toUpperCase`/`toLowerCase`), `str.count(needle)`, `str.split(sep[, maxsplit])`, no-arg `str.split()`, unlimited `str.rsplit()`, `str.splitlines()` (`list<str>`), `str.find(sub)`, guarded `str.index(sub)`, `str.removeprefix`/`removesuffix`, `sep.join(list<str>)` and `str.strip(chars)` on Python strings, chained string method calls such as `text.strip().lower()`, and a few other builtins and string methods). Ruby recording probes scalar, one-level list and map argument groups, and Ruby drafts also translate local assignments, `while`/`for` range/`times`/`each` loops and implicit final returns in simple functions. Python drafts also accept functions with default parameter values (recorded cases pass them explicitly), draft functions whose recorded exceptions come from explicit `raise Kind(...)` statements into `fails { PortError }` with `fail PortError.Failed { kind: "Kind" }`, build scalar `Map<str, T>` literals (numeric, bool or string values), build scalar tuple literals on return, index scalar tuple arguments (`pair[0]`, `pair[1]`), translate f-strings, `str + str` concatenation, `str += str` assignment (including `s + t` and f-string right sides), `str * i64` repetition, `str(i64)` conversion into Blood interpolation, JavaScript `String(i64)` and identity `Number(number)` casts, and `int(f64)`/`float(i64)` numeric conversions, `bool(number)`/`bool(str)` conversions, float `**` powers as `std.f64.pow`, and translate `m.get(key, default)` plus `key in m`, `key not in m`, `x in xs` and `x not in xs` membership tests on map and list arguments. The gate verifies each draft; unsupported shapes are reported and left as stubs.
- **Contracts**: `contracts` applies `requires` and `ensures` clauses from `.blood-anything/contracts.json` to ported function signatures, keeping `extract_function` contract-aware so existing clauses survive later gates.
- **Mutation testing**: `mutate` applies operator mutations to the port (comparisons, logical ops and `+ - * / %` arithmetic) in code only, skipping string literals and comments, and reports survivors; exit code is 1 while survivors exist.
- **Fuzzing**: `fuzz` runs seeded held-out cases from the live original through the gate.
- **Coverage**: `coverage` reports discovered, recorded, skipped and missing units with reasons, including adapter units known from state.
- **FFI bridge**: `bridge` writes `blood/bridge.blood` with `@export` C ABI wrappers, updates `package.blood`'s `ffi.symbols`, builds a shared library with `blood build --emit cdylib` plus `.blood-anything/bridge.h`, and writes `.blood-anything/bridge.py` (ctypes wrapper). C and C++ hosts include the header and link the library. Only `i64`, `f64`, `bool`, `str`, `list<i64>`, `list<f64>`, `list<bool>`, `list<str>`, `map<str, i64>`, `map<str, f64>` and `map<str, bool>` signatures without recorded exceptions or `needs`/`fails` clauses are exported; others are reported as skipped.
- **TypeScript**: `.ts` and `.mts` modules are discovered, scanned, recorded, drafted and gated through the JavaScript backend using Node's native type stripping (Node 22.18+). TypeScript parameter annotations drive per-argument sampling, including `T[]` and `Array<T>` list annotations and `Record<string, T>` map annotations for scalar `T`, and JavaScript functions with mixed argument types are sampled per position as well.
- **C/C++/Java**: sibling sources in the same directory compile together so helper functions and classes resolve during recording.
- C++ built-in recording supports one-level scalar `std::vector<T>` signatures as Blood lists.
- C++ and Java drafts translate typed local declarations and range-for loops over vector/array parameters.
- Lua recording probes scalar, one-level list, and map groups; Lua drafts translate `#xs` as list length and shift one-based list indices to zero-based Blood indices. Numeric `for` steps are drafted as guarded while loops.
- Java built-in recording supports one-level scalar array signatures (`long[]`, `double[]`, `boolean[]`, `String[]`) as Blood lists.
- **Rust**: `.rs` modules with scalar, `String`/`&str`, and one-level scalar `Vec<T>` signatures are discovered, scanned, recorded through a generated `rustc` harness, drafted for supported functions, and gated. `Vec<T>` arguments/returns record as Blood lists.
- **Benchmark**: `bench` compiles a temporary Blood binary and compares process time against the original backend (Python, Node or adapter). Times and speedup include process startup; for Python and Node, `original_startup_ms` shows how long loading the module takes without the call. `--all` benches every ported success-only unit and returns a JSON array. Map arguments are constructed with `Map.new` before invocation.
- **MCP server**: `mcp` speaks JSON-RPC over stdio and exposes the main commands as tools.
- `--inputs cases.json` adds your own argument lists: `{"module:func": [[arg1, arg2], ...]}`. Invalid JSON, non-object files and entries that are not lists of argument lists fail with a clear message naming the file.
- Python keyword-only parameters record and replay positionally in Blood, and scalar default parameter values are sampled as explicit recorded cases. Static and class methods draft like functions (the implicit first parameter is dropped); instance methods draft only when their body avoids instance state such as `self.base`. Variadic parameters, constructors with required arguments, and instance methods on classes without a no-argument constructor are skipped.

A permanent regression corpus lives under `corpus/` (arithmetic with tuples and lists, recorded exceptions, string-keyed maps and class methods) and is gated by `tests/test_corpus.py`; semantic tests cover integer boundaries, floats, strings, lists, maps and exceptions. Every `gate` checks the installed Blood compiler version against the supported range (0.0.x, >= 0.0.24, tested 0.0.24 through 0.0.30) and records compiler and backend provenance in `.blood-anything/state.json`; a passing gate also snapshots the last good port and tests under `.blood-anything/last-good/`.

Not yet: async functions and generators; structured user types (classes, structs, enums, unions) outside the documented Python values; helper/import extraction in drafts; Bash and AWK drafts; string-valued map bridges; non-scalar Rust/Go wrapper exports; `needs`/`fails` bridges; and full live shadow/app migration. See [ROADMAP.md](../ROADMAP.md) and [roadmap-research.md](roadmap-research.md) for the plan and evidence.
## FAQ

### What is Blood Anything?

Blood Anything is an open source CLI that moves code into Blood, the systems programming language from Anomaly. It records the original behavior, generates Blood replay tests, and gates the port on matching every recorded case plus fresh held-out inputs.

### What is Blood?

Blood is a general-purpose programming language from Anomaly, the company behind OpenCode. It compiles to native code and WebAssembly, checks ownership at compile time without a garbage collector or lifetime annotations, tracks services and errors in function types, and ships its own UI, SQL, HTTP and data libraries. The compiler is self-hosted and written in Blood.

### What is the difference between bleed and transfuse?

`bleed` ports one function: it profiles a workload, picks the slowest project function, and prepares that function only. `transfuse` prepares every recordable function in the project; `transfuse --only module:func` records a single function key. Use `bleed` for a quick win and `transfuse` for a full migration.

### Which languages does Blood Anything support?

Any language. Python, JavaScript, TypeScript, Go, C, C++, Rust, Ruby, Java, Bash, Lua, Perl and AWK work out of the box. For everything else, add a small adapter that answers `list` and `call` with JSON. See [adapters.md](adapters.md). The generated port and tests are always Blood.

### Can my app call the Blood port?

Yes for Python and for ported functions whose arguments and return types are `i64`, `f64`, `bool`, `str`, `list<i64>`, `list<f64>`, `list<bool>`, `list<str>` or string-keyed maps of `i64`/`f64`/`bool`. Run `blood-anything bridge <project>`, then import `.blood-anything/bridge.py`; it loads the shared library and calls the Blood exports through ctypes.

### How is a port verified?

Every recorded case and raised exception becomes a Blood test. `blood-anything gate` refuses stale recordings, refuses stubs, regenerates tests from its own state, records fresh held-out inputs from the live original, and runs `blood test`. The gate passes only when every recorded and held-out case matches.

### How does Blood Anything detect stale recordings?

State schema 2 stores a SHA-256 hash of each recorded source file and the adapter. If the file changes after recording, gate fails and names the stale units. `blood-anything transfuse <project> --refresh` re-records them while preserving your port.

### Can a test edit fake a pass?

No. `blood/port_tests.blood` is regenerated from state before every gate run, and stubs are detected by their `// stub` marker plus normalized function body.

### Does Blood Anything need an AI agent?

No. The tool records cases, generates stubs and tests, and runs the gate by itself. You or your coding agent write the Blood port. `context` and `gate --json` make it easy for agents.

### How does Blood Anything compare with other blood-anything projects?

Blood Anything is a zero-dependency harness that combines any-language adapters, provenance-checked recordings, regenerated replay tests, exception replay, held-out fuzzing, mutation testing, coverage, benchmarking, Python/JavaScript/TypeScript/Go/Rust/C drafts, contracts, C ABI bridging, an MCP server, and agent setup. Other independent projects include vincentkoc/blood-anything, QromaDigital/blood-anything, nazeeh111/blood-anything, cmdr-chara/blood-anything, haalp/paint2blood and srsjony/blood-anything.

### Is Blood Anything affiliated with Anomaly?

No. Blood Anything is an independent project. It is inspired by rust-anything, go-anything and fast-anything, and targets Blood.


## Compact status for agents

`blood-anything status <project> --agent` prints one-line JSON with `summary`, `paths` (`port`, `tests`, `state`), `unported` keys, `skipped` reasons and `next` command.


`doctor --json` includes `toolchain_summary` with sorted `available` and `missing` built-in language toolchains.


`languages --check` prints a human `toolchains: N/M available` summary line, and `languages --check --json` adds `toolchain_summary` with sorted `available` and `missing` backend names alongside per-row `toolchain` and `available` fields; `--language`/`--ext` filters apply to the summary too.


`analyze --json` summary includes `by_language` counts for discovered units.


## Pasted snippets

`blood-anything snippet --language python < function.py` (or `blood-anything translate - --language python`) records source from stdin in a temporary project and prints the drafted Blood port. `--json` returns `language`, `drafted`, `skipped`, `blood` and `tool_version`; use `--only module:func` to pick one unit; `--out PATH` saves the drafted Blood file; add `--gate` to verify the drafted function and include `gate.passed`/`gate.output`. The MCP server exposes the same as the `snippet` tool with `source`, `language` and optional `only`, `gate`, `timeout` arguments. Supported choices match the built-in languages plus aliases `py`, `js`, `ts`, `rb`, `pl`, `rs`, `sh` and `c++`.

Human `doctor` output includes a `toolchains: X/Y available` line with missing backend names when applicable.

`status` JSON summary includes `by_language` backend counts.


### One-shot conversion

`blood-anything convert <project>` runs `transfuse`, `draft` and `gate` in sequence for supported functions; add `--json` for one combined JSON object with `transfuse`, `draft`, `gate` and `ok`. MCP exposes the same as the `convert` tool. Use `--timeout`, `--held-out`, `--seed`, `--inputs`, `--adapter` or `--only` to tune it.


The MCP `languages` tool accepts `check: true` for toolchain availability, and MCP `status` returns JSON (including `summary.by_language`); `agent: true` returns the compact paths/next/unported payload.

MCP `scan` accepts optional `language` and `limit` filters and returns `tool_version`.

Markdown `report` output includes a Languages line with per-language unit counts.

`explain snippet`, `explain convert` and `explain agent_status` cover the pasted-snippet, one-shot conversion and compact agent-status workflows.

`context` JSON includes `by_language` counts alongside unit signatures and ported status.

`snippet --file PATH` reads source from a file; aliases include `python3`, `node`, `nodejs`, `golang` and `cxx`.

MCP `scan` filters: `language`, `limit`, `async_only`, `include`, `exclude`; `summary: true` returns counts without units.

MCP `scan` accepts `files: true` for per-file counts.

`explain languages` summarizes built-in language coverage and toolchain checking.

MCP `scan` accepts `sort` (`key`, `file`, `language`).

`scan --sort key|file|language` matches MCP scan sorting before limiting.

`map --language <backend>` filters map rows and adds `backend` to JSON rows.

MCP `map` accepts `language`, `status`, `ready`, `open`, `search` and `limit` filters.

`snippet --file -` reads stdin; `map --sort backend` orders rows by backend.

Coverage JSON includes `by_language`; `explain go` and `explain rust` summarize those backends.

`coverage --language <backend>` and `report --language <backend>` filter to one backend; MCP `coverage` supports stale/missing/skipped/recorded/files modes and MCP `report` supports language/no_units.

`analyze --language`, `next --language`, and MCP `analyze`/`next` language filters select one backend; MCP `analyze` also supports status/ready/limit/summary_only and MCP `next` all/limit.

`status --language`, `report --status`, `next --status` and MCP `status`/`report`/`next` matching filters narrow rows and summaries.

`draft --language <backend>` and `bridge --language <backend>` filter unit selection; MCP `draft`/`bridge` accept `language`.

MCP `projects`, `history` and `cases` now expose their CLI filter/flag options.

MCP `diff` accepts unit/category/summary, `fuzz` accepts journal, and `gate` accepts history/limit.

MCP `status` strict, `transfuse` refresh, `snippet` out, `canary` out, and `convert` refresh/CLI `--refresh` are supported.

MCP `bridge` accepts timeout; MCP `report` accepts title/no_history; MCP `coverage` accepts min_recorded/max_skipped.

Rust drafts `.sqrt()`/`.powf(y)`; Go drafts `strings.Fields`; MCP `draft` accepts limit and MCP `scan` accepts out.

Rust drafts float `.sqrt`, `.powf`, `.abs`, `.floor`, `.ceil`, `.min`, `.max` and `.clamp` methods.

C++ drafts `std::sqrt`/`floor`/`ceil`/`pow`/`fabs`; MCP `rules` accepts remove/clear and MCP `report` accepts out.

Lua drafts `string.upper`/`lower`/`len` and `tostring`; Perl drafts single-arg `sprintf`; Go drafts `strings.Index`; MCP `ir` accepts out.

MCP option parity: explain(search,count), context(unit,summary,out), obligations(check,filter,out), contract(out,check,diff), verifier(out), confidence(min,units), audit(strict,summary_only,out), log(event,out), status(unit,sort,stale_only,summary_only,out).

Java drafts `Math.floor`/`ceil`; MCP `map` accepts sort/errors/cases_min/summary/out; MCP `rules` accepts export/import/has/count.

Lua drafts `string.rep`; Rust drafts `x.powi(literal)`; MCP adds `bundle`, `selftest`, and `setup` check.

MCP parity: diff known-failure options, history/cases/analyze/coverage out and filters, and bleed tool. Math drafts: Rust recip/trunc/fract/trig, Java signum/hypot, Ruby trig/hypot, C++ trig/trunc/hypot/fmin/fmax, Lua trig, Python math trig.

Math drafts additionally cover f64 exp, natural log, log2 and atan2 across Python/Rust/Ruby/C++/Go, Lua exp, Python pow/hypot; MCP adds snippet file, convert inputs and projects/next out.

WebAssembly checks: `gate --wasm` and `upgrade --wasm` (and MCP `wasm: true`) build the port for `wasm32-unknown` and `wasm32-wasi` in a temporary package copy.

Bridge bindings now generate `bridge.py`, `bridge.h`, `bridge.rs` and `bridge.go`; Rust and Go wrappers cover scalar i64/f64/bool exports.

Python recorder supports `*args` (`Vec<T>`), `**kwargs` (`Map<str, T>`), and scalar default parameters; defaulted functions generate omitted-call test cases and Blood signatures keep the defaults.

Class instance methods include required/defaulted constructor parameters before method parameters; instance snapshot changes are recorded under `state_transitions` in state units.

Python recorder supports `Option<T>` (including runtime `None` and `None` defaults), nested `Vec`/`Map` types, and non-string `Map` keys (`i64`, `bool`) with typed literals and JSON key coercion.

Python recorder also snapshots project files around each call and records created/modified/deleted paths under `file_effects`; state mutating methods record `state_transitions`.

AWK backend: `.awk` files expose `function name(a, b)` units through `discover_awk_units` / `record_awk_units`, snippet language `awk`, and held-out gate recording.

Final draft coverage adds Go `strings.ToTitle`, Java `equalsIgnoreCase`, C++ `.front()`, Rust `Vec<String>::join`, Ruby list `.reverse`, Lua `table.concat`/`table.insert`, and Perl `until` loops.

## Whole-app and rollout commands

- `app record <project> -- <command...>` or `app record <project> --http URL --cases cases.json`: record CLI exit/stdout/stderr/files or HTTP status/body/headers, with optional `--pin-clock`, `--seed`, `--env`, `--redact` and `--sandbox docker --image ... --memory 512m --cpus 1`.
- `app replay <project> --candidate ... [--fallback ...]` or `--http-base URL [--fallback-base URL]`: compare a candidate/front door, count fallbacks and write divergence details (`--out`).
- `app lift <project> --out PATH`: build `blood/app.blood` as a standalone Blood app and verify recorded cases.
- `rollout <project> --unit KEY|--route PATH --enable|--disable --share 0.5` and `rollout <project> --check`: per-unit/route enablement, traffic share and cutover rollback checks using shadow fallback rates.
- `shadow-proxy <project> --original URL --candidate URL --mode shadow|live`: HTTP shadow/live proxy with JSONL divergence log and fallback-rate stats.
- `standin <project>`: local HTTP and SMTP stand-in servers that record side effects to `.blood-anything/effects.jsonl` with secret redaction.
- `transfuse <project> --from-tests --pin-clock --seed N --env KEY=VALUE -- <test command>`: capture calls from pytest/Python and Node/Jest-style tests, quarantine unstable cases and merge stable calls into recordings. `--inputs` also accepts `{args, files}` fixture objects.

## Structured values and dependency drafting

- Python recording normalizes dataclasses, NamedTuple/TypedDict values, sets/frozensets, bytes, enums and `NewType` annotations into Blood `Map<str, T>` / `Vec<T>` representations tested by gates; cross-backend coverage is tracked in `docs/STATUS.md` and `blood-anything matrix`.
- Python drafts resolve called helpers (public Blood functions or inlined private helpers), scalar module constants and unresolved-dependency diagnostics (`unresolved dependency: <name>`).
- `matrix --json|--out` prints the generated capability matrix; `scripts/generate_status.py` refreshes `docs/STATUS.md` from the corpus inventory.

## Curated language probes and advanced values

- Built-in curated backends: PHP, C#, Kotlin, Swift and PowerShell (discovery, snippets/drafts for PHP/C#/Kotlin/Swift, `doctor`/`languages --check` probes; runtime recording uses the installed toolchain or adapter). Fixtures live in `examples/curated/`.
- Python recording accepts `async def` functions (awaited via asyncio) and materializes generator/iterator results into `Vec<T>` (capped at 1000 items). JSON/CSV/regex/date APIs and closures/callbacks are covered by adapter/fixture patterns where direct Blood stdlib mappings are unavailable; Zig, Dart, Scala and Elixir remain evaluated but not built in until the curated toolchains have CI coverage.
