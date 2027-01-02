### refactor: split Python and Go translator modules
- Move Python AST translation helpers, expression/JSON/assignment/control lowering, and call handlers into focused mixin modules.
- Split Go source helpers, parser core, expression parser, and primary-expression parser into separate modules while keeping public imports stable.
- Fix Go regex/match/time and type-switch lowering regressions exposed by the split, and preserve `fails` stripping across template interpolations.
