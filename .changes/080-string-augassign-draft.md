### improvement: draft Python string augmented assignment

- Python drafts translate `out += suffix` on string locals by rebuilding the local with Blood string interpolation (`"${out}${suffix}"`), with literal suffixes folded as escaped text.
- Covered by a drafted and gated `wrap` builder that appends two parameters and literals.
