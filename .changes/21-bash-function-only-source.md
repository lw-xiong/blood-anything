### fix: run only the extracted Bash function instead of sourcing the whole script
- Bash recording now emits only the target function definition (`bash_function_definition`) and calls it, so scripts with top-level side effects (installers, benchmarks that start servers) are not executed while recording.
- A function whose definition cannot be extracted is skipped with `function definition not found`.
- Regression test records a script with a top-level file write and asserts the marker file is never created.
