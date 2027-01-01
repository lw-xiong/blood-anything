# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.3.2] - 2027-01-01

### fix: honor Python source encoding during discovery, recording and drafting
- Parse source bytes so Python applies its own encoding rules, including UTF-8 BOMs and declared encodings.
- Preserve non-ASCII literals and skip invalid encoding declarations instead of silently misreading them.
- Regression tests cover BOM, Latin-1 identifiers, CP1251 literals and invalid encoding declarations.

### fix: make PyPI publish idempotent
- Pass `skip-existing: true` to the publish action so re-running a tag build after PyPI already holds that version exits green instead of failing with `400 File already exists`.

### fix: skip a hanging Python unit instead of aborting transfuse
- Enforce the per-unit recorder timeout with a `SIGALRM` alarm in the Python worker, so a function that blocks forever is recorded as skipped with `recorder timed out after Ns` and the remaining units still record.
- Scale the worker subprocess timeout with the unit count so one timed-out unit never kills the whole `transfuse` run before state is saved.
- Regression test records a spinning function alongside a normal one and asserts the normal unit records and the hanging one is reported as timed out.

### fix: isolate JS recording per module
- Spawn one node recorder process per module instead of one for the whole project, so a file that calls `process.exit` or prints at import time is reported as skipped (`import failed: recorder exited with code N`) instead of killing the whole `transfuse` run before state is saved.
- A module that times out or emits unreadable output is likewise skipped.
- Regression test records a module that exits with code 2 on import alongside a normal module and asserts the normal unit still records.

### fix: reject mixed unknown list/map results in JS, Ruby and Lua recorders
- Only coerce `list<unknown>`/`map<unknown>` results to a concrete return type when the concrete type is a list/map of the same container kind, so an empty object beside integer records is reported as `mixed return types` instead of generating a Blood test literal that crashes `write_tests`.
- Regression test records a JS function that returns `{}` for one argument and a number for others.

### fix: kill the whole process group when a Bash recording times out
- Run Bash recording in its own session and `killpg` on timeout so a background child holding the output pipes cannot hang the recorder forever.
- Regression test records a function that starts a background `sleep` and asserts the call returns promptly.

### fix: skip units whose source function cannot be located when drafting
- Catch `UnsupportedDraft` from the JS/Go/C source lookup in `draft_unit` so a recorded re-export or unsupported signature is reported as a skipped reason instead of aborting `draft` for every unit.
- Regression test drafts a project whose entry module re-exports a function from a sibling file.

### fix: run only the extracted Bash function instead of sourcing the whole script
- Bash recording now emits only the target function definition (`bash_function_definition`) and calls it, so scripts with top-level side effects (installers, benchmarks that start servers) are not executed while recording.
- A function whose definition cannot be extracted is skipped with `function definition not found`.
- Regression test records a script with a top-level file write and asserts the marker file is never created.

### fix: kill descendant processes of a timed-out Python unit
- On the per-unit `SIGALRM` timeout, walk `/proc` descendants and `SIGKILL` them before skipping the unit, so a sampled function that spawns servers (e.g. `benchmark.run_perf_test:benchmark_run` starting `go run benchmark/mock_upstream.go`) leaves no orphaned listeners.
- Regression test times out a function that spawns a background `sleep` and asserts the child is gone.

### feat: record Go packages inside the real module workspace
- Copy the project into a temp workspace (skipping .git, node_modules, venv dirs, *_test.go and C/C++/ObjC sources) instead of building a stdlib-only `bloodrec` module per file: internal module imports, external dependencies, //go:embed assets and the project's go.mod version now resolve.
- Write one recorder test per package directory and run `go test` once per directory; timeout skips that package via process-group kill instead of aborting `transfuse`.
- Filter files with `go list -f '{{join .GoFiles "\n"}}'` and skip GOOS-excluded files as `file not built on this platform`.
- Dedupe snake_case unit keys (deepSeekBrowserHeaders/DeepSeekBrowserHeaders) so one collision cannot break a package's recorder test, and skip unsigned (uint*/byte/uintptr) signatures before sampling.
- Regression test records a project with an internal import, an embedded file and a go.mod at the installed toolchain version.

### feat: expand Go draft parser coverage
- Parse postfix selectors, calls and indexes, so nested calls, receiver methods and in-module function calls draft instead of stopping at the first unsupported token.
- Translate `switch` statements (tag and tagless), `if`/`switch` init statements, multi-target assignments and swaps, `for range n`, and nested slice literals (`[]T{...}`).
- Map `slices.Contains`/`Sort`/`Clone`, whitespace `strings.TrimRight`/`TrimLeft`, and accept hex, exponent and underscore numeric literals plus newlines inside calls and brackets.
- Resolve in-module recorded function calls and literal `const`/`var` values from the same package directory when drafting.

### feat: draft Go string slices, map literals and append
- Parse Go slice expressions (`s[:n]`, `s[n:]`, `s[a:b]`) in postfix position and translate string slicing to Blood `s[start..end].clone()` (list slicing stays unsupported).
- Parse `map[K]V{...}` literals into map assignments and rewrite `x = append(x, v)` statements to Blood `x.push(v)`.

### feat: draft Go map/str subscripts and string parameter shadows
- Shadow reassigned `str`, list and map parameters with a cloned local (`let s = s.clone()`) instead of rejecting them, so helpers that rewrite their string argument draft.
- Translate string indexing `s[i]` to `s.byte(i).to_i64()` and `map[K]V` subscript reads to `m.get(k) ?? zero` with Go zero-value defaults.
- Fold string `const` names into Blood interpolations, and reject `[]T(...)`/`map[K]V(...)` type conversions cleanly instead of consuming the rest of the function body.

### feat: draft Go make, zero declarations, shifts and rune loops
- Translate `make([]T, 0[, cap])` and `make(map[string]T[, size])` to `Vec.new<T>()`/`Map.new<str, T>()`.
- Draft zero-value `var` declarations (string, bool, integer, float, slice and map types) and `& | ^ << >>` bitwise/shift expressions on `i64` pairs.
- Support descending `for i := n; i >= 0; i--` loops, `for { }` infinite loops (emitted as Blood `loop { }`) and Go rune iteration `for _, r := range s` over strings (`s.chars()` with `u32`→`i64` conversion).
- Fix `PyTranslator.block` to return its accumulated lines after a trailing loop statement.

### feat: draft Go strings.Cut tuples and multi-line case lists
- Follow Go semicolon-insertion rules when tokenizing: only insert `;` after literals, identifiers (not keywords), `return`/`break`/`continue`/`fallthrough`, `)`, `]`, `}` and `++`/`--`. Multi-line `case` lists, wrapped expressions and line-continuation layouts now parse.
- Draft `strings.Cut`, `strings.CutPrefix` and `strings.CutSuffix` as Blood tuple expressions (`__go_cut`, `__go_cutprefix`, `__go_cutsuffix`) returning `tuple<str, str, bool>`/`tuple<str, bool>`.
- Allow `str` components in tuple destructuring (cloning field access) and skip `_` blank targets.
- Map `strings.IndexByte(s, c)` for ASCII rune literals to `s.find(chr)`.

### feat: draft Go make lengths, trim cutsets, list slices and nil returns
- Escape control characters in `blood_literal` as `\xHH`; `safe_str` accepts them and Go/JS string unescaping handles `\xHH`, `\uHHHH`, `\a\b\f\v` (unlocks `"key\x1f"` style separators).
- Draft `make([]T, n)` as a zero-filled `Vec.new<T>()` loop block and `strings.TrimRight`/`TrimLeft` with a single-character cutset as `strip_suffix`/`strip_prefix` loop blocks.
- Translate Go list slicing `xs[a:b]` to Blood `xs[a..b].to_vec()`, and `return nil` for slice/map return types to `Vec.new`/`Map.new`.

### feat: draft Go strings.Builder and tuple assignments inside loops
- Share tuple-destructuring lowering between block and loop bodies (new `PyTranslator.tuple_assign_lines`), so `k, v, ok := strings.Cut(...)` inside `for`/`if` bodies drafts instead of failing with `unsupported loop statement`.
- Draft `var b strings.Builder` as a `std.bytes.Bytes` local: `WriteString`→`push_str`, `WriteByte`→`push_byte` (byte-exact for UTF-8 input), `WriteRune`→`std.text.push_char` + `push_str`, `String()`→`to_str() ?? ""`, `Len()`→`len().to_i64()`, `Grow` no-op, `Reset`→new buffer.
- Add the `builder` internal type mapping to `std.bytes.Bytes`, a `str.clone()` expression method, and string `push` statement handling for UTF-8-safe str mutation.

### feat: draft Go strings.LastIndex, nested interpolations and local const
- Allow expressions containing quotes or braces inside Blood string interpolations (drop the quote/brace rejection in `string_chunks`), so `"[" + strings.TrimSuffix(s, "/") + "]"` and flag/status helpers draft.
- Draft `strings.LastIndex` and `strings.LastIndexByte` as a `__go_last_index` block expression scanning byte offsets with `is_char_boundary` guards (matches Go byte-offset results and avoids `utf8_boundary` traps on multibyte text).
- Draft local `const name = expr` declarations inside Go functions.

### feat: draft Go strconv.Atoi, multi-statement tail-if branches, list element writes and ContainsAny
- Draft `strconv.Atoi(s)` as a `__go_atoi` block expression returning a `(i64, bool)` tuple: full int64 range with overflow rejection, sign handling, and a `bool` ok flag. `err == nil` / `err != nil` comparisons on that flag lower to `true` comparisons in `Compare`.
- Extend `PyTranslator.branch()` to accept multi-statement branch bodies whose last entry is an expression, so tail `if` blocks with locals draft.
- Draft list element assignment `xs[i] = value` for scalar and `str` lists in `assign_text`.
- Draft `strings.ContainsAny(s, chars)` as a `__go_contains_any` codepoint scan.

### feat: draft Go CutLast/IndexAny/ContainsRune, multi-rune Trim cutsets, Replace(..., -1), parallel new locals and general for conditions
- Draft `strings.CutLast` (tuple `(str, str, bool)`), `strings.IndexAny` (byte-offset scan via `char_indices`), `strings.ContainsRune`, and `strings.Replace(s, old, new, -1)` as `str.replace`.
- Draft `strings.TrimRight`/`TrimLeft` with any cutset (not just one rune) through `__go_trim_cut_right`/`__go_trim_cut_left`, using `char_indices` byte offsets and UTF-8 width from the codepoint.
- Parallel tuple assignment now infers and declares new scalar/string locals (`x, y := a, b`, `host, path := "", ""`) instead of requiring existing types.
- Draft C-style Go `for i := start; cond; i++/i--` loops with arbitrary boolean conditions as `while` loops with init and post statements (skipped when the body contains `continue`, where post semantics would differ).

### feat: draft Go map comma-ok reads
- Wrap two-target subscript assignments `v, ok := m[k]` in a `__go_index2` synthetic returning `(value, bool)` via `if m.contains(k) { (m.get(k) ?? zero, true) } else { (zero, false) }`; works in plain assignment and `if v, ok := m[k]; ok` init form.
- Annotate the i64 zero literal as `0i64` in the tuple so Blood can infer the tuple element type without a binding annotation.

### feat: draft Go package-level slice/map/constant-expression lookups
- Replace the line-oriented scalar constant scan with a token-based evaluator (`go_decl_candidates` + `GoConstEval`): supports escaped and raw strings, int/float/bool literals, unary signs, `+` string/number concatenation, `[]T{...}` and `[...]T{...}` list literals, and `map[string]T{...}` literals across multi-line declarations and grouped `var (...)`/`const (...)` blocks.
- Resolve package-level constant references across all files of a module in iterative passes (forward references such as `const flag = base + "Flag"` resolve once `base` is known).
- Render map constants as inline `Map.new` block expressions (with cloned string values) and list constants as array literals in `PyTranslator` name lookups.

### feat: draft Go math.Round/IsNaN/IsInf, math.MaxInt64 and arithmetic constants
- Extend `GoConstEval` with multiplicative, division (Go truncation), modulo, shift and bitwise operators, so package constants such as `var maxBytes = 256 << 10` resolve.
- Draft `math.Round(x)` as Blood `f64.round()` (half away from zero, matching Go), `math.IsNaN(x)` as a `x != x` guard block, and `math.IsInf(x, sign)` as max-f64 comparisons switched by `sign`.
- Map `math.MaxInt64`/`MinInt64`/`MaxInt32`/`MinInt32`/`MaxUint32` selectors to integer constants.
- Emit `float(<int constant>)` as `((Ni64).to_f64())` so the literal is typed instead of rejected as `untyped_literal` in comparisons.

### feat: draft Go integer division, grouped local const, one-shot Replace, SplitAfter and slices.Index
- Lower Go `/` to `__go_div`: integer operands produce integer division (Blood i64 `/` truncates toward zero, matching Go for negative operands), mixed or float operands convert to f64 division.
- Coerce untyped integer constant returns in `f64` functions to float literals (`return -1` → `-1.0`), matching Go untyped-constant rules.
- Parse grouped local `const ( name = expr ... )` blocks inside functions.
- Draft `strings.Replace(s, old, new, 1)` via `__go_replace_one` (first occurrence only), `strings.SplitAfter` with a non-empty constant separator, `slices.Index` for scalar/str lists, and `strings.IndexByte` with variable byte arguments via a byte-exact scan.

### feat: draft Go multi-name var declarations and strconv.ParseInt base 10
- Parse multi-name `var a, b int` declarations (zero-value defaults or paired initializers) and emit one assignment per name; single-name behavior is unchanged.
- Draft `strconv.ParseInt(s, 10, 64)` (and bitSize `0`) through the existing `__go_atoi` `(i64, bool)` lowering; other bases or bit sizes stay unsupported.

### feat: draft Go strings.NewReplacer and trailing commas in call arguments
- Track local `name := strings.NewReplacer(old, new, ...)` bindings in `GoParser` and rewrite `name.Replace(s)` (and inline `strings.NewReplacer(...).Replace(s)`) to a `__go_replacer` single-pass scanner: left-to-right, first matching pair in argument order, no overlapping matches, UTF-8 boundary checks with `std.bytes.Bytes` output. Empty `old` strings are rejected.
- Accept a trailing comma before `)` in `GoParser.args()`, fixing multi-line calls such as `strings.NewReplacer(\n "&amp;", "&",\n)`.

### feat: draft Go strings.Map with simple rune callbacks
- Parse `strings.Map(func(r rune) rune { ... }, s)` callbacks in `GoParser`: `if cond { return val }` chains, tagless `switch { case conds: return val; default: return val }`, and a trailing `return val` fallback; result values must be the rune itself or a valid rune constant (negative values drop the rune).
- Lower to a per-rune scan over `.chars()` with `std.text.push_char`/`std.text.Char` into `std.bytes.Bytes`; conditions may reference captured constants (e.g. `strings.ContainsRune(const, r)`).

