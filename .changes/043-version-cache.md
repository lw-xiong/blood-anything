### fix: refresh cached Blood version when compiler binary changes

- Cache Blood version by binary path, mtime and size so an in-place compiler upgrade is detected by the same process.
- Covered rewriting the compiler binary at the same path with a newer version string.
