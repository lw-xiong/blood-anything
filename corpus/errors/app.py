def check_positive(value: int) -> int:
    if value < 0:
        raise ValueError("negative")
    return value * 2
