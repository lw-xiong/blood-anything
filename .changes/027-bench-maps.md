### feat: benchmark map units

- `bench` now builds map arguments with `Map.new` + `insert` in its temporary `main` instead of rejecting `Map` signatures; `--all` includes map units.
