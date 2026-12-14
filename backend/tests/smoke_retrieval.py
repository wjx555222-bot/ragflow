"""Opt-in real embedding/Chroma acceptance. Run: python -m tests.smoke_retrieval.

Uses a new temporary database and synthetic documents. May download the configured
embedding model on first run. No chat provider is called; artifacts are retained.
"""
import os
import json
import time
from datetime import datetime, timezone
from pathlib import Path
import secrets
import tempfile
from io import BytesIO
from unittest.mock import patch


def main():
    root = Path(tempfile.mkdtemp(prefix="ragflow-real-retrieval-"))
    os.environ.update(
        DATABASE_URL="sqlite+aiosqlite:///" + (root / "test.db").as_posix(),
        SECRET_KEY=secrets.token_urlsafe(48),
        UPLOAD_DIR=str(root / "uploads"), CHROMA_PERSIST_DIR=str(root / "chroma"),
    )
    from fastapi.testclient import TestClient
    from app.main import app
    from app.core.config import settings
    from app.services.rag_service import build_context
    from app.services.retrieval_evaluation import assess_retrieval

    print(f"Artifacts: {root}", flush=True)
    print(f"Real embedding model: {settings.embedding_model}", flush=True)
    report_path = root / 'retrieval-report.json'
    report = {'checked_at': datetime.now(timezone.utc).isoformat(), 'embedding_model': settings.embedding_model,
              'scope': 'Synthetic retrieval checks only; no generated answers or semantic quality score.',
              'acceptance_completed': False, 'cases': []}
    with TestClient(app) as client:
        def checked(method, path, expected=200, **kwargs):
            response = client.request(method, path, **kwargs)
            assert response.status_code == expected, (path, response.status_code, response.text)
            return response.json() if response.content else None

        def query_case(question, knowledge_base, top_k, *, expected_id=None, expected_text=None,
                       empty=False, excluded_id=None, expected_location=None, category="baseline", defer_failure=False):
            started = time.perf_counter()
            context, sources = client.portal.call(build_context, question, knowledge_base, top_k)
            assessment = assess_retrieval(sources, expected_id=expected_id, expected_text=expected_text,
                expected_location=expected_location, empty=empty, excluded_id=excluded_id)
            passed = assessment['passed'] and (not context if empty else True)
            report['cases'].append({'question': question, 'knowledge_base_id': knowledge_base, 'top_k': top_k,
                'expected_document_id': expected_id, 'excluded_document_id': excluded_id,
                'expected_text': expected_text, 'expected_empty': empty,
                'category': category, 'expected_location': expected_location, 'assessment': assessment,
                'elapsed_ms': round((time.perf_counter() - started) * 1000, 2),
                'passed': passed, 'sources': sources})
            report['summary'] = {'checked_cases': len(report['cases']),
                                 'passed_cases': sum(case['passed'] for case in report['cases'])}
            # Persist after each query, including failed expectations, before asserting.
            report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
            if not defer_failure:
                assert passed, (question, sources)
            return context, sources

        account = checked('POST', '/api/auth/register', 201, json={
            'username': 'retrieval_test', 'email': 'retrieval@example.com', 'password': secrets.token_urlsafe(20),
        })
        headers = {'Authorization': 'Bearer ' + account['access_token']}
        kb = checked('POST', '/api/knowledge_bases', 201, headers=headers, json={'name': '真实检索验收'})['id']
        base = '/api/knowledge_bases/' + kb
        for name, content in [('refund.txt', '蓝星商店支持在收货后七天内申请退款。退款将在三个工作日内到账。'),
                              ('delivery.txt', '绿叶配送每天上午九点出发，配送范围为市区，周日休息。')]:
            checked('POST', base + '/documents', 201, headers=headers,
                    files={'file': (name, content.encode('utf-8'), 'text/plain')})
        docs = checked('GET', base + '/documents', headers=headers)['items']
        assert len(docs) == 2 and all(d['status'] == 'ready' and d['chunks_count'] > 0 for d in docs), docs
        refund = next(d for d in docs if d['filename'] == 'refund.txt')
        context, sources = query_case('蓝星商店退款多久到账？', kb, 1,
                                     expected_id=refund['id'], expected_text='三个工作日')
        assert len(sources) == 1 and sources[0]['document_name'] == 'refund.txt', sources
        assert '三个工作日' in context
        paraphrase_context, paraphrase_sources = query_case(
            '退款款项何时返还？', kb, 2, expected_id=refund['id'], expected_text='三个工作日')
        assert paraphrase_sources and paraphrase_sources[0]['document_name'] == 'refund.txt', paraphrase_sources
        assert '三个工作日' in paraphrase_context
        for unrelated_query in ('电脑蓝屏如何修复？', '明天北京天气如何？', '公司发票税率是多少？'):
            unrelated_context, unrelated_sources = query_case(unrelated_query, kb, 2, empty=True)
            assert (unrelated_context, unrelated_sources) == ('', []), (unrelated_query, unrelated_sources)
        from openpyxl import Workbook
        workbook = Workbook()
        workbook.active.title = '采购价格表'
        workbook.active.append(['物料编号', '物料名称', '单价'])
        workbook.active.append(['A-1', '星河零件', '75 元'])
        excel = BytesIO()
        workbook.save(excel)
        checked('POST', base + '/documents', 201, headers=headers,
                files={'file': ('prices.xlsx', excel.getvalue(),
                                'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')})
        spreadsheet_context, spreadsheet_sources = query_case(
            '星河零件 A-1 的单价是多少？', kb, 3, expected_text='星河零件')
        assert any(source.get('sheet_name') == '采购价格表' and source.get('row_start') == 1
                   and source.get('row_end') == 2 for source in spreadsheet_sources), spreadsheet_sources
        assert '星河零件' in spreadsheet_context
        from docx import Document as DocxDocument
        contract = DocxDocument()
        contract.add_paragraph('北辰供应商采购合同说明')
        terms = contract.add_table(rows=2, cols=2)
        terms.cell(0, 0).text = '付款期限'
        terms.cell(0, 1).text = '北辰供应商付款期限为45天'
        terms.cell(1, 0).text = '付款前提'
        terms.cell(1, 1).text = '验收合格后才能付款'
        contract.add_paragraph('合同约定按上述条款执行')
        word_content = BytesIO()
        contract.save(word_content)
        word_doc = checked('POST', base + '/documents', 201, headers=headers,
                           files={'file': ('contract.docx', word_content.getvalue(),
                                  'application/vnd.openxmlformats-officedocument.wordprocessingml.document')})
        query_case('北辰供应商的付款期限是多少，付款前提是什么？', kb, 3,
                   expected_id=word_doc['id'], expected_text='验收合格后才能付款')
        rebuilt = checked('POST', base + '/rebuild-index', headers=headers)
        assert rebuilt['chunks_indexed'] >= 3
        query_case('蓝星商店退款多久到账？', kb, 1, expected_id=refund['id'], expected_text='三个工作日')
        clone = checked('POST', base + '/clone', 201, headers=headers, json={})['id']
        cloned_docs = checked('GET', '/api/knowledge_bases/' + clone + '/documents', headers=headers)['items']
        cloned_refund = next(d for d in cloned_docs if d['filename'] == 'refund.txt')
        _, copied = query_case('蓝星商店退款多久到账？', clone, 1, expected_id=cloned_refund['id'])
        assert copied and copied[0]['document_name'] == 'refund.txt'
        checked('DELETE', base + '/documents/' + refund['id'], 204, headers=headers)
        _, remaining = query_case('蓝星商店退款多久到账？', kb, 5, excluded_id=refund['id'])
        assert all(s['document_id'] != refund['id'] for s in remaining)
        _, clone_remaining = query_case('蓝星商店退款多久到账？', clone, 1, expected_id=cloned_refund['id'])
        assert clone_remaining[0]['document_name'] == 'refund.txt'
        # Similar-looking identifiers exercise exact identity instead of only topic similarity.
        code_docs = {}
        for code, owner, action in [('DOC-Q7A', '采购主管', '补齐验收记录'),
                                     ('DOC-Q7B', '财务主管', '补齐付款凭证'),
                                     ('DOC-Q8A', '项目主管', '补齐交付记录')]:
            content = f'业务审批规则编号{code}。该编号由{owner}审批，办理前须{action}。'
            uploaded = checked('POST', base + '/documents', 201, headers=headers,
                files={'file': (f'{code}.txt', content.encode('utf-8'), 'text/plain')})
            code_docs[code] = uploaded['id']
        for code, owner in [('DOC-Q7A', '采购主管'), ('DOC-Q7B', '财务主管'), ('DOC-Q8A', '项目主管')]:
            query_case(f'编号{code}由谁审批？', kb, 3, expected_id=code_docs[code],
                       expected_text=owner, category='short_identifier', defer_failure=True)
        query_case('DOC-Q7A办理前需要补齐什么资料？', kb, 3, expected_id=code_docs['DOC-Q7A'],
                   expected_text='补齐验收记录', category='identifier_field', defer_failure=True)
        # The clone predates these documents; no identifier may leak across its index boundary.
        _, clone_codes = query_case('编号DOC-Q7A由谁审批？', clone, 3,
            excluded_id=code_docs['DOC-Q7A'], category='knowledge_base_isolation', defer_failure=True)
        assert all(source['document_id'] not in code_docs.values() for source in clone_codes)
        inventory = Workbook()
        inventory.active.title = '库存台账'
        inventory.active.append(['物料编号', '物料名称', '库存数量'])
        inventory.active.append(['ZX-410', '星桥连接器', 91])
        inventory.active.append(['ZX-401', '星桥连接器', 37])
        inventory.active.append(['ZX-411', '星桥连接器', 63])
        inventory_bytes = BytesIO()
        inventory.save(inventory_bytes)
        inventory_doc = checked('POST', base + '/documents', 201, headers=headers,
            files={'file': ('inventory.xlsx', inventory_bytes.getvalue(),
                'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')})
        query_case('库存台账中ZX-401的库存数量是多少？', kb, 3, expected_id=inventory_doc['id'],
            expected_text='ZX-401 | 星桥连接器 | 37',
            expected_location={'sheet_name': '库存台账', 'row_start': 1, 'row_end': 4},
            category='table_identifier_and_location', defer_failure=True)
        rebuilt = checked('POST', base + '/rebuild-index', headers=headers)
        for code, owner in [('DOC-Q7A', '采购主管'), ('DOC-Q7B', '财务主管')]:
            query_case(f'编号{code}由谁审批？', kb, 3, expected_id=code_docs[code],
                       expected_text=owner, category='identifier_after_rebuild', defer_failure=True)
        # Isolate lexical recall while still using the real query model, SQL index,
        # active Chroma embeddings and actual cosine gate. This is a controlled
        # channel test, not evidence that natural ranking put this record below 50.
        with patch('app.services.rag_service.search_similar', return_value=[]):
            _, identifier_only = query_case('编号DOC-Q7A由谁审批？', kb, 3,
                expected_id=code_docs['DOC-Q7A'], expected_text='采购主管',
                category='identifier_channel_with_semantic_candidates_suppressed')
            assert identifier_only[0]['retrieval_method'] == 'identifier'
        code_clone = checked('POST', base + '/clone', 201, headers=headers, json={})['id']
        code_clone_docs = checked('GET', '/api/knowledge_bases/' + code_clone + '/documents', headers=headers)['items']
        copied_code = next(doc for doc in code_clone_docs if doc['filename'] == 'DOC-Q7A.txt')
        with patch('app.services.rag_service.search_similar', return_value=[]):
            query_case('编号DOC-Q7A由谁审批？', code_clone, 3, expected_id=copied_code['id'],
                expected_text='采购主管', excluded_id=code_docs['DOC-Q7A'], category='identifier_clone_isolation')
        checked('DELETE', base + '/documents/' + code_docs['DOC-Q7A'], 204, headers=headers)
        with patch('app.services.rag_service.search_similar', return_value=[]):
            query_case('编号DOC-Q7A由谁审批？', kb, 3, empty=True,
                category='identifier_channel_after_source_deletion')
        with patch('app.services.rag_service.search_similar', return_value=[]):
            _, keyword_only = query_case('蓝星商店退款多久到账？', clone, 1,
                expected_id=cloned_refund['id'], expected_text='三个工作日',
                category='keyword_channel_with_semantic_candidates_suppressed')
            assert keyword_only[0]['retrieval_method'] == 'keyword'
            query_case('蓝星商店退款多久到账？', kb, 3, empty=True,
                category='keyword_channel_after_source_deletion')
        failures = [case for case in report['cases'] if not case['passed']]
        if failures:
            report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
            raise AssertionError(f"{len(failures)} retrieval expectations failed; inspect {report_path}")
        print('PASS: upload, relevant and unrelated retrieval, Excel row citations, real embeddings, staged rebuild, clone isolation, document deletion', flush=True)
        report['acceptance_completed'] = True
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f'Retrieval report: {report_path}', flush=True)


if __name__ == '__main__':
    main()
