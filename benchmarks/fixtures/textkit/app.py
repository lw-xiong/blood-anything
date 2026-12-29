def slugify(text: str) -> str:
    cleaned = []
    for ch in text.strip().lower():
        if ch.isalnum():
            cleaned.append(ch)
        elif cleaned and cleaned[-1] != "-":
            cleaned.append("-")
    return "".join(cleaned).strip("-")


def clamp(value: int, low: int, high: int) -> int:
    if value < low:
        return low
    if value > high:
        return high
    return value


def word_count(text: str) -> int:
    return len(text.split())


def count_vowels(text: str) -> int:
    lowered = text.lower()
    return lowered.count("a") + lowered.count("e") + lowered.count("i") + lowered.count("o") + lowered.count("u")


def shout(words: list[str]) -> list[str]:
    out = []
    for word in words:
        out.append(word.strip().upper())
    return out


def total(xs: list[int]) -> int:
    acc = 0
    for x in xs:
        acc += x
    return acc


def evens(xs: list[int]) -> list[int]:
    out = []
    for x in xs:
        if x % 2 == 0:
            out.append(x)
    return out


def running_max(xs: list[int]) -> list[int]:
    out = []
    best = 0
    for i, x in enumerate(xs):
        if i == 0 or x > best:
            best = x
        out.append(best)
    return out


def sorted_desc(xs: list[int]) -> list[int]:
    ys = sorted(xs, reverse=True)
    return ys


def fizzbuzz(n: int) -> str:
    if n % 15 == 0:
        return "FizzBuzz"
    if n % 3 == 0:
        return "Fizz"
    if n % 5 == 0:
        return "Buzz"
    return str(n)


def gcd(a: int, b: int) -> int:
    while b != 0:
        t = b
        b = a % b
        a = t
    return a


def triangle(n: int) -> int:
    acc = 0
    for i in range(n + 1):
        acc += i
    return acc


def mean(xs: list[float]) -> float:
    if len(xs) == 0:
        return 0.0
    acc = sum(xs)
    return acc / len(xs)


def lookup(scores: dict[str, int], key: str, default: int) -> int:
    return scores.get(key, default)


def score_total(scores: dict[str, int]) -> int:
    acc = 0
    for key, value in scores.items():
        acc += value
    return acc


def join_words(words: list[str], sep: str) -> str:
    return sep.join(words)


def mentions(text: str, word: str) -> bool:
    return word.lower() in text.lower()


def min_max(xs: list[int]) -> tuple[int, int]:
    if len(xs) == 0:
        return (0, 0)
    lo = min(xs)
    hi = max(xs)
    return (lo, hi)
