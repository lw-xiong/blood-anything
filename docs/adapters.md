# Adapters: make Blood Anything work for any language

Blood Anything has built-in backends for Python, JavaScript/TypeScript, Go, C, C++, Rust, Ruby, Java, Bash, Lua, and Perl, plus a generic **adapter** protocol. Any language can use the adapter protocol without changing Blood Anything.

An adapter is an executable at `.blood-anything/adapter` in the project (or any command passed with `--adapter "<command>"`). Blood Anything runs it from the project directory with one argument: `list` or `call`. Every adapter call has a `--timeout` (default 60 seconds).

## `adapter list`

Print one JSON object to stdout:

```json
{
  "units": [
    {
      "key": "app:slugify",
      "module": "app",
      "func": "slugify",
      "file": "app.go",
      "params": [{"name": "text", "type": "str"}],
      "returns": "str"
    }
  ]
}
```

Supported types: `i64`, `f64`, `str`, `bool`, one-level scalar lists (`list<i64>`, `list<f64>`, `list<str>`, `list<bool>`), string-keyed scalar maps (`map<str, i64>`, `map<str, f64>`, `map<str, str>`, `map<str, bool>`) and scalar tuples (`tuple<i64, str>`, `tuple<i64, i64, bool>` and similar). In JSON payloads a tuple is a plain array, e.g. `[1, "a"]`. `file`, `line`, `module`, and `func` are optional. `key` must be a non-empty string and unique. Blood Anything sanitizes generated Blood names and escapes test titles, so arbitrary keys are safe.

## `adapter call`

Read JSON lines from stdin. Each line is one request:

```json
{"id": 0, "key": "app:sum", "args": [2, 3]}
```

Write one JSON line per request to stdout, in any order:

```json
{"id": 0, "ok": true, "value": 5}
{"id": 1, "ok": false, "error": "ZeroDivisionError"}
```

`ok: true` requires `value` to be a JSON value matching the declared `returns` type (scalar, list, map or tuple). Arguments and extra `--inputs` cases whose JSON value does not match the declared parameter type are skipped before calling the adapter; tuple arguments arrive as JSON arrays. `ok: false` with an `error` string is recorded as an exception case; generated Blood tests assert the port raises `PortError.Failed { kind: "<error>" }`. A missing response for a request is counted as skipped.

## How Blood Anything uses it

1. `blood-anything transfuse <project>` or `blood-anything bleed <project> --unit app:sum` calls `list`.
2. It generates edge-case arguments for each declared type and sends them to `call` in one batch.
3. It stores the adapter file SHA-256 in state so a changed adapter fails the gate as stale.
4. It writes Blood stubs and replay tests into `blood/`, the same as for Python, JavaScript and TypeScript.
5. On `gate`, it calls `call` again with fresh held-out inputs and adds them to the tests.

Run `blood-anything transfuse . --adapter "node adapter.js"` to use a command without placing a file in `.blood-anything/`.

## Examples

- `examples/godemo` uses a Go adapter at `.blood-anything/adapter` that runs `go run ./cmd/adapter`. The same pattern works for Rust, C, C++, Zig, Java, Ruby, or any other language: compile or run a small CLI that prints `list` and answers `call` lines.

An AI agent can write an adapter for a new language in one pass: list the functions, map parameter types to `i64`/`f64`/`str`/`bool` or supported list/map types, and call the originals from the `call` loop.