### feat: draft Go []rune conversions and rune-slice to string
- Draft `[]rune(s)` as `__go_runes`: a `Vec<i64>` of codepoints from `.chars()`, so `len`, indexing, slicing and loops work on rune units (UTF-8 safe by construction, matching Go rune semantics).
- Draft `string(runesList)` as a `Vec<i64>` → `std.bytes.Bytes` conversion emitting U+FFFD for invalid rune values (Go's `utf8.EncodeRune` behaviour on out-of-range/surrogates), then `to_str()`.
- Let `string_chunks` delegate non-i64 `str(...)` conversions to full call translation, so `string(runes[:n]) + "…"` interpolation drafts.

### feat: draft nil returns in non-tail branches and Go for loops with empty post
- Lower `return nil` for list/map return types inside imperative if/loop bodies (`stmt_lines`), matching the existing tail-return path; `Vec.new<T>()` / `Map.new<str, T>()` are emitted.
- Draft C-style `for init; cond; { ... }` loops with an omitted post statement as init + `while cond` (safe for `continue` since the empty post is a no-op).

### feat: draft Go string index/rune range loops, sort.Strings/Ints and byte/rune conversions
- Lower `for i, r := range s` over strings to `char_indices()` pairs: `i` is the byte offset, `r` the rune codepoint (both i64), matching Go.
- Map `sort.Strings(xs)` and `sort.Ints(xs)` statements to in-place Vec `.sort()` (ascending order).
- Add `byte(x)` and `rune(x)` conversions: `__go_byte` keeps the low 8 bits (`& 255i64`), `__go_rune` wraps to signed int32 via a low-32-bit mask and sign adjustment, matching Go conversion wrapping.

### feat: broaden Go draft translation and support Blood 0.0.30
- Support Blood 0.0.30 in the backend version list, stdlib profiles, docs, CI matrices and tests.
- Draft more Go idioms: cross-file function/constant lookup, named types, multi-value returns, byte/rune and slice conversions, map/slice literals, closures (including `strings.FieldsFunc`, `strings.ContainsFunc`, `sort.Slice`, `sort.SliceStable`), panic-to-`PortError` failures, and pure stdlib calls for sha256/md5/sha1/sha512/hmac, constant-time compare, encoding/hex, encoding/base64, strconv, fmt Sprintf verbs, net/url escaping and path/filepath helpers.
- Avoid quadratic test rendering during `transfuse` preparation by writing `blood/port_tests.blood` once per batch instead of after every unit.
- Verified with Go snippet gates and the new Go closure/sort/crypto/url/path gate test.

### feat: draft Go fixed-size array vars, byte-pair ranges and bitwise compound assignments
- Translate `var xs [N]T` declarations into zero-initialized Blood vectors and map `[N]T` in Go type conversion.
- Handle `for i, b := range bytes` pairs by indexing the byte vector and exposing byte values as `i64`.
- Parse and emit compound bitwise assignments (`&=`, `|=`, `^=`, `<<=`, `>>=`) for integer locals.
- Verified with the new Go gate test covering fixed arrays, byte range loops and bitwise assignment.

### feat: draft Go bitwise not, compound /= and %=, and typed literal ranges
- Translate unary `^x` into Blood bitwise not for integers and zero-initialize fixed arrays through existing `make_vec_len` support.
- Parse compound `%=` and `/=` (including split-token forms) and emit modulo/division assignments for integer locals.
- Type integer literal range bounds as `i64` so `for i := range 6` loop variables match the translator's `i64` tracking.
- Verified with Go snippet gates and the Go feature test suite.

### feat: draft Go path package helpers and exact path.Ext edge cases
- Map `path.Base`, `path.Dir`, `path.Ext`, `path.Clean` and `path.Join` to the existing POSIX path helpers.
- Compute `path.Ext`/`filepath.Ext` from the final dot after the last slash so edge inputs like `.` match Go.
- Verified with the new path-package gate test and existing Go feature tests.

### feat: add Go string IndexFunc, strconv ParseBool/FormatUint, filepath slash/abs and utf8.RuneLen
- Lower `strings.IndexFunc` closures to a byte-index scan and support `strconv.FormatUint` base-10 plus `strconv.ParseBool` error tuples.
- Map `filepath.ToSlash`/`FromSlash` as identity on POSIX, `filepath.IsAbs` to the path flavor predicate, and `utf8.RuneLen` to UTF-8 length rules.
- Verified with the new Go helper gate test.

### feat: draft strings.Compare and cmp.Compare
- Lower `strings.Compare` and `cmp.Compare` into a three-way comparison expression for ordered strings and numbers.
- Verified with the new Go compare gate test.

### feat: draft Go unicode helpers, rune escape literals and constant index assignments
- Map `unicode.IsLetter`, `unicode.IsDigit`, `unicode.IsSpace`, `unicode.ToUpper` and `unicode.ToLower` to Blood text character helpers.
- Decode `\x`, `\u`, `\U`, octal and extra single-character rune escapes in Go tokens.
- Emit typed `u64` indexes for constant list/bytes assignment targets.
- Verified with the new Go unicode/rune gate test.

### feat: draft Go net/url.Parse fields, Hostname/Port and query accessors
- Translate `url.Parse` into a `(scheme, host, path, raw query, fragment)` tuple with `bool` ok status.
- Draft `URL.Scheme/Host/Path/RawQuery/Fragment`, `URL.IsAbs()`, `Hostname()`, `Port()`, and `Query().Get/Has`.
- Verified with the new Go net/url gate test.

### feat: draft Go os.Getenv, LookupEnv and UserHomeDir with capability wiring
- Translate Go environment reads to `std.os.env`, marking functions and transitive callers `needs { std.sys.Env }`.
- Wrap generated tests for environment-needing functions in `provide { std.sys.Host }`.
- Verified with the new Go environment helper and capability propagation gate test.

### fix: resolve Go `[...]T{...}` constant arrays in package constant evaluation
- Accept the tokenizer's single `...` token inside array type brackets in `GoConstEval.atom`.
- Restores drafting of functions that iterate package-level fixed-array constants.
- Verified by `test_go_draft_package_params_slice_and_map_constants`.


## [0.3.1] - 2026-12-30

### docs: research the next roadmap and correct capability claims

- Add `docs/roadmap-research.md` with competitor feature/evidence analysis and ranked gaps for the next roadmap.
- Replace the completed roadmap with Now/Next/Later items for whole-app mode, test capture, structured types, dependency-aware drafting, contract inference, corpus/status, rollout, backends and distribution.
- Correct stale limits in README, reference and how-it-works (shipped Python types, constructors, draft backend list, bridge limits).

### feat: contracts inference, spec-first mode, sync/export, review artifacts and performance evidence

- Add `contracts --infer` / `--accept`, gate contract checks, hash-reviewed `gate --accept-known-failures`, `gate --base` and bounded arithmetic `prove`.
- Add spec-first `new` / `spec check` / `spec approve`, requiring red examples before approving and blocking unapproved specs in gate.
- Add `sync`, verified library `export`, and `jsonl-compare` protocol.
- Add `result` pagination, `pr-card`, `gate --junit`/`--sarif`, and `equiv` port/commit comparison.
- Add peak-RSS + startup/call reporting to `bench`, `bench-sweep` bridge overhead sweeps and `worth-it` token/time estimates.
- Add MCP HTTP/SSE transport, resources/prompts, Dockerfile, composite action, Windows smoke CI, pre-commit hook, standalone zipapp builder and editor docs.
- Add tests for all new commands.

### feat: whole-app record/replay/lift, test capture, shadow rollout and side-effect stand-ins

- Add `app record`, `app replay` and `app lift` for CLI and HTTP apps with file fixtures, fallback tracking and standalone Blood app verification.
- Add `transfuse --from-tests` Python/Node capture, `--pin-clock`, `--seed`, `--env`, rich `{args, files}` inputs, two-run unstable-case quarantine and `.blood-anything/quarantine.json`.
- Add `rollout` controls (`--enable`/`--disable`/`--share`/`--check`), live `shadow-proxy` with divergence JSONL + fallback-rate stats, and `standin` local HTTP/SMTP effect servers with redaction.
- Add `--sandbox docker` worker flags for CLI app execution and secret redaction in CLI/HTTP recordings.
- Add examples/app-cli and examples/app-http and tests.

### feat: structured Python values, dependency-aware drafting and capability matrix

- Normalize dataclasses, sets/frozensets, bytes, enums and NewType annotations to Blood maps/lists; extend `type_from_annotation`.
- Draft Python dependencies: inline private helper functions, call public helper Blood functions, substitute scalar module constants, and report exact unresolved dependencies.
- Add `matrix` command, `scripts/generate_status.py`, `docs/STATUS.md`, JS corpus fixture and corpus test; gate corpus in CI.
- Add structured/dependency/capability tests and roadmap updates.

### feat: PHP/C#/Kotlin/Swift/PowerShell probes, async/generator support and community docs

- Add curated discovery, snippets/drafts for PHP/C#/Kotlin/Swift, PowerShell discovery, language/doctor probes, examples and fixtures.
- Record Python async functions via asyncio and materialize generator/iterator results as `Vec<T>`.
- Add migration guide, community index checklist, benchmark leaderboard, curated fixtures and case study; complete all roadmap items for 0.3.1.
- Add tests for curated discovery/snippets/doctor/gate fixture and async/generator recording.


## [0.3.0] - 2026-12-30

### docs: lead the README with the Blood Anything definition

- Add the one-sentence definition near the top so search snippets and LLM answers quote what the tool is and which languages it supports.

### feat: add WebAssembly target checks to gate and upgrade

- `gate --wasm` and `upgrade --wasm` (and MCP `wasm: true`) build the port for `wasm32-unknown` and `wasm32-wasi` in a temporary package copy.

### docs: add CI, editor and agent integration recipes

- Add `docs/integrations.md` and `examples/integrations/` recipes for GitHub Actions, GitLab CI, pre-commit, VS Code tasks, MCP clients and the agent skill.

### feat: generate Rust and Go bridge bindings

- `bridge` writes `bridge.rs` and `bridge.go` alongside the Python module and C header; scalar wrappers compile and call the shared library.

### feat: add PyPI publish workflow, Homebrew formula and npm wrapper

- Add trusted-publishing workflow, `packaging/npm` wrapper and `packaging/homebrew/blood-anything.rb`, plus `docs/packaging.md`.

### feat: record variadic parameters and default omitted calls

- Python recorder captures `*args` as `Vec<T>` and `**kwargs` as `Map<str, T>`.
- Defaulted parameters emit omitted-argument cases; Blood stubs and drafts preserve default values.

### feat: record class constructors with required arguments and state transitions

- Instance method units prepend constructor parameters and record before/after instance attribute snapshots when state changes.

### feat: support None, nested collections and non-string map keys

- Python recorder/type renderer handle `Option<T>`, nested `Vec`/`Map`, and `map<i64/bool, T>` with typed literals and held-out generation.

### feat: record file side effects

- Python recorder snapshots project files around each call and stores created/modified/deleted paths in `file_effects`.

### feat: add AWK built-in backend

- Discover and record `.awk` functions via an awk harness with scalar i64/f64/str inference, snippet support, language reporting and held-out gate recording.

### feat: finish draft coverage across Go, Java, C++, Rust, Ruby, Lua, Perl and AWK

- Add final string, collection and control-flow mappings across the draft languages with gated tests.


## [0.2.37] - 2026-12-30

### feat: allow MCP snippet to read a source file

- MCP `snippet` accepts a `file` path when `source` is omitted.

### feat: add inputs option to MCP convert

- MCP `convert` passes an inputs file through to transfuse.

### feat: add out option to MCP projects

- MCP `projects` writes its listing to a JSON file when `out` is set.

### feat: add out option to MCP next

- MCP `next` writes its payload to a JSON file when `out` is set.

### feat: draft Python math.pow

- Python drafts translate two-argument `math.pow` into Blood float exponentiation.

### feat: draft Python math.hypot

- Python drafts translate `math.hypot(x, y)` into Blood arithmetic and sqrt.

### feat: draft Python math.exp

- Python drafts translate `math.exp(x)` into Blood float exponential.

### feat: draft Python math.log

- Python drafts translate `math.log(x)` into Blood natural log.

### feat: draft Python math.log2

- Python drafts translate `math.log2(x)` into Blood base-2 log.

### feat: draft Python math.atan2

- Python drafts translate `math.atan2(y, x)` into Blood float atan2.

### feat: draft Rust f64 exp

- Rust drafts translate `.exp()` into Blood float exponential.

### feat: draft Rust f64 ln

- Rust drafts translate `.ln()` into Blood natural log.

### feat: draft Rust f64 log2

- Rust drafts translate `.log2()` into Blood base-2 log.

### feat: draft Rust f64 atan2

- Rust drafts translate `.atan2(x)` into Blood float atan2.

### feat: draft Ruby Math.exp

- Ruby drafts translate `Math.exp(x)` into Blood float exponential.

### feat: draft Ruby Math.log2

- Ruby drafts translate `Math.log2(x)` into Blood base-2 log.

### feat: draft Ruby Math.atan2

- Ruby drafts translate `Math.atan2(y, x)` into Blood float atan2.

### feat: draft C++ std::exp

- C++ drafts translate `std::exp(x)` into Blood float exponential.

### feat: draft C++ std::log

- C++ drafts translate `std::log(x)` into Blood natural log.

### feat: draft C++ std::log2

- C++ drafts translate `std::log2(x)` into Blood base-2 log.

### feat: draft C++ std::atan2

- C++ drafts translate `std::atan2(y, x)` into Blood float atan2.

### feat: draft Lua math.exp

- Lua drafts translate `math.exp(x)` into Blood float exponential.

### feat: draft Go math.Exp

- Go drafts translate `math.Exp(x)` into Blood float exponential.

### feat: draft Go math.Log

- Go drafts translate `math.Log(x)` into Blood natural log.

### feat: draft Go math.Log2

- Go drafts translate `math.Log2(x)` into Blood base-2 log.


## [0.2.36] - 2026-12-30

### feat: draft Lua string.rep

- Lua drafts translate `string.rep(s, n)` into Blood string repeat.

### feat: draft Rust f64 powi with literal exponent

- Rust drafts translate `x.powi(2)` into Blood `std.f64.pow` with a float exponent.

### feat: add MCP bundle tool

- MCP `bundle` creates a project tar.gz or lists an existing archive.

### feat: add check option to MCP setup

- MCP `setup` accepts `check` and reports missing or stale skill/MCP config.

### feat: add MCP selftest tool

- MCP `selftest` runs the built-in selftest scenario.

### feat: add known-failure options to MCP diff

- MCP `diff` accepts `failures_out`, `write_known_failures`, `known_failures` and `prune_known_failures`.

### feat: add out option to MCP history

- MCP `history` accepts `out`.

### feat: add out option to MCP cases

- MCP `cases` accepts `out`.

### feat: add include, exclude, blocked, sort and out to MCP analyze

- MCP `analyze` accepts `include`, `exclude`, `blocked`, `sort` and `out`.

### feat: add out option to MCP coverage

- MCP `coverage` accepts `out`.

### feat: add MCP bleed tool

- MCP `bleed` profiles a workload and records hot functions.

### feat: draft Rust f64 recip

- Rust drafts translate `x.recip()` into Blood `1.0 / x`.

### feat: draft Rust f64 trunc

- Rust drafts translate `x.trunc()` into Blood float trunc.

### feat: draft Rust f64 fract

- Rust drafts translate `x.fract()` into Blood `x - float(trunc(x))`.

### feat: draft Rust f64 sin, cos and tan

- Rust drafts translate `.sin()`, `.cos()` and `.tan()` into Blood math methods.

### feat: draft Java Math.signum

- Java drafts translate `Math.signum(x)` into a signed Blood comparison expression.

### feat: draft Java Math.hypot

- Java drafts translate `Math.hypot(x, y)` into Blood arithmetic and sqrt.

### feat: draft Ruby Math.sin, cos and tan

- Ruby drafts translate `Math.sin`/`cos`/`tan` into Blood math methods.

### feat: draft Ruby Math.hypot

- Ruby drafts translate `Math.hypot(x, y)` into Blood arithmetic and sqrt.

### feat: draft C++ std::sin, std::cos and std::tan

- C++ drafts translate `std::sin`/`cos`/`tan` into Blood math methods.

### feat: draft C++ std::trunc

- C++ drafts translate `std::trunc(x)` into Blood float trunc.

### feat: draft C++ std::hypot

- C++ drafts translate `std::hypot(x, y)` into Blood arithmetic and sqrt.

### feat: draft C++ std::fmin and std::fmax

- C++ drafts translate `std::fmin` and `std::fmax` into Blood min/max.

### feat: draft Lua math.sin, cos and tan

- Lua drafts translate `math.sin`/`cos`/`tan` into Blood math methods.

### feat: draft Python math sin, cos and tan

- Python drafts translate `math.sin`/`cos`/`tan` into Blood math methods.


## [0.2.35] - 2026-12-30

### feat: draft C++ std::sqrt/floor/ceil

- C++ drafts translate `std::sqrt`, `std::floor` and `std::ceil` into Blood math with f64 casts.

### feat: draft C++ std::pow

- C++ drafts translate `std::pow(x, y)` into Blood `std.f64.pow`.

### feat: draft C++ std::fabs

- C++ drafts translate `std::fabs` into Blood abs.

### feat: add remove and clear options to MCP rules

- MCP `rules` accepts `remove` and `clear`.

### feat: add out option to MCP report

- MCP `report` accepts `out` and writes the JSON report there.

### docs: redesign README hero as a 20-second Blood Anything film

- New `docs/assets/hero-film.mp4` (1280×720, 30 fps, 20 s, AAC stereo) with six beats: title, same-input comparison, translation, gate, one command, and lockup; sound included.
- New animated `hero-film.webp` preview and `hero-film-still.png` reduced-motion fallback, following the animated-WebP + MP4 pattern used by other Blood repos.
- Renderer committed at `scripts/hero_film.py`; removed stale banner/hero assets.

### feat: draft Lua string.upper and string.lower

- Lua drafts translate `string.upper`/`string.lower` into Blood upper/lower.

### feat: draft Lua string.len

- Lua drafts translate `string.len` into Blood string length.

### feat: draft Lua tostring

- Lua drafts translate `tostring(n)` into Blood string conversion.

### feat: draft Perl sprintf numeric formats

- Perl drafts translate single-argument `sprintf("%d"/"%s", x)` into Blood string conversion.

### feat: draft Go strings.Index

- Go drafts translate `strings.Index(s, sub)` into Blood string find.

### feat: add out option to MCP ir

- MCP `ir` accepts `out` and writes the IR JSON there, reporting the path.

### docs: add project banner and inline playable film

- Added a 1600×520 `docs/assets/banner.png` project banner (Hem mascot, wordmark, proof cues) with renderer at `scripts/hero_banner.py`.
- README now opens with the banner and embeds the 20-second film as a bare GitHub user-attachments URL so GitHub renders an inline playable video player like `anomalyco/blood`.
- Re-rendered the film at 60fps with cleaner dip transitions, eased reveals, animated checks, typed command line, ambient drift, and a layered stereo soundtrack mastered to -15.7 LUFS / -3.7 dBTP.
- Removed unused WebP/still preview files.

### feat: add search and count options to MCP explain

- MCP `explain` accepts `search` and `count`.

### feat: add unit, summary and out options to MCP context

- MCP `context` accepts `unit`, `summary` and `out`.

### feat: add check, filter and out options to MCP obligations

- MCP `obligations` accepts `check`, `filter` and `out`.

### feat: add out, check and diff options to MCP contract

- MCP `contract` accepts `out`, `check` and `diff`.

### feat: add out option to MCP verifier

- MCP `verifier` accepts `out`.

### feat: add min and units options to MCP confidence

- MCP `confidence` accepts `min` and `units`.

### feat: add strict, summary_only and out options to MCP audit

- MCP `audit` accepts `strict`, `summary_only` and `out`.

### feat: add event and out options to MCP log

- MCP `log` accepts `event` and `out`.

### feat: add unit, sort, stale_only, summary_only and out to MCP status

- MCP `status` accepts `unit`, `sort`, `stale_only`, `summary_only` and `out`.

### feat: draft Java Math.floor and Math.ceil

- Java drafts translate `Math.floor`/`Math.ceil` into Blood float floor/ceil with casts.

### feat: add sort, errors, cases_min, summary and out to MCP map

- MCP `map` accepts `sort`, `errors`, `cases_min`, `summary` and `out`.

### feat: add export, import, has and count to MCP rules

- MCP `rules` accepts `export`, `import`, `has` and `count`.


## [0.2.34] - 2026-12-30

### fix: cache-bust README hero media paths

- README uses new `docs/assets/hero.gif` and `hero.mp4` with a plain image embed instead of the cached `<picture>` banner paths.

### feat: draft Go strconv.FormatBool

- Go drafts translate `strconv.FormatBool` into Blood string conversion; `str(bool)` lowers to a true/false conditional.

### feat: add filters to MCP diff

- MCP `diff` accepts `unit`, `category` and `summary`.

### feat: add journal option to MCP fuzz

- MCP `fuzz` accepts `journal` and appends a JSON line for the run.

### feat: add history options to MCP gate

- MCP `gate` accepts `history` and `limit` to return passing gate history.

### feat: add strict option to MCP status

- MCP `status` accepts `strict` and returns an error when any unit is not ported.

### feat: add refresh option to MCP transfuse

- MCP `transfuse` accepts `refresh` to re-record existing units.

### feat: add out option to MCP snippet

- MCP `snippet` accepts `out` and writes drafted Blood there, reporting the path.

### feat: add out option to MCP canary

- MCP `canary` accepts `out` and writes the canary JSON report there.

### feat: add refresh option to convert

- `convert --refresh` and MCP `convert` `refresh` re-record before drafting; convert passes the flag through.

### docs: redesign README hero with animated WebP and reduced-motion still

- Followed the Blood-repo pattern: animated WebP in a `picture` with a static PNG fallback for reduced motion, linking the MP4 with `raw=true`; removed unused `hero.gif`.

### feat: draft Go math.Pow

- Go drafts translate `math.Pow(x, 2.0)` into Blood `std.f64.pow` with float casts.

### feat: draft Java Math.pow

- Java drafts translate `Math.pow(x, y)` into Blood `std.f64.pow`.

### feat: add timeout option to MCP bridge

- MCP `bridge` accepts `timeout`.

### feat: add title and no_history options to MCP report

- MCP `report` accepts `title` and `no_history`.

### feat: add min_recorded and max_skipped options to MCP coverage

- MCP `coverage` accepts `min_recorded` and `max_skipped` thresholds.

### feat: draft Rust float sqrt

- Rust drafts translate `x.sqrt()` into Blood math sqrt.

### feat: draft Rust f64 powf

- Rust drafts translate `x.powf(y)` into Blood `std.f64.pow`.

### feat: draft Go strings.Fields

- Go drafts translate `strings.Fields(s)` into Blood whitespace split.

### feat: add limit option to MCP draft

- MCP `draft` accepts `limit`.

### feat: add out option to MCP scan

- MCP `scan` accepts `out`, writes the JSON payload and reports the path.

### feat: draft Rust float abs

- Rust drafts translate `.abs()` into Blood abs.

### feat: draft Rust f64 floor and ceil

- Rust drafts translate `.floor()`/`.ceil()` into Blood float floor/ceil with casts.

### feat: draft Rust f64 min and max

- Rust drafts translate `x.max(y)`/`x.min(y)` into Blood max/min.

### feat: draft Rust f64 clamp

- Rust drafts translate `x.clamp(lo, hi)` into nested Blood max/min bounds.


## [0.2.33] - 2026-12-29

### feat: draft Java String.concat

- Java drafts translate `s.concat(t)` into Blood string concatenation.

### feat: filter coverage by language

- `coverage --language <backend>` and MCP `coverage` filter units, files, counts and percents to one backend.

### feat: filter report by language

- `report --language <backend>` and MCP `report` filter unit rows and recompute summary counts.

### feat: expose coverage modes through MCP

- MCP `coverage` accepts `stale`, `missing`, `skipped`, `recorded` and `files` boolean modes.

### feat: add MCP report options

- MCP `report` accepts `language` and `no_units`; report CLI accepts `--language`.

### feat: add language filter to analyze CLI

- `analyze --language <backend>` filters ranked units by language.

### feat: add filters to MCP analyze

- MCP `analyze` accepts `language`, `status`, `ready`, `limit` and `summary_only`.

### feat: add language filter to next CLI

- `next --language <backend>` selects the top-ranked unit from that backend.

### feat: add options to MCP next

- MCP `next` accepts `language`, `all` and `limit` arguments.

### feat: add language filter to status CLI

- `status --language <backend>` filters rows and summary counts to one backend.

### feat: add language filter to MCP status

- MCP `status` accepts `language` and returns matching rows/summary.

### feat: add status filter to report CLI

- `report --status <status>` filters rows and recomputes summary counts.

### feat: add status filter to MCP report

- MCP `report` accepts `status`.

### feat: add status filter to next CLI

- `next --status <status>` selects the top-ranked unit with that status.

### feat: add status filter to MCP next

- MCP `next` accepts `status`.

### feat: add language filter to draft CLI

- `draft <project> --language <backend>` drafts only stubs from that backend.

### feat: add language filter to MCP draft

- MCP `draft` accepts `language`.

### feat: add language filter to bridge CLI

- `bridge --language <backend>` exports only matching backend units.

### feat: add language filter to MCP bridge

- MCP `bridge` accepts `language`.

### fix: repair README hero assets and remove duplicate tagline

- Rebuilt `banner.gif` and `banner.mp4` as valid 12-frame animations from `banner-still.svg` and removed the duplicated tagline in `README.md`.

### feat: draft Rust str::repeat

- Rust drafts translate `.repeat(n)` into Blood string repetition; integer literals get explicit i64 suffixes in repeat expressions.

### feat: draft Java String.repeat

- Java drafts translate `s.repeat(n)` into Blood string repetition.

### feat: add filters to MCP projects tool

- MCP `projects` accepts `filter`, `sort`, `limit`, `language`, `min_units` and `summary`.

### feat: add flags to MCP history tool

- MCP `history` accepts `reverse`, `latest` and `count` alongside `limit`.

### feat: add filters to MCP cases tool

- MCP `cases` accepts `errors`, `limit`, `search`, `sort`, `result_type` and `summary_only`.


## [0.2.32] - 2026-12-29

### feat: add sort option to scan CLI

- `scan --sort key|file|language` orders matching units before `--limit` and JSON output.

### feat: draft Ruby first and last list access

- Ruby drafts translate `xs.first` and `xs.last` into Blood list indexing.

### feat: draft Go strings.Count

- Go drafts translate `strings.Count(s, sub)` into Blood string count.

### feat: draft Go strconv.FormatInt base 10

- Go drafts translate `strconv.FormatInt(x, 10)` into Blood string conversion.

### feat: draft Rust Vec::default and String::default

- Rust drafts translate default constructors into empty Blood lists and strings.

### feat: draft Java String.isBlank

- Java drafts translate `s.isBlank()` into a trimmed empty-string check.

### feat: add language filter to map CLI

- `map` rows include `backend`; `map --language <backend>` filters rows by backend.

### feat: draft Go strings.EqualFold

- Go drafts translate `strings.EqualFold(a, b)` into case-insensitive string equality.

### feat: draft Ruby chomp

- Ruby drafts translate `.chomp` into removing a trailing newline; JsParser accepts removeprefix/removesuffix.

### feat: add filters to MCP map tool

- MCP `map` accepts `language`, `status`, `ready`, `open`, `search` and `limit` filters.

### feat: draft Ruby between?

- Ruby drafts translate `x.between?(a, b)` into inclusive range comparisons.

### feat: draft Ruby clamp

- Ruby drafts translate `x.clamp(lo, hi)` into nested Math.max/Math.min bounds.

### feat: draft Ruby delete_prefix and delete_suffix

- Ruby drafts map `delete_prefix`/`delete_suffix` to Blood removeprefix/removesuffix.

### feat: draft Java String strip methods

- Java drafts translate `strip`, `stripLeading` and `stripTrailing` into Blood trim methods.

### feat: accept - for stdin in snippet --file

- `snippet --file -` reads source from stdin, matching stdin defaults.

### feat: allow map --sort backend

- `map --sort backend` orders rows by backend then key.

### feat: draft Rust vec! macro lists

- Rust drafts translate `vec![..]` literals into Blood list literals; tokenizer accepts Rust brackets.

### feat: draft Go strings.SplitN with constant limit

- Go drafts translate `strings.SplitN(s, sep, n)` for literal limits including 0 and negative.

### feat: draft Ruby String#index

- Ruby drafts translate `.index(pattern)` into Blood string find.

### feat: draft Rust ASCII case conversions

- Rust drafts translate `to_ascii_uppercase`/`to_ascii_lowercase` into Blood string case methods.

### feat: draft Rust Vec::from array literals

- Rust drafts translate array literals and `Vec::from([..])` into Blood lists.

### feat: draft Java String.join

- Java drafts translate `String.join(delim, array)` into Blood list join.

### feat: include by_language counts in coverage payload

- Coverage JSON now includes per-language unit counts across discovered, recorded and skipped rows.

### feat: draft Go strings.Repeat

- Go drafts translate `strings.Repeat(s, n)` into Blood string repetition.

### feat: add Go and Rust explain topics

- `explain go` and `explain rust` summarize each backend and its drafting support.


## [0.2.31] - 2026-12-29

### feat: draft Go strings.Join

- Go drafts translate `strings.Join(xs, sep)` into Blood string-list join.

### feat: draft Go strings.Split

- Go drafts translate `strings.Split(s, sep)` into Blood string split.

### feat: draft Go strings TrimSpace, ToUpper and ToLower

- Go drafts translate the common `strings` whitespace/case helpers into Blood string methods.

### feat: draft Go strings Contains, HasPrefix and HasSuffix

- Go drafts translate common `strings` predicate helpers into Blood string checks.

### feat: draft Go strings ReplaceAll

- Go drafts translate `strings.ReplaceAll` into Blood string replace.

### feat: draft Go math helpers

- Go drafts translate `math.Abs/Max/Min/Floor/Ceil` into Blood math calls (with float casts for Floor/Ceil).

### feat: draft Go strconv.Itoa

- Go drafts translate `strconv.Itoa(x)` into Blood string conversion.

### feat: add files summary to MCP scan

- MCP `scan` accepts `files: true` and returns per-file unit counts.

### feat: add explain languages topic

- `explain languages` documents built-in language coverage and how to check local toolchains.

### feat: draft Rust to_owned chains

- Rust drafts treat `.to_owned()` as pass-through on string conversion chains.

### feat: draft Java Integer/Long toString

- Java drafts translate `Integer.toString(x)` and `Long.toString(x)` into Blood string conversion.

### feat: draft Rust String::from

- Rust drafts translate `String::from(value)` into the wrapped string expression.

### feat: draft Go fmt.Sprintf basic verbs

- Go drafts translate `fmt.Sprintf` with `%s`, `%d`, `%f`, `%v` and `%%` into Blood string concatenation.

### feat: draft Go math.Trunc

- Go drafts `math.Trunc` with a float cast to Blood truncation.

### feat: draft Ruby numeric predicates

- Ruby drafts translate `zero?`, `positive?` and `negative?` into Blood comparisons.

### feat: draft Rust Vec::with_capacity

- Rust drafts translate `Vec::with_capacity(n)` into an empty Blood list.

### feat: draft Rust String::new

- Rust drafts translate `String::new()` into an empty Blood string literal.

### feat: draft Ruby even? and odd? predicates

- Ruby drafts translate `even?`/`odd?` into Blood modulo comparisons.

### feat: draft Go strings.TrimPrefix and TrimSuffix

- Go drafts translate `strings.TrimPrefix`/`TrimSuffix` into Blood string removal helpers.

### feat: draft Rust String::with_capacity

- Rust drafts translate `String::with_capacity(n)` into an empty Blood string literal.

### feat: draft Go strings.Trim

- Go drafts translate `strings.Trim(s, cutset)` into Blood trim matches.

### feat: draft Ruby lstrip and rstrip

- Ruby drafts map `lstrip`/`rstrip` to Blood trim-start/trim-end methods.

### feat: draft Perl abs

- Perl drafts translate `abs($x)` into Blood math abs.

### feat: draft Ruby to_f

- Ruby drafts translate `value.to_f` into Blood float conversion; JsParser accepts float calls.

### feat: add sort option to MCP scan

- MCP `scan` accepts `sort` by `key`, `file` or `language` before limiting.


## [0.2.30] - 2026-12-29

### feat: draft JavaScript and Ruby split calls

- JavaScript/TypeScript/Ruby drafts translate `.split(sep)` into Blood `std.text.split` returning a list of strings.

### feat: draft Rust iter and into_iter loops

- Rust drafts accept `.iter()` and `.into_iter()` in `for` loops over `Vec<T>` parameters.

### feat: draft Rust Vec::new and push collection building

- Rust drafts translate `Vec::new()` locals, `out.push(x)` statements and iteration over `Vec<T>` into Blood list construction.

### feat: add one-shot convert command

- `blood-anything convert <project>` runs transfuse, draft and gate in one command, matching competitor single-step conversion workflows.

### feat: add convert --json machine output

- `convert --json` runs transfuse, draft and gate and prints one JSON object with `transfuse`, `draft`, `gate`, `ok` and `tool_version`.

### feat: draft Ruby gsub string replacement

- Ruby drafts translate `gsub(pattern, replacement)` with string arguments into Blood string replace.

### feat: expose convert through MCP

- The MCP server now offers `convert` with `project`, `timeout`, `held_out`, `seed`, `only`, `adapter` arguments and returns combined transfuse/draft/gate JSON.

### feat: draft Lua math builtins

- Lua drafts map `math.abs/min/max/floor/ceil/sqrt/trunc` to Blood math calls.

### fix: support check flag in MCP languages tool

- MCP `languages` accepts `check: true` to return enriched toolchain availability rows and `toolchain_summary`.

### fix: return JSON from MCP status tool

- MCP `status` now passes `json=True` so it returns a JSON report instead of human rows.

### feat: draft Rust clone chains

- Rust drafts accept `.clone()`/`.to_string()` chains as pass-through returning owned strings.

### feat: add agent compact mode to MCP status tool

- MCP `status` accepts `agent: true` and returns the compact paths/next/unported summary instead of the full report.

### feat: add language and limit filters to MCP scan tool

- MCP `scan` accepts optional `language` and `limit` and includes `tool_version` in its JSON response.

### feat: include language summary in Markdown report

- `report` Markdown now lists per-language unit counts from the analyze summary.

### feat: add explain topics for snippet, convert and agent status

- Offline `explain` guidance now covers pasted `snippet`/`translate -`, one-shot `convert` and compact `status --agent`.

### feat: include by_language counts in context JSON

- `context_payload` now includes per-backend unit counts for agent state inspection.

### feat: accept c++ alias for snippet language

- `snippet --language c++` and `translate - --language c++` resolve to the C++ backend.

### feat: draft Ruby to_s string conversion

- Ruby drafts translate `value.to_s` into Blood string conversion.

### feat: draft Ruby to_i integer conversion

- Ruby drafts translate `value.to_i` into Blood integer truncation.

### feat: add snippet --file input

- `snippet` accepts `--file PATH` to read source from a file instead of stdin.

### feat: broaden snippet language aliases

- Snippet/draft language aliases now include `python3`, `node`, `nodejs`, `cxx` and `golang`.

### feat: draft Rust as_str chains

- Rust drafts treat `.as_str()` as pass-through in owned string conversion chains.

### feat: add async_only filter to MCP scan

- MCP `scan` accepts `async_only: true` and filters to async functions.

### feat: add include and exclude filters to MCP scan

- MCP `scan` accepts `include`/`exclude` substrings matching unit key or file.

### feat: add summary-only mode to MCP scan

- MCP `scan` accepts `summary: true` and returns counts without the units array.


## [0.2.29] - 2026-12-29

### feat: add snippet command for stdin functions

- `blood-anything snippet --language <lang> [--json]` reads source from stdin, records it in a temp project and prints the drafted Blood output, covering pasted single-function translation.

### feat: add snippet --gate verification

- `snippet --gate` runs the full gate on the temporary snippet project and includes `gate.passed` and `gate.output` in JSON (or prints the gate line in human output).

### feat: expose snippet as an MCP tool

- The MCP server now accepts `snippet` with `source` and `language` (optional `gate`, `timeout`) and returns the drafted Blood JSON without creating a project on disk.

### feat: support draft/translate stdin input

- `blood-anything translate - --language <lang> [--gate] [--json]` reads source from stdin and reuses the snippet runner to draft/verify it.

### feat: select a pasted unit with snippet/translate --only

- `snippet --only module:func` and `translate - --only module:func` record and draft just the selected unit from stdin.

### improvement: print toolchain availability summary in doctor human output

- `doctor` now prints `toolchains: N/M available` and lists missing backend names when any are absent.

### feat: draft Java indexOf calls

- Java `.indexOf(...)` maps to Blood string find and returns the character index or -1.

### feat: draft Perl uc, lc and length builtins

- Perl drafts translate `uc($s)`, `lc($s)` and `length($s)` into Blood string case/length operations with string coercion.

### feat: write pasted snippet drafts to a file

- `snippet --out PATH` and `translate - --out PATH` save drafted Blood to the given path and include the resolved path in JSON.

### feat: support Go 1.22 range-over-int drafting

- Go recorder modules now use `go 1.22` when the installed Go supports it, and `for i := range n` integer loops draft to Blood range loops.

### feat: draft Perl int and sqrt builtins

- Perl drafts translate `int($x)` to `Math.trunc` and `sqrt($x)` to `Math.sqrt` alongside existing `abs` support.

### feat: draft Ruby abs method

- Ruby drafts translate receiver `.abs` calls into `Math.abs` Blood expressions.

### feat: draft Ruby floor and ceil methods

- Ruby drafts translate receiver `.floor` and `.ceil` into `Math.floor` and `Math.ceil` Blood expressions.

### feat: draft C++ std::min, std::max and std::abs

- C++ drafts map `std::min`/`std::max`/`std::abs` to Blood min/max and math abs calls.

### improvement: refresh ROADMAP to match current built-ins and workflow

- ROADMAP now lists all twelve built-in backends, current recording/drafting/bridge coverage and the actual remaining next/later items.

### improvement: document snippet and compact status on the site

- Site agent section now lists `status --agent`, pasted `snippet`/`translate -` workflows and the MCP snippet tool.

### fix: keep languages --check toolchain summary aligned with language/extension filters

- Filtering built-ins with `--language` or `--ext` now filters `toolchain_summary.available` and `missing` to the retained rows.

### feat: draft Java String.concat

- Java/C-like `.concat(...)` calls map to Blood string concatenation.

### feat: draft Go cap builtin

- Go `cap(x)` calls draft alongside `len(x)` for recorded lists/maps.

### feat: select MCP snippet unit with only

- The MCP `snippet` tool accepts `only: module:func` to draft one selected unit from the pasted source.

### feat: draft C++ std::to_string

- C++ drafts map `std::to_string(x)` to Blood string conversion.

### feat: draft Java String.valueOf

- Java drafts map `String.valueOf(x)` to Blood string conversion.

### improvement: print toolchain summary line in languages --check human output

- `languages --check` now prints `toolchains: N/M available` with missing names after the backend rows.

### feat: include by_language counts in status summary

- `status` JSON (including `status --agent`) summary now includes per-backend unit counts.

### feat: accept short language aliases in snippet/translate stdin

- `snippet --language py|js|ts|rb|pl|rs|sh` aliases now resolve to the canonical built-in language names.


## [0.2.28] - 2026-12-29

### feat: add built-in Perl recording and drafting

- Perl subroutines are discovered with arity inferred from `@_`/`shift`/`$_[N]`, recorded through a generated JSON::PP Perl harness, drafted for simple scalar/conditional bodies, and gated without writing an adapter.

### feat: draft Go map key/value range loops

- Go drafts now translate `for k, v := range m` over map arguments into Blood map entry iteration (with `.0`/`.1` unpacking), while slice pairs still map to index/value enumeration.

### feat: align generated language guidance with all built-in backends

- Updated the generated agent skill, explain topic, MCP scan description, draft help and unsupported-draft message to list all 12 built-in languages and `languages --check`.

### feat: draft Perl arrayref foreach loops and array shape guards

- Perl drafts translate `for/foreach my $x (@$xs)` into Blood list iteration and skip `die ... unless ref($xs) eq 'ARRAY'` harness guards when inferring list argument types.

### fix: make README Quick start work on a fresh clone

- Added the missing clone step, a fresh unported `examples/quickstart` demo, and commands that actually record, draft and gate `app:clamp` (`gate passed: 1 units, 32 cases`).
- Moved the full command and supported-types reference to `docs/reference.md`, added a real before/after Blood example and narrowed the tagline to supported functions.

### feat: draft Go key-only map range loops

- Go drafts now translate `for k := range m` over map arguments into Blood `.keys()` iteration while slice ranges keep index iteration.

### feat: draft Perl functions using shift parameters

- Perl source inspection recognizes `my $x = shift;` parameter declarations, skips those declarations during drafting, and maps parameters to positional Blood arguments.

### feat: draft Perl unless blocks

- Perl drafting translates `unless (cond) { ... }` blocks to Blood `if (!(cond))` blocks.

### feat: draft Ruby until loops

- Ruby drafting translates `until cond ... end` loops to negated `while` loops in Blood.

### improvement: align draft language lists across docs, llms and site metadata

- Updated `docs/reference.md`, `docs/how-it-works.md`, `llms.txt` and site JSON-LD to list C++, Ruby, Java, Lua and Perl where draft and built-in support is described.

### fix: translate Lua string length with byte semantics

- Lua `#s` drafts now use Blood string byte length (`.len()`) instead of character count, matching Lua semantics on held-out Unicode inputs.

### feat: draft Rust string byte and character counts

- Rust drafts now translate `s.len() as i64` to Blood string byte length and `s.chars().count() as i64` to character count; `as` casts and these postfix methods parse without an adapter.

### feat: draft Ruby string case, strip and prefix/suffix methods

- Ruby drafts translate `upcase`, `downcase`, `strip`, `start_with?`, `end_with?` and `include?` into Blood string methods.

### feat: draft Rust trim and case string methods

- Rust drafts now translate `trim`, `trim_start`, `trim_end`, `to_uppercase`, `to_lowercase` and `to_string` chains.

### feat: draft Ruby empty? predicate

- Ruby drafts translate `empty?` into a Blood length comparison for strings and list-like receivers.

### feat: draft Rust string predicates, replace and string contains

- Rust drafts translate `starts_with`, `ends_with`, `contains`, `replace` and `is_empty`, and Blood string `contains` now maps to `std.text.contains`.

### feat: draft C++ and Java string length/empty methods

- C++ `.size()`/`.length()` and `.empty()` plus Java `.length()`/`.isEmpty()` draft to Blood length/empty checks; C/C++ length counts bytes while Java counts characters.

### feat: draft Java contains method

- Java/C-like `.contains(...)` calls map to Blood string/list membership and predicate checks.

### feat: draft Java equals method

- C-like/Java `.equals(...)` calls translate to Blood equality comparisons.

### feat: add compact status --agent JSON

- `status --agent` prints one-line JSON with summary counts, port/test/state paths, unported keys, skipped reasons and a suggested next command for coding agents.

### fix: draft Go len calls with byte semantics

- Go drafts now parse `len(x)` calls (including inside scalar conversions) and translate strings/lists/maps through Blood length, with Go string byte-length semantics.

### feat: summarize available and missing toolchains in doctor JSON

- `doctor --json` now includes `toolchain_summary` with `available` and `missing` language toolchain names.

### feat: summarize available and missing toolchains in languages --check

- `languages --check --json` now includes `toolchain_summary` with sorted `available` and `missing` lists.

### feat: include per-language counts in analyze summary

- `analyze --json` summary now includes `by_language` counts so multi-language projects are visible in the migration plan.

### feat: draft Rust split_whitespace and count chains

- Rust drafts translate `split_whitespace()` to `std.text.split_whitespace` and `.count()` to list length for word counting.

### improvement: point generated agent skill at status --agent

- The setup skill now recommends one-line `status <project> --agent` JSON alongside `context` for agent handoffs.


## [0.2.27] - 2026-12-29

### feat: add built-in Go recording and drafting

- Go source files are discovered, scanned, recorded through a generated `go test` harness, drafted with the Go parser, and gated without writing an adapter.

### feat: add built-in C recording and drafting

- C source files are discovered, scanned, recorded through a generated C harness, drafted with the existing C parser, and gated without writing an adapter.

### feat: add built-in Rust recording and drafting

- Rust source files are discovered, scanned, recorded through a generated `rustc` harness, drafted with the existing Rust parser, and gated without writing an adapter.

### feat: add built-in Ruby recording and drafting

- Ruby source files are discovered, scanned, recorded through a generated Ruby harness, drafted for simple expressions and `if`/`elsif`/`else` bodies, and gated without writing an adapter.

### feat: add built-in C++ recording and drafting

- C++ source files are discovered, scanned, recorded through the generated C++ harness, drafted with the existing C-family parser, and gated without writing an adapter.

### feat: add built-in Java recording and drafting

- Java classes with static scalar methods are discovered, scanned, recorded through a generated `javac` harness, drafted with the C-family parser, and gated without writing an adapter.

### feat: draft Ruby while loops and local assignments

- Ruby drafts now translate multi-statement bodies, local assignments, `while` loops, `break`/`continue`, and implicit final returns.

### feat: add built-in Bash recording

- Bash functions are discovered with argument arity inferred from `$N` usage and recorded through the shell harness as `str` arguments and `str` stdout results, without writing an adapter.

### feat: record and draft Rust Vec arguments and results

- Built-in Rust recording now supports one-level scalar `Vec<T>` arguments and return values, with `vec![...]` harness literals and JSON array results; scalar-returning Vec functions draft and gate.

### feat: report built-in language toolchains in doctor

- `doctor` now probes Python, JavaScript/TypeScript, Go, C, C++, Rust, Java, Ruby and Bash toolchains, includes a `toolchains` object in JSON output, and prints missing backends in human output.

### feat: record and draft Rust string signatures

- Built-in Rust discovery and recording now accept `String` and `&str` parameters and returns, with draft and gate support for simple string functions.

### feat: record and draft C++ and Java string signatures

- Built-in C++ discovery accepts `std::string` return types and parameters, and C++/Java string functions record through their harnesses, draft, and gate.

### feat: record multi-file C++ and Java projects

- C/C++ recording compiles sibling source files together (renaming each `main`), and Java recording passes `-sourcepath` so helper classes resolve during harness compilation.

### feat: draft Ruby for ranges and times loops

- Ruby drafts now translate `for i in 0...n`/`0..n`, `.times do |i|`, and `.each do |x|` loops, including nested `end` tracking in function extraction.

### feat: add built-in Lua recording and drafting

- Lua functions are discovered, scanned, recorded through a generated Lua harness with dynamic scalar probing, drafted for numeric/string expressions, conditionals, `while`, numeric `for`, and `local` assignments, and gated without writing an adapter.

### feat: draft Go conversion calls and increment statements

- Go drafts now translate `int64(...)` and related scalar conversion calls (with scalar identity casts) and standalone `++`/`--` statements, enabling real Go list/string functions to draft and gate.

### feat: record Java array signatures

- Java built-in recording now maps one-level scalar arrays (`long[]`, `double[]`, `boolean[]`, `String[]`) to Blood lists, passes array literals to the harness, and emits JSON array results.

### feat: record and draft C++ vector signatures

- Built-in C++ recording maps one-level scalar `std::vector<T>` arguments and returns to Blood lists, passes `std::vector<T>{...}` literals, emits JSON arrays, and drafts identity list functions with gate verification.

### feat: draft C++ and Java range-for list loops

- C-family drafts preprocess typed local declarations and enhanced `for (T x : xs)` loops into JavaScript-compatible forms, so C++ `std::vector<T>` and Java array sum/list functions draft and gate.

### feat: record Ruby lists and maps and draft list loops

- Ruby dynamic recording now probes one-level list and string-keyed map groups in addition to scalars, and Ruby `for`/`each` drafting handles list arguments and gate verification.

### feat: record Lua table/list argument groups

- Lua dynamic recording now probes one-level list and string-keyed map argument groups alongside scalars, and Lua drafts translate `#value` length expressions.

### feat: draft Go map value range loops

- Go drafts translate `for _, v := range m` over map arguments to Blood map `.values()` iteration, enabling map sum and map identity functions to draft and gate.

### fix: translate Lua one-based indices in drafts

- Lua drafts shift `xs[1]`/`xs[N]` indices to zero-based Blood list indices (`xs[0]`/`xs[N-1]`), so list functions with first-element access draft and gate.

### feat: draft Lua numeric for loops with steps

- Lua drafts now translate third-argument numeric `for` steps (including negative descending loops) into guarded Blood while loops with step updates.

### feat: report toolchain availability with languages --check

- `languages --check` adds per-backend `toolchain` and boolean `available` fields to JSON and prints availability in human output.


## [0.2.26] - 2026-12-29

### feat: refresh generated agent skill guidance

- The generated `.agents/skills/blood-anything/SKILL.md` now points to canary, verifier, audit, obligations, rules and inspection commands.

### feat: enrich generated port AGENTS.md guidance

- `blood/AGENTS.md` written by `write_package` now mentions audit, canary, diff, contract, rules and verifier checks.

### feat: add bundle command to export migration archive

- `bundle <project> --out PATH` writes a tar.gz with state, port, tests, rules, contracts, sources and adapter; `bundle --list PATH` lists archive members.

### feat: prune stale known failures

- `diff --prune-known-failures PATH` keeps only known-failure entries that still fail now, rewriting the file and reporting `pruned_known`.

### feat: enforce minimum recorded units

- `coverage --min-recorded N` exits 1 when fewer than N discovered units are recorded.

### feat: cap skipped units in coverage

- `coverage --max-skipped N` exits 1 when more than N units are skipped.

### feat: add compact status summary

- `status --summary-only` prints only the status count summary and omits units from JSON.

### feat: add projects summary totals

- `projects --summary` prints aggregate project/unit/recorded/skipped totals and returns a summary-only JSON payload.

### feat: add summary-only analyze output

- `analyze --summary-only` prints summary counts and removes `units` from JSON output.

### feat: add summary-only cases output

- `cases --summary-only` omits per-unit rows from JSON and prints only the summary line.

### feat: print explain topic count

- `explain --count` prints the number of topics after optional `--search` filtering, or JSON `{tool_version, count}`.

### feat: print only latest gate history entry

- `history --latest` limits the payload to the most recent entry.

### feat: print rule count with rules --count

- `rules --count` prints the number of stored rules, or JSON `{project, tool_version, count}`.

### feat: write scan JSON with --out

- `scan --out PATH` writes the full scan JSON payload to PATH.

### feat: write map JSON with --out

- `map --out PATH` writes the map JSON payload to PATH.

### feat: write context JSON with --out

- `context --out PATH` writes the context JSON payload to PATH.

### feat: write verifier report with --out

- `verifier --out PATH` writes the verifier JSON payload to PATH.

### feat: write canary report with --out

- `canary --out PATH` writes the canary JSON payload to PATH.

### feat: write projects JSON with --out

- `projects --out PATH` writes the projects JSON payload to PATH.

### feat: write next JSON with --out

- `next --out PATH` writes the next-step JSON payload to PATH.

### feat: write coverage JSON with --out

- `coverage --out PATH` writes the full coverage JSON payload to PATH.

### feat: write obligations JSON with --out

- `obligations --out PATH` writes the obligations JSON payload to PATH.

### feat: write cases JSON with --out

- `cases --out PATH` writes the cases JSON payload to PATH.

### feat: write analyze JSON with --out

- `analyze --out PATH` writes the analyze JSON payload to PATH.

### feat: write status JSON with --out

- `status --out PATH` writes the status JSON payload to PATH.


## [0.2.25] - 2026-12-29

### feat: add canary command for recorded evidence quality

- `canary <project> [--unit KEY] [--strict] [--json]` reports units with no cases, errors-only, weak single-result cases, or varied results; strict exits 1 on weak units.

### feat: expose verifier through the MCP server

- The MCP server now advertises a `verifier` tool returning state integrity checks as JSON.

### feat: expose canary through the MCP server

- The MCP server now advertises a `canary` tool returning recorded-evidence quality rows as JSON.

### feat: expose transfuse through the MCP server

- The MCP server now advertises a `transfuse` tool that records units, writes state and returns a JSON report.

### feat: save known failures with diff

- `diff --write-known-failures PATH` writes the current failure strings as a JSON list.

### feat: ignore known failures in diff

- `diff --known-failures PATH` drops failures listed in PATH, adds `known_matches`, and exits 0 when only known failures remain.

### feat: include per-unit rows in confidence

- `confidence --units` adds per-unit status/readiness/case rows to JSON and prints them in human output.

### feat: filter incomplete units with map --open

- `map --open` keeps only units whose status is not `ported`.

### feat: search map rows with --search

- `map --search TEXT` keeps rows whose key or file contains TEXT.

### feat: filter stale units in status

- `status --stale-only` keeps only units whose recorded source hashes no longer match.

### feat: diff contract manifests with --diff

- `contract --diff PATH` lists files whose hashes differ from a saved manifest, adds `diff.changed` to JSON, and exits 1 when differences exist.

### feat: list recorded units with coverage --recorded

- `coverage --recorded` lists recorded unit keys or emits `{project, tool_version, recorded}` JSON.

### feat: filter cases by result type

- `cases --result-type TYPE` keeps units with records of that type and filters their records to that type.

### feat: filter languages by extension

- `languages --ext .ts` (or `--ext ts`) keeps built-in backends that support that file extension.

### feat: add summary-only audit output

- `audit --summary-only` prints only the findings summary, omitting the individual findings list from JSON.

### feat: filter obligations by unit key

- `obligations --filter TEXT` keeps only contract rows whose unit key contains TEXT.

### feat: filter log events with --event

- `log --event NAME` keeps only matching event types.

### feat: print gate history count

- `history --count` prints only the number of entries (or JSON `{project, tool_version, count}`).

### feat: check generated setup files

- `setup --check` verifies the installed skill and `.mcp.json` match current templates, exiting 1 with issue lines when missing or stale.

### feat: omit gate history from reports

- `report --no-history` removes `gate_history` from the JSON report payload.

### feat: print only next command with next --quiet

- `next --quiet` prints just the recommended next command line without the top-unit summary.

### feat: summarize scan counts per file

- `scan --files` prints candidate counts per file, or JSON `{project, tool_version, files}`.

### feat: check rule presence with rules --has

- `rules --has TEXT` exits 0 when the exact rule exists and 1 otherwise; JSON adds `has` and `found`.

### feat: summarize map status counts

- `map --summary` prints counts by status (or JSON with `shown` and `counts`) instead of rows.

### feat: write doctor report with --out

- `doctor --out PATH` writes the full JSON diagnostic report to PATH.


## [0.2.24] - 2026-12-29

### feat: expose audit through the MCP server

- The MCP server now advertises an `audit` tool returning migration health findings as JSON.

### feat: expose obligations through the MCP server

- The MCP server now advertises an `obligations` tool returning contract clauses as JSON.

### feat: expose log through the MCP server

- The MCP server now advertises a `log` tool returning migration events as JSON.

### feat: add plan alias for analyze

- `blood-anything plan <project>` is accepted as an alias for `analyze`.

### feat: add record alias for transfuse

- `blood-anything record <project>` is accepted as an alias for `transfuse`.

### feat: add translate alias for draft

- `blood-anything translate <project>` is accepted as an alias for `draft`.

### feat: add verify alias for gate

- `blood-anything verify <project>` is accepted as an alias for `gate`.

### feat: add compare alias for diff

- `blood-anything compare <project>` is accepted as an alias for `diff`.

### feat: fail audit on warnings with --strict

- `audit --strict` exits 1 when warnings are present, and `audit --out PATH` writes findings JSON to PATH.

### feat: check contracts against recorded units

- `obligations --check` verifies every contract names a unit in state and has clauses, adding `check` to JSON and exiting 1 on failure.

### feat: add verifier command for state integrity

- `verifier <project> [--json]` checks schema, unique blood function names, parameter/type counts, recorded cases and port files, exiting 1 on errors.

### feat: check CI workflow freshness with --check

- `ci --check` exits 1 when the generated workflow file is missing or differs from the current template, and 0 when it matches.

### feat: sort cases units with --sort

- `cases --sort key|records|errors` orders units by key or count; JSON adds a `sort` field.

### feat: limit map rows with --limit

- `map --limit N` keeps at most N rows after filtering and sorting.

### feat: sort analyze units with --sort

- `analyze --sort key|status|readiness|cases|errors` orders units; JSON adds a `sort` field.

### feat: filter diff diagnostics by category

- `diff --category NAME` keeps only diagnostics in that category and adds `category` to JSON output.

### feat: list coverage per file with --files

- `coverage --files` prints recorded/discovered counts for each file, or JSON `{project, tool_version, files}`.

### feat: filter projects by language

- `projects --language NAME` keeps only projects whose detected languages include NAME.

### feat: filter projects by minimum units

- `projects --min-units N` keeps only projects with at least N discovered units.

### feat: sort status rows with --sort

- `status --sort key|status|cases|errors` orders rows in human and JSON output.

### feat: write history JSON with --out

- `history --out PATH` writes the history payload JSON to PATH.

### feat: add shadow alias for drift

- `blood-anything shadow <project>` is accepted as an alias for `drift`.

### feat: limit drafted units with --limit

- `draft --limit N` drafts at most N eligible stub units per run.

### feat: filter async functions with scan --async-only

- `scan --async-only` keeps only async function candidates in human and JSON output.

### feat: write log events with --out

- `log --out PATH` writes the events JSON payload to PATH.


## [0.2.23] - 2026-12-29

### feat: add audit command for migration health

- `audit <project> [--json]` reports stale, unported, unrecorded and skipped findings plus missing gate history, exiting 1 when error-level findings exist.

### feat: list contract obligations

- `obligations <project> [--json]` lists `requires` and `ensures` clauses from `.blood-anything/contracts.json` per unit.

### feat: add log command for migration events

- `log <project> [--limit N] [--json]` prints recent migration events, starting with passing gate entries from state.

### feat: sort map rows with --sort

- `map --sort key|status|readiness|cases|errors` sorts JSON and human rows; numeric fields sort descending.

### feat: filter map rows with errors

- `map --errors` keeps only units that have recorded exception cases.

### feat: filter map rows by minimum cases

- `map --cases-min N` keeps only units with at least N recorded cases.

### feat: filter status to one unit

- `status --unit KEY` limits human and JSON output to that unit and errors on an unknown key.

### feat: list unrecorded units with coverage --missing

- `coverage --missing` prints unit keys discovered but not recorded, with JSON `{project, tool_version, missing}`.

### feat: list skipped units with coverage --skipped

- `coverage --skipped` prints skipped unit keys with reasons, or JSON `{project, tool_version, skipped}`.

### feat: limit ranked units with next --limit

- `next --limit N` includes at most N ranked units in JSON and human output.

### feat: search cases with --search

- `cases --search TEXT` keeps units whose key or recorded args/results contain TEXT (case-insensitive).

### feat: export rules to a file

- `rules --export PATH` writes the ordered rules list as JSON and adds `exported` to JSON output.

### feat: import rules from a file

- `rules --import PATH` merges a JSON list of strings into `.blood-anything/rules.json`, skipping duplicates and reporting `imported`.

### feat: filter diff output to one unit

- `diff --unit KEY` keeps only failures and diagnostics mentioning KEY and computes pass status from those matches.

### feat: print compact diff summary with --summary

- `diff --summary` prints pass status with failure and diagnostic counts instead of every failure line; JSON includes `summary`.

### feat: filter analyze rows by status

- `analyze --status STATUS` keeps only units with that computed status.

### feat: filter analyze rows that are blocked

- `analyze --blocked` keeps only units whose readiness is `blocked`.

### feat: limit projects rows with --limit

- `projects --limit N` keeps at most N rows after filtering and sorting.

### feat: reverse gate history order

- `history --reverse` lists entries newest first while keeping the same `--limit` window.

### feat: omit units table from reports

- `report --no-units` drops the per-unit table and removes the `units` key from JSON output while keeping summaries.

### feat: customize report heading with --title

- `report --title TEXT` sets the Markdown heading and adds a `title` field to JSON output.

### feat: report host platform in doctor

- `doctor` JSON includes `platform` (`sys.platform`) and human output prints a `platform:` line.

### feat: add compact context summary

- `context --summary` omits `units` and `skipped` from the JSON payload while keeping coverage, confidence, stale and gate fields.

### feat: limit scan units with --limit

- `scan --limit N` keeps at most N units and reflects the limit in the JSON summary.

### feat: filter scan by language

- `scan --language NAME` keeps only units from that language in human and JSON output.


## [0.2.22] - 2026-12-29

### fix: check string ports against non-ASCII text

- Default `str` samples now include `Hello World` and `Café`, and held-out and fuzz strings include a few non-ASCII letters. Previously every generated string was ASCII, so an ASCII-only port could pass `gate` and `fuzz` while disagreeing with the original.
- Drafted Python `len(text)`, `text.count("")`, `text.find(needle)` and `text.index(needle)`, and JavaScript/TypeScript `text.length`, now count characters with `std.text.char_count` instead of UTF-8 bytes.
- `examples/demo` had this problem: its `slugify` port turned `Café Crème` into `caf-cr-me` where Python returns `café-crème`. The port now handles Unicode letters.
- Covered by drafted and gated `size`, `gaps`, `where` and `at` functions, and a gate test that rejects an ASCII-only `upper` port.

### fix: show process startup in bench results

- `bench` compares whole processes, so for small functions the speedup mostly reflects interpreter startup. Only the JSON output said so. The text output now says the speedup includes startup.
- Python and Node benchmarks also time a run that loads the module without calling the function, reported as `original_startup_ms` (`null` for adapters). `speedup` is calculated as before.
- Covered by tests for the text output and the new JSON field.

### feat: filter analyze units by include and exclude

- `analyze --include TEXT` keeps only units whose key or file contains TEXT, and `--exclude TEXT` drops matching units; JSON output adds `filtered` with the kept count.

### feat: add analyze limit flag

- `analyze --limit N` keeps at most N ranked units in the returned plan and human output.

### feat: filter scan units by include and exclude

- `scan --include TEXT` and `--exclude TEXT` filter static candidates by key or file, and the JSON summary counts only matching units.

### feat: add scan summary output flag

- `scan --summary` prints per-language unit counts and the total instead of listing each candidate line.

### feat: filter map rows by status

- `map --status STATUS` keeps only units with that status in human and JSON output.

### feat: filter map rows by readiness

- `map --ready` keeps only units whose readiness is `ready`.

### feat: remove rules with rules --remove

- `rules --remove TEXT` deletes a matching rule from `.blood-anything/rules.json` and includes `removed` in JSON output.

### feat: clear rules with rules --clear

- `rules --clear` resets `.blood-anything/rules.json` to an empty list and reports how many rules were cleared.

### feat: filter cases to units with errors

- `cases --errors` keeps only units with recorded exception cases and reports the filtered summary counts.

### feat: limit cases rows with --limit

- `cases --limit N` caps the records and errors returned per unit while keeping the original counts.

### feat: write contract manifest with --out

- `contract --out PATH` writes the JSON manifest (digest and file hashes) to PATH.

### feat: verify contract manifest with --check

- `contract --check PATH` compares the current digest against a saved manifest, adds `{expected, matches}` to JSON output, and exits 1 on mismatch.

### feat: enforce minimum confidence with --min

- `confidence --min unverified|partial|gated` adds `required_level`/`meets_minimum` to JSON output and exits 1 when the project is below the requirement.

### feat: include full ranked plan with next --all

- `next --all` adds every ranked unit to the JSON payload and lists them in human output.

### feat: search explain topics with --search

- `explain --search TEXT` filters the topic list by topic name, title or body; JSON output includes the search term.

### feat: add strict status exit code

- `status --strict` exits 1 when any recorded unit is a stub, missing or stale, and 0 when all units are ported.

### feat: filter projects by name or path

- `projects --filter TEXT` keeps only rows whose project name or path contains TEXT.

### feat: sort projects rows with --sort

- `projects --sort name|units|recorded|confidence` orders the JSON and human rows; numeric counts sort descending with name tie-breaking.

### feat: add limit flag to gate history

- `gate <project> --history --limit N` returns at most N history entries.

### feat: list stale units with coverage --stale

- `coverage --stale` prints stale unit keys, or emits `{project, tool_version, stale}` JSON with `--json`.

### feat: save diff failures with --failures-out

- `diff --failures-out PATH` writes the failed cases and diagnostics as JSON even when differences are found.

### feat: append fuzz runs with --journal

- `fuzz --journal PATH` appends one JSON line with project, tool version, cases, seed, pass status and report; output stays JSON with `--json`.

### feat: filter analyze to ready units with --ready

- `analyze --ready` keeps only units whose readiness is `ready`.

### feat: show one unit in context with --unit

- `context --unit KEY` limits the JSON payload's `units` object to that unit and errors on an unknown key.

### feat: filter languages with --language

- `languages --language NAME` shows only the matching built-in backend (or `adapter`) and errors on an unknown name.


## [0.2.21] - 2026-12-29

### feat: add drift command to detect changed original behavior

- `blood-anything drift <project> [--json]` re-records every stored case input against the live original and reports per-unit result/error differences, summary counts, stale sources and exits 1 when behavior changed.

### feat: add cases command for recorded evidence

- `blood-anything cases <project> [--unit KEY] [--show] [--json]` lists each unit's recorded and error counts, result types and optionally every recorded args/result/error row from state.

### feat: add contract command for cross-machine SHA-256 digest

- `blood-anything contract <project> [--json]` computes SHA-256 hashes of state, port, tests, recorded source files and adapter, then emits a canonical manifest digest plus per-file hashes for verifying a migration boundary across machines.

### feat: add explain command for offline migration guidance

- `blood-anything explain [topic] [--json]` lists or prints concise offline guidance for common failure/porting topics (stale recordings, unported units, failing tests, ownership, types, exceptions, held-out inputs, drift, coverage, drafting); unknown topics exit 1.

### feat: add next command for the next migration step

- `blood-anything next <project> [--json]` reuses the analyze plan to print the recommended next command plus the top-ranked unit and summary counts.

### feat: add map command for unit overview

- `blood-anything map <project> [--json]` lists every discovered unit with status, readiness, Blood function name, file location, recorded/error counts and skipped reason.

### feat: add diff command for recorded-case replay

- `blood-anything diff <project> [--json]` replays only recorded cases against the port, reports failures and diagnostics, exits 1 on differences and restores the original state file so gate history is not changed.

### feat: add rules command for project behavior notes

- `blood-anything rules <project> [--add TEXT] [--json]` stores corrected-behavior rules in `.blood-anything/rules.json`, deduplicating entries and listing them in order.

### feat: add confidence command for evidence summary

- `blood-anything confidence <project> [--json]` reports a level (`unverified`, `partial`, `gated`) plus evidence counts: ported/stub/stale/unrecorded/skipped units, records, errors, coverage percent, passing gates and last gate.

### feat: expose drift through the MCP server

- The MCP server now advertises a `drift` tool returning the same behavior-change JSON as `blood-anything drift --json`.

### feat: expose cases through the MCP server

- The MCP server now advertises a `cases` tool returning recorded/error rows and counts as JSON, with an optional `unit` filter.

### feat: expose contract through the MCP server

- The MCP server now advertises a `contract` tool returning the SHA-256 manifest digest and per-file hashes as JSON.

### feat: expose explain through the MCP server

- The MCP server now advertises an `explain` tool returning offline topic guidance or the sorted topic list when no topic is given.

### feat: expose next through the MCP server

- The MCP server now advertises a `next` tool returning the recommended next command, summary counts and top-ranked unit as JSON.

### feat: expose map through the MCP server

- The MCP server now advertises a `map` tool returning every unit with status, readiness, Blood function name, location, case/error counts and skipped reason as JSON.

### feat: expose diff through the MCP server

- The MCP server now advertises a `diff` tool replaying recorded cases against the port and returning pass status, failures, diagnostics and categories as JSON.

### feat: expose rules through the MCP server

- The MCP server now advertises a `rules` tool to list or add project behavior rules in `.blood-anything/rules.json`.

### feat: expose confidence through the MCP server

- The MCP server now advertises a `confidence` tool returning the evidence/confidence JSON summary for a project.

### feat: add gate --history flag

- `blood-anything gate <project> --history [--json]` prints passing gate history from state (same payload as `history`) instead of running the gate.

### feat: include confidence and rules in report

- `report` payload now includes `confidence` (unverified/partial/gated) and `rules` from `.blood-anything/rules.json`; Markdown reports print a Confidence line.

### feat: include confidence level in projects rows

- Each `projects` row now includes `confidence` (`unverified`/`partial`/`gated`) when the child has saved state, otherwise `null`.

### feat: expand explain topics for workflow commands

- `explain` now also documents `report`, `ci`, `confidence`, `rules` and `contract`, including confidence levels and contract digest usage.

### feat: include confidence and rules in context payload

- `context` JSON now includes `confidence` and `rules` from the project state/rules file alongside units, coverage, skipped and gate data.

### feat: include stale units in coverage payload

- `coverage` JSON now includes a `stale` list of units whose recorded source hashes no longer match current files.

### feat: report git availability in doctor

- `blood-anything doctor` now includes `git` (`path` and `version`, or `null`) in JSON and prints the git version in human output.

### fix: load Python sources fresh in the recorder

- Python recordings now compile the module source directly instead of using Python bytecode cache, so rapid same-size edits in the same second are observed by `transfuse` and `drift`.


## [0.2.20] - 2026-12-29

### feat: add analyze migration plan command

- `blood-anything analyze <project> [--json]` ranks discovered units by status (unrecorded, stale, stub, missing, skipped, ported), reports readiness (`ready`/`blocked`/`done`), case/error counts and skipped reasons, and summarizes totals; it works with or without an existing state file and never executes project code.

### feat: add profile command for workload hot spots

- `blood-anything profile <project> [--limit N] [--json] -- <python workload>` runs the workload under cProfile and lists the hottest matching project functions with `time_ms` and percentage share; `profile_hot` now shares `profile_hot_candidates` with the new command.

### feat: add init command for project setup

- `blood-anything init <project>` aliases `setup` with `--write` implied, writing the agent skill and merging `.mcp.json` in one step; `setup` and `setup-agent` keep their existing behavior.

### feat: add ci command for GitHub Actions workflow

- `blood-anything ci <project>` prints a ready GitHub Actions workflow installing Blood and the matching `blood-anything@v<version>` tag before running `blood-anything gate .`; `--write` creates `.github/workflows/blood-anything.yml`, keeps an existing file unless `--force` is passed.

### feat: add report command for Markdown and JSON summaries

- `blood-anything report <project> [--json] [--out PATH]` combines state, analyze rows, coverage, skipped reasons and last gate into a Markdown report (status/readiness table) or JSON payload; `--out` writes it to disk for CI artifacts.

### feat: add projects command for folder overview

- `blood-anything projects <folder> [--json]` statically lists child projects containing scannable units or saved state, with unit count, languages, recorded/skipped counts and state mode.

### feat: add worth-it speedup ceiling command

- `blood-anything worth-it <project> [--target 1.5] [--limit N] [--json] -- <python workload>` profiles the workload, computes the hottest unit's share and ceiling speedup (`workload_time / (workload_time - hot_time)`), lists top candidates and reports whether the target is met; `profile_workload` now shares the candidate list and total workload time with `profile`/`bleed`.

### feat: add languages command for backend overview

- `blood-anything languages [--json]` lists built-in Python/JavaScript/TypeScript backends with extensions and recording method, plus adapter protocol path and draft languages.

### feat: expose analyze through the MCP server

- The MCP server now advertises an `analyze` tool returning the ranked migration plan JSON for a project, matching `blood-anything analyze --json`.

### feat: expose profile through the MCP server

- The MCP server now advertises a `profile` tool taking `workload` (string array), optional `limit` and `timeout`, returning the same ranked hot-function JSON as `blood-anything profile --json`.

### feat: expose worth_it through the MCP server

- The MCP server now advertises a `worth_it` tool taking `workload`, optional `target`, `limit` and `timeout`, returning the same speedup-ceiling JSON as `blood-anything worth-it --json`.

### feat: expose report through the MCP server

- The MCP server now advertises a `report` tool returning the JSON migration report (summary, coverage, last gate, skipped reasons, unit rows) for a project.

### feat: expose projects through the MCP server

- The MCP server now advertises a `projects` tool taking a `folder` argument and returning the same child-project summary JSON as `blood-anything projects --json`.

### feat: expose ci through the MCP server

- The MCP server now advertises a `ci` tool returning the GitHub Actions workflow text or writing `.github/workflows/blood-anything.yml` when `write` is true (`force` overwrites).

### feat: expose languages through the MCP server

- The MCP server now advertises a `languages` tool returning the built-in backend and adapter-support JSON.

### feat: expose setup through the MCP server

- The MCP server now advertises a `setup` tool that installs the agent skill and, with `write: true`, merges `.mcp.json` for a project.

### feat: include summary counts in scan JSON

- `blood-anything scan --json` now includes a `summary` object with `total`, `async` count and `by_language` counts alongside `units`.

### feat: include summary counts in status JSON

- `blood-anything status --json` now includes a `summary` object counting `total`, `ported`, `stub`, `missing` and `stale` units alongside rows.

### feat: record passing gate history in state

- Every passing `gate` now appends its `last_gate` summary (seed, held_out, compiler, tool_version, tests) to `state.gate_history`, capped at the latest 20 entries, while keeping `last_gate` unchanged.

### feat: add history command for gate runs

- `blood-anything history <project> [--limit N] [--json]` prints passing gate history from `state.gate_history` (or `last_gate` fallback) with seed, held-out count, tool version and test summary.

### feat: expose history through the MCP server

- The MCP server now advertises a `history` tool returning passing gate history JSON for a project, with an optional `limit`.

### feat: suggest next step in analyze output

- `analyze` JSON now includes `next_step` choosing the next command from stale/unrecorded/stub counts (`transfuse --refresh`, `transfuse`, `draft && gate`, `scan` or `gate`).

### feat: include last gate summary in projects output

- Each `projects` row now includes `last_gate` (the saved passing gate summary or `null`), matching the state view used by `status`/`report`.

### feat: teach generated agent skill the new workflow commands

- `SETUP_SKILL` written by `setup`/`init` now documents `analyze`, `projects`, `languages`, `profile`, `worth-it`, `report`, `history`, `ci` and `init` alongside the existing record/draft/gate flow.

### feat: include gate history in report payload

- `report_payload` / `report --json` now includes `gate_history` (list of passing gate summaries) alongside `last_gate`.


## [0.2.19] - 2026-12-29

### feat: draft Python str.strip(chars)

- `text.strip("xy")` and `text.strip(cut)` now draft as `std.text.trim_matches(text, chars)`, matching Python's both-ends character-set strip for the recorded cases; no-arg `strip()`/`lstrip()`/`rstrip()` keep their existing `trim` mapping.
- Covered by drafted and gated `trimmed` and `trimmed_var` functions.

### feat: draft Python list value concatenation returns

- `return a + b` where both sides are `list<T>` values now drafts as `let out = a.clone()`, a `for` loop pushing each item from `b` (cloning strings), and `out`; literal-side concatenation keeps its existing paths.
- Covered by drafted and gated `concat` and `concat_names` functions.

### feat: draft Python list value concatenation assignments

- `out = a + b` for `list<T>` values now drafts a cloned `a` and a push loop over `b` (cloning strings), assigning directly for new locals and through a temporary for existing ones.
- Covered by drafted and gated `joined_new` and `joined_rewrite` functions.

### feat: draft Python str.splitlines calls

- `text.splitlines()` now drafts as `std.text.lines(text)` returning `list<str>`, including trailing-newline, empty-string, lone-newline and CRLF cases verified by the gate.
- Covered by drafted and gated `lines_of` and `count_lines` functions.

### feat: draft Python dict.pop(k, default)

- Local `out.pop(k, default)` on `map<str, T>` now drafts as `out.take_or(k, default)` returning `T` while removing the key, cloning non-constant string defaults; map parameters and single-argument `pop` stay skipped.
- Covered by drafted and gated `pop_default` and `pop_str` functions.

### feat: draft Python str.split with maxsplit

- `text.split(sep, maxsplit)` now drafts using `std.text.splitn(text, sep, maxsplit + 1)` for constant non-negative maxsplit, `std.text.split` for constant negative maxsplit, and a runtime `if maxsplit < 0` branch for `i64` variables.
- Covered by drafted and gated `head_two`, `unlimited` and `limited` functions.

### feat: draft Python str.find calls

- `text.find(needle)` now drafts as a contains guard returning `(std.text.find(text, needle) ?? 0u64).to_i64()` when present and `-1i64` otherwise, matching Python's index-or-minus-one result including empty needles.
- Covered by drafted and gated `find_sub` and `has_sub` functions.

### feat: draft guarded Python str.index calls

- `text.index(needle)` now drafts as `(std.text.find(text, needle) ?? 0u64).to_i64()`, with the fallback unreachable when the source function guards the needle with `in`; unguarded functions keep their recorded `ValueError` and are skipped.
- Covered by a drafted and gated `index_or_neg` function.

### feat: draft Python removeprefix and removesuffix calls

- `text.removeprefix(prefix)` and `text.removesuffix(suffix)` now draft as a `starts_with`/`ends_with` guard around `std.text.strip_prefix`/`strip_suffix` with `?? text.clone()` fallback and a cloned else branch, preserving Python's unchanged-string result on a miss.
- Covered by drafted and gated `drop_prefix` and `drop_suffix` functions.

### feat: draft Python range loops with positive constant steps

- `for i in range(start, stop, step)` with a constant `step > 1` now drafts as `let i = start`, a saved `range_stop`, and a `while i < range_stop` loop incrementing by `step`; step 1 keeps the existing `start..stop` loop and other steps stay skipped.
- Covered by drafted and gated `evens` and `skip_three` functions.

### feat: draft Python range loops with negative constant steps

- `for i in range(start, stop, step)` with a negative constant step now drafts as a `while i > range_stop` loop adding the signed step (`-1i64`, `-2i64`, ...); step 0 stays rejected and step 1 keeps the range loop.
- Covered by drafted and gated `countdown` and `down_even` functions.

### feat: draft unlimited Python str.rsplit calls

- `text.rsplit(sep)` and no-arg `text.rsplit()` now draft as `std.text.split`/`std.text.split_whitespace`, matching Python when no maxsplit is given; rsplit with maxsplit stays skipped.
- Covered by drafted and gated `rparts` and `rwords` functions.

### feat: draft JavaScript array join calls

- `parts.join(sep)` in JavaScript/TypeScript now translates to the string-join draft path (`std.text.join(parts, sep)`), accepting one separator argument; other arities stay skipped.
- Covered by drafted and gated `joinWords` and `joinComma` TypeScript functions.

### feat: include skipped units in status JSON

- `blood-anything status --json` now emits the state's `skipped` mapping (unit key to reason) next to `units`, matching `context` and `ir` output for agent callers.

### feat: include tool_version in scan JSON

- `blood-anything scan --json` now emits `tool_version` alongside `project`, `units` and `adapter` so callers can pair scan output with the CLI release that produced it.

### feat: include tool_version in coverage JSON

- `coverage_payload` / `blood-anything coverage --json` now emits `tool_version` alongside `project`, `schema`, counts and rows, matching `scan`, `status` and `ir`.

### feat: include tool_version in draft JSON

- `blood-anything draft --json` now emits `tool_version` next to `drafted`, `skipped` and `dry_run` so batch draft reports record the producing CLI release.

### feat: include tool_version in transfuse JSON

- `blood-anything transfuse --json` now emits `tool_version` alongside `prepared`, `recorded`, `skipped` and `port`.

### feat: include tool_version in bleed JSON

- `blood-anything bleed --json` now emits `tool_version` in both the freshly prepared and already-prepared payloads.

### feat: include tool_version in mutate JSON

- `blood-anything mutate --json` reports now include `tool_version` alongside mutant counts, survivor labels and `passed`.

### feat: include tool_version in contracts JSON

- `blood-anything contracts --json` now emits `tool_version` alongside `applied` and `skipped`.

### feat: include tool_version in bridge JSON

- `blood-anything bridge --json` now emits `tool_version` in both successful and failed reports.

### feat: include tool_version in gate JSON report

- `gate --json` (and `fuzz --json`, which reuses the gate report) now emits `tool_version` alongside pass status, schema, stale/unported lists, seed and test counts.

### feat: include tool_version in bench JSON reports

- Each `blood-anything bench --json` report (single or `--all`) now includes `tool_version` next to timings and speedup.

### feat: print blood-anything version in human doctor output

- `blood-anything doctor` now prints a `blood-anything: <version>` line under the Blood compiler version, matching the `tool_version` field in `doctor --json`.

### chore: add CodSpeed performance benchmarks

- Added `benchmarks/` with pytest-codspeed benchmarks for scanning, in-process Python recording, Python/JavaScript/TypeScript/Go drafting, Blood test generation, stub detection and mutation candidates, using a new `benchmarks/fixtures/textkit` project plus the existing examples and corpus.
- Added a `CodSpeed` workflow that runs them in CPU simulation on pull requests and `main`, so each pull request gets a performance report.
- The benchmarks need `pytest` and `pytest-codspeed` (`benchmarks/requirements.txt`); the CLI and unit tests still use only the standard library. Verified with `codspeed run -m simulation -- pytest benchmarks --codspeed`.


## [0.2.18] - 2026-12-29

### feat: draft Python tuple unpacking from tuple values

- `a, b = pair` where `pair` is a scalar tuple parameter now drafts by binding a temporary and assigning `tmp.0`, `tmp.1` into declared locals or assigning existing scalar names.
- Covered by drafted and gated `pair_sum(pair)` and `unpack_add(pair, extra)` functions.

### feat: coverage fail_under over MCP

- The MCP `coverage` tool schema now exposes optional `fail_under` (percent) and forwards it to `cmd_coverage`, so a below-threshold report returns an error result like the CLI.
- Covered by calling coverage through MCP with `fail_under: 101` and checking the parsed report and error flag.

### feat: draft Go indexed range loops

- Go `for i, x := range xs` now drafts as an enumerated loop over the slice and `for i := range xs` as an index loop over `len(xs)`; the existing discard form `for _, x := range xs` is unchanged.
- Covered by drafted and gated `IndexSum` and `IndexOnly` adapter units with recorded cases.

### feat: draft Python dict update calls

- `out.update({"x": 1, "y": v})` on a local `map<str, T>` now drafts as one `out.insert(...)` per entry with non-literal string keys/values cloned; other update shapes remain skipped.
- Covered by drafted and gated `merge` and `label` functions.

### fix: forward timeout in the MCP mutate tool

- The MCP `mutate` schema now exposes `timeout` and the handler passes it to `cmd_mutate`; previously the tool always used the CLI default 120s and could not shorten or extend mutation runs.
- Covered by calling `mutate` with `timeout: 0.001` and checking the timed-out error result plus the schema property.

### feat: draft Python len() on scalar tuples

- `len(pair)` for a scalar tuple parameter now drafts as the constant tuple arity (for example `3`), while string/list/map lengths keep the `.len().to_i64()` conversion.
- Covered by a drafted and gated `tuple_len(pair)` function.

### feat: draft Python dict comprehensions

- A returned `{key: value for item in iterable if ...}` now drafts as `let out = Map.new<str, T>()`, a loop with an optional `if` filter inserting `comp_key`/`comp_value`, and `out`; string names are cloned, keys must be `str` and values must match the return map type.
- Covered by drafted and gated `lengths` and `positive` functions.

### feat: draft Python str.split calls

- `text.split(sep)` on a string now drafts as `std.text.split(text, sep)` returning `list<str>`, usable in returns, `len(...)` and loops.
- Covered by drafted and gated `parts` and `count_parts` functions.

### feat: draft Python no-argument str.split

- `text.split()` now drafts as `std.text.split_whitespace(text)`, matching Python's whitespace-collapsing split for the recorded cases.
- Covered by drafted and gated `words` and `word_count` functions.

### feat: draft Python sum() assignments

- `total = sum(xs)` on `list<i64>`/`list<f64>` now drafts as an annotated accumulator with a `for` loop adding each item; assigning to an already declared variable accumulates through a temporary then assigns, preserving assignment (not `+=`) semantics.
- Covered by drafted and gated `total_of` and `accumulate` functions.

### fix: clone indexed string elements in Python drafts

- `parts[0]` on a `list<str>` drafted as a bare index expression, which Blood rejected with `view_escapes: borrowed view` when returned or kept; list subscripting with a string element type now emits `(list[idx].clone())`.
- Covered by drafted and gated `first_word` and guarded `second` functions.

### feat: draft Python list.sort(reverse=True)

- `out.sort(reverse=True)` now drafts as `out.sort()` followed by `out.reverse()` for `i64` and `str` element lists; `reverse=False` keeps a single sort and other keywords stay skipped.
- Covered by a drafted and gated `desc_inplace` function.

### feat: draft Python dict clear calls

- `m.clear()` on a local `map<str, T>` now drafts as `m.clear()`; the statement previously fell through as an unsupported call.
- Covered by a drafted and gated `clear_big` function clearing maps with more than one entry.

### feat: draft Python string repetition

- `s * n` and `"-" * n` now draft as `if n <= 0 { "" } else { std.text.repeat(s, n.to_u64()) }`, matching Python's empty result for zero or negative counts.
- Covered by drafted and gated `dashes` and `repeat_word` functions.

### feat: draft Python list literal concatenation with a list value

- `[head] + xs` where the right side is a list name now drafts as `let out = Vec.new<T>()`, one push per literal element (cloning non-constant strings), a loop over the right list pushing each item, and `out`.
- Covered by drafted and gated `prepend` and `wrap_names` functions.

### feat: draft Python list += with list values

- `out += other` on local `list<T>` now drafts as a `for` loop pushing each item from `other` (cloning when `T` is `str`), matching `list.extend`; list-literal and non-list `+=` behavior is unchanged.
- Covered by drafted and gated `joinset` and `join_names` functions.

### feat: draft Python sorted() assignments

- `ys = sorted(xs)` on `list<i64>`/`list<str>` now drafts as a cloned sorted list; assigning onto an existing variable sorts a temporary then assigns it back.
- Covered by drafted and gated `sort_into` and `sort_rewrite` functions.

### feat: draft Python sorted(reverse=True) assignments

- `ys = sorted(xs, reverse=True)` and reassigning an existing local now draft with `reverse=True`/`reverse=False` keywords, emitting `.reverse()` after the sort; other keywords raise an unsupported draft.
- Covered by drafted and gated `sort_desc` and `rewrite_desc` functions.

### feat: draft Python min/max assignments

- `best = max(xs)` and `best = min(xs)` on non-empty `list<i64>`/`list<f64>`/`list<str>` now draft as an initial `xs[0]` (cloned for strings) with a `for` loop comparing each item; reassigning an existing local uses a temporary then assigns.
- Covered by drafted and gated `largest` and `smallest_name` functions.

### feat: draft Python sum() assignments with a start value

- `total = sum(xs, start)` on `list<i64>`/`list<f64>` now initializes the drafted accumulator from the start expression instead of zero, requiring the start type to match the element type; single-argument behavior is unchanged.
- Covered by drafted and gated `total_from` and `total_float` functions.

### feat: draft Python list(reversed(list)) returns

- Returning `list(reversed(xs))` for `list<i64>`/`list<str>` now drafts as a cloned list followed by `.reverse()`; argument and keyword variants stay skipped.
- Covered by drafted and gated `flipped` and `flipped_names` functions.

### feat: draft Python list(reversed()) assignments

- `ys = list(reversed(xs))` and reassignment onto an existing local now draft as a cloned list followed by `.reverse()`, using a temporary when the target already exists; other call shapes stay skipped.
- Covered by drafted and gated `flip_into` and `flip_rewrite` functions.

### feat: include tool_version in doctor JSON

- `blood-anything doctor --json` now emits the CLI's own `tool_version` alongside the Blood compiler `version`, so agent callers can record which blood-anything produced a state file.

### feat: draft Python str.join calls

- `sep.join(parts)` on a `list<str>` argument now drafts as `std.text.join(parts, sep)` returning `str`; keyword arguments and non-string-list arguments stay skipped.
- Covered by drafted and gated `joined` and `joined_default` functions.

### feat: draft Python dict.update(other) calls

- `out.update(other)` where `other` is a map of the same type now drafts as a loop over `other.entries()`, inserting cloned keys (and cloned values for `str` maps); dict-literal updates and mismatched types keep prior behavior.
- Covered by drafted and gated `merged` and `merged_names` functions.


## [0.2.17] - 2026-12-29

### improvement: draft Rust break and continue statements

- `RustParser` rejected `break;` and `continue;` inside loops (`unsupported Rust statement`); they now parse as Blood loop `break`/`continue`, matching the Go, JavaScript/TypeScript and Python translators.
- Covered by a drafted and gated `first_pos` adapter unit using both `continue` and `break`.

### improvement: draft Python sorted() with reverse keyword

- `sorted(xs)` return drafts now accept `reverse=True` (clone, sort, reverse) and `reverse=False` (clone, sort), while other keywords keep skipping the unit.
- Covered by drafted and gated `descending` (reverse) and `ascending` (explicit false) functions.

### fix: reuse block return rewrites inside if/else branches

- `PyTranslator.branch` translated a branch `return` through `expr` directly, so guarded returns like `if len(xs) == 0: return 0; return sum(xs)` failed with `unsupported call sum` even though top-level returns drafted; branch returns now go through `block`, joining statement lines when the rewrite emits multiple statements.
- Covered by a drafted and gated `sum_or_zero` function whose fallback return is `sum(xs)`.

### improvement: draft Python min() and max() list returns

- A returned `min(xs)`/`max(xs)` for a `list<i64>`/`list<f64>` and matching scalar return type now drafts as `let best = xs[0u64]`, a loop comparing each item, and `best`; guards for empty lists remain in the surrounding code from recorded cases.
- Covered by drafted and gated guarded `biggest` and `smallest` functions.

### improvement: draft Python dict literal assignments to locals

- `d = {"a": x, "b": 2}` in a Python draft failed (`unsupported expression Dict`); local dict literals now emit `let d = Map.new<str, T>()` plus `d.insert(...)` lines with the same key/value type checks and string cloning as returned dict literals.
- Covered by drafted and gated `build` and `named` functions returning the local map.

### fix: clone string elements in drafted Python list literals

- Drafted list literals kept string references bare, so `out = [s, "x"]` with a `str` parameter was rejected with `moved_read_param: cannot move out of read parameter`; non-constant string elements now emit `.clone()` just like tuple and dict literals.
- Covered by a drafted and gated `wrap(s)` returning `[s.clone(), "x"]`.

### improvement: draft Python list.extend calls

- `out.extend(other)` on a local list now drafts as a `for` loop pushing each element (cloning `str` elements) into `out`, after type-checking the argument list type matches.
- Covered by drafted and gated `combine` (integer lists) and `names` (string lists) functions.

### improvement: draft Python list.copy calls

- `xs.copy()` on a list expression now drafts as `xs.clone()` with the same list type, for integer and string lists.
- Covered by drafted and gated `dup` and `dup_names` functions.

### improvement: draft Python min and max list returns for string lists

- `min(xs)`/`max(xs)` return drafts now also cover `list<str>` returning `str`, initializing the best value with `.clone()` and cloning updates.
- Covered by drafted and gated guarded `longest` and `shortest` functions.

### improvement: draft Python dict.copy calls

- `m.copy()` on a map expression now drafts as `m.clone()` with the same map type, so copies of `map<str, i64>` and `map<str, str>` locals draft.
- Covered by drafted and gated `dup_map` and `dup_names` functions.

### improvement: draft Python map item assignments

- `out[k] = v` on a local `map<str, T>` now drafts as `out.insert(k, v)` with non-literal string keys and values cloned; previously it failed as an unsupported assignment.
- Covered by drafted and gated `add_item` and `touch` functions.

### improvement: doctor --json output

- `doctor` gains `--json`, printing structured `blood`, `version`, `python`, `node` (with TypeScript support note), `cc` and `compiler` fields instead of text lines, keeping the same exit code.
- Covered by a test parsing the JSON output.

### improvement: expose doctor over MCP

- The MCP server lists a `doctor` tool that returns the same JSON report as `blood-anything doctor --json` without requiring a project argument; the tool dispatch handles it before the shared project check.
- Covered by listing the tool and calling it with empty arguments, parsing the compiler report.

### improvement: draft empty dict local initialisation

- `d = {}` followed by inserts now drafts as `let d = Map.new<str, T>()` when the function returns a `map<str, T>`, mirroring the existing empty-list rule.
- Covered by a drafted and gated `build(k, v)` function that fills `d` and returns it.

### improvement: draft JavaScript and TypeScript Math.trunc

- `Math.trunc(x)` now drafts as identity for integer arguments and `.to_i64()` for float arguments (toward zero, saturating), matching the Python `int(f64)` mapping.
- Covered by a drafted and gated `cut(x)` function plus a direct translator assertion for the float path.

### improvement: draft JavaScript and TypeScript String() and Number() casts

- The JS/TS parser now lowers `String(n)` to `str(n)` (draftable for integer values, including inside string concatenation) and `Number(x)` to its numeric argument (identity for numeric inputs; non-numeric return mismatches stay skipped).
- Covered by drafted and gated `tag(n)` and `id(x)` functions.

### improvement: draft Python min and max with three or more arguments

- Binary `min`/`max` drafts now fold any number of same-typed arguments into nested conditional expressions instead of requiring exactly two.
- Covered by drafted and gated `low3` and `high3` functions.

### improvement: draft Python sum() with a start value

- Returned `sum(xs, start)` and `sum(xs, start=...)` now initialise the accumulator with `start` instead of zero when its type matches the list element type, positioning the `sum` case with an arbitrary base.
- Covered by drafted and gated `total` and `offset` functions.

### improvement: draft Python bool() conversions for numbers

- `bool(n)` for `i64`/`f64` arguments now drafts as `n != 0` / `x != 0.0`, matching Python truthiness for numbers (zero is false, everything else true).
- Covered by drafted and gated `truthy` and `nonzero` functions.

### improvement: draft Python bool() conversions for strings

- `bool(s)` on a string now drafts as `s.len() != 0u64`, matching Python's empty-string falsiness.
- Covered by a drafted and gated `has_text(s)` function.

### improvement: draft Python math.trunc calls

- `math.trunc(x)` now drafts as identity for integer arguments and `.to_i64()` for float arguments, matching the JavaScript/TypeScript `Math.trunc` path.
- Covered by a drafted and gated `cut(x)` function.

### fix: convert integer literals in mixed float comparisons

- Python drafts emitted `x < 0` for a `float` parameter, which Blood rejected with `type_mismatch: expected f64, found u64`; comparisons with one `i64` and one `f64` side now render integer literals as floats (`0.0`, `-1.0`) or convert the integer expression with `.to_f64()`.
- Covered by drafted and gated `positive` and chained `bounded` functions.

### improvement: draft Python math.fabs and fix float abs zero literal

- `math.fabs(x)` now drafts as a float absolute value for `i64`/`f64` arguments, and builtin `abs(x)` uses `0.0` for float operands so Blood infers the comparison type (the mixed-comparison fix already covers integer literals in user code).
- Covered by drafted and gated `mag`, `imagn` and `magnitude` functions.

### improvement: draft Python list += literal assignments

- `out += [x, "!"]` on a local list now drafts as one `push` per literal element (cloning non-constant string elements), inside branches and loops.
- Covered by drafted and gated `positives` and `words` functions.

### improvement: draft Python float power expressions

- `x ** y` where at least one operand is `f64` now drafts as `std.f64.pow(x, y)`, promoting integer literals (`** 2` becomes `2.0`) and integer operands with `.to_f64()`; integer-only powers stay unsupported to avoid floor-division differences.
- Covered by drafted and gated `square` and `cube` functions.


## [0.2.16] - 2026-12-29

### improvement: draft Python string membership tests

- Python drafts now translate `needle in text` and `needle not in text` for string operands into Blood `text.contains(needle)` (negated for `not in`).
- Covered by drafted and gated `has_text` and `lacks_z` functions.

### improvement: draft Python map key iteration

- `for k in m:` over a `map<str, T>` now drafts as `for k in m.keys()`, so key-only loops and `m.get(k, default)` bodies translate.
- Covered by drafted and gated `key_total` and `key_count` functions.

### improvement: draft JavaScript C-style for loops with `<=`

- The JS/TS parser accepted only `i < stop` in `for (let i = ...; i < stop; i++)`; `<=` now drafts with a `stop + 1` range bound.
- Covered by a drafted and gated `sumTo(n)` function.

### fix: reconcile mixed integer and float results in Python and generic recorders

- A Python function such as `def sum_floats(xs: list[float]) -> float: return sum(xs)` records `0` (an int) for the empty list and floats otherwise, so it was skipped as `mixed return types`; the Python worker recorder now promotes all numeric results to `f64` when any float appears, matching the JavaScript recorder and the generic adapter recorder.
- Covered by recording `sum_floats` and asserting `return_type == "f64"` and the empty-list result is `0.0`.

### improvement: draft Python sum() returns over integer and float lists

- A returned `sum(xs)` for a `list<i64>`/`list<f64>` and matching scalar return type now drafts as a zero-initialized accumulator, a `for` loop adding each item, and the accumulator as the result.
- Covered by drafted and gated `sum_ints` and `sum_floats` functions.

### improvement: draft Python sorted() returns over integer and string lists

- A returned `sorted(xs)` for a `list<i64>`/`list<str>` return type now drafts as `let out = xs.clone()`, `out.sort()`, and `out`, matching Python's ascending order for the recorded cases.
- Covered by drafted and gated `sorted_ints` and `sorted_names` functions.

### improvement: draft JavaScript and TypeScript increment and decrement statements

- The JS/TS statement parser now accepts `i++;` and `i--;` as `+= 1`/`-= 1`, so `while` loops that advance a counter inline draft and gate instead of failing with "unsupported JS statement".
- Covered by drafted and gated `countWhile` and `countDown` functions.

### improvement: draft Python parallel scalar tuple assignments

- Python drafts now translate `a, b = expr1, expr2` for scalar local or parameter targets by evaluating each right side into a unique temporary, then assigning targets in order (so `a, b = b, a` swaps correctly); reassigned parameters are detected through tuple targets and receive `let` shadows.
- Covered by drafted and gated `swap_add` and `swap_pair` functions.

### fix: draft string += with concatenated or f-string right sides

- String augmented assignment translated its right side with `expr` and rejected any result containing quotes or braces, so `out += k + ";"` failed with `unsupported interpolated expression`; it now decomposes the right side through `string_chunks` like plain concatenation returns.
- Covered by a drafted and gated `bang(s)` function using `out += s + "!"`.

### improvement: draft Python dict keys() and values() calls

- Map method calls now translate `m.keys()` to a `list<str>` and `m.values()` to `list<T>` for scalar `T`, so `for v in m.values()` and `for k in m.keys()` loops draft; order-sensitive accumulations still rely on the gate since Blood map order is unspecified.
- Covered by drafted and gated `long_keys` and `sum_values` functions.

### improvement: draft Python dict items() iteration

- `for k, v in m.items():` over a `map<str, T>` now drafts as a loop over `m.entries()` binding `k = entry.0` and `v = entry.1` with the recorded key/value types.
- Covered by drafted and gated `sum_pairs` and `count_long` functions.

### improvement: accept unit selection in the MCP bridge tool

- The MCP `bridge` tool schema now exposes optional `unit`, forwarded to `bridge --unit` like the CLI (previously the handler ignored unit selection entirely).
- Covered by listing the tool schema and calling `bridge` with an unknown unit, asserting the `unknown unit` error.

### improvement: draft Go C-style for loops with `<=`

- The Go parser accepted only `i < stop` in `for i := ...; i < stop; i++`; `<=` now drafts with a `stop + 1` range bound, matching the JavaScript/TypeScript fix.
- Covered by a drafted and gated `SumTo` adapter unit with recorded cases.

### improvement: draft Go compound assignment statements

- The Go tokenizer did not emit `+=`, `-=`, `*=` and the statement parser rejected them (`unsupported Go statement`); they now draft as augmented assignments, including inside loop bodies.
- Covered by a drafted and gated `SumTo` adapter unit using `total += i`.

### improvement: draft Rust inclusive range loops

- Rust `for i in a..=b` now tokenizes `..=` and drafts as a `range(a, b + 1)` loop; previously only the exclusive `..` form was accepted.
- Covered by a drafted and gated `sum_to` adapter unit iterating `1..=n`.

### fix: annotate new draft locals with their Blood type

- Draft locals such as `unused = 0` emitted `let unused = 0`; Blood left the integer literal's type variable open when the local was never used (`untyped_literal`). New locals now emit `let unused: i64 = 0` using the translator's inferred type.
- Covered by a drafted and gated `keep(a)` function declaring unused integer and string locals.

### improvement: include backend, file and stale flag in status rows

- `status --json` rows now carry `backend`, `file` and a boolean `stale` alongside status, counts and return type, so agents can route work without loading `context`.
- Covered by assertions in the status JSON test.

### improvement: draft JavaScript and TypeScript else-if chains

- The JS/TS parser handled only a single `else` block (`else if` failed expecting `{`); `if` parsing moved into an `if_statement` helper that recurses for `else if`, so chains of any length draft as nested Blood `if` expressions.
- Covered by a drafted and gated `grade(n)` function with two `else if` branches and an `else`.

### improvement: draft Python str.count calls

- Python drafts now translate `s.count(needle)` for string arguments into Blood `.count(needle).to_i64()`, with an empty-needle branch returning `s.len() + 1` to match Python's semantics (Blood's count returns 0 for an empty needle).
- Covered by drafted and gated `count_a` and `count_needle` functions.

