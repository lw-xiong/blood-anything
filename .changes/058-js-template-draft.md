### improvement: draft JavaScript and TypeScript template literals

- The JS tokenizer accepts backtick template literals and the parser converts literal text and `${...}` fields into the shared string interpolation builder, which escapes `$`, quotes and control characters.
- Plain templates, scalar interpolation, escapes (`\n`, `\t`, `` \` ``, `\$`) and nested expressions are covered by a drafted and gated example.
