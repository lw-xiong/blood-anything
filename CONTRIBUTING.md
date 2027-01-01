# Contributing to Blood Anything

Thanks for helping move code into Blood. Bug reports, docs fixes, new language backends, and tests are welcome.

## Good first contributions

- Report a Python or JavaScript pattern that fails to record, with the smallest example you can make.
- Improve the README, `llms.txt`, or docs.
- Add a test case to `tests/test_blood_anything.py`.
- Add an example project under `examples/`.

## Development setup

```sh
git clone https://github.com/lw-xiong/blood-anything.git
cd blood-anything
python3 blood_anything.py doctor
python3 blood_anything.py selftest
```

Blood Anything uses only the Python standard library. You need Python 3.10+ and the [Blood compiler](https://github.com/anomalyco/blood).

## Run the checks

```sh
python3 -m compileall -q blood_anything.py blood_anything_lib tests
python3 -m unittest discover -s tests -v
python3 blood_anything.py selftest
python3 blood_anything.py gate examples/demo
python3 blood_anything.py gate examples/jsdemo
python3 blood_anything.py gate examples/godemo
```

CI runs the same checks on Linux and macOS.

## Benchmarks

`benchmarks/` holds performance benchmarks for the hot paths: scanning, recording, drafting, test generation and mutation. They use `pytest` and `pytest-codspeed`, which stay out of the CLI and the unit tests.

```sh
python3 -m pip install -r benchmarks/requirements.txt
python3 -m pytest benchmarks
```

The `CodSpeed` workflow runs them in CPU simulation on every pull request and posts a performance report. To measure locally with CodSpeed, run `codspeed run -m simulation -- python3 -m pytest benchmarks --codspeed`.

## Pull requests

1. Fork the repository and create a branch from `main`.
2. Keep the change small and focused.
3. Add or update tests for behavior changes, including failure cases.
4. Add one `.changes/<pr-number>-<slug>.md` fragment instead of editing `CHANGELOG.md`. See [`.changes/README.md`](.changes/README.md).
5. Run the checks above.
6. Open a pull request and fill in the template.

Code style: match the surrounding code. Keep functions small. Write comments only when the code cannot explain itself. Releases are cut with `python3 scripts/release.py <version> --push`, which folds fragments into `CHANGELOG.md`, bumps versions, commits, and tags.

## Reporting bugs

Open an issue with the bug report template. Include:

- Python version and Blood version (`blood --version`).
- The smallest project or function that reproduces the problem.
- The command you ran and the full output.

Do not paste secrets, private source code, or customer data into issues.

## Adding a language

Python, JavaScript and TypeScript are built in, and any language can use the adapter protocol. A new built-in backend needs three pieces:

1. Unit discovery: find functions with scalar arguments and scalar returns.
2. Recording: call the original on generated and user-supplied inputs, recording exceptions.
3. Blood generation: map types and literals into `blood/port.blood` and `blood/port_tests.blood`.

Keep the generated files readable and keep the gate behavior the same.

## Security

Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).

## Code of conduct

This project follows the [Code of Conduct](CODE_OF_CONDUCT.md). Be kind and direct.
