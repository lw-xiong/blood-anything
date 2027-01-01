### feat: fold IIFE map-set constants in Go
- Evaluate `func() map[string]bool { ... for _, name := range slice ... return m }()` constants into set maps.

