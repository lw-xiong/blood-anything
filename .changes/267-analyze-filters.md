### feat: filter analyze units by include and exclude

- `analyze --include TEXT` keeps only units whose key or file contains TEXT, and `--exclude TEXT` drops matching units; JSON output adds `filtered` with the kept count.
