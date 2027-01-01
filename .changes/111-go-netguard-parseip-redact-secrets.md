### feat: draft netguard.ParseIP alias and secret-line redaction
- Reuse std net.ParseIP lowering for `netguard.ParseIP`.
- Lower the credential-shaped key/value `ReplaceAllString` redaction pattern.

