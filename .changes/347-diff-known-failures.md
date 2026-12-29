### feat: ignore known failures in diff

- `diff --known-failures PATH` drops failures listed in PATH, adds `known_matches`, and exits 0 when only known failures remain.
