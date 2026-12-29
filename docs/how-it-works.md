# How Blood Anything works

Blood Anything is a small wrapper around three steps: record, port, gate.

## Record

For a Python module, Blood Anything finds top-level functions and non-private class methods with scalar arguments and scalar returns. `@staticmethod` and `@classmethod` methods call directly; instance methods require a class constructible with no arguments and receive a fresh instance per recorded call.

Recording runs in a subprocess worker, so a hang or crash in the target project cannot take down the tool. The worker calls each function with generated edge-case inputs based on the type annotations:

| Python type | Blood type | Sample inputs |
| --- | --- | --- |
| `int` | `i64` | 0, 1, -1, 2, 10, 100 |
| `float` | `f64` | 0.0, 1.5, -2.5, 10.25 |
| `str` | `str` | empty, short, with punctuation, padded, mixed case, accented |
| `bool` | `bool` | true, false |

If a function has no annotations, Blood Anything tries scalar, list and map argument type candidates, including mixed two-argument pairs, and keeps the highest-scoring signatures rather than stopping at a single accidental success. Integers outside the signed 64-bit range and non-finite floats are not recorded, so generated Blood literals always fit their types.

Annotations wrapped in `typing.Optional[T]`, `Union[T, None]` or `T | None` sample and record as `T`; runtime `None` values are still skipped because Blood ports take plain values. Raised exceptions become error cases keyed by exception class name (`ZeroDivisionError`, `ValueError`, and so on). Non-scalar returns and unsupported strings with control characters are skipped and counted.

Recording stores schema 2 state in `.blood-anything/state.json`:

- source file SHA-256 and adapter SHA-256
- tool version
- parameters, argument types, return type
- recorded success cases and error cases
- generated stub text and Blood function name
- skipped case count and skipped unit reasons

You can add your own cases with `--inputs cases.json`:

```json
{
  "app:slugify": [["Hello World"], ["  padded  "]]
}
```

Passing `--inputs` also refreshes existing units with the new cases. The file must be a JSON object mapping unit keys to lists of argument lists; malformed JSON or wrong shapes exit with a message naming the file.

## JavaScript

For `.js` and `.mjs` files, Blood Anything runs a small Node.js recorder in a temporary directory. It imports each module, lists exported functions, and tries integer, string, boolean, float, one-level scalar list and flat string-keyed scalar object inputs. Types are inferred from the recorded argument and return values; array results become `list<T>`, plain object results become `map<str, T>`, and empty collections resolve against the non-empty cases. A function whose only results are empty lists or objects is skipped as `unresolved return type`, and `async` exports are not invoked and are skipped as `async functions are not recorded`. Write the module as ESM (`export function ...`).

Zero-argument functions record with an empty argument list. Because JavaScript has no type annotations, a function that accepts several types keeps the first type that produces scalar results. Pass `--inputs` to pin exact cases. Thrown errors are recorded by `error.name`.

## Any other language

A project can provide an adapter executable at `.blood-anything/adapter`. Blood Anything calls it with `list` to get units and types, then with `call` to record a batch of inputs. `ok: false` responses with an `error` string are recorded as error cases. Scalar tuples travel as JSON arrays and gate as Blood tuple values. The protocol is small JSON: see [adapters.md](adapters.md) and the Go example in `examples/godemo`.

## Port

Blood Anything writes files inside `blood/` in your project:

- `blood/port.blood`: one typed stub per recorded function.
- `blood/port_tests.blood`: generated Blood tests. Treat this file as generated output; `gate` overwrites it.
- `blood/AGENTS.md`: the agent loop for this project.

Keep the generated function names and signatures, and replace the stub body with your Blood implementation. Stubs are compared by normalized body, so whitespace edits do not count as a port.

When a function has recorded exceptions, its signature includes `fails { PortError }` and `port.blood` defines:

```blood
@derive(Discard)
pub enum PortError {
    Failed { kind: str }
}
```

Raise `PortError.Failed { kind: "<kind>" }` with the recorded kind string. Generated success tests use `?`; error tests fail when the port returns normally or raises a different kind. Signature clauses that carry braces (`fails { PortError }`, `needs { ... }`, `ensures { ... }`) are skipped when locating the function body, so extraction, stub detection, drafts, contracts and benchmarks work on functions that declare them.

