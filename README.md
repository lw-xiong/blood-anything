<div align="center">

<img src="docs/logo.svg" alt="Blood Anything" width="420">

**Move any code into Blood, verified against the original.**

[![CI](https://github.com/lw-xiong/blood-anything/actions/workflows/ci.yml/badge.svg)](https://github.com/lw-xiong/blood-anything/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/lw-xiong/blood-anything?color=c1121f)](https://github.com/lw-xiong/blood-anything/releases)
[![MIT license](https://img.shields.io/badge/license-MIT-c1121f)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab)](pyproject.toml)
[![Blood 0.0.25](https://img.shields.io/badge/blood-0.0.25-c1121f)](https://github.com/anomalyco/blood)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen)](CONTRIBUTING.md)
[![GitHub stars](https://img.shields.io/github/stars/lw-xiong/blood-anything?color=c1121f)](https://github.com/lw-xiong/blood-anything/stargazers)

[Install](#install) · [Modes](#two-modes) · [How it works](#how-it-works) · [Demo](#demo) · [FAQ](#faq) · [Credits](#credits) · [Docs](https://lw-xiong.github.io/blood-anything/)

</div>

**Blood Anything is an open source CLI that moves code into [Blood](https://github.com/anomalyco/blood), the systems programming language from Anomaly, and verifies each port against the original.** Python and JavaScript work out of the box. Any other language plugs in through a small JSON adapter, including Go, Rust, C, and Zig. Give it a project and a mode. It records what the code does, writes Blood replay tests, and holds a gate that passes only when the port matches every recorded case.

**Status:** actively maintained. Latest release: v0.1.0 (December 2026).

Two modes, both named for blood:

| Mode | Command | What moves | Inspired by |
| --- | --- | --- | --- |
| **Bleed** | `blood-anything bleed . -- python3 run.py` | The one hottest function found by profiling a real workload | fast-anything |
| **Transfuse** | `blood-anything transfuse .` | Every recordable function in the project | rust-anything and go-anything |

> [!WARNING]
> Blood is early pre-alpha and changes without backward compatibility before 1.0. Blood Anything generates tests and stubs; review every port before shipping it.

## Install

Requires [Blood](https://github.com/anomalyco/blood), Python 3.10+, and Node.js 18+ for JavaScript projects.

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
blood-anything transfuse examples/jsdemo
blood-anything transfuse examples/godemo
blood-anything status examples/demo
blood-anything gate examples/demo
```

`transfuse` records every function it can. It skips the rest and names why.

For JavaScript, point at a module file with `--unit`:

```sh
blood-anything bleed examples/jsdemo --unit app:slugify
```

## How it works

1. **Record.** Blood Anything loads the project, builds edge-case inputs from type annotations or value inference, calls the original, and saves return values in `.blood-anything/state.json`.
2. **Port.** It writes typed stubs to `blood/port.blood` and replay tests to `blood/port_tests.blood`. Both are plain Blood code you can edit.
3. **Gate.** `blood-anything gate` fails while any stub is unchanged. Once every stub is replaced, it runs `blood test` in `blood/` and passes only when every recorded case matches.

Read [how it works](docs/how-it-works.md) for the recording rules, supported types, and limits.

## Built for AI agents

Blood was made for AI agents, and Blood Anything keeps that spirit: the tool does the deterministic work, and an agent does the writing and fixing.

- `blood-anything context <project>` prints JSON with every unit, its Blood signature, case counts, and stubs remaining.
- Every generated project gets `blood/AGENTS.md` with the exact agent loop.
- `docs/agents.md` explains the loop; `docs/adapters.md` explains how to add a language.
- This repository ships `AGENTS.md` and an agent skill at `skills/blood-anything/SKILL.md`.

## Demo

`examples/demo` is a small Python module, `examples/jsdemo` is JavaScript, and `examples/godemo` is Go using the adapter protocol. All three include a real Blood port:

| Example | Language | Units | Blood tests |
| --- | --- | --- | --- |
| [`examples/demo`](examples/demo) | Python | `slugify`, `repeat`, `clamp` | 53 |
| [`examples/jsdemo`](examples/jsdemo) | JavaScript | `slugify`, `sum`, `clamp` | 47 |
| [`examples/godemo`](examples/godemo) | Go | `slugify`, `sum`, `clamp` | 53 |

```sh
blood-anything gate examples/demo
blood-anything gate examples/jsdemo
blood-anything gate examples/godemo
```

## Supported today

- **Python 3.10+**: top-level functions with scalar arguments and scalar return values (`int` → `i64`, `float` → `f64`, `str`, `bool`). Type annotations guide recording; unannotated arguments are inferred.
- **JavaScript**: ES module exports (`.js`, `.mjs`) with scalar arguments and scalar return values. Types are inferred from recorded values.
- **Any other language**: place an adapter at `.blood-anything/adapter` (or pass `--adapter "<command>"`). The adapter answers `list` and `call` with JSON, and Blood Anything records, generates, and gates the same way. See [docs/adapters.md](docs/adapters.md) and the Go example.
- `--inputs cases.json` adds your own argument lists: `{"module:func": [[arg1, arg2], ...]}`.

Not yet: classes and methods, collections, exception replay, automatic wiring of the Blood port back into the original app, and TypeScript without compiling.

## Blood Anything compared

| Tool | Target | Scope | Proof |
| --- | --- | --- | --- |
| **Blood Anything** | Blood | Any language via adapter; bleed one hot function or transfuse the whole project | Recorded cases replayed with `blood test` |
| [rust-anything](https://github.com/erkamyaman/rust-anything) | Rust | Function, CLI or HTTP app | Recorded cases replayed against Rust |
| [go-anything](https://github.com/boracomet/go-anything) | Go | Function or whole app | Recorded cases plus build and test gates |
| [fast-anything](https://github.com/EL4CTEO/fast-anything) | Rust, C++, Go, Zig | Slowest pure functions | Private-copy trials, diff, timing |

## Contributing

Contributions are welcome: bug reports, docs fixes, new language backends, example projects, and tests. Read [CONTRIBUTING.md](CONTRIBUTING.md), then open an issue or a pull request. This project follows the [Code of Conduct](CODE_OF_CONDUCT.md).

```sh
python3 -m unittest discover -s tests -v
python3 blood_anything.py selftest
```

## FAQ

### What is Blood Anything?

Blood Anything is an open source CLI that moves code into Blood, the systems programming language from Anomaly. It records the original behavior, generates Blood replay tests, and gates the port on matching every recorded case.

### What is Blood?

Blood is a general-purpose programming language from Anomaly, the company behind OpenCode. It compiles to native code and WebAssembly, checks ownership at compile time without a garbage collector or lifetime annotations, tracks services and errors in function types, and ships its own UI, SQL, HTTP and data libraries. The compiler is self-hosted and written in Blood.

### What is the difference between bleed and transfuse?

`bleed` ports one function: it profiles a workload, picks the slowest project function, and prepares that function only. `transfuse` prepares every recordable function in the project. Use `bleed` for a quick win and `transfuse` for a full migration.

### Which languages does Blood Anything support?

Any language. Python and JavaScript work out of the box. For everything else, add a small adapter that answers `list` and `call` with JSON. See [docs/adapters.md](docs/adapters.md). The generated port and tests are always Blood.

### How is a port verified?

Every recorded case becomes a Blood `assert` test. `blood-anything gate` refuses while generated stubs remain, then runs `blood test`. The gate passes only when every recorded case matches the original.

### Does Blood Anything need an AI agent?

No. The tool records cases, generates stubs and tests, and runs the gate by itself. You or your coding agent write the Blood port.

### Is Blood Anything actively maintained?

Yes. The latest release is v0.1.0 (December 2026). Releases are built by GitHub Actions, and CI tests Linux and macOS on every change.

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
