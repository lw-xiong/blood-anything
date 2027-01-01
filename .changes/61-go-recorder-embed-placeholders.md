### fix: satisfy missing Go embed assets while recording
- Create placeholder files for missing `//go:embed` patterns in the temporary Go recording workspace, so packages with generated frontend bundles can be recorded.
- Unlocks recording for `cmd/9router-go` and other Go packages that embed build-time assets.

