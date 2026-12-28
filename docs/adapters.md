# Adapters: make Blood Anything work for any language

Blood Anything has three built-in backends: Python, JavaScript, and a generic **adapter** protocol. Any language can use the adapter protocol without changing Blood Anything.

An adapter is an executable at `.blood-anything/adapter` in the project (or any command passed with `--adapter "<command>"`). Blood Anything runs it from the project directory with one argument: `list` or `call`.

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

Supported types: `i64`, `f64`, `str`, `bool`. `file`, `line`, `module`, and `func` are optional. `key` must be unique and is the unit name used by `--unit`.

## `adapter call`

Read JSON lines from stdin. Each line is one request:

```json
{"id": 0, "key": "app:sum", "args": [2, 3]}
```

Write one JSON line per request to stdout, in any order:

```json
{"id": 0, "ok": true, "value": 5}
{"id": 1, "ok": false, "error": "divide by zero"}
```

`ok: false` marks the case as skipped. `value` must be a JSON scalar that maps to the declared `returns` type.

## How Blood Anything uses it

1. `blood-anything transfuse <project>` or `blood-anything bleed <project> --unit app:sum` calls `list`.
2. It generates edge-case arguments for each declared type and sends them to `call` in one batch.
3. It writes Blood stubs and replay tests into `blood/`, the same as for Python and JavaScript.

Run `blood-anything transfuse . --adapter "node adapter.js"` to use a command without placing a file in `.blood-anything/`.

## Examples

- `examples/godemo` uses a Go adapter at `.blood-anything/adapter` that runs `go run ./cmd/adapter`. The same pattern works for Rust, C, C++, Zig, Java, Ruby, or any other language: compile or run a small CLI that prints `list` and answers `call` lines.

An AI agent can write an adapter for a new language in one pass: list the functions, map parameter types to `i64`/`f64`/`str`/`bool`, and call the originals from the `call` loop.
