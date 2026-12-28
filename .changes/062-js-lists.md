### improvement: record and gate scalar lists in JavaScript and TypeScript

- The Node recorder now samples `list<i64>`, `list<str>`, `list<bool>` and `list<f64>` arguments, classifies homogeneous array results and resolves empty arrays against non-empty cases; type inference requires two successful cases before settling on a signature.
- Held-out collection passes stored argument types into the JS recorder so empty held-out lists keep their recorded element type.
- Covered by a recorded, hand-ported and gated `doubled` list function with held-out cases.
