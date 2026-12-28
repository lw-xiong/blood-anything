def lookup(scores: dict[str, int], key: str, default: int) -> int:
    return scores.get(key, default)


def has(scores: dict[str, int], key: str) -> bool:
    return key in scores


def count(scores: dict[str, int]) -> int:
    return len(scores)
