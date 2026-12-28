### improvement: draft Python f-strings as Blood string interpolation

- Python drafts translate f-strings whose fields are scalar expressions (`int`, `float`, `str`, `bool`) into Blood string literals with `$name`/`${expr}` interpolation; literal text escapes `$` as `$$`, quotes and control characters.
- Format specs, conversions other than `!s`, and complex interpolated expressions stay unsupported and report a reason.
