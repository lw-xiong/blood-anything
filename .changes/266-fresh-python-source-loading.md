### fix: load Python sources fresh in the recorder

- Python recordings now compile the module source directly instead of using Python bytecode cache, so rapid same-size edits in the same second are observed by `transfuse` and `drift`.