Generated test titles, arguments and expected strings are embedded as Blood string literals with quotes, backslashes, control characters and `$` escaped (`$` becomes `$$`), so recorded dollar signs stay literal instead of triggering interpolation.

A corrupt `.blood-anything/state.json` fails with a message naming the file and the JSON error.

`blood/package.blood` is created with the package name `blood_port`.

## Gate

`blood-anything gate <project>` checks, in order:

1. State schema is 2. Old state fails with a `--refresh` instruction.
2. `blood/port.blood` exists.
3. No recorded source file or adapter changed since recording (SHA-256 check). Stale units are named.
4. No generated stub or missing function remains in `blood/port.blood` (normalized body comparison).
5. Regenerates `blood/port_tests.blood` from state, so edits to generated tests cannot fake a pass.
6. If `--held-out N` is greater than 0 (default 8), generates seeded fresh inputs per unit, runs them against the live original, and adds the results to the tests. Default seed is 0; pass `--seed` for a new sample.
7. Runs `blood test` with `--timeout` (default 120 seconds).
8. On failure, prints failing cases and `gate --json` returns `tests.failures`.

A pass covers the recorded cases and the held-out inputs for that seed. It is not a proof of equivalence, and non-deterministic functions can still fail or pass by chance.

## Compiler compatibility

Every gate verifies `blood --version` first and fails with `unsupported_compiler` if the compiler is outside the supported 0.0.x range (>= 0.0.24, tested against 0.0.24 through 0.0.26). State records the compiler version, backend version and stdlib profile. Passing gates save `last_gate` metadata plus a `last-good` snapshot of the port, tests and state.

`upgrade` runs a compile check, maps compiler diagnostics back to unit keys, generated Blood functions and the original source file/function, classifies syntax, type, ownership, stdlib and other failures, and writes `.blood-anything/compatibility-report.json`. With `--repair` it applies bounded safe syntax repairs (currently stripping `let mut`) and keeps them only after behavioral gate tests pass; any failure restores the previous port, tests and state and reports `preserved_previous`.

CI runs the suite and example migrations against Blood 0.0.26 and 0.0.25; the Blood compatibility workflow repeats that daily and on `blood-release` repository dispatches.

## Intermediate representation

State saves a language-independent IR to `.blood-anything/ir.json` (and `blood-anything ir <project>` prints it). Each unit carries normalized source metadata, SHA-256 provenance, typed signature, success cases, error cases, skipped count and assigned Blood function name; the envelope records tool version, backend version, stdlib profile, the recorded compiler provenance, the last gate summary and the skipped-unit reasons. Recording backends produce typed cases; Blood-facing generators consume unit data through shared helpers rather than backend-specific record shapes.

`upgrade` also compares the recorded compiler's stdlib profile with the current compiler profile and reports renamed or changed mappings under `stdlib.changes`.

## Modes and commands