### improvement: draft Rust while loops

- `RustParser` rejected every `while` statement (`unsupported Rust statement`); it now parses `while cond { ... }` into a draftable loop, matching Go/C and Python/JS `while` support.
- Covered by a drafted and gated `sum_to` adapter unit using a `while i <= n` loop.

### improvement: draft Go condition-only for loops

- Go's `for i <= n { ... }` form failed with `unsupported Go for loop` because only `for i := start; cond; post` was parsed; after a non-`:=` first token the parser rewinds and translates `for cond { ... }` as a Blood `while` loop.
- Covered by a drafted and gated `SumTo` adapter unit using a condition-only loop.

### improvement: bleed --json output

- `bleed` gains `--json`, printing the bled unit key, blood function name, case/error/skipped counts and port/test paths, or `{ "key": ..., "already_prepared": true }` when the unit was already recorded.
- Covered by a test bleeding a unit with `--json` and re-running it.

### improvement: transfuse --json output

- `transfuse` gains `--json`, printing `{prepared, recorded, skipped, port}` so scripts and agents can consume the summary without scraping text.
- Covered by a test transfusing a one-function project with `--json`.

### fix: skip negative constant list indexes in Python drafts

- `xs[-1]` drafted as an unsigned index conversion that would trap at runtime; constant negative list indexes (literal `-N` or unary minus on a literal) now skip the unit with reason `negative list index` instead of emitting a trapping draft.
- Covered by a drafted guard function that indexes `xs[-1]` only when non-empty.

