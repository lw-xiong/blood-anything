<div align="center">

<img src="docs/logo.svg" alt="Blood Anything" width="420">

**Move any code into Blood, verified against the original.**

[![CI](https://github.com/lw-xiong/blood-anything/actions/workflows/ci.yml/badge.svg)](https://github.com/lw-xiong/blood-anything/actions/workflows/ci.yml)
[![Version](https://img.shields.io/badge/version-v0.2.27-c1121f)](https://github.com/lw-xiong/blood-anything/releases)
[![MIT license](https://img.shields.io/badge/license-MIT-c1121f)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab)](pyproject.toml)
[![Blood 0.0.26](https://img.shields.io/badge/blood-0.0.26-c1121f)](https://github.com/anomalyco/blood)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen)](CONTRIBUTING.md)
[![CodSpeed](https://img.shields.io/endpoint?url=https://codspeed.io/badge.json)](https://app.codspeed.io/lw-xiong/blood-anything?utm_source=badge)
[![GitHub stars](https://img.shields.io/github/stars/lw-xiong/blood-anything?color=c1121f)](https://github.com/lw-xiong/blood-anything/stargazers)

[Install](#install) · [Modes](#two-modes) · [How it works](#how-it-works) · [Demo](#demo) · [FAQ](#faq) · [Credits](#credits) · [Docs](https://lw-xiong.github.io/blood-anything/)

</div>

**Blood Anything is an open source CLI that moves code into [Blood](https://github.com/anomalyco/blood), the systems programming language from Anomaly, and verifies each port against the original.** Python, JavaScript, TypeScript, Go, C, C++, Rust, Ruby, Java, Bash, Lua and Perl work out of the box (TypeScript through Node's native type stripping, Node 22.18+; Go through a generated `go test` harness; C/C++/Rust/Java through generated compiler harnesses; Ruby, Bash, Lua and Perl through generated runtime harnesses; Perl drafts cover arrayref `for my $x (@$xs)` loops). Any other language plugs in through a small JSON adapter.

The gate is built for trust: it records source hashes so stale recordings fail, regenerates replay tests from its own state, replays raised exceptions, and adds fresh held-out inputs from the live original on every run. On top of that, it drafts simple Python, JavaScript, TypeScript, Go, Rust and C adapter functions to Blood, runs mutation testing and seeded fuzzing, benchmarks the port, reports coverage, builds a C ABI shared library plus Python wrapper so your app can call the port, and serves an MCP server for coding agents.

## Two modes

| Mode | Command | What moves | Inspired by |
| --- | --- | --- | --- |
| **Bleed** | `blood-anything bleed . -- python3 run.py` | The one hottest function found by profiling a real workload | fast-anything |
| **Transfuse** | `blood-anything transfuse .` | Every recordable function in the project | rust-anything and go-anything |

> [!WARNING]
> Blood is early pre-alpha and changes without backward compatibility before 1.0. Blood Anything runs the target project and generated code with your permissions. Use it on code you trust and review every port before shipping it.

## Install

Requires [Blood](https://github.com/anomalyco/blood), Python 3.10+, Node.js 18+ for JavaScript projects, Go 1.20+ for built-in Go projects, a C compiler for built-in C projects, `rustc` for built-in Rust projects, C/C++ compilers for C/C++ projects, a JDK for Java projects, Ruby 3+ for built-in Ruby projects, Bash for shell projects, Lua 5.3+ for Lua projects, and Perl 5 for Perl projects.

```sh
# Blood
curl -fsSL https://blood-lang.org/install.sh | sh
export PATH="$HOME/.blood/bin:$PATH"

# Blood Anything
uv tool install git+https://github.com/lw-xiong/blood-anything
blood-anything doctor
blood-anything selftest
```

`pipx install git+https://github.com/lw-xiong/blood-anything` works too. Without installing, run `python3 blood_anything.py` from a clone.

## Quick start

### 1. See what can move, without running anything

```sh
blood-anything scan examples/demo
blood-anything scan examples/demo --json
```

### 2. Bleed one hot function

```sh
blood-anything bleed examples/demo -- python3 run.py
```

Blood Anything profiles `run.py`, picks the hottest project function, records edge-case calls plus exceptions, and writes:

- `blood/port.blood`: typed Blood stubs
- `blood/port_tests.blood`: one Blood test per recorded case

### 3. Draft, port and gate

Let `draft` fill supported Python, JavaScript, TypeScript, Go, Rust and C adapter stubs automatically, or edit `blood/port.blood` yourself:

```sh
blood-anything draft examples/demo
blood-anything draft examples/demo --dry-run --json
blood-anything draft examples/demo --only calc:add
blood-anything gate examples/demo
```

```text
gate passed: 3 units, 79 cases match recorded and held-out behavior (seed 0)
```

### 4. Transfuse the whole project

```sh
blood-anything transfuse examples/demo
blood-anything transfuse examples/jsdemo
blood-anything transfuse examples/godemo
blood-anything status examples/demo
blood-anything gate examples/demo --json
```

`transfuse` records every function it can. It skips the rest, stores why, and names the reason.

Add your own cases or refresh stale recordings without touching your port:

```sh
blood-anything transfuse examples/demo --inputs cases.json --refresh
```

For JavaScript, point at a module file with `--unit`:

```sh
blood-anything bleed examples/jsdemo --unit app:slugify
```

### 5. Trust and measure

```sh
blood-anything fuzz examples/demo --cases 64 --seed 7
blood-anything mutate examples/demo --limit 20
blood-anything coverage examples/demo --json
blood-anything coverage examples/demo --fail-under 90
blood-anything bench examples/demo --unit app:clamp --runs 7 --json
blood-anything bench examples/demo --all --json
blood-anything bridge examples/demo --json
blood-anything upgrade examples/demo --json
blood-anything upgrade examples/demo --repair --json
blood-anything ir examples/demo
```

Add Blood `requires`/`ensures` clauses to ported functions from `.blood-anything/contracts.json`:

```sh
blood-anything contracts examples/demo --json
```

`ir` prints the language-independent migration IR (`ir_version`, normalized source metadata, signatures, cases, errors and backend/stdlib profile); `save_state` mirrors it to `.blood-anything/ir.json`.

`upgrade` checks an existing migration against the current Blood compiler, reports syntax, type, ownership, standard-library and behavioral failures separately, reports stdlib mapping changes, and writes `.blood-anything/compatibility-report.json`. It restores the previous files on failure. `--repair` applies bounded safe syntax repairs (currently stripping removed `let mut`) and keeps them only after behavioral tests pass.

`bridge` builds `.blood-anything/libbridge.so` (or `.dylib`) and `.blood-anything/bridge.py`. Import the module to call ported `i64`/`f64`/`bool`/`str`/`list<i64>`/`list<f64>`/`list<bool>` functions from Python with ctypes; string arguments cross as UTF-8 byte slices, numeric and boolean list arguments and returns use C arrays, and string or list returns grow a caller buffer on demand. It raises `BloodTrapError` on a Blood trap. C and C++ hosts can include `.blood-anything/bridge.h` and link the shared library directly; see `examples/cbridge`. Pass `--unit module:func` to export one unit. `bridge` is also available as an MCP tool.

## How it works

1. **Record.** Blood Anything loads the project, builds edge-case inputs from type annotations or value inference, calls the original, and saves return values, raised exceptions, and source hashes in `.blood-anything/state.json` (schema 2).
2. **Port.** It writes typed stubs to `blood/port.blood`. Functions that raise declare `fails { PortError }`; stubs are compared by normalized function body.
3. **Gate.** `blood-anything gate` checks that source and adapter hashes still match the recordings, checks that no stub remains, regenerates `blood/port_tests.blood` from stored state, records fresh held-out inputs from the live original (`--held-out`, `--seed`), and runs `blood test`.
4. **Report.** `gate --json` prints a machine-readable report with failing cases. `context` prints signatures, ported status, coverage, and stale units for coding agents.

Read [how it works](docs/how-it-works.md) for the recording rules, supported types, and limits.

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
- `blood-anything explain [topic] [--json]` shows offline guidance for common failure and workflow topics.
- `blood-anything explain [topic] [--json]` shows offline guidance for stale recordings, unported units, failing tests, ownership, types, exceptions, held-out inputs, drift, coverage and drafting.
- `blood-anything history <project> [--limit N] [--json]` lists passing gate history recorded in state (seed, held-out, tool version, test summary).
- `blood-anything languages [--json]` lists built-in Python/JavaScript/TypeScript/Go/C/C++/Rust/Ruby/Java/Bash/Lua/Perl backends and the JSON adapter protocol for any other language; `--check` reports installed toolchains and availability.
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

## Demo

`examples/demo` is a small Python module, `examples/jsdemo` is JavaScript, and `examples/godemo` is Go using the adapter protocol. All three include a real Blood port and pass the default held-out gate:

| Example | Language | Units | Cases checked by default gate |
| --- | --- | --- | --- |
| [`examples/demo`](examples/demo) | Python | `slugify`, `repeat`, `clamp` | 79 |
| [`examples/jsdemo`](examples/jsdemo) | JavaScript | `slugify`, `sum`, `clamp` | 71 |
| [`examples/godemo`](examples/godemo) | Go | `slugify`, `sum`, `clamp` | 77 |

```sh
blood-anything gate examples/demo
blood-anything gate examples/jsdemo
blood-anything gate examples/godemo
```

## Supported today

- **Python 3.10+**: top-level functions plus class methods with scalar arguments and scalar return values (`int` → `i64`, `float` → `f64`, `str`, `bool`). Supported class methods are `@staticmethod`, `@classmethod`, and instance methods on classes constructible without arguments; each instance call uses a fresh instance. Tuple arguments and returns of scalar values record as Blood tuples and gate by equality. Type annotations guide recording; unannotated arguments are inferred.
- **JavaScript**: ES module exports (`.js`, `.mjs`) with scalar arguments and scalar return values, plus one-level homogeneous scalar lists (`Vec<T>`) and string-keyed homogeneous scalar objects (`Map<str, T>`) as arguments and returns. Types are inferred from recorded values.
- **Any other language**: place an adapter at `.blood-anything/adapter` (or pass `--adapter "<command>"`). The adapter answers `list` and `call` with JSON, and Blood Anything records, generates, and gates the same way. See [docs/adapters.md](docs/adapters.md) and the Go example.
- **Exceptions**: raised exceptions become Blood tests asserting `PortError.Failed { kind }`.
- **Provenance**: source and adapter SHA-256 hashes, tool version, records, and exceptions live in schema 2 state.
- **Python collections**: one-level homogeneous Python lists (`list[int]`, `list[str]`, `list[bool]`, `list[float]`) record and replay as Blood `Vec<T>`; string-keyed homogeneous dicts (`dict[str, int]`, and similar) record and replay as `Map<str, T>`. Tests build map arguments with `Map.new` and compare returned maps by length and keyed `get`.
- **Stub marker**: generated stubs contain a `// stub` marker so a real constant implementation such as returning `0` is not mistaken for an untouched stub.
- **Isolation and limits**: Python recording runs in a subprocess worker; every external command has `--timeout`; temp files are removed.
- **Draft dry run**: `draft --dry-run` reports which stubs would be drafted and which would be skipped without writing `blood/port.blood`.
- **Draft translator**: `draft` translates simple Python, JavaScript, TypeScript, Go, Rust and C adapter functions to Blood (arithmetic, booleans, comparisons, membership tests on lists, maps and strings, `for k in dict` key iteration, `dict.keys()`/`values()`/`copy()` calls and `for k, v in dict.items()` loops, `sum(list[, start])` returns and assignments (with optional start), `min(list)`/`max(list)` (non-empty, numeric or string lists) and `sorted(list, reverse=True/False)` returns and assignments, `list(reversed(list))` returns and assignments, parallel scalar tuple assignments and tuple unpacking (`a, b = b, a`, `a, b = pair`), dict literals returned or assigned to locals as `Map<str, T>` (empty `{}` locals take their type from the return annotation), dict item assignment `m[k] = v`, `m.update({...})`/`m.update(other)` as `insert`, `m.clear()` and local `m.pop(k, default)` as `take_or`, local assignments (new locals carry explicit Blood type annotations), scalar parameter reassignment via a local shadow copy, early-return ifs (including `elif` chains whose tail returns, and `return` inside loop or if-statement branches), ternary `?:`, `range` (including positive and negative constant steps) and list `for` loops plus `while` loops and filtered list and dict comprehensions in Python, list literals (string elements cloned), `list.append` (string elements cloned), `list.extend` (string elements cloned), `list += [elements]` or another list (string elements cloned), `list.copy()`, `list.sort` (with `reverse=True`)/`reverse`/`clear`, list indexing (clones string elements), `xs + [elements]`, `[elements] + xs` and `xs + ys` concatenation returns/assignments and cloning returns, `for i, x in enumerate(xs)` loops (with optional `start`), `for`/`for..of` (C-style headers with `<` or `<=`) and `while` loops with `break`/`continue`, `else if` chains, array literals, indexing, `.push`, `.includes`, object literals returned as `Map<str, T>` and template literals in JavaScript and TypeScript, `join(sep)` array calls in JavaScript/TypeScript, `for`/`range` loops in Go (C-style `<` or `<=`, condition-only `for cond { }`, `for i, x := range xs` and `for i := range xs`, `+=`/`-=`/`*=` statements, `break`/`continue`), C and Rust (including `..=` inclusive ranges, `while` loops and `break`/`continue`), loop-body ifs and `+=`/`-=`/`*=` plus `++`/`--` statements in JavaScript/TypeScript, variadic `min`/`max`, `Math.floor`/`Math.ceil`/`Math.sqrt`/`Math.trunc`, `math.floor`/`math.ceil`/`math.sqrt`/`math.trunc`/`math.fabs`, `len` (including constant `len(tuple)`), string case methods (`upper`/`lower`, `toUpperCase`/`toLowerCase`), `str.count(needle)`, `str.split(sep[, maxsplit])`, no-arg `str.split()`, unlimited `str.rsplit()`, `str.splitlines()` (`list<str>`), `str.find(sub)`, guarded `str.index(sub)`, `str.removeprefix`/`removesuffix`, `sep.join(list<str>)` and `str.strip(chars)` on Python strings, chained string method calls such as `text.strip().lower()`, and a few other builtins and string methods). Ruby recording probes scalar, one-level list and map argument groups, and Ruby drafts also translate local assignments, `while`/`for` range/`times`/`each` loops and implicit final returns in simple functions. Python drafts also accept functions with default parameter values (recorded cases pass them explicitly), draft functions whose recorded exceptions come from explicit `raise Kind(...)` statements into `fails { PortError }` with `fail PortError.Failed { kind: "Kind" }`, build scalar `Map<str, T>` literals (numeric, bool or string values), build scalar tuple literals on return, index scalar tuple arguments (`pair[0]`, `pair[1]`), translate f-strings, `str + str` concatenation, `str += str` assignment (including `s + t` and f-string right sides), `str * i64` repetition, `str(i64)` conversion into Blood interpolation, JavaScript `String(i64)` and identity `Number(number)` casts, and `int(f64)`/`float(i64)` numeric conversions, `bool(number)`/`bool(str)` conversions, float `**` powers as `std.f64.pow`, and translate `m.get(key, default)` plus `key in m`, `key not in m`, `x in xs` and `x not in xs` membership tests on map and list arguments. The gate verifies each draft; unsupported shapes are reported and left as stubs.
- **Contracts**: `contracts` applies `requires` and `ensures` clauses from `.blood-anything/contracts.json` to ported function signatures, keeping `extract_function` contract-aware so existing clauses survive later gates.
- **FFI bridge**: `bridge` exports ported `i64`, `f64`, `bool`, `str`, `list<i64>`, `list<f64>`, `list<bool>` and `list<str>` functions with `@export`, builds a C ABI shared library with `blood build --emit cdylib`, and writes a Python ctypes wrapper at `.blood-anything/bridge.py`. String inputs use `[u8]` slices (`std.text.from_utf8_slice`), numeric and boolean lists use C pointer/size slices copied into `Vec<T>`, and string or list returns fill a `mut out` buffer and retry at the returned length when it is too small.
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

A permanent regression corpus lives under `corpus/` (arithmetic with tuples and lists, recorded exceptions, string-keyed maps and class methods) and is gated by `tests/test_corpus.py`; semantic tests cover integer boundaries, floats, strings, lists, maps and exceptions. Every `gate` checks the installed Blood compiler version against the supported range (0.0.x, >= 0.0.24, tested 0.0.24 through 0.0.26) and records compiler and backend provenance in `.blood-anything/state.json`; a passing gate also snapshots the last good port and tests under `.blood-anything/last-good/`.

Not yet: constructors with required arguments, nested collections and non-string map keys, runtime `None` values, async functions, string APIs in drafts, bridges for string-valued maps, generated bindings beyond Python and C/C++ hosts, and complex TypeScript syntax. See [ROADMAP.md](ROADMAP.md).

## Compared with other tools

| Tool | Target | Scope | Proof |
| --- | --- | --- | --- |
| **Blood Anything** | Blood | Any language via adapter; bleed one hot function or transfuse the whole project | Freshness-checked recordings, regenerated tests, exceptions, held-out inputs, mutation testing, drafts, MCP |
| [rust-anything](https://github.com/erkamyaman/rust-anything) | Rust | Function, CLI or HTTP app | Recorded cases replayed against Rust |
| [go-anything](https://github.com/boracomet/go-anything) | Go | Function or whole app | Recorded cases plus build and test gates |
| [fast-anything](https://github.com/EL4CTEO/fast-anything) | Rust, C++, Go, Zig | Slowest pure functions | Private-copy trials, diff, timing |

Blood Anything combines any-language adapters, provenance-checked recordings, regenerated replay tests, exception replay, held-out fuzzing, mutation testing, contracts, coverage, benchmarking, Python lists and maps, Python/JavaScript/TypeScript/Go/Rust/C drafts, C ABI bridging, MCP, and agent setup in one zero-dependency harness. Other independent Blood migration projects include [vincentkoc/blood-anything](https://github.com/vincentkoc/blood-anything), [QromaDigital/blood-anything](https://github.com/QromaDigital/blood-anything), [nazeeh111/blood-anything](https://github.com/nazeeh111/blood-anything), [cmdr-chara/blood-anything](https://github.com/cmdr-chara/blood-anything), [haalp/paint2blood](https://github.com/haalp/paint2blood) and [srsjony/blood-anything](https://github.com/srsjony/blood-anything). All are independent projects.

## Contributing

Contributions are welcome: bug reports, docs fixes, new language backends, example projects, and tests. Read [CONTRIBUTING.md](CONTRIBUTING.md), then open an issue or a pull request. This project follows the [Code of Conduct](CODE_OF_CONDUCT.md). Add one `.changes/` fragment per change instead of editing `CHANGELOG.md`.

```sh
python3 -m unittest discover -s tests -v
python3 blood_anything.py selftest
```

Performance benchmarks live in `benchmarks/` and run on every pull request with [CodSpeed](https://codspeed.io). To run them locally:

```sh
python3 -m pip install -r benchmarks/requirements.txt
python3 -m pytest benchmarks
```

## FAQ

### What is Blood Anything?

Blood Anything is an open source CLI that moves code into Blood, the systems programming language from Anomaly. It records the original behavior, generates Blood replay tests, and gates the port on matching every recorded case plus fresh held-out inputs.

### What is Blood?

Blood is a general-purpose programming language from Anomaly, the company behind OpenCode. It compiles to native code and WebAssembly, checks ownership at compile time without a garbage collector or lifetime annotations, tracks services and errors in function types, and ships its own UI, SQL, HTTP and data libraries. The compiler is self-hosted and written in Blood.

### What is the difference between bleed and transfuse?

`bleed` ports one function: it profiles a workload, picks the slowest project function, and prepares that function only. `transfuse` prepares every recordable function in the project; `transfuse --only module:func` records a single function key. Use `bleed` for a quick win and `transfuse` for a full migration.

### Which languages does Blood Anything support?

Any language. Python, JavaScript, TypeScript, Go, C, C++, Rust, Ruby, Java, Bash, Lua and Perl work out of the box. For everything else, add a small adapter that answers `list` and `call` with JSON. See [docs/adapters.md](docs/adapters.md). The generated port and tests are always Blood.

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

## Credits

- [Blood](https://github.com/anomalyco/blood) by Anomaly and Kit Langton.
- [rust-anything](https://github.com/erkamyaman/rust-anything) by Erkam Yaman.
- [go-anything](https://github.com/boracomet/go-anything) by boracomet.
- [fast-anything](https://github.com/EL4CTEO/fast-anything) by EL4CTEO.

Blood Anything is independent and not affiliated with any of the projects above.

## License

MIT

Go drafts also translate scalar conversion calls (`int64(x)`, `float64(x)`, `string(x)`) and standalone `++`/`--` statements. Map value range loops are drafted as `.values()` iteration. Key/value range loops draft as map entry iteration.
