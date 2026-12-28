### feat: mixed JavaScript/TypeScript argument types

- JavaScript recording now supports mixed argument types per position, tries mixed-type sample groups when homogeneous types fail, and promotes mixed int/float numeric returns to `f64`.
- TypeScript parameter annotations (number/string/boolean) are parsed as sampling hints before generic sampling.
- `bleed --unit` and `doctor` handle TypeScript files and report native type-stripping support.