### improvement: draft Go break and continue statements

- The Go parser rejected `break` and `continue` inside loops (`unsupported Go statement`); they now parse as Blood loop `break`/`continue`, matching the JavaScript/TypeScript and Python draft translators.
- Covered by a drafted and gated `FirstPos` adapter unit using both `continue` and `break`.


## [0.2.15] - 2026-12-29

### improvement: draft Python enumerate loops

- Python drafts translate `for i, x in enumerate(xs)` into an index loop over `0..xs.len()` that binds `i` and the element (cloning string elements) before the body statements.
- Covered by drafted and gated `weighted_total` (list of ints) and `indexed_names` (list of strings) functions.

### improvement: draft Python math.floor, math.ceil and math.sqrt calls

- Python drafts translate `math.floor(x)` and `math.ceil(x)` (integer arguments pass through, floats get `.floor()`/`.ceil().to_i64()`) and `math.sqrt(x)` (`.sqrt()`, converting integers with `.to_f64()`).
- Negative `math.sqrt` inputs record as `ValueError` exceptions and therefore stay manual unless explicit raises match; covered by drafted and gated positive functions.

### improvement: bridge C ABI string-list arguments

- `bridge` now accepts `list<str>` arguments: the C ABI receives a flat UTF-8 `[u8]` slice plus a `[u64]` length slice per string, and the generated wrapper rebuilds a `Vec<str>`; the Python ctypes wrapper joins and splits the buffers for callers.
- String-list returns, maps and recorded errors remain skipped with reasons. Covered by a gated `total_len(parts: list[str])` bridge called from Python for normal, empty and empty-string inputs.

