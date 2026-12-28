# C host bridge example

A minimal C program that calls ported Blood functions through the generated
`bridge.h` header and shared library.

```sh
./build.sh
```

Expected output: `c-host-ok`.

`build.sh` runs `transfuse`, `bridge`, compiles `host.c` with `cc`, and runs
the host against `.blood-anything/libbridge.so`.
