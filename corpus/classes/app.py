class Counter:
    def __init__(self):
        self.base = 10

    def bump(self, n: int) -> int:
        self.base = self.base + n
        return self.base

    @staticmethod
    def double(n: int) -> int:
        return n * 2

    @classmethod
    def sign(cls, n: int) -> int:
        return 1 if n > 0 else 0
