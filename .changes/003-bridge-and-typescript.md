### feat: C ABI bridge and TypeScript support

- Added `bridge`: collects ported scalar and boolean functions, writes `blood/bridge.blood` with `@export` C ABI wrappers, updates `package.blood` `ffi.symbols`, builds a shared library with `blood build --emit cdylib --emit-header`, and writes `.blood-anything/bridge.py` (ctypes wrapper raising `BloodTrapError` on traps). Exposed as an MCP tool too.
- TypeScript `.ts` and `.mts` modules are discovered, scanned, recorded, drafted and gated through the JavaScript backend using Node native type stripping; draft parsing strips TypeScript parameter and return annotations.
