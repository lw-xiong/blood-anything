# How Blood Anything works

Blood Anything is a small wrapper around three steps: record, port, gate.

## Record

For a Python module, Blood Anything finds top-level functions with scalar arguments and scalar returns.

It imports the module and calls each function with generated edge-case inputs based on the type annotations:

| Python type | Blood type | Sample inputs |
| --- | --- | --- |
| `int` | `i64` | 0, 1, -1, 2, 10, 100 |
| `float` | `f64` | 0.0, 1.5, -2.5, 10.25 |
| `str` | `str` | empty, short, with punctuation, padded |
| `bool` | `bool` | true, false |

If a function has no annotations, Blood Anything tries integer inputs first, then strings, booleans, and floats, and keeps the first type that works.

Calls that raise exceptions or return values that cannot be represented as a scalar are skipped and counted.

You can add your own cases with `--inputs cases.json`:

```json
{
  "app:slugify": [["Hello World"], ["  padded  "]]
}
```

## JavaScript

For `.js` and `.mjs` files, Blood Anything runs a small Node.js recorder. It imports each module, lists exported functions, and tries integer, string, boolean and float inputs. Types are inferred from the recorded argument and return values. Write the module as ESM (`export function ...`).

Because JavaScript has no type annotations, a function that accepts several types keeps the first type that produces scalar results. Pass `--inputs` to pin exact cases.

## Any other language

A project can provide an adapter executable at `.blood-anything/adapter`. Blood Anything calls it with `list` to get units and types, then with `call` to record a batch of inputs. The protocol is small JSON: see [adapters.md](adapters.md) for the format and the Go example in `examples/godemo`. A coding agent can write an adapter for a new language in one pass.

## Port

Blood Anything writes two files inside `blood/` in your project:

- `blood/port.blood`: one typed stub per recorded function.
- `blood/port_tests.blood`: one `test` block per recorded case.

Both files are ordinary Blood source code. Keep the generated function names and signatures, and replace the stub body with your Blood implementation.

`blood/package.blood` is created with the package name `blood_port`.

## Gate

`blood-anything gate <project>` checks two things:

1. No generated stub is still present in `blood/port.blood`.
2. `blood test` passes in the `blood/` directory.

A pass means the port matches every recorded case. It does not prove behavior on inputs that were never recorded. Add cases with `--inputs` when a function has important boundaries.

## Modes

- `bleed` profiles a workload with Python's `cProfile`, keeps functions whose source file lives inside the project, ranks them by self time, and picks the top match. Use `--unit module:func` to skip profiling.
- `transfuse` prepares every recordable function in the project. Re-running it adds new functions without touching functions you already ported.

## Limits in 0.1.0

- Built-in backends: Python and JavaScript. Any other language needs an adapter.
- Scalar arguments and returns only.
- Exception cases are skipped.
- Class methods are skipped.
- The Blood port is verified with tests; wiring it back into the original app is left to you.
