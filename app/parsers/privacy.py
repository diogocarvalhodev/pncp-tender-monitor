"""Detect and remove CPF numbers (natural persons) from free text."""

import re

REDACTED = "[removido]"

_CPF = re.compile(
    r"(?<![0-9*])"
    r"(?:[0-9]{3}|\*{3})[.\s]?[0-9]{3}[.\s]?[0-9]{3}\s?[-–./]?\s?(?:[0-9]{2}|\*{2})"
    r"(?![0-9*])"
)


def _has_valid_digits(digits: str) -> bool:
    if len(set(digits)) == 1:
        return False
    for size in (9, 10):
        total = sum(int(d) * w for d, w in zip(digits[:size], range(size + 1, 1, -1), strict=True))
        if int(digits[size]) != total * 10 % 11 % 10:
            return False
    return True


def _is_cpf(candidate: str) -> bool:
    # A masked or conventionally punctuated number is a CPF even with wrong check digits;
    # a bare run of 11 digits must pass them, to spare other numbers.
    if "*" in candidate or re.fullmatch(r"\d{3}\.\d{3}\.\d{3}\s?[-–]\s?\d{2}", candidate):
        return True
    return _has_valid_digits(re.sub(r"\D", "", candidate))


def contains_cpf(text: str) -> bool:
    return any(_is_cpf(match.group()) for match in _CPF.finditer(text))


def redact_cpf(text: str) -> str:
    return _CPF.sub(lambda m: REDACTED if _is_cpf(m.group()) else m.group(), text)
