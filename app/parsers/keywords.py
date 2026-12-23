"""Generic keyword filter, insensitive to case and accents."""

import unicodedata


def normalize_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(plain.casefold().split())


def matches_keyword(text: str | None, keyword: str) -> bool:
    """True when every word of the keyword occurs in the text. A blank keyword matches nothing."""
    terms = normalize_text(keyword).split()
    if not terms or text is None:
        return False
    haystack = normalize_text(text)
    return all(term in haystack for term in terms)
