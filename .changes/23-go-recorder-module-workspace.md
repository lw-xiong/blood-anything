### feat: record Go packages inside the real module workspace
- Copy the project into a temp workspace (skipping .git, node_modules, venv dirs, *_test.go and C/C++/ObjC sources) instead of building a stdlib-only `bloodrec` module per file: internal module imports, external dependencies, //go:embed assets and the project's go.mod version now resolve.
- Write one recorder test per package directory and run `go test` once per directory; timeout skips that package via process-group kill instead of aborting `transfuse`.
- Filter files with `go list -f '{{join .GoFiles "\n"}}'` and skip GOOS-excluded files as `file not built on this platform`.
- Dedupe snake_case unit keys (deepSeekBrowserHeaders/DeepSeekBrowserHeaders) so one collision cannot break a package's recorder test, and skip unsigned (uint*/byte/uintptr) signatures before sampling.
- Regression test records a project with an internal import, an embedded file and a go.mod at the installed toolchain version.
