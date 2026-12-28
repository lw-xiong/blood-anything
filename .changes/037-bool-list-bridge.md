### feat: bridge boolean list arguments and returns

- `bridge` exports ported `list<bool>` signatures as C `bool` pointer/size slices and caller-buffer returns, matching numeric list protocol.
- Covered boolean list conversions, empty lists and Python ctypes round trips.
