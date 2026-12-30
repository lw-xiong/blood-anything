<div align="center">

<img src="docs/assets/banner.png" width="100%" alt="Blood Anything banner: Hem the droplet beside the project name, tagline Port code. Preserve behavior., and replay-tested proof line.">

</div>

https://github.com/user-attachments/assets/92c53b70-9ff9-4110-96d5-97cc9335decf

<div align="center">

**Port supported functions to Blood, checked against the original.**

[Download the 20-second film (MP4, with sound)](docs/assets/hero-film.mp4?raw=true) · [Meet Hem](docs/assets/mascot.svg)

[![Version](https://img.shields.io/badge/version-v0.3.1-c1121f)](https://github.com/lw-xiong/blood-anything/releases)
[![PyPI](https://img.shields.io/pypi/v/blood-anything?color=c1121f)](https://pypi.org/project/blood-anything/)
[![MIT license](https://img.shields.io/badge/license-MIT-c1121f)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab)](pyproject.toml)
[![Blood 0.0.28](https://img.shields.io/badge/blood-0.0.28-c1121f)](https://github.com/anomalyco/blood)
[![Downloads](https://img.shields.io/github/downloads/lw-xiong/blood-anything/total?label=downloads&color=c1121f)](https://github.com/lw-xiong/blood-anything/releases)
[![Contributors](https://img.shields.io/github/contributors/lw-xiong/blood-anything?label=contributors&color=c1121f)](https://github.com/lw-xiong/blood-anything/graphs/contributors)
[![CI](https://github.com/lw-xiong/blood-anything/actions/workflows/ci.yml/badge.svg)](https://github.com/lw-xiong/blood-anything/actions/workflows/ci.yml)
[![CodSpeed](https://img.shields.io/endpoint?url=https://codspeed.io/badge.json)](https://app.codspeed.io/lw-xiong/blood-anything?utm_source=badge)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen)](CONTRIBUTING.md)
[![Find us on PitchHut](https://img.shields.io/badge/Find%20us%20on-PitchHut-c1121f)](https://www.pitchhut.com/project/blood-anything-cli)

[Install](#quick-start) · [Modes](#two-modes) · [Compare](#compared-with-other-tools) · [Docs](https://lw-xiong.github.io/blood-anything/) · [Reference](docs/reference.md)

</div>

**Blood Anything** is an open source CLI that moves code into [Blood](https://github.com/anomalyco/blood), the systems programming language from Anomaly, and verifies each port against the original. Python, JavaScript, TypeScript, Go, C, C++, Rust, Ruby, Java, Bash, Lua, Perl and AWK work out of the box; any other language plugs in through a small JSON adapter.

## Before and after

Python input:

```python
def clamp(value: int, low: int, high: int) -> int:
    if value < low:
        return low
    if value > high:
        return high
    return value
```

`blood-anything draft` generates this Blood port:

```blood
pub fn app_clamp(value: i64, low: i64, high: i64) -> i64 {
    if (value < low) {
        low
    } else {
        if (value > high) {
            high
        } else {
            value
        }
    }
}
```

`blood-anything gate` compiles it and checks it against recorded and fresh held-out inputs:

```text
gate passed: 1 units, 32 cases match recorded and held-out behavior (seed 0)
```

Built-in backends: Python, JavaScript, TypeScript, Go, C, C++, Rust, Ruby, Java, Bash, Lua, Perl and AWK. Any other language plugs in through a small JSON adapter; [docs/adapters.md](docs/adapters.md) explains how. The full translator and supported-type list is in [docs/reference.md](docs/reference.md#supported-today).

> [!WARNING]
> Blood is early pre-alpha and changes without backward compatibility before 1.0. Blood Anything runs the target project and generated code with your permissions. Use it on code you trust and review every port before shipping it.

## Two modes

| Mode | Command | What moves | Inspired by |
| --- | --- | --- | --- |
| **Bleed** | `blood-anything bleed . -- python3 run.py` | The one hottest function found by profiling a real workload | fast-anything |
| **Transfuse** | `blood-anything transfuse .` | Every recordable function in the project | rust-anything and go-anything |

## Quick start

Requires [Blood](https://github.com/anomalyco/blood) and Python 3.10+; other language toolchains are listed in [docs/reference.md](docs/reference.md#supported-today).

```sh
# 1. Install Blood, then clone the repo and install the CLI from the clone
curl -fsSL https://blood-lang.org/install.sh | sh
export PATH="$HOME/.blood/bin:$PATH"
git clone https://github.com/lw-xiong/blood-anything
cd blood-anything
uv tool install .
blood-anything doctor
blood-anything selftest

# 2. Scan the unported demo without running it
blood-anything scan examples/quickstart

# 3. Profile, record, draft and gate one function
blood-anything bleed examples/quickstart -- python3 run.py
blood-anything draft examples/quickstart
blood-anything gate examples/quickstart

# 4. Whole-project migration and checks
blood-anything transfuse examples/jsdemo
blood-anything status examples/jsdemo
blood-anything gate examples/jsdemo
```

`examples/quickstart` ships unported so the first three steps really write `blood/port.blood`, `blood/port_tests.blood` and `.blood-anything/state.json`. Replace the path and workload with your own project. `examples/demo`, `examples/jsdemo`, `examples/godemo`, `examples/tsdemo` and `examples/cbridge` are already ported showcase projects; run `blood-anything gate` on them to see passing gates.

Gate means: source hashes still match the recordings, no stub remains, replay tests were regenerated from state, fresh held-out inputs came from the live original, and `blood test` passed. If a recording is stale, `blood-anything transfuse <project> --refresh` re-records it while keeping your port. See [docs/how-it-works.md](docs/how-it-works.md) for the full loop.

## Limits

- Drafts cover simple functions and the documented collection/control-flow subsets across 11 backends; Bash and AWK record and gate but do not draft. Structured types, helper extraction and arbitrary programs are not drafted yet.
- Async functions are not recorded. Python records `Option`/`None`, nested collections, non-string map keys, variadics, defaults and constructors with state transitions; other backends mostly cover scalar and one-level list/map signatures.
- Bridges cover selected scalar, list, map and string signatures for Python, C/C++ hosts and generated Rust/Go wrappers; units with `needs`/`fails`, structured types and string-valued maps are not bridged yet.
- Check [ROADMAP.md](ROADMAP.md), [docs/roadmap-research.md](docs/roadmap-research.md) and [docs/reference.md](docs/reference.md) before porting a large module.

## Compared with other tools

| Tool | Target | Scope | Proof |
| --- | --- | --- | --- |
| **Blood Anything** | Blood | Any language via adapter; bleed one hot function or transfuse the whole project | Freshness-checked recordings, regenerated tests, exceptions, held-out inputs, mutation testing, drafts, MCP |
| [rust-anything](https://github.com/erkamyaman/rust-anything) | Rust | Function, CLI or HTTP app | Recorded cases replayed against Rust |
| [go-anything](https://github.com/boracomet/go-anything) | Go | Function or whole app | Recorded cases plus build and test gates |
| [fast-anything](https://github.com/EL4CTEO/fast-anything) | Rust, C++, Go, Zig | Slowest pure functions | Private-copy trials, diff, timing |

Other independent Blood migration projects: [vincentkoc/blood-anything](https://github.com/vincentkoc/blood-anything), [QromaDigital/blood-anything](https://github.com/QromaDigital/blood-anything), [nazeeh111/blood-anything](https://github.com/nazeeh111/blood-anything), [cmdr-chara/blood-anything](https://github.com/cmdr-chara/blood-anything), [haalp/paint2blood](https://github.com/haalp/paint2blood) and [srsjony/blood-anything](https://github.com/srsjony/blood-anything).

## Contributing

Bug reports, docs fixes, new language backends, examples and tests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md); add one `.changes/` fragment per change instead of editing `CHANGELOG.md`.

```sh
python3 -m unittest discover -s tests -v
python3 blood_anything.py selftest
```

## FAQ

### Is Blood Anything affiliated with Anomaly?

No. It is an independent project targeting Blood, inspired by rust-anything, go-anything and fast-anything.

### Does Blood Anything need an AI agent?

No. Recording, stubs, generated tests and gate work without one. `context`, `gate --json` and the MCP server make agent loops easier; see [docs/agents.md](docs/agents.md).

## Credits

- [Blood](https://github.com/anomalyco/blood) by Anomaly and Kit Langton.
- [rust-anything](https://github.com/erkamyaman/rust-anything) by Erkam Yaman.
- [go-anything](https://github.com/boracomet/go-anything) by boracomet.
- [fast-anything](https://github.com/EL4CTEO/fast-anything) by EL4CTEO.

## License

MIT
