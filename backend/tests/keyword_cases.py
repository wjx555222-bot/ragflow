import asyncio
import uuid
from unittest.mock import patch, AsyncMock


class KeywordCases:
    def test_keyword_channel_recovers_chinese_english_outside_vector_pool_and_keeps_cosine_gate(self):
        from app.services.rag_service import build_context
        from app.services.keyword_index import keyword_candidates
        _, headers = self.account()
        own, other = self._identifier_kb(headers), self._identifier_kb(headers)
        prefix = uuid.uuid4().hex
        target, low, stale, foreign = [prefix + str(i) for i in range(4)]
        self._seed_identifiers(own, [(target, '数据库 deadlock 排查需要查看事务锁等待', 'ready'),
            (low, '数据库 deadlock 低相关', 'ready'), (stale, '数据库 deadlock 未处理', 'processing')])
        self._seed_identifiers(other, [(foreign, '数据库 deadlock 其他客户资料', 'ready')])
        candidates = asyncio.run(keyword_candidates(own, '数据库 deadlock 排查'))
        self.assertEqual(set(candidates), {target, low})
        with patch('app.services.rag_service.vector_index_count', new=AsyncMock(return_value=3)), \
             patch('app.services.rag_service.create_embeddings', new=AsyncMock(return_value=[[1., 0.]])), \
             patch('app.services.rag_service.search_similar', return_value=[]), \
             patch('app.services.rag_service.score_chunk_ids', return_value=[(target, .7, {}), (low, .1, {})]):
            context, sources = asyncio.run(build_context('数据库 deadlock 排查', own, 3))
        self.assertEqual([source['chunk_id'] for source in sources], [target])
        self.assertEqual(sources[0]['retrieval_method'], 'keyword')
        self.assertEqual(sources[0]['score'], .7)
        self.assertTrue(context.startswith('[1]'))

    def test_keyword_backfill_idempotence_and_transactional_delete(self):
        from app.services.keyword_index import backfill_keyword_index, keyword_candidates
        from app.services.identifier_index import delete_chunk_identifiers
        from app.core.database import async_session
        from sqlalchemy import select, func
        from app.models.document_chunk import ChunkKeyword, DocumentChunk
        _, headers = self.account()
        kb = self._identifier_kb(headers)
        prefix = uuid.uuid4().hex
        rows = [(prefix + f'{i:03}', '事务锁等待', 'ready') for i in range(205)]
        self._seed_identifiers(kb, rows, index=False)
        async def check():
            await backfill_keyword_index()
            await backfill_keyword_index()
            async with async_session() as db:
                count = await db.scalar(select(func.count()).select_from(ChunkKeyword).where(
                    ChunkKeyword.chunk_id.in_([row[0] for row in rows]), ChunkKeyword.term == ''))
                ids = select(DocumentChunk.id).where(DocumentChunk.id.in_([row[0] for row in rows]))
                await delete_chunk_identifiers(db, ids)
                await db.rollback()
            self.assertTrue(await keyword_candidates(kb, '事务锁'))
            async with async_session() as db:
                await delete_chunk_identifiers(db, ids)
                await db.commit()
            self.assertEqual(await keyword_candidates(kb, '事务锁'), [])
            return count
        self.assertEqual(asyncio.run(check()), 205)

    def test_fusion_uses_ranks_and_deduplicates_channels_without_faking_cosine(self):
        from app.services.keyword_index import fused_ranks, keyword_terms
        scores = fused_ranks(['a', 'b', 'b'], ['c', 'b'])
        self.assertGreater(scores['b'], scores['a'])
        self.assertEqual(scores['a'], scores['c'])
        self.assertEqual(keyword_terms('事务锁 deadlock DEADLOCK'), ['deadlock', '事务', '务锁'])
