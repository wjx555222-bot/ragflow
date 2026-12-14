import asyncio,json,tempfile,uuid
from pathlib import Path
from unittest.mock import patch,AsyncMock


class EvidenceCases:
    def evidence_fixture(self):
        from app.core.database import async_session
        from app.models.document import Document
        from app.models.document_chunk import DocumentChunk
        _,headers=self.account()
        kb=self.client.post('/api/knowledge_bases',headers=headers,json={'name':'versions'}).json()['id']
        old,new=str(uuid.uuid4()),str(uuid.uuid4())
        async def seed():
            async with async_session() as db:
                for id,text in ((old,'旧预算1000'),(new,'新预算2000')):
                    db.add(Document(id=id,knowledge_base_id=kb,filename=id+'.txt',file_type='txt',status='ready',chunks_count=1))
                    db.add(DocumentChunk(id=id+'-chunk',document_id=id,chunk_index=0,content=text,chunk_metadata='{}'))
                await db.commit()
        asyncio.run(seed())
        return headers,kb,old,new

    def test_document_replacement_keeps_history_but_excludes_stale_vectors(self):
        from app.services import rag_service as service
        headers,kb,old,new=self.evidence_fixture()
        with patch('app.services.vector_store.delete_document_chunks',side_effect=RuntimeError('fixture cleanup failure')):
            response=self.client.post(f'/api/knowledge_bases/{kb}/document-replacement',headers=headers,
                json={'previous_document_id':old,'current_document_id':new})
        self.assertEqual(response.status_code,200,response.text)
        self.assertTrue(response.json()['index_cleanup_pending'])
        history=self.client.get(f'/api/knowledge_bases/{kb}/document-revisions',headers=headers).json()
        self.assertEqual(history['items'][0]['previous_id'],old)
        self.assertEqual(self.client.post(f'/api/knowledge_bases/{kb}/documents/{old}/reprocess',headers=headers).status_code,409)
        with patch.object(service,'create_embeddings',new=AsyncMock(return_value=[[1.0]])), \
             patch.object(service,'vector_index_count',new=AsyncMock(return_value=2)), \
             patch.object(service,'search_similar',return_value=[(old+'-chunk',.95,{}),(new+'-chunk',.9,{})]):
            _,sources=asyncio.run(service.build_context('预算',kb))
        self.assertEqual([s['document_id'] for s in sources],[new])
        _,other=self.account()
        self.assertEqual(self.client.get(f'/api/knowledge_bases/{kb}/document-revisions',headers=other).status_code,404)

    def test_retained_version_can_be_explicitly_restored(self):
        headers,kb,old,new=self.evidence_fixture()
        path=f'/api/knowledge_bases/{kb}/document-replacement'
        with patch('app.services.vector_store.delete_document_chunks'):
            self.assertEqual(self.client.post(path,headers=headers,json={'previous_document_id':old,'current_document_id':new}).status_code,200)
            with patch('app.services.document_service.create_embeddings',new=AsyncMock(return_value=[[1.0]])),patch('app.services.vector_store.add_chunks') as add:
                restored=self.client.post(path,headers=headers,json={'previous_document_id':new,'current_document_id':old})
                self.assertEqual(restored.status_code,200,restored.text)
                add.assert_called_once()
        self.assertEqual(len(self.client.get(f'/api/knowledge_bases/{kb}/document-revisions',headers=headers).json()['items']),2)

    def test_evidence_checks_do_not_confuse_quotes_with_semantic_truth(self):
        headers,kb,old,new=self.evidence_fixture()
        path=f'/api/knowledge_bases/{kb}/check-evidence'
        case={'claim':'预算已获得批准','quote':'新预算2000','document_id':new,'chunk_id':new+'-chunk'}
        response=self.client.post(path,headers=headers,json={'claims':[case,{**case,'quote':'根本不存在'}]})
        self.assertEqual(response.status_code,200,response.text)
        rows=response.json()['results']
        self.assertEqual(rows[0]['status'],'quote_found_claim_needs_review')
        self.assertFalse(rows[0]['claim_support_verified'])
        self.assertEqual(rows[1]['status'],'quote_not_found')
        with patch('app.services.vector_store.delete_document_chunks'):
            self.client.post(f'/api/knowledge_bases/{kb}/document-replacement',headers=headers,json={'previous_document_id':old,'current_document_id':new})
        stale=self.client.post(path,headers=headers,json={'claims':[{**case,'document_id':old,'chunk_id':old+'-chunk','quote':'旧预算1000'}]})
        self.assertEqual(stale.json()['results'][0]['status'],'superseded_source')

    def test_retrieval_evaluation_requires_references_and_keeps_absence_failures(self):
        headers,kb,old,new=self.evidence_fixture()
        path=f'/api/knowledge_bases/{kb}/evaluate-retrieval'
        sources=[{'document_id':new,'chunk_id':new+'-chunk','content':'新预算2000'}]
        with patch('app.services.rag_service.build_context',new=AsyncMock(return_value=('',sources))) as search:
            result=self.client.post(path,headers=headers,json={'cases':[{'query':'预算','expected_document_id':new,'expected_text':'新预算2000'},
                {'query':'不存在的政策','expected_empty':True}]})
            self.assertEqual(result.status_code,200,result.text)
            self.assertEqual(result.json()['passed'],1)
            self.assertFalse(result.json()['cases'][1]['assessment']['passed'])
            self.assertEqual(result.json()['model_answer_calls'],0)
        for case in ({'query':'预算'},{'query':'预算','expected_document_id':'foreign'},
                     {'query':'预算','expected_empty':True,'expected_document_id':new}):
            self.assertEqual(self.client.post(path,headers=headers,json={'cases':[case]}).status_code,422)

    def test_pdf_partial_extraction_is_recorded_instead_of_silently_complete(self):
        from app.core.database import async_session
        from app.models.document import Document
        from app.services import document_service as service
        headers,kb,old,_=self.evidence_fixture()
        async def process():
            async with async_session() as db:
                doc=await db.get(Document,old);doc.status='processing';await db.commit()
                await service.process_document(db,old,'fixture.pdf','pdf')
        with patch.object(service,'parse_pdf_pages',return_value=[(1,'第一页内容'),(2,'')]), \
             patch.object(service,'create_embeddings',new=AsyncMock(return_value=[[1.0]])), \
             patch.object(service,'add_chunks'),patch.object(service,'delete_chunk_ids'):
            asyncio.run(process())
        doc=self.client.get(f'/api/knowledge_bases/{kb}/documents/{old}',headers=headers).json()
        self.assertEqual(doc['status'],'ready')
        self.assertEqual(doc['extraction_state'],'partial')
        self.assertIn('2',doc['extraction_warnings'][0])

    def test_csv_chunks_preserve_logical_record_locations(self):
        from app.services.document_service import parse_csv_rows,split_xlsx_rows
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'source.csv';path.write_text('项目,金额\nA,100\nB,200\n',encoding='utf8')
            rows=parse_csv_rows(str(path))
            self.assertEqual(rows[1][1],2)
            pieces=split_xlsx_rows(rows)
            self.assertEqual(pieces[0][1]['row_start'],1)
            self.assertEqual(pieces[0][1]['row_end'],3)
            self.assertIn('CSV row 2',pieces[0][0])

    def test_platform_trace_contract(self):
        trace=str(uuid.uuid4())
        response=self.client.get('/api/knowledge_bases',headers={'X-Trace-ID':trace})
        self.assertEqual(response.headers['X-Trace-ID'],trace)
        self.assertNotEqual(self.client.get('/api/knowledge_bases',headers={'X-Trace-ID':'invalid'}).headers['X-Trace-ID'],'invalid')

    def test_optional_model_review_is_explicit_strict_and_not_human_acceptance(self):
        headers,kb,old,new=self.evidence_fixture()
        path=f'/api/knowledge_bases/{kb}/check-evidence'
        case={'claim':'预算是1000','quote':'新预算2000','document_id':new,'chunk_id':new+'-chunk'}
        calls=[]
        async def model(*args,**kwargs):
            calls.append((args,kwargs))
            yield json.dumps({'verdicts':[{'index':0,'verdict':'contradicted','explanation':'原文是2000',
                                          'support_quote':'新预算2000'}]})
        with patch('app.services.rag_service.stream_rag_response',side_effect=model):
            ordinary=self.client.post(path,headers=headers,json={'claims':[case]})
            self.assertEqual(ordinary.json()['model_response_attempts'],0)
            self.assertFalse(calls)
            reviewed=self.client.post(path,headers=headers,json={'claims':[case],'allow_model_review':True})
        self.assertEqual(reviewed.status_code,200,reviewed.text)
        self.assertEqual(reviewed.json()['results'][0]['model_opinion']['verdict'],'contradicted')
        self.assertFalse(reviewed.json()['results'][0]['claim_support_verified'])
        self.assertEqual(len(calls),1)
        async def fabricated(*args,**kwargs):
            yield json.dumps({'verdicts':[{'index':0,'verdict':'supported','explanation':'fake','support_quote':'虚构'}]})
        with patch('app.services.rag_service.stream_rag_response',side_effect=fabricated):
            rejected=self.client.post(path,headers=headers,json={'claims':[case],'allow_model_review':True})
        self.assertEqual(rejected.json()['results'][0]['model_opinion']['verdict'],'insufficient')

    def test_vector_metadata_flattens_nested_context_without_losing_sql_input(self):
        from unittest.mock import MagicMock
        from app.services.vector_store import add_chunks
        metadata=[{'document_id':'D','table_first_row_context':{'text':'金额'},'page_number':1,'missing':None}]
        collection=MagicMock()
        with patch('app.services.vector_store.get_chroma_collection',return_value=collection):
            add_chunks('K',['C'],['text'],[[1.0]],metadata)
        sent=collection.upsert.call_args.kwargs['metadatas'][0]
        self.assertEqual(sent,{'document_id':'D','page_number':1})
        self.assertEqual(metadata[0]['table_first_row_context'],{'text':'金额'})

    def test_local_ocr_worker_is_bounded_and_failure_remains_unknown(self):
        from types import SimpleNamespace
        from app.services import pdf_ocr
        from app.core.config import settings
        import subprocess
        def worker(command,**kwargs):
            self.assertEqual(json.loads(command[-2]),[1,2])
            self.assertLessEqual(kwargs['timeout'],90)
            Path(command[-1]).write_text(json.dumps({'status':'completed','pages':{'1':{'text':'1000'}}}),encoding='utf8')
            return SimpleNamespace(returncode=0)
        with patch.object(settings,'pdf_ocr_max_pages',2),patch.object(pdf_ocr.importlib.util,'find_spec',return_value=object()), \
             patch.object(pdf_ocr.subprocess,'run',side_effect=worker):
            result=pdf_ocr.extract_pdf_ocr('fixture.pdf',[1,2,3])
            self.assertEqual(result['pages']['1']['text'],'1000')
        with patch.object(pdf_ocr.importlib.util,'find_spec',return_value=object()), \
             patch.object(pdf_ocr.subprocess,'run',side_effect=subprocess.TimeoutExpired('fixture',1)):
            self.assertEqual(pdf_ocr.extract_pdf_ocr('fixture.pdf',[1])['status'],'failed_or_timed_out')
