### feat: bridge numeric list arguments and returns

- `bridge` exports ported `list<i64>` and `list<f64>` signatures: inputs cross as C pointer/size slices copied into `Vec`, returns use the caller-buffer length-or-negative-needed protocol.
- Generated Python wrappers convert Python lists to typed ctypes arrays, retry small return buffers and return Python lists.
- Covered empty lists, scalar plus list signatures and long list returns that trigger buffer retry.
