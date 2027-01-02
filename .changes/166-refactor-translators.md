### refactor: split Python and Go translator modules
- Move Python AST translation helpers, expression/JSON/assignment/control lowering, and call handlers into focused mixin modules.
- Split Go source helpers, parser core, expression parser, and primary-expression parser into separate modules while keeping public imports stable.
- Fix Go regex/match/time and type-switch lowering regressions exposed by the split, and preserve `fails` stripping across template interpolations.
 - Bump CI Go toolchain to 1.27 so new Go stdlib/module fixtures record and draft in CI.
 - Match Go float-to-int overflow semantics on AArch64 and add recorder startup grace so slow macOS Python workers do not trip the outer timeout.
 - Add `ps` descendant lookup fallback so Python recorder timeout cleanup kills child processes on macOS too.
 - Add dynamic `regexp.MustCompile`/`regexp.Compile` patterns, `ReplaceAllStringFunc` closures, proper `regexp.QuoteMeta` escaping, and `bytes.Repeat`.
 - Add Go reference-layout formatting for common date/time layouts in `time.Time.Format`.
