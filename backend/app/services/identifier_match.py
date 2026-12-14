"""Whole ASCII identifiers only; no fuzzy prefix matching or invented similarity scores."""

import re

_IDENTIFIER = re.compile(r"(?<![A-Za-z0-9_.-])[A-Za-z][A-Za-z0-9]*(?:[-_.][A-Za-z0-9]+)*(?![A-Za-z0-9_.-])")


def identifier_tokens(text: str, limit: int | None = 8) -> list[str]:
    found = []
    seen = set()
    for match in _IDENTIFIER.finditer(text):
        value = match.group()
        if len(value) <= 64 and any(char.isdigit() for char in value) and value not in seen:
            seen.add(value)
            found.append(value)
            if limit is not None and len(found) >= limit:
                break
    return found


def matching_identifiers(content: str, identifiers: list[str]) -> list[str]:
    available = set(identifier_tokens(content, limit=None))
    return [identifier for identifier in identifiers if identifier in available]
