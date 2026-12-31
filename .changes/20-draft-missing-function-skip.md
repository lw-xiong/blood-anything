### fix: skip units whose source function cannot be located when drafting
- Catch `UnsupportedDraft` from the JS/Go/C source lookup in `draft_unit` so a recorded re-export or unsupported signature is reported as a skipped reason instead of aborting `draft` for every unit.
- Regression test drafts a project whose entry module re-exports a function from a sibling file.
