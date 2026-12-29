### improvement: include compiler and last gate provenance in the IR

- The `ir.json` envelope now carries the recorded `compiler` block and the `last_gate` summary (seed, held-out count, compiler, tool and backend versions, test summary), so IR consumers can see freshness and provenance without reading state separately.
- Covered by a gate run followed by IR assertions on the saved compiler and gate fields.
