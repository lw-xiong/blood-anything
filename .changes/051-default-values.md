### improvement: sample Python default parameter values

- Recording adds explicit cases for each scalar default parameter value (keeping up to four value combinations per default), so generated Blood tests and held-out gates check the default behavior too.
- Non-representable defaults such as `None` are skipped without dropping the unit.
