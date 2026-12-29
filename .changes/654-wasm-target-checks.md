### feat: add WebAssembly target checks to gate and upgrade

- `gate --wasm` and `upgrade --wasm` (and MCP `wasm: true`) build the port for `wasm32-unknown` and `wasm32-wasi` in a temporary package copy.
