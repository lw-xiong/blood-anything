### feat: migration IR, stdlib change reporting and wider semantic checks

- State writes `.blood-anything/ir.json` with normalized unit source metadata, signatures, cases, errors and backend/stdlib profile; `blood-anything ir <project>` prints it.
- `upgrade` reports versioned stdlib mapping changes between recorded and current compilers; docs describe compiler compatibility, IR and provenance.
- Semantic tests now cover string list transformation and string map lookup/swap round trips in addition to numeric boundaries and floats.
