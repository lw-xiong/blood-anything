### feat: lower Go os.MkdirAll and skip log calls
- Use `std.sys.Fs.make_dir_all` for `os.MkdirAll`; omit standalone `log.*` statements.

