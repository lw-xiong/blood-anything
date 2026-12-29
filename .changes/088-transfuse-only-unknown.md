### fix: fail clearly when transfuse --only matches no unit

- `transfuse --only module:func` with an unknown key used to print "prepared 0 units" and exit 0; it now exits with `no recordable unit matched --only <key>` unless the unit is already recorded.
- Covered by an assertion in the transfuse --only test.
