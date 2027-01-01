### feat: draft Go os file helpers, json.Marshal strings/maps and filepath.EvalSymlinks
- Map `os.ReadFile`, `os.Stat`/`Lstat` (via explicit `fileinfo` tuple type) and `os.Readlink` to `std.sys.Fs` with `needs { std.sys.Fs }` propagation and generated test `provide` layers.
- Map `json.Marshal` for strings and sorted string maps/literals to JSON bytes.
- Map `filepath.EvalSymlinks` with existence check before resolve.
- Verified with a combined Go gate test; +27 units on the 9router-go copy (1,033/1,521).

