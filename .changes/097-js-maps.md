### improvement: record and gate maps in JavaScript and TypeScript

- The Node recorder now samples flat string-keyed objects (`map<str, i64>`, `map<str, f64>`, `map<str, bool>`, `map<str, str>`), classifies homogeneous object results as `map<str, T>` and resolves empty objects against non-empty cases.
- TypeScript annotations map `Record<string, T>` (and `Readonly<Record<...>>`) to map hints, and annotation parsing splits parameter lists only on top-level commas so generic annotations are not cut in half.
- Covered by TypeScript `lookup(scores: Record<string, number>, key: string)` and `wrap(n): Record<string, number>` recording and gating against handwritten Blood ports.
