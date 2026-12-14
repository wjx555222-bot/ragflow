import asyncio
import tempfile
from pathlib import Path
from unittest.mock import patch
from native_fixture import native_provider


class NativeCases:
    def test_native_saved_selection_reaches_task_runtime(self):
        from app.core.config import settings
        from app.core.model_connections import PROJECT
        from unittest.mock import AsyncMock
        _, headers = self.account()
        for protocol in ('anthropic', 'gemini'):
            with self.subTest(protocol=protocol), native_provider(protocol) as (url, requests), patch.object(settings, 'model_connection_allowed_origins', url[:-3]):
                connection = self.client.post('/api/model-connections', headers=headers, json=dict(name=protocol, provider=protocol, protocol=protocol, base_url=url, api_key='selected-native-key', model=protocol+'-test')).json()
                self.assertEqual(self.client.put('/api/model-connections/selection/default/me', headers=headers, json={'connection_id':connection['id']}).status_code, 200)
                if PROJECT == 'pipeflow':
                    wf = self.client.post('/api/workflows', headers=headers, json={'name':'native', 'nodes':[{'id':'llm','type':'llm','label':'Native','position':{'x':0,'y':0},'config':{}}], 'edges':[]}).json()
                    path = '/api/workflows/'+wf['id']
                    run = self.client.post(path+'/execute', headers=headers, json={})
                    result = self.client.get(path+'/runs/'+run.json()['id'], headers=headers)
                    self.assertEqual(result.json()['status'], 'completed', result.text)
                else:
                    if PROJECT == 'agentflow':
                        agent = self.client.post('/api/agents', headers=headers, json={'name':'Native', 'max_tokens':128}).json()
                        body, query = {'agent_id':agent['id']}, {'message':'hello'}
                    else:
                        kb = self.client.post('/api/knowledge_bases', headers=headers, json={'name':'Native'}).json()
                        body, query = {'knowledge_base_id':kb['id']}, {'query':'hello'}
                    conv = self.client.post('/api/conversations', headers=headers, json=body).json()
                    if PROJECT == 'ragflow':
                        with patch('app.routers.conversations.build_context', new=AsyncMock(return_value=('[1] Source: test\nevidence',[{'chunk_id':'one'}]))):
                            result = self.client.post('/api/conversations/'+conv['id']+'/chat', headers=headers, json=query)
                    else:
                        result = self.client.post('/api/conversations/'+conv['id']+'/chat', headers=headers, json=query)
                    self.assertIn('"type": "done"', result.text)
                self.assertEqual(len(requests), 1)
                self.assertNotIn('/chat/completions', requests[0]['path'])
                if PROJECT == 'agentflow':
                    body = requests[0]['body']
                    self.assertEqual(body['max_tokens'] if protocol == 'anthropic' else body['generationConfig']['maxOutputTokens'], 128)

    def test_native_saved_connections_probe_models_and_authentication(self):
        from app.core.config import settings
        _, headers = self.account()
        path = '/api/model-connections'
        for protocol in ('anthropic','gemini'):
            with self.subTest(protocol=protocol), native_provider(protocol) as (url, requests), patch.object(settings,'model_connection_allowed_origins',url[:-3]):
                body=dict(name=protocol,provider=protocol,protocol=protocol,base_url=url,api_key='native-secret',model=protocol+'-test')
                response=self.client.post(path,headers=headers,json=body)
                self.assertEqual(response.status_code,201,response.text)
                self.assertEqual(response.json()['protocol'],protocol)
                cid=response.json()['id']
                response=self.client.post(path+'/'+cid+'/test',headers=headers)
                self.assertEqual(response.status_code,200,response.text)
                model_list=self.client.get(path+'/'+cid+'/models',headers=headers)
                self.assertEqual(model_list.status_code,200,model_list.text)
                self.assertEqual(model_list.json()['models'],['claude-test' if protocol=='anthropic' else 'gemini-test'])
                self.assertNotIn('native-secret',response.text+model_list.text)
                auth_header='x-api-key' if protocol=='anthropic' else 'x-goog-api-key'
                for request in requests:
                    self.assertEqual({k.lower():v for k,v in request['headers'].items()}[auth_header],'native-secret')
                    self.assertNotIn('native-secret',request['path'])
                self.assertTrue(requests[0]['path'].endswith('/messages' if protocol=='anthropic' else ':streamGenerateContent?alt=sse'))
                # An older client that omits protocol must not change a native connection.
                del body['protocol']; del body['api_key']
                edited=self.client.put(path+'/'+cid,headers=headers,json=body)
                self.assertEqual(edited.json()['protocol'],protocol)
                changed=self.client.put(path+'/'+cid,headers=headers,json={**body,'protocol':'openai'})
                self.assertEqual(changed.status_code,422)

    def test_native_runtime_text_and_failure_boundaries(self):
        from app.core.config import settings
        from app.core.model_connections import connection_client, PROJECT
        from app.core.native_models import make_native_model
        from app.core.model_config import require_complete_response, ModelConfigurationError, ModelResponseError
        for protocol in ('anthropic','gemini'):
            for mode in ('ok','truncated','length','401','429','error'):
                with self.subTest(protocol=protocol,mode=mode), native_provider(protocol,mode) as (url, requests), patch.object(settings,'model_connection_allowed_origins',url[:-3]):
                    connection=dict(protocol=protocol,base_url=url,api_key='runtime-native-key',model=protocol+'-test')
                    async def call():
                        if PROJECT=='pipeflow':
                            from app.services.workflow_engine import execute_llm_node
                            return await execute_llm_node({}, {'input':'hello'}, connection=connection)
                        if PROJECT=='agentflow':
                            from app.services.agent_service import stream_agent_response
                            events=[e async for e in stream_agent_response('system','unused',0.7,[{'role':'user','content':'hello'}],[],connection=connection)]
                        else:
                            from app.services.rag_service import stream_rag_response
                            events=[e async for e in stream_rag_response('system','unused','hello','',connection=connection)]
                        return ''.join(e.get('content','') for e in events if e['type']=='text')
                    if mode=='ok': self.assertEqual(asyncio.run(call()),'原生回答：你好')
                    else:
                        with self.assertRaises((ModelConfigurationError,ModelResponseError,RuntimeError)) as caught: asyncio.run(call())
                        self.assertNotIn('never-return',str(caught.exception))
                        if mode == '401': self.assertIn('密钥无效', str(caught.exception))
                        if mode == '429': self.assertIn('限流或额度不足', str(caught.exception))
                    self.assertEqual(len(requests),1)

    def test_native_tool_roundtrip_preserves_gemini_signature(self):
        from app.core.config import settings
        from app.core.model_connections import connection_client, PROJECT
        from app.core.native_models import make_native_model
        from langchain_core.messages import HumanMessage, ToolMessage
        for protocol in ('anthropic','gemini'):
            with self.subTest(protocol=protocol), native_provider(protocol,'tool') as (url, requests), patch.object(settings,'model_connection_allowed_origins',url[:-3]):
                connection=dict(protocol=protocol,base_url=url,api_key='tool-native-key',model=protocol+'-test')
                async def call():
                    if PROJECT=='agentflow':
                        from app.services.agent_service import stream_agent_response
                        events=[e async for e in stream_agent_response('system','unused',0.7,[{'role':'user','content':'1+1'}],[{'tool_type':'calculator'}],connection=connection)]
                        self.assertTrue(any(e['type']=='tool_result' for e in events))
                        return
                    async with connection_client(connection) as options:
                        model=make_native_model(connection,options).bind_tools([{'type':'function','function':{'name':'calculator','description':'Math','parameters':{'type':'object','properties':{'expression':{'type':'string'}}}}}])
                        messages=[HumanMessage(content='1+1')]
                        reply=await model.ainvoke(messages)
                        self.assertEqual(reply.tool_calls[0]['args'],{'expression':'1+1'})
                        reply2=await model.ainvoke(messages+[reply,ToolMessage(content='2',tool_call_id=reply.tool_calls[0]['id'],name='calculator')])
                        self.assertEqual(reply2.content,'原生回答：你好')
                asyncio.run(call())
                self.assertEqual(len(requests),2)
                second=requests[1]['body']
                if protocol=='gemini':
                    parts=[part for turn in second['contents'] for part in turn['parts']]
                    self.assertTrue(any(part.get('thoughtSignature')=='signed-test-part' for part in parts))
                    self.assertTrue(any(part.get('functionResponse',{}).get('name')=='calculator' for part in parts))
                else:
                    self.assertTrue(any(part.get('type')=='tool_result' for turn in second['messages'] for part in turn['content']))

    def test_native_protocol_migration_keeps_existing_connections_and_backup(self):
        from sqlalchemy import create_engine, text
        from app.core.connection_migration import backup_connection_protocol, migrate_connection_protocol
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'legacy.db'; engine=create_engine('sqlite:///'+path.as_posix())
            try:
                with engine.begin() as db:
                    db.execute(text('CREATE TABLE model_connections (id TEXT PRIMARY KEY, encrypted_key TEXT)'))
                    db.execute(text("INSERT INTO model_connections VALUES ('old', 'ciphertext')"))
                backup_connection_protocol(engine)
                with engine.begin() as db:
                    migrate_connection_protocol(db); migrate_connection_protocol(db)
                    self.assertEqual(db.execute(text('SELECT encrypted_key, protocol FROM model_connections')).one(),('ciphertext','openai'))
                backup_connection_protocol(engine)
                self.assertEqual(len(list(Path(folder).glob('*.bak'))),1)
            finally: engine.dispose()
