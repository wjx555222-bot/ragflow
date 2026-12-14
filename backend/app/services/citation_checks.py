"""Check source-number references; this cannot verify the truth of a claim."""

import re
from functools import lru_cache
from markdown_it import MarkdownIt


def _parse_citation_numbers(answer: str) -> tuple[int, ...]:
    numbers = set()
    # Match the UI's plain-text citations, not code, images, link labels or
    # Markdown reference definitions. Regex alone misclassifies these formats.
    for block in MarkdownIt('commonmark').parse(answer):
        link_depth = 0
        for token in block.children or []:
            if token.type == 'link_open':
                link_depth += 1
            elif token.type == 'link_close':
                link_depth -= 1
            elif token.type == 'text' and not link_depth:
                for match in re.finditer(r"\[([0-9]{1,6}(?:\s*[,，]\s*[0-9]{1,6})*)\]", token.content):
                    numbers.update(int(value.strip()) for value in re.split(r"[,，]", match.group(1)))
    return tuple(sorted(numbers))


@lru_cache(maxsize=64)
def _cached_citation_numbers(answer: str) -> tuple[int, ...]:
    return _parse_citation_numbers(answer)


def citation_check(answer: str, source_count: int) -> dict:
    # Retain at most 64 bounded answers, not unbounded legacy messages or ASTs.
    # Only immutable numbers are cached; source ranges are checked per request.
    cited = list(_cached_citation_numbers(answer) if len(answer) <= 50_000 else _parse_citation_numbers(answer))
    invalid = [number for number in cited if number < 1 or number > source_count]
    return {"status": "invalid_numbers" if invalid else "numbers_in_range" if cited else "no_citations",
            "cited_numbers": cited, "invalid_numbers": invalid, "source_count": source_count,
            "claim_support_verified": False}