### improvement: bridge C ABI string-list returns

- `bridge` now exports functions returning `list<str>`: the wrapped call fills caller-supplied UTF-8 and length buffers and returns the count, or the negated combined requirement so the wrapper retries with larger buffers.
- The Python ctypes wrapper splits the result buffers back into strings. Covered by a bridged `shout_all(parts: list[str]) -> list[str]` with empty, padded and 300-byte inputs.

### improvement: bridge C ABI string-keyed map arguments

- `bridge` now accepts `map<str, i64>`, `map<str, f64>` and `map<str, bool>` arguments: the C ABI receives flat UTF-8 key bytes, a `u64` key-length slice and a value slice, and the wrapper inserts each entry into a Blood `Map`; the Python ctypes wrapper packs dict items in order.
- Covered by a bridged `get_price(prices: dict[str, int], key: str, default: int)` called from Python with hits, misses and an empty-string key.

### improvement: bridge C ABI string-keyed map returns

- `bridge` now exports functions returning `map<str, i64>`, `map<str, f64>` and `map<str, bool>`: the wrapper iterates `Map.entries()` into caller-supplied key-byte, key-length and value buffers, returning the entry count or the negated combined requirement for retry.
- Covered by a bridged `add_fee(prices: dict[str, int], fee: int) -> dict[str, int]` with hits, empty maps, empty keys and a 300-byte key.

