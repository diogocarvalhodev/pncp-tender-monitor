"""CNPJ validation, numeric and alphanumeric (the format issued since July 2026)."""

import re

_SHAPE = re.compile(r"[0-9A-Z]{12}[0-9]{2}")
_WEIGHTS = (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)


def _check_digit(chars: str) -> str:
    weights = _WEIGHTS[-len(chars) :]
    total = sum(
        (ord(char) - ord("0")) * weight for char, weight in zip(chars, weights, strict=True)
    )
    remainder = total % 11
    return "0" if remainder < 2 else str(11 - remainder)


def normalize_cnpj(value: object) -> str | None:
    """Return the 14 characters of a valid CNPJ, or None.

    Only the usual punctuation is removed, so free text never turns into a CNPJ.
    """
    if not isinstance(value, str):
        return None
    cnpj = re.sub(r"[.\-/\s]", "", value).upper()
    if not _SHAPE.fullmatch(cnpj) or len(set(cnpj)) == 1:
        return None
    first = _check_digit(cnpj[:12])
    second = _check_digit(cnpj[:12] + first)
    return cnpj if cnpj[12:] == first + second else None
