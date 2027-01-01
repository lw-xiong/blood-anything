### feat: draft Go exec.LookPath using PATH and filesystem checks
- Map `exec.LookPath` to a Blood helper that checks direct slash paths or scans `PATH` with `std.sys.Fs.stat`, emitting `needs { std.sys.Env, std.sys.Fs }`.
- Verified with a Go gate test; +4 units on the 9router-go copy (1,045/1,521).

