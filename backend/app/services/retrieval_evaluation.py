"""Evaluate document identity, text and location in the same retrieved excerpt."""


def assess_retrieval(sources, *, expected_id=None, expected_text=None, expected_location=None,
                     empty=False, excluded_id=None):
    expected_location = expected_location or {}
    document_ranks = [index + 1 for index, source in enumerate(sources)
                      if expected_id is not None and source.get("document_id") == expected_id]
    candidates = [source for source in sources
                  if expected_id is None or source.get("document_id") == expected_id]
    supporting = [source for source in candidates
                  if (expected_text is None or expected_text in source.get("content", ""))
                  and all(source.get(key) == value for key, value in expected_location.items())]
    positive = expected_id is not None or expected_text is not None or bool(expected_location)
    checks = {
        'expected_empty': not sources if empty else None,
        'expected_document_rank': bool(document_ranks) and document_ranks[0] == 1 if expected_id is not None else None,
        'supporting_excerpt': bool(supporting) if positive else None,
        'excluded_document_absent': all(source.get('document_id') != excluded_id for source in sources) if excluded_id is not None else None,
        'nonempty': bool(sources) if not empty and not positive and excluded_id is None else None,
    }
    passed = all(check for check in checks.values() if check is not None)
    return {"passed": passed, "assessment_version": 2, "checks": checks,
            "first_expected_rank": document_ranks[0] if document_ranks else None,
            "matching_excerpt_count": len(supporting),
            "scope": "retrieved_identity_text_and_location_not_answer_correctness"}
