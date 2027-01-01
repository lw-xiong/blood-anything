### improvement: resolve Go package-level function aliases and seams
- Scan package sources for `var name = pkg.Func` aliases and map them to the existing synthetic helpers (`os.Getenv`, `os.UserHomeDir`, `os.Geteuid`, `exec.LookPath`, etc.).
- Recognize common `lookPath` and `isDir` seam closures, adding `__go_look_path_str`, `__go_geteuid`, and `__go_is_dir` translations.
- Follow symlinks in LookPath checks with `std.sys.Fs.resolve`, matching Go `os.Stat` behavior.

