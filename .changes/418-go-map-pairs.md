### feat: draft Go map key/value range loops

- Go drafts now translate `for k, v := range m` over map arguments into Blood map entry iteration (with `.0`/`.1` unpacking), while slice pairs still map to index/value enumeration.
