<div align="center">

<img src="docs/logo.svg" alt="Blood Anything" width="420">

**Move code into Blood, verified against the original.**

[![MIT license](https://img.shields.io/badge/license-MIT-c1121f)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab)](pyproject.toml)
[![Blood 0.0.25](https://img.shields.io/badge/blood-0.0.25-c1121f)](https://github.com/anomalyco/blood)
[![GitHub stars](https://img.shields.io/github/stars/lw-xiong/blood-anything?color=c1121f)](https://github.com/lw-xiong/blood-anything/stargazers)

[Install](#install) · [Modes](#two-modes) · [How it works](#how-it-works) · [Demo](#demo) · [FAQ](#faq) · [Credits](#credits)

</div>

Blood Anything records what your Python code does, writes Blood replay tests, and gates the port until every recorded case matches.

Two modes, both named for blood:

| Mode | Command | What moves | Inspired by |
| --- | --- | --- | --- |
| **Bleed** | `blood-anything bleed . -- python3 run.py` | The one hottest function found by profiling a real workload | fast-anything |
| **Transfuse** | `blood-anything transfuse .` | Every recordable function in the project | rust-anything and go-anything |

> [!WARNING]
> Blood is early pre-alpha and changes without backward compatibility before 1.0. Blood Anything generates tests and stubs; review every port before shipping it.

## Install

Requires [Blood](https://github.com/anomalyco/blood) and Python 3.10+.

```sh
# Blood
curl -fsSL https://blood-lang.org/install.sh | sh
export PATH="$HOME/.blood/bin:$PATH"

# Blood Anything
uv tool install git+https://github.com/lw-xiong/blood-anything
blood-anything doctor
blood-anything selftest
```

`pipx install git+https://github.com/lw-xiong/blood-anything` works too. Without installing, run `python3 blood_anything.py`.

## Quick start

### Bleed one hot function

```sh
blood-anything bleed examples/demo -- python3 run.py
```

Blood Anything profiles `run.py`, picks the hottest project function, records edge-case calls, and writes:

- `blood/port.blood`: typed Blood stubs
- `blood/port_tests.blood`: one Blood test per recorded case

Replace the stub, then gate it:

```sh
blood-anything gate examples/demo
```

```text
ok listed=0 picked=53 executed=53 passed=53 failed=0 skipped=0 refused=0
gate passed: 3 units match recorded behavior
```

### Transfuse the whole project

```sh
blood-anything transfuse examples/demo
blood-anything status examples/demo
blood-anything gate examples/demo
```

`transfuse` records every Python function with scalar arguments and a scalar return value. It skips the rest and names why.

## How it works

1. **Record.** Blood Anything imports the project, builds edge-case inputs from type annotations, calls the original, and saves return values in `.blood-anything/state.json`.
2. **Port.** It writes typed stubs to `blood/port.blood` and replay tests to `blood/port_tests.blood`. Both are plain Blood code you can edit.
3. **Gate.** `blood-anything gate` fails while any stub is unchanged. Once every stub is replaced, it runs `blood test` in `blood/` and passes only when every recorded case matches.

## Demo

`examples/demo` is a small Python module with three functions. The included Blood port passes all 53 recorded cases:

| Unit | Python | Blood |
| --- | --- | --- |
| `app:slugify` | lowercase, strip, hyphenate | `blood/port.blood` |
| `app:repeat` | repeat a string `n` times | `blood/port.blood` |
| `app:clamp` | clamp an integer to a range | `blood/port.blood` |

Run it yourself:

```sh
blood-anything gate examples/demo
```

## Supported today

- Python 3.10+ projects.
- Top-level functions with scalar arguments and scalar return values: `int` (`i64`), `float` (`f64`), `str`, `bool`.
- Successful return values. Calls that raise exceptions are counted as skipped.
- `--inputs cases.json` adds your own argument lists: `{"module:func": [[arg1, arg2], ...]}`.

Not yet: classes and methods, collections, exception replay, automatic wiring of the Blood port back into the Python app, and languages other than Python.

## FAQ

### What is Blood Anything?

Blood Anything is a CLI that moves Python code into Blood, the systems programming language from Anomaly. It records the original behavior, generates Blood replay tests, and gates the port on matching every recorded case.

### What is Blood?

Blood is a general-purpose programming language from Anomaly, the company behind OpenCode. It compiles to native code and WebAssembly, checks ownership at compile time without a garbage collector or lifetime annotations, tracks services and errors in function types, and ships its own UI, SQL, HTTP and data libraries. The compiler is self-hosted and written in Blood.

### What is the difference between bleed and transfuse?

`bleed` ports one function: it profiles a workload, picks the slowest project function, and prepares that function only. `transfuse` prepares every recordable function in the project. Use `bleed` for a quick win and `transfuse` for a full migration.

### How is a port verified?

Every recorded case becomes a Blood `assert` test. `blood-anything gate` refuses while generated stubs remain, then runs `blood test`. The gate passes only when every recorded case matches the original.

### Does Blood Anything need an AI agent?

No. The tool records cases, generates stubs and tests, and runs the gate by itself. You or your coding agent write the Blood port.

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
