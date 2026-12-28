### fix: remove accidental probe directory from the repository

- Release's `git add -A` had picked up a local `.probe/` Blood package; the directory is deleted and `.probe/` is ignored so stray probes never re-enter the tree.