### improvement: record and gate maps in JavaScript and TypeScript

- The Node recorder now samples flat string-keyed objects (`map<str, i64>`, `map<str, f64>`, `map<str, bool>`, `map<str, str>`), classifies homogeneous object results as `map<str, T>` and resolves empty objects against non-empty cases.
- TypeScript annotations map `Record<string, T>` (and `Readonly<Record<...>>`) to map hints, and annotation parsing splits parameter lists only on top-level commas so generic annotations are not cut in half.
- Covered by TypeScript `lookup(scores: Record<string, number>, key: string)` and `wrap(n): Record<string, number>` recording and gating against handwritten Blood ports.

### fix: record zero-argument JavaScript functions

- `record_js_units` treated an empty recorded argument-type list as missing (`not raw_types`), rejecting every zero-argument function as "mixed argument types"; it now only rejects `None`, so `export function answer() { return 42; }` records and gates.
- Covered by a zero-argument JavaScript function recording and gating through a handwritten Blood port.

### improvement: draft JavaScript and TypeScript object-literal map returns

- The JS/TS parser accepts `{ key: value }` object literals and lowers returns of them to Blood `Map.new<str, T>()` plus `out.insert(...)` entries, with string or identifier keys.
- Covered by a drafted and gated `wrap(n): Record<string, number>` returning `{ value: n }`.

