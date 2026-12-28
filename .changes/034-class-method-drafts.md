### feat: draft Python static and class methods

- Python drafts now resolve class methods from source; `@staticmethod` and `@classmethod` methods drop the implicit first parameter and translate supported bodies.
- Instance methods draft when the body does not touch instance state; `self` attribute access reports a skip reason and remains manual.
