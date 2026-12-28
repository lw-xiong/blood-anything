def clamp(value: int, low: int, high: int) -> int:
    if value < low:
        return low
    if value > high:
        return high
    return value


def label(flag: bool, text: str) -> tuple[bool, str]:
    return (flag, text.strip())


def stats(xs: list[int]) -> tuple[int, int]:
    return (sum(xs), len(xs))