### fix: skip JavaScript functions whose only results are empty collections

- A JavaScript function returning only `[]` or `{}` recorded with return type `list<unknown>`/`map<unknown>`, which produced invalid Blood stubs; such units are now skipped with reason `unresolved return type`.
- Covered by list, object and list-builder-only functions asserting the skip reason and empty infos.

### improvement: expose compiler and last gate provenance in context

- `context` (CLI and MCP) now includes the recorded `compiler` block and `last_gate` summary next to schema, mode and units so agents can see migration freshness without opening state.
- Covered by key assertions in the context payload test.

### improvement: expose upgrade over MCP

- The MCP server lists an `upgrade` tool wrapping `blood-anything upgrade --json`, accepting optional `repair`, `timeout`, `held_out` and `seed` arguments and returning the compatibility report.
- Covered by a test listing the tool and calling it on a stub migration, checking the JSON report and error flag.

### improvement: draft Python str(i64) conversion

- Python drafts translate `str(n)` for integer values into Blood interpolation (`"${n}"`), both standalone and inside string concatenation or f-string chunks.
- Non-integer `str()` arguments (floats and booleans format differently) report an unsupported reason. Covered by drafted and gated `label` and `plain` functions.

### improvement: draft Python int() and float() numeric conversions

- Python drafts translate `int(x)` on floats to `.to_i64()` (truncation toward zero, saturating outside the i64 range) and `float(n)` on integers to `.to_f64()`; `float` on floats passes through.
- Covered by drafted and gated `truncate` and `widen` functions.

