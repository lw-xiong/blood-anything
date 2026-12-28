### improvement: draft Python string concatenation

- Python drafts translate `str + str` chains (including literal separators) into Blood string interpolation literals, sharing the f-string chunk builder so `$`, quotes and control characters stay escaped.
- Non-string operands and interpolated expressions containing braces or quotes stay unsupported and report a reason.
