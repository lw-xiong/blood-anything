### fix: skip async JavaScript exports with a clear reason

- The Node recorder invoked `async` exports and classified their Promise result, reporting a misleading `unresolved return type` and risking unhandled rejections; the harness now marks `AsyncFunction` exports without calling them and the Python side skips them with `async functions are not recorded`.
- Covered by a JavaScript module with one `async` and one plain export.
