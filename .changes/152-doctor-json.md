### improvement: doctor --json output

- `doctor` gains `--json`, printing structured `blood`, `version`, `python`, `node` (with TypeScript support note), `cc` and `compiler` fields instead of text lines, keeping the same exit code.
- Covered by a test parsing the JSON output.
