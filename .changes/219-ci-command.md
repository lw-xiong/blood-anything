### feat: add ci command for GitHub Actions workflow

- `blood-anything ci <project>` prints a ready GitHub Actions workflow installing Blood and the matching `blood-anything@v<version>` tag before running `blood-anything gate .`; `--write` creates `.github/workflows/blood-anything.yml`, keeps an existing file unless `--force` is passed.