- `bleed` profiles a Python workload with `cProfile`, keeps functions whose source file lives inside the project, ranks them by self time, and picks the top match. Use `--unit module:func` to skip profiling, and `--json` for the prepared unit key, case/error/skipped counts and port/test paths (or `already_prepared`).
- `transfuse` prepares every recordable function in the project. Re-running it adds new functions without touching functions you already ported. `--refresh` re-records all units and keeps your port; it drops units that are no longer discovered. `--only module:func` records just that one unit (Python, JavaScript, TypeScript, Go, C, C++, Rust, Ruby, Java, Bash, Lua or adapter) and never prunes the other recorded units; a key that matches nothing exits with an error. `transfuse --json` prints `{prepared, recorded, skipped, port, tool_version}` instead of the human summary.
- `scan` lists Python, JavaScript, TypeScript, Go, C, C++, Rust, Ruby, Java, Bash and Lua candidates without executing anything; `.ts`/`.mts` units are labelled `typescript`.
- `diff <project> [--json]` runs the recorded-case replay (held-out 0) against the port, returns failures/diagnostics and restores the original state file so gate history and `last_gate` are untouched; exit 1 on differences.
- `explain [topic] [--json]` prints offline topic guidance (stale recordings, unported units, failing tests, ownership, types, exceptions, held-out inputs, drift, coverage, drafting); unknown topics exit 1.
- `contract <project> [--json]` hashes state, port, tests, recorded source files and adapter (when present), then prints the canonical manifest digest and per-file SHA-256 values for checking the same migration boundary on two machines.
- `cases <project> [--unit KEY] [--show] [--json]` prints recorded/error counts and result types per unit, with `--show` listing each args/result/error row.
- `drift <project> [--json]` replays every stored recorded/error input through the live original and compares results and exception kinds per unit; exit code is 1 when any unit changed, and stale source files are listed.
- `history <project> [--limit N] [--json]` lists the latest passing gate entries from `state.gate_history` (falling back to `last_gate` for older states); every passing gate appends its summary, capped at 20 entries.
- `languages [--json]` prints the built-in backends (Python, JavaScript, TypeScript, Go, C, C++, Rust, Ruby, Java, Bash, Lua, Perl), their recording method, and with `--check` each backend toolchain availability and the adapter protocol for other languages.
- `worth-it <project> -- <python workload>` profiles the workload, reports the hottest unit's share and the ceiling speedup if that unit became free (`workload_time / (workload_time - hot_time)`), and compares it with `--target` (default 1.5).
- `projects <folder>` lists immediate child directories that contain scannable units or state, reporting unit counts, languages, recorded/skipped counts and mode statically.
- `report <project> [--json] [--out PATH]` summarizes state, analyze statuses, coverage, skipped reasons and last gate as Markdown (default) or JSON; requires an existing state file.
- `ci <project>` prints a GitHub Actions workflow that installs Blood and the matching blood-anything tag, then runs `gate .`; `--write` writes `.github/workflows/blood-anything.yml` without overwriting an existing file unless `--force` is given.
- `profile <project> -- <python workload>` runs the workload under cProfile and ranks matching project functions by total time and percentage (`--limit`, `--json`); non-Python workloads still use `bleed --unit`.
- `analyze` combines static candidates with existing state into a ranked migration plan: unrecorded/stale/stub/missing units first, skipped units with reasons, ported units last, plus summary counts.
- `draft` (optionally limited with `--only module:func`) translates simple Python, JavaScript, TypeScript, Go, C, C++, Rust, Ruby, Java, Lua and Perl functions (plus adapter functions) into Blood stubs: arithmetic, booleans, comparisons (mixed int/float operands promote to float literals), local variables (new locals declare their Blood type), if/elif/else chains (an `elif` chain without `else` folds a final `return` into the last branch; a mid-function `if` whose body only assigns or mutates stays a plain statement before the final return), scalar parameter reassignment (the draft emits `let p = p` so writes do not hit the read-borrow check; reassigning non-scalar parameters is skipped), `return` inside loop or if-statement branches (return rewrites such as `sum(xs)` work inside if/else branch blocks too), ternary expressions, Python list literals (non-literal string elements are cloned), `append` (string elements are cloned), `extend`/`sort` (including `reverse=True`)/`reverse`/`clear` on local lists (extend pushes each element, cloning strings), `out += [elements]` pushing literal elements or `out += other` looping over another list, `xs.copy()` as `.clone()`, indexing (clones string elements), `xs + [literal elements]`, `[literal elements] + xs` and `xs + ys` concatenation returns and assignments (cloning or building the left list and pushing elements), cloned returns, `for` loops over `range` (constant steps other than 1 use a `while` loop, with `<` for positive and `>` for negative steps), scalar lists or map keys (`for k in m:`, `m.keys()`/`m.values()` and `for k, v in m.items()` become Blood map keys/values/entries (`m.copy()` becomes `.clone()`); Blood map iteration order is unspecified, so order-sensitive ports fail the gate), `while` loops and single-generator list and dict comprehensions with optional filters, JavaScript/TypeScript C-style (`<` or `<=`), `for..of` and `while` loops with `break`/`continue` and `i++`/`i--` statements, and Go/C/Rust `for`/`range` loops (Go C-style headers with `<` or `<=`, condition-only `for cond { }` loops, indexed range loops (`for i, x := range xs`, `for i := range xs`), `+=`/`-=`/`*=` statements and `break`/`continue`; Rust `..=` inclusive ranges, `while` loops and `break`/`continue`) with assignment and if bodies, Python drafts additionally translate single-generator list comprehensions with filters, `for i, x in enumerate(xs)` loops (with optional `start`), `while` loops, `m.get(key, default)`, `in`/`not in` membership tests on map, list and string arguments, `s.strip(chars)` as `std.text.trim_matches`, `s.find(sub)` via `std.text.contains`/`find` with `-1i64` when absent, `s.index(sub)` as `(std.text.find(...) ?? 0u64).to_i64()` (functions with recorded missing-needle errors are skipped), `s.removeprefix`/`removesuffix` via `starts_with`/`ends_with` + `strip_prefix`/`strip_suffix` with a cloned fallback, `s.count(needle)` (empty needle handled as Python's len+1), `s.split(sep)` as `std.text.split`, `s.split(sep, maxsplit)` as `std.text.splitn(..., maxsplit + 1)` (negative maxsplit falls back to `split`), `s.split()` as `std.text.split_whitespace`, unlimited `s.rsplit()` as the same split/split_whitespace calls, and `s.splitlines()` as `std.text.lines`, all returning `list<str>`, `sep.join(parts)` as `std.text.join(parts, sep)`, `sum(xs[, start])` returns and `total = sum(xs[, start])` assignments for `i64`/`f64` lists, `min(xs)`/`max(xs)` returns and assignments for non-empty `i64`/`f64`/`str` lists, `sorted(xs)` returns and assignments for `i64`/`str` lists (including `reverse=True`/`reverse=False`, rejecting other keywords), `list(reversed(xs))` returns and assignments as a cloned `.reverse()`, parallel scalar tuple assignments and unpacking from tuple values (`a, b = b, a`, `a, b = pair`, including parameters via `let` shadows), scalar tuple return literals, scalar tuple argument indexing, f-strings over scalar values, `str + str` concatenation, string `+=` assignment (including concatenated and f-string right sides), `str * i64` repetition via `std.text.repeat` with an `n <= 0` empty guard, `str(i64)`, `int(f64)`, `float(i64)` and `bool(number)`/`bool(str)` conversions, float `**` powers via `std.f64.pow` (integer-only powers and mixed int exponents convert) (JavaScript `String(i64)` maps to `str` and `Number(number)` is identity) and scalar `Map<str, T>` literals returned or assigned to locals (built with `Map.new` and `insert`; an empty `{}` local takes its type from the function return), map item assignment `m[k] = v` as `m.insert(...)`, `m.update({...})` as per-entry inserts (cloning non-literal keys/values), `m.update(other)` as an `entries()` loop of cloned inserts, `m.clear()`, and local `m.pop(k, default)` as `m.take_or(k, default)`, JavaScript/TypeScript drafts translate `else if` chains, `while` loops with `break`/`continue`, array literals, indexing, `.push`, `.includes(x)` as `contains`, object literals returned from map functions (`return { key: value }`) and backtick template literals with `${...}` fields over scalar expressions. Constant list indexes emit typed `u64` literals so Blood accepts them without an annotation; constant negative list indexes are skipped as `negative list index` instead of drafting trapping unsigned conversions. `abs`, `min`/`max` (two or more arguments), `len` (tuple length folds to its constant), `Math.abs/min/max/floor/ceil/sqrt/trunc`, `math.floor/ceil/sqrt/trunc/fabs`, `.length`, string case methods (`upper`/`lower`, `toUpperCase`/`toLowerCase`), JavaScript array `join(sep)` as `std.text.join` for string arrays, chained string method calls such as `text.strip().lower()`, and a few other string methods. Python drafts translate explicit `raise Kind(...)` statements into `fail PortError.Failed { kind: "..." }` and add `fails { PortError }` when every recorded exception kind has a matching explicit raise; implicit exceptions such as division by zero stay manual. Ruby drafts translate simple expression bodies, `if`/`elsif`/`else`, local assignments, `while`/`for` range/`times`/`each` loops, `break`/`continue` and implicit final returns. Unsupported functions stay stubs and report why.
- `bridge` generates C ABI `@export` wrappers for ported scalar, boolean, string and numeric, boolean or string list functions, builds a shared library with a C header, and writes a Python `ctypes` wrapper; `--unit module:func` limits exports. `map<str, i64>`, `map<str, f64>` and `map<str, bool>` arguments arrive as a flat UTF-8 key byte slice, a `u64` key-length slice and a value slice, rebuilt into a `Map` by the wrapper. `list<str>` arguments arrive as a flat UTF-8 byte slice plus a `u64` length-per-string slice, which the wrapper rebuilds into `Vec<str>`; string-list results fill a mutable UTF-8 byte buffer plus a mutable per-string length buffer, returning the count or the negative combined requirement so the wrapper retries. Map results fill key byte, key length and value buffers the same way, using `Map.entries()`. Functions whose signature declares `needs { ... }` or `fails { ... }` clauses are skipped with a reason instead of failing the library build. C and C++ hosts include `.blood-anything/bridge.h` and link the library directly. String arguments use `[u8]` slices decoded with `std.text.from_utf8_slice`; numeric and boolean lists use slices copied into `Vec<i64>`/`Vec<f64>`/`Vec<bool>`. String and list results are copied into a caller `mut out` buffer, with a negative return carrying the required length so the wrapper retries. It reports skipped units with reasons.
- `contracts` reads `.blood-anything/contracts.json` (`{"unit:key": {"requires": ["..."], "ensures": ["..."]}}`) and rewrites matching function headers with Blood contract clauses. Units with recorded exceptions are skipped.
- `fuzz` runs the gate with a chosen number of seeded held-out cases.
- `mutate` applies operator mutations to `blood/port.blood` in a temporary copy (comparison, logical and arithmetic operators including `*`, `/` and `%`), skipping operators inside string literals and `//` comments, runs the recorded tests, and reports surviving mutants. It exits 1 while survivors remain.
- `coverage` reports discovered, recorded, skipped and missing units per file (`--json` includes `tool_version`); `--fail-under N` exits 1 when recorded coverage percentage is below N. Adapter projects count the adapter's recorded and skipped units from state as discovered adapter rows. The JSON payload includes the state `schema`, and a non-JSON run prints an old-schema warning to stderr.
- `bench` builds a temporary Blood binary around one ported unit and compares process time with the original backend; map arguments are built with `Map.new` in the temporary `main`; `bench --all` loops over every ported success-only unit.
- `mcp` serves doctor, scan, ir, upgrade, bench, context, gate, status, coverage, draft, mutate, bridge, contracts and fuzz over MCP stdio JSON-RPC. A tool that fails (missing state, adapter error) returns an `isError` result with the message instead of terminating the server.
- `setup` writes `.agents/skills/blood-anything/SKILL.md` (covering scan, transfuse including `--only`, draft, gate, `ir`, `upgrade`, verification extras and `doctor`) and, with `--write`, merges `.mcp.json`; `init` is the same with `--write` implied.
- `status` and `context` show ported, stubbed, stale, coverage, and skipped information; `status --json` includes the `skipped` map alongside unit rows.

## Limits in 0.2.x

- Built-in backends: Python, JavaScript and TypeScript (through Node's native type stripping, Node 22.18+), Go, C, C++, Rust, Ruby, Java, Bash, Lua, and Perl. JavaScript and TypeScript arguments may have mixed types per position; TypeScript annotations drive sampling hints, with `T[]`/`Array<T>` mapping to list types and `Record<string, T>` to map types for scalar `T`, splitting parameter lists on top-level commas only. Lua records scalar, list, and map argument groups through a generated Lua harness; Go functions with scalar/list/map signatures are recorded through a generated `go test` harness and drafted with the Go parser, including `len`/`cap` calls on strings, lists and maps and Go 1.22 `for i := range n` integer loops. Rust records scalar and one-level `Vec<T>` signatures through a generated `rustc` harness, and drafts support `s.len() as i64` byte length, `s.chars().count() as i64` character counts, and `trim`/`to_uppercase`/`to_lowercase`/`to_ascii_*`/`clone`/`as_str`/`to_owned`, `String::from`/`new`/`default`/`with_capacity`, `Vec::with_capacity`, `starts_with`/`ends_with`/`contains`/`replace`/`is_empty` string methods and `split_whitespace().count()` word counts, plus `iter()`/`into_iter()` loops and `Vec::new()`/`push` list construction; C/C++/Java drafts translate typed local declarations, enhanced range-for loops over lists, and string/collection length, empty checks and `.contains(...)`/`.equals(...)`/`.indexOf(...)` methods plus `std::min`/`std::max`/`std::abs` and `.concat(...)`/`String.valueOf`/`isBlank`/`strip*`/`join`/`concat`/`std::to_string`; C/C++/Java record scalar and `std::string`/`String` signatures through generated compiler harnesses; Java records one-level scalar arrays and C++ records one-level scalar `std::vector<T>` lists; C/C++ compile sibling sources together and Java resolves sibling classes from the source directory; Ruby records scalars plus one-level lists/maps and drafts simple expressions/loops; Bash records stdout strings. Any other language needs an adapter.
- Scalar arguments and returns plus one-level homogeneous lists of scalars as `Vec<T>`, string-keyed homogeneous maps of scalars as `Map<str, T>` (Python dicts and JavaScript/TypeScript objects), and tuple arguments and returns of scalar values as Blood tuples (Python); nested collections, non-string map keys and custom types are not recorded.
- Exception kinds are language-specific strings. Messages, attributes, and stack traces are not compared.
- Variadic parameters, async functions, and instance methods whose class needs constructor arguments are skipped with reasons. Optional annotations (`Optional[T]`, `T | None`) record as `T`; passing `None` at runtime is not recorded. Python keyword-only parameters record and replay positionally in Blood; scalar default parameter values are sampled as explicit recorded cases when they are representable, so the port is checked against them too. Static and class methods draft like top-level functions with the implicit first parameter dropped; instance methods draft only when their bodies avoid `self` state, otherwise they stay manual stubs. Functions with default parameter values draft too: the Blood signature lists every parameter and recorded cases pass values explicitly.
- Draft translation covers Python (including required keyword-only parameters), JavaScript, TypeScript and Go/Rust/C adapter simple functions; the gate verifies drafts, it does not assume they are right.
- Bridge exports only `i64`, `f64`, `bool`, `str`, `list<i64>`, `list<f64>`, `list<bool>`, `list<str>`, `map<str, i64>`, `map<str, f64>` and `map<str, bool>` signatures without recorded exceptions; map-of-string values and errors stay in Blood for now. Functions with `needs`/`fails` clauses are skipped. Only Python and C/C++ host consumption is documented; other language bindings are not generated.
- Contracts are user-authored Blood expressions over parameter names and `r`; they are not inferred automatically.
- Mutation testing can report equivalent mutants as survivors; review the list.
- Bench includes process startup and is not a microbenchmark.
- Held-out inputs use short strings of ASCII characters plus a few non-ASCII letters, moderate numbers, and short scalar lists. Numeric results that mix integers and floats are promoted to `f64` in the Python recorder, the JavaScript recorder and generic adapters (for example `sum([])` returning `0` for a `float` function records as `0.0`).
- Generated stubs carry a `// stub` marker; remove it (or replace the body) when porting.
- The Blood port is verified with tests; wiring it back into the original app is left to you.

- `doctor [--json]` probes the toolchains for all built-in language backends and includes a `toolchains` map with paths and versions.

- Go drafts translate numeric/string conversion calls such as `int64(x)` and standalone `++`/`--` statements in loops. Map value range loops (`for _, v := range m`) draft to Blood `.values()` iteration. Key/value map loops draft to `.entries()` iteration. Key-only ranges (`for k := range m`) draft as `.keys()` iteration.

- Lua drafts translate `#xs` as list length and subtract one from list indices (`xs[1]` becomes `xs[0]`).

- Lua numeric `for` loops with positive or negative step arguments draft to guarded while loops.


## Perl lists

Perl functions that declare an arrayref parameter can guard it with `die "..." unless ref($xs) eq 'ARRAY';`. The recorder uses the guard to infer `list<...>` argument types, and `draft` translates `for my $x (@$xs)` loops to Blood list iteration.


## Ruby loops

Ruby drafts cover `if`/`unless`/`elsif`, `while` and `until` loops, `for` ranges and `each` blocks, and `upcase`/`downcase`/`strip`/`start_with?`/`end_with?`/`include?`/`empty?`/`abs`/`floor`/`ceil`/`split`/`gsub`/`lstrip`/`rstrip`/`chomp`/`delete_prefix`/`delete_suffix`, `to_s`/`to_i`/`to_f`/`zero?`/`positive?`/`negative?`/`even?`/`odd?`, `first`/`last`/`index`, `between?`/`clamp` methods when the body stays within the supported scalar and list subset.