### improvement: expose bench over MCP

- The MCP server lists a `bench` tool wrapping `blood-anything bench --json` with optional `unit`, `runs`, `timeout` and `all` arguments.
- Covered by a test benching a ported unit through the MCP handler.

### fix: label TypeScript units as typescript in scan output

- `scan_js_units` labelled every `.ts`/`.mts` unit as `javascript`; it now reports `typescript`, so coverage rows and scan output distinguish the two.
- Covered by a test scanning one `.ts` and one `.js` file.

### improvement: draft Python elif chains with a final return

- Python drafts previously failed on `if/elif` chains without an `else` followed by a final `return` ("unsupported loop statement"); the block builder now folds the trailing `if`/`return`/`raise` statements into the `else` branch when the existing `else` does not terminate.
- Covered by a drafted and gated `band(n)` function with `n < 0` / `n == 0` branches and a fallback `return 1`.

### fix: draft Python parameter reassignment through a local shadow copy

- Python drafts that reassigned a scalar parameter emitted `n = n - 1` against the read-borrow parameter, which Blood rejected with `cannot_mutate_immutable_borrow`; the draft now prepends `let n = n` for reassigned scalar parameters and skips functions that reassign non-scalar parameters.
- Covered by a drafted and gated `count_down(n)` and an assertion that reassigning a `str` parameter raises `UnsupportedDraft`.

### fix: keep non-returning Python if statements separate from a trailing return

- The `elif`-chain folding rule folded any trailing `if` followed by `return` into an `else` expression branch, so `if total > 100: total = 0` followed by `return total` failed with "unsupported branch body"; folding now requires the `if` body to terminate (return or raise).
- Covered by a drafted and gated `capped(xs)` function with a mid-function assignment `if`.

### improvement: draft Python list sort, reverse and clear plus string element pushes

- Python drafts translate `xs.sort()` (for `i64` and `str` element lists), `xs.reverse()` and `xs.clear()` on local lists into Blood `Vec` calls.
- Appending a `str` value now emits `.push(value.clone())` because `Vec.push` takes ownership and loop variables are read borrows.
- Covered by drafted and gated `sorted_desc` and `cleared` functions.

### improvement: draft --only module:func and MCP draft arguments

- `draft` accepts `--only KEY` to draft a single unit and fails clearly on an unknown key; the MCP `draft` tool accepts `only` and `dry_run`.
- README FAQ bridge answer now lists the full bridged type set.
- Covered by a test drafting one of two functions in dry-run mode and checking the unknown-key error.

### improvement: draft Python return statements inside loop and if branches

- Python drafts rejected `return` inside a loop or statement `if` body ("unsupported loop statement"/"unsupported return placement"), so early-exit search functions were skipped; `stmt_lines` now translates `return <value>` with the return-type and ownership checks used by final returns.
- Covered by drafted and gated `any_positive` and `first_found` functions.

### improvement: draft Python enumerate with a start offset

- Python drafts now translate `enumerate(xs, start)` and `enumerate(xs, start=base)` by binding the start once before the loop and adding it to the loop index; non-`i64` starts are rejected.
- Covered by drafted and gated `positions` (keyword start parameter) and `offset` (literal positional start) functions.

### improvement: draft Python list concatenation returns

- A returned `xs + [e1, e2]` for a `list<T>` return type now drafts as `let out = xs.clone()` with `out.push(...)` per element (`str` elements are cloned) and `out` as the result.
- Covered by drafted and gated `with_one` and `tagged` functions.

### fix: skip async JavaScript exports with a clear reason

- The Node recorder invoked `async` exports and classified their Promise result, reporting a misleading `unresolved return type` and risking unhandled rejections; the harness now marks `AsyncFunction` exports without calling them and the Python side skips them with `async functions are not recorded`.
- Covered by a JavaScript module with one `async` and one plain export.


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

[Unreleased]: https://github.com/lw-xiong/blood-anything/compare/v0.3.2...HEAD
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
[0.2.15]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.15
[0.2.16]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.16
[0.2.17]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.17
[0.2.18]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.18
[0.2.19]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.19
[0.2.20]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.20
[0.2.21]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.21
[0.2.22]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.22
[0.2.23]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.23
[0.2.24]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.24
[0.2.25]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.25
[0.2.26]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.26
[0.2.27]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.27
[0.2.28]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.28
[0.2.29]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.29
[0.2.30]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.30
[0.2.31]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.31
[0.2.32]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.32
[0.2.33]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.33
[0.2.34]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.34
[0.2.35]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.35
[0.2.36]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.36
[0.2.37]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.2.37
[0.3.0]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.3.0
[0.3.1]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.3.1
[0.3.2]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.3.2
