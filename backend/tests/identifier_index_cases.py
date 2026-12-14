import asyncio
from unittest.mock import patch, AsyncMock
import uuid


class IdentifierIndexCases:
    def test_index_health_distinguishes_count_mismatch_from_document_processing_without_models(self):
        from app.services import rag_service
        _, headers = self.account()
        kb = self._identifier_kb(headers)
        prefix = uuid.uuid4().hex[:8]
        self._seed_identifiers(kb, [(prefix + 'a', '一号内容', 'ready'), (prefix + 'b', '二号内容', 'ready')])
        path = f'/api/knowledge_bases/{kb}/index-health'
        with patch.object(rag_service, 'vector_index_count', new=AsyncMock(return_value=1)), \
             patch.object(rag_service, 'create_embeddings', new=AsyncMock()) as embed:
            response = self.client.get(path, headers=headers)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['status'], 'counts_mismatch')
            self.assertEqual((response.json()['ready_chunks'], response.json()['vectors']), (2, 1))
            embed.assert_not_awaited()
        self._seed_identifiers(kb, [(prefix + 'c', '处理中的内容', 'processing')])
        with patch.object(rag_service, 'vector_index_count', new=AsyncMock(return_value=3)):
            processing = self.client.get(path, headers=headers).json()
        self.assertEqual(processing['status'], 'processing')
        self.assertEqual(processing['processing_documents'], 1)
        self.assertEqual(processing['ready_chunks'], 2)

    def test_index_health_preserves_ownership_and_reports_unavailable_index(self):
        from app.services import rag_service
        _, headers = self.account()
        _, other = self.account()
        kb = self._identifier_kb(headers)
        path = f'/api/knowledge_bases/{kb}/index-health'
        with patch.object(rag_service, 'vector_index_count', new=AsyncMock(return_value=0)) as count:
            self.assertEqual(self.client.get(path).status_code, 401)
            self.assertEqual(self.client.get(path, headers=other).status_code, 404)
            count.assert_not_awaited()
            result = self.client.get(path, headers=headers).json()
            self.assertEqual(result['status'], 'counts_match')
            self.assertEqual(result['ready_chunks'], 0)
        with patch.object(rag_service, 'vector_index_count', new=AsyncMock(side_effect=RuntimeError('offline'))):
            response = self.client.get(path, headers=headers)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('Traceback', response.text)

    def _identifier_kb(self, headers):
        return self.client.post('/api/knowledge_bases', headers=headers, json={'name': '编号索引'}).json()['id']

    def _seed_identifiers(self, kb, rows, index=True):
        from app.core.database import async_session
        from app.models.document import Document
        from app.models.document_chunk import DocumentChunk
        from app.services.identifier_index import index_chunk_identifiers
        async def seed():
            async with async_session() as db:
                documents = []
                for chunk_id, content, status in rows:
                    doc = Document(knowledge_base_id=kb, filename=chunk_id + '.txt', file_type='txt', status=status, chunks_count=1)
                    db.add(doc)
                    await db.flush()
                    db.add(DocumentChunk(id=chunk_id, document_id=doc.id, chunk_index=0, content=content))
                    documents.append(doc.id)
                await db.flush()
                if index:
                    await index_chunk_identifiers(db, [(row[0], row[1]) for row in rows])
                await db.commit()
                return documents
        return asyncio.run(seed())

    def test_identifier_lookup_recovers_outside_semantic_pool_without_changing_threshold(self):
        from app.services.rag_service import build_context
        prefix = uuid.uuid4().hex[:8]
        _, headers = self.account()
        kb = self._identifier_kb(headers)
        wrong = [(prefix + str(i), f'DOC-Q7AB 近似资料 {i}', 'ready') for i in range(50)]
        target, low, stale = prefix + 'target', prefix + 'low', prefix + 'stale'
        self._seed_identifiers(kb, wrong + [(target, 'DOC-Q7A由财务审批', 'ready'),
            (low, 'DOC-Q7A低相关内容', 'ready'), (stale, 'DOC-Q7A未完成资料', 'processing')])
        with patch('app.services.rag_service.vector_index_count', new=AsyncMock(return_value=53)), \
             patch('app.services.rag_service.create_embeddings', new=AsyncMock(return_value=[[1.0, 0.0]])), \
             patch('app.services.rag_service.search_similar', return_value=[(row[0], .95, {}) for row in wrong]), \
             patch('app.services.rag_service.score_chunk_ids', return_value=[(target, .7, {}), (low, .1, {})]) as score:
            context, sources = asyncio.run(build_context('DOC-Q7A由谁审批？', kb, 1))
        self.assertEqual(sources[0]['chunk_id'], target)
        self.assertEqual(sources[0]['score'], .7)
        self.assertEqual(sources[0]['retrieval_method'], 'identifier')
        self.assertIn('财务', context)
        self.assertEqual(set(score.call_args.args[2]), {target, low})

    def test_identifier_backfill_is_idempotent_and_preserves_exact_case_and_boundaries(self):
        from app.services.identifier_index import backfill_identifier_index, identifier_candidates
        from app.core.database import async_session
        from app.models.document_chunk import ChunkIdentifier
        from sqlalchemy import select, func
        prefix = uuid.uuid4().hex[:8]
        _, headers = self.account()
        kb = self._identifier_kb(headers)
        ids = [prefix + str(i) for i in range(4)]
        self._seed_identifiers(kb, list(zip(ids, ['DOC-Q7A DOC-Q7A', 'DOC-Q7AB', 'doc-q7a', '普通无编号资料'], ['ready'] * 4)), index=False)
        async def check():
            await backfill_identifier_index()
            matches = await identifier_candidates(kb, ['DOC-Q7A'])
            async def count():
                async with async_session() as db:
                    return await db.scalar(select(func.count()).select_from(ChunkIdentifier).where(ChunkIdentifier.chunk_id.in_(ids)))
            before = await count()
            await backfill_identifier_index()
            return matches, before, await count()
        matches, before, after = asyncio.run(check())
        self.assertEqual(matches, [ids[0]])
        self.assertEqual(before, 7)
        self.assertEqual(after, before)

    def test_identifier_backfill_completes_multiple_batches_without_skipping_tail(self):
        from app.services.identifier_index import backfill_identifier_index, identifier_candidates
        from app.core.database import async_session
        from app.models.document_chunk import ChunkIdentifier
        from sqlalchemy import select, func
        _, headers = self.account()
        kb = self._identifier_kb(headers)
        prefix = uuid.uuid4().hex[:8]
        rows = [(prefix + f'{i:04}', '尾部编号 BATCH-Z9' if i == 400 else '普通内容', 'ready') for i in range(401)]
        self._seed_identifiers(kb, rows, index=False)
        async def check():
            await backfill_identifier_index()
            async with async_session() as db:
                count = await db.scalar(select(func.count()).select_from(ChunkIdentifier).where(
                    ChunkIdentifier.chunk_id.in_([row[0] for row in rows]), ChunkIdentifier.identifier == ''))
            return count, await identifier_candidates(kb, ['BATCH-Z9'])
        count, matches = asyncio.run(check())
        self.assertEqual(count, 401)
        self.assertEqual(matches, [rows[-1][0]])

    def test_identifier_candidates_require_current_vectors_ready_status_and_kb_scope(self):
        from app.services.identifier_index import identifier_candidates
        from app.services.rag_service import build_context
        prefix = uuid.uuid4().hex[:8]
        _, headers = self.account()
        own, other = self._identifier_kb(headers), self._identifier_kb(headers)
        self._seed_identifiers(own, [(prefix + 'ready', 'REQ-A12 已确认资料', 'ready'), (prefix + 'error', 'REQ-A12失败资料', 'error')])
        self._seed_identifiers(other, [(prefix + 'other', 'REQ-A12其他库', 'ready')])
        self.assertEqual(asyncio.run(identifier_candidates(own, ['REQ-A12'])), [prefix + 'ready'])
        with patch('app.services.rag_service.vector_index_count', new=AsyncMock(return_value=1)), \
             patch('app.services.rag_service.create_embeddings', new=AsyncMock(return_value=[[1.0]])), \
             patch('app.services.rag_service.search_similar', return_value=[]), \
             patch('app.services.rag_service.score_chunk_ids', return_value=[]):
            self.assertEqual(asyncio.run(build_context('REQ-A12是什么', own)), ('', []))

    def test_vector_candidate_scores_use_actual_cosine_and_reject_bad_embeddings(self):
        from types import SimpleNamespace
        from app.services.vector_store import score_chunk_ids
        vectors = {'ids': ['valid', 'low', 'wrong', 'nan', 'zero', 'absent', 'invalid'],
                   'embeddings': [[3, 4], [-1, 0], [1], [float('nan'), 1], [0, 0], None, ['bad', 1]]}
        with patch('app.services.vector_store.get_chroma_collection', return_value=SimpleNamespace(get=lambda **kwargs: vectors)):
            self.assertEqual(score_chunk_ids('kb', [1, 0], vectors['ids']), [('valid', .6, {}), ('low', -1.0, {})])
            self.assertEqual(score_chunk_ids('kb', [0, 0], vectors['ids']), [])

    def test_identifier_terms_follow_clone_merge_document_and_kb_deletion(self):
        from app.services.identifier_index import identifier_candidates
        from app.core.database import async_session
        from app.models.document_chunk import ChunkIdentifier, DocumentChunk
        from sqlalchemy import select, func
        _, headers = self.account()
        source, target = self._identifier_kb(headers), self._identifier_kb(headers)
        documents = self._seed_identifiers(source, [(uuid.uuid4().hex, 'DOC-K17由项目主管核查', 'ready')])
        with patch('app.services.kb_service.create_embeddings', new=AsyncMock(return_value=[[1.0]])), \
             patch('app.services.kb_service.add_chunks'), patch('app.services.kb_service.delete_chunk_ids'):
            copied = self.client.post(f'/api/knowledge_bases/{source}/clone', headers=headers, json={})
            merged = self.client.post(f'/api/knowledge_bases/{target}/merge', headers=headers, json={'source_ids': [source], 'target_id': target})
        self.assertEqual(copied.status_code, 201, copied.text)
        self.assertEqual(merged.status_code, 200, merged.text)
        clone = copied.json()['id']
        self.assertTrue(asyncio.run(identifier_candidates(clone, ['DOC-K17'])))
        self.assertTrue(asyncio.run(identifier_candidates(target, ['DOC-K17'])))
        with patch('app.routers.documents.delete_document_chunks'):
            response = self.client.delete(f'/api/knowledge_bases/{source}/documents/{documents[0]}', headers=headers)
        self.assertEqual(response.status_code, 204, response.text)
        self.assertEqual(asyncio.run(identifier_candidates(source, ['DOC-K17'])), [])
        with patch('app.routers.knowledge_bases.delete_collection'):
            self.assertEqual(self.client.delete(f'/api/knowledge_bases/{clone}', headers=headers).status_code, 204)
        async def orphans():
            async with async_session() as db:
                return await db.scalar(select(func.count()).select_from(ChunkIdentifier).where(~ChunkIdentifier.chunk_id.in_(select(DocumentChunk.id))))
        self.assertEqual(asyncio.run(orphans()), 0)
        self.assertTrue(asyncio.run(identifier_candidates(target, ['DOC-K17'])))

    def test_identifier_reprocessing_rolls_back_terms_with_chunks_and_replaces_on_success(self):
        from app.core.database import async_session
        from app.services.document_service import process_document
        from app.models.document_chunk import ChunkIdentifier
        from sqlalchemy import select
        _, headers = self.account()
        kb = self._identifier_kb(headers)
        old_id = uuid.uuid4().hex
        doc_id = self._seed_identifiers(kb, [(old_id, 'OLD-A1 原文', 'ready')])[0]
        async def exercise():
            async with async_session() as db:
                with patch('app.services.document_service.parse_file', return_value='NEW-A2 新文'), \
                     patch('app.services.document_service.create_embeddings', new=AsyncMock(return_value=[[1.0]])), \
                     patch('app.services.document_service.add_chunks'), patch('app.services.document_service.delete_chunk_ids'):
                    with patch('app.services.identifier_index.index_chunk_identifiers', new=AsyncMock(side_effect=RuntimeError('index fixture failed'))):
                        await process_document(db, doc_id, 'fixture.txt', 'txt')
                    old = list((await db.scalars(select(ChunkIdentifier.identifier).where(ChunkIdentifier.chunk_id == old_id))).all())
                    self.assertEqual(set(old), {'', 'OLD-A1'})
                    await db.commit()
                    await process_document(db, doc_id, 'fixture.txt', 'txt')
                    self.assertEqual(list((await db.scalars(select(ChunkIdentifier.identifier).where(ChunkIdentifier.chunk_id == old_id))).all()), [])
                    from app.services.identifier_index import identifier_candidates
                    self.assertTrue(await identifier_candidates(kb, ['NEW-A2']))
        asyncio.run(exercise())
