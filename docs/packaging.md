# Packaging and distribution

## PyPI

`.github/workflows/publish.yml` builds sdist and wheel and publishes to PyPI with trusted publishing on version tags. Configure the `pypi` environment and PyPI trusted-publisher entry for this repository once.

Local check:

```sh
python3 -m pip install --upgrade build
python3 -m build
```

## npm wrapper

`packaging/npm/` contains the `blood-anything` npm wrapper. It forwards arguments to the Python CLI, so install the CLI with pip first or set `BLOOD_ANYTHING_PYTHON`:

```sh
python3 -m pip install blood-anything
node packaging/npm/bin/blood-anything.js --version
```

## Homebrew

`packaging/homebrew/blood-anything.rb` is the formula for the release tarball. Update `url`/`sha256` in the formula when cutting a release, then copy it into a Homebrew tap and install with `brew install <tap>/blood-anything`.
