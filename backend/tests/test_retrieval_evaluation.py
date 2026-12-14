import unittest

from app.services.retrieval_evaluation import assess_retrieval


class RetrievalEvaluationTests(unittest.TestCase):
    def test_positive_and_exclusion_requirements_must_both_pass(self):
        options = {'expected_id': 'target', 'expected_text': '75元',
                   'expected_location': {'row_start': 2}, 'excluded_id': 'foreign'}
        for sources in ([], [{'document_id': 'other', 'content': '75元', 'row_start': 2}],
                        [{'document_id': 'target', 'content': 'wrong', 'row_start': 2}],
                        [{'document_id': 'target', 'content': '75元', 'row_start': 3}]):
            self.assertFalse(assess_retrieval(sources, **options)['passed'])
        correct = {'document_id': 'target', 'content': '75元', 'row_start': 2}
        valid = assess_retrieval([correct], **options)
        self.assertTrue(valid['passed'])
        self.assertTrue(valid['checks']['supporting_excerpt'])
        leaked = assess_retrieval([correct, {'document_id': 'foreign', 'content': 'other'}], **options)
        self.assertFalse(leaked['passed'])
        self.assertFalse(leaked['checks']['excluded_document_absent'])
        self.assertFalse(assess_retrieval([], empty=True, expected_id='target')['passed'])

    def test_identifier_matching_keeps_exact_boundaries_case_and_bounded_query_size(self):
        from app.services.identifier_match import identifier_tokens, matching_identifiers
        identifiers = identifier_tokens('编号DOC-Q7A由谁审批，ZX-401的库存？版本v2.4。')
        self.assertEqual(identifiers, ['DOC-Q7A', 'ZX-401', 'v2.4'])
        self.assertEqual(matching_identifiers('DOC-Q7AB XDOC-Q7A doc-q7a ZX-4010', identifiers), [])
        self.assertEqual(matching_identifiers('编号DOC-Q7A，物料ZX-401。', identifiers), ['DOC-Q7A', 'ZX-401'])
        self.assertEqual(identifier_tokens('金额2026.10.19和普通Python文本'), [])
        self.assertEqual(len(identifier_tokens(' '.join(f'DOC-{i}' for i in range(30)))), 8)
        self.assertEqual(identifier_tokens('A' * 80 + '-123'), [])

    def test_correct_document_cannot_borrow_text_or_location_from_another_source(self):
        sources = [{"document_id": "target", "content": "unrelated", "sheet_name": "prices"},
                   {"document_id": "other", "content": "ZX-401: 75元", "sheet_name": "prices", "row_start": 2}]
        result = assess_retrieval(sources, expected_id="target", expected_text="75元",
                                  expected_location={"row_start": 2})
        self.assertFalse(result["passed"])
        self.assertEqual(result["first_expected_rank"], 1)
        self.assertEqual(result["matching_excerpt_count"], 0)
        sources[0].update(content="ZX-401: 75元", row_start=2)
        self.assertTrue(assess_retrieval(sources, expected_id="target", expected_text="75元",
                                       expected_location={"row_start": 2})["passed"])

    def test_rank_negative_and_deleted_document_checks_are_distinct(self):
        sources = [{"document_id": "other", "content": "wrong"},
                   {"document_id": "target", "content": "correct"}]
        result = assess_retrieval(sources, expected_id="target", expected_text="correct")
        self.assertEqual(result["first_expected_rank"], 2)
        self.assertFalse(result["passed"])
        self.assertFalse(assess_retrieval(sources, empty=True)["passed"])
        self.assertFalse(assess_retrieval(sources, excluded_id="target")["passed"])
        self.assertTrue(assess_retrieval([], empty=True)["passed"])
        self.assertTrue(assess_retrieval(sources, excluded_id="deleted")["passed"])
