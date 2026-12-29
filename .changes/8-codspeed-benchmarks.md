### chore: add CodSpeed performance benchmarks

- Added `benchmarks/` with pytest-codspeed benchmarks for scanning, in-process Python recording, Python/JavaScript/TypeScript/Go drafting, Blood test generation, stub detection and mutation candidates, using a new `benchmarks/fixtures/textkit` project plus the existing examples and corpus.
- Added a `CodSpeed` workflow that runs them in CPU simulation on pull requests and `main`, so each pull request gets a performance report.
- The benchmarks need `pytest` and `pytest-codspeed` (`benchmarks/requirements.txt`); the CLI and unit tests still use only the standard library. Verified with `codspeed run -m simulation -- pytest benchmarks --codspeed`.
