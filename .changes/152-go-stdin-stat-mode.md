### feat: lower Go os.Stdin.Stat and ModeCharDevice
- Translate stdin/stdout Stat to host file stat with character-device mode bit.
- Expose FileMode helper on fileinfo values.

