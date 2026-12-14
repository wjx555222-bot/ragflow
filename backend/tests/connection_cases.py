"""Shared behavioral acceptance checks mixed into each project's isolated test app."""
import asyncio
from unittest.mock import patch, AsyncMock
from provider_fixture import provider


class ConnectionCases:
    def test_connection_probe_rejects_empty_output(self):
        from app.core.config import settings
        _, headers = self.account()
        with provider('empty') as (url, _), patch.object(settings, 'model_connection_allowed_origins', url[:-3]):
            created = self.client.post('/api/model-connections', headers=headers, json={
                'name': 'empty-response', 'provider': 'test', 'base_url': url,
                'model': 'test-model', 'api_key': 'synthetic-test-key',
            })
            self.assertEqual(created.status_code, 201, created.text)
            result = self.client.post('/api/model-connections/' + created.json()['id'] + '/test', headers=headers)
            self.assertEqual(result.status_code, 502, result.text)
            self.assertIn('响应格式', result.json()['detail'])

    def test_changing_service_origin_requires_its_own_key(self):
        from app.core.config import settings

        _, headers = self.account()
        path = '/api/model-connections'
        with provider() as (first_url, first_requests), provider() as (second_url, second_requests), patch.object(
            settings, 'model_connection_allowed_origins', first_url[:-3] + ',' + second_url[:-3]
        ):
            payload = dict(name='switch', provider='first', base_url=first_url, model='test-model', api_key='first-secret')
            created = self.client.post(path, headers=headers, json=payload)
            self.assertEqual(created.status_code, 201, created.text)
            connection = path + '/' + created.json()['id']
            changed = {**payload, 'provider': 'second', 'base_url': second_url, 'api_key': ''}
            rejected = self.client.put(connection, headers=headers, json=changed)
            self.assertEqual(rejected.status_code, 422, rejected.text)
            self.assertNotIn('first-secret', rejected.text)
            same_host_new_path = self.client.put(connection, headers=headers, json={**payload, 'base_url': first_url + '/other', 'api_key': ''})
            self.assertEqual(same_host_new_path.status_code, 422, same_host_new_path.text)
            self.assertEqual(self.client.post(connection + '/test', headers=headers).status_code, 200)
            self.assertEqual(first_requests[-1]['authorization'], 'Bearer first-secret')
            updated = self.client.put(connection, headers=headers, json={**changed, 'api_key': 'second-secret'})
            self.assertEqual(updated.status_code, 200, updated.text)
            self.assertEqual(self.client.post(connection + '/test', headers=headers).status_code, 200)
            self.assertEqual(second_requests[-1]['authorization'], 'Bearer second-secret')

    def test_connection_probe_explains_provider_status_without_leaking_body(self):
        from app.core.config import settings
        _, headers = self.account()
        expected = {
            '400': '接口类型',
            '401': '密钥无效',
            '402': '欠费或额度',
            '403': '没有访问此模型的权限',
            '404': '模型或 API 路径不存在',
            '429': '限流或额度不足',
            '500': '暂时不可用',
        }
        for status, guidance in expected.items():
            with self.subTest(status=status), provider(status) as (url, _), patch.object(settings, 'model_connection_allowed_origins', url[:-3]):
                created = self.client.post('/api/model-connections', headers=headers, json={
                    'name': status, 'provider': 'test', 'base_url': url,
                    'model': 'test-model', 'api_key': 'synthetic-test-key',
                })
                self.assertEqual(created.status_code, 201, created.text)
                result = self.client.post('/api/model-connections/'+created.json()['id']+'/test', headers=headers)
                self.assertEqual(result.status_code, 502)
                self.assertIn(guidance, result.json()['detail'])
                self.assertNotIn('private-key-and-provider-body', result.text)
                self.assertNotIn('synthetic-test-key', result.text)

    def test_multiple_keys_same_provider_switch_and_rotate(self):
        from app.core.config import settings
        from app.core.database import async_session
        from app.core.model_connections import resolve_connection
        user, headers = self.account()
        path = '/api/model-connections'
        with provider() as (url, requests), patch.object(settings, 'model_connection_allowed_origins', url[:-3]):
            ids = []
            for name, key in [('work', 'work-account-key'), ('personal', 'personal-account-key')]:
                response = self.client.post(path, headers=headers, json=dict(name=name, provider='same-provider', base_url=url, model='same-model', api_key=key))
                self.assertEqual(response.status_code, 201, response.text)
                cid = response.json()['id']; ids.append(cid)
                self.assertEqual(self.client.put(path+'/selection/default/me', headers=headers, json={'connection_id':cid}).status_code, 200)
                async def resolved():
                    async with async_session() as db:
                        return await resolve_connection(db, user['id'])
                self.assertEqual(asyncio.run(resolved())['api_key'], key)
                self.assertEqual(self.client.post(path+'/'+cid+'/test', headers=headers).status_code, 200)
                self.assertEqual(requests[-1]['authorization'], 'Bearer '+key)
            self.assertEqual(len(self.client.get(path, headers=headers).json()), 2)
            response = self.client.put(path+'/'+ids[1], headers=headers, json=dict(name='personal', provider='same-provider', base_url=url, model='same-model', api_key='rotated-personal-key'))
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(asyncio.run(resolved())['api_key'], 'rotated-personal-key')
            async def first():
                async with async_session() as db:
                    return await resolve_connection(db, user['id'], explicit_id=ids[0])
            self.assertEqual(asyncio.run(first())['api_key'], 'work-account-key')

    def test_connections_encrypted_owned_and_key_preserved(self):
        from app.core.config import settings
        from app.core.database import async_session
        from app.core.model_connections import ModelConnection, decrypt, resolve_connection
        user, headers = self.account()
        _, other = self.account()
        path = '/api/model-connections'
        self.assertEqual(self.client.get(path).status_code, 401)
        with provider() as (url, requests), patch.object(settings, 'model_connection_allowed_origins', url[:-3]):
            payload = dict(name='primary', provider='custom', base_url=url, model='chosen-model', api_key='connection-secret-123')
            created = self.client.post(path, headers=headers, json=payload)
            self.assertEqual(created.status_code, 201, created.text)
            cid = created.json()['id']
            self.assertNotIn(payload['api_key'], created.text)
            self.assertNotIn('encrypted_key', created.text)
            self.assertEqual(self.client.get(path, headers=other).json(), [])
            for method, suffix, body in [('PUT', '', payload), ('DELETE', '', None), ('POST','/test',None), ('GET','/models',None)]:
                result = self.client.request(method, path+'/'+cid+suffix, headers=other, json=body)
                self.assertEqual(result.status_code,404,result.text)
            async def inspect():
                async with async_session() as db:
                    row = await db.get(ModelConnection,cid)
                    self.assertNotIn(payload['api_key'],row.encrypted_key)
                    self.assertEqual(decrypt(row),payload['api_key'])
            asyncio.run(inspect())
            edited = self.client.put(path+'/'+cid, headers=headers, json={**payload,'api_key':'','name':'renamed'})
            self.assertEqual(edited.status_code,200,edited.text)
            asyncio.run(inspect())
            self.assertEqual(self.client.post(path+'/'+cid+'/test', headers=headers).status_code,200)
            self.assertEqual(requests[-1]['body']['model'],'chosen-model')
            self.assertEqual(requests[-1]['authorization'],'Bearer connection-secret-123')
            selection=path+'/selection/default/me'
            self.assertEqual(self.client.put(selection,headers=other,json={'connection_id':cid}).status_code,404)
            self.assertEqual(self.client.put(selection,headers=headers,json={'connection_id':cid}).status_code,200)
            async def resolve():
                async with async_session() as db:
                    return await resolve_connection(db,user['id'])
            self.assertEqual(asyncio.run(resolve())['api_key'],payload['api_key'])
            self.client.put(path+'/'+cid,headers=headers,json={**payload,'is_active':False})
            from app.core.model_config import ModelConfigurationError
            with self.assertRaises(ModelConfigurationError): asyncio.run(resolve())
            self.client.delete(path+'/'+cid,headers=headers)
            with self.assertRaises(ModelConfigurationError): asyncio.run(resolve())
            self.client.put(selection,headers=headers,json={'connection_id':None})
            self.assertIsNone(asyncio.run(resolve()))

    def test_connection_url_and_validation_do_not_leak_secret(self):
        _, headers=self.account()
        path='/api/model-connections'
        key='sensitive-do-not-echo'
        for url in ['http://127.0.0.1:11234/v1','https://127.0.0.1/v1','https://user:pass@example.com/v1','https://example.com/v1?key=secret']:
            response=self.client.post(path,headers=headers,json=dict(name='test',provider='custom',base_url=url,model='x',api_key=key))
            self.assertEqual(response.status_code,422,response.text)
            self.assertNotIn(key,response.text)
        response=self.client.post(path,headers=headers,json={'api_key':key})
        self.assertEqual(response.status_code,422)
        self.assertNotIn(key,response.text)

    def test_connection_selected_runtime_and_resource_ownership(self):
        from app.core.config import settings
        from app.core.model_connections import PROJECT
        _, headers=self.account()
        _, other=self.account()
        path='/api/model-connections'
        with provider() as (url, requests), patch.object(settings,'model_connection_allowed_origins',url[:-3]):
            cid=self.client.post(path,headers=headers,json=dict(name='runtime',provider='custom',base_url=url,model='explicit-model',api_key='runtime-secret')).json()['id']
            if PROJECT=='agentflow':
                agent=self.client.post('/api/agents',headers=headers,json={'name':'connected'}).json()
                selection=f"{path}/selection/agent/{agent['id']}"
                self.assertEqual(self.client.put(selection,headers=other,json={'connection_id':cid}).status_code,404)
                self.assertEqual(self.client.put(selection,headers=headers,json={'connection_id':cid}).status_code,200)
                conv=self.client.post('/api/conversations',headers=headers,json={'agent_id':agent['id']}).json()
                result=self.client.post(f"/api/conversations/{conv['id']}/chat",headers=headers,json={'message':'hello'})
                self.assertIn('done',result.text)
            elif PROJECT=='ragflow':
                kb=self.client.post('/api/knowledge_bases',headers=headers,json={'name':'connected'}).json()
                conv=self.client.post('/api/conversations',headers=headers,json={'knowledge_base_id':kb['id']}).json()
                selection=f"{path}/selection/conversation/{conv['id']}"
                self.assertEqual(self.client.put(selection,headers=other,json={'connection_id':cid}).status_code,404)
                self.assertEqual(self.client.put(selection,headers=headers,json={'connection_id':cid}).status_code,200)
                with patch('app.routers.conversations.build_context',new=AsyncMock(return_value=('[1] Source: test\nevidence',[{'chunk_id':'one'}]))):
                    result=self.client.post(f"/api/conversations/{conv['id']}/chat",headers=headers,json={'query':'hello'})
                self.assertIn('done',result.text)
            else:
                from app.core.database import async_session
                from app.models.workflow import Workflow
                from app.models.workflow_run import WorkflowRun
                from app.services.workflow_engine import run_workflow_dag
                nodes=[dict(id='llm',type='llm',label='Test',position={'x':0,'y':0},config={'model_connection_id':cid})]
                wf=self.client.post('/api/workflows',headers=headers,json={'name':'connected','nodes':nodes,'edges':[]}).json()
                async def run():
                    async with async_session() as db:
                        workflow=await db.get(Workflow,wf['id'])
                        execution=WorkflowRun(workflow_id=workflow.id)
                        db.add(execution); await db.commit()
                        await run_workflow_dag(db,workflow,execution.id,{'input':'hello'})
                        self.assertEqual(execution.status,'completed',execution.error_message)
                asyncio.run(run())
            self.assertTrue(requests, result.text if PROJECT!='pipeflow' else 'No model request')
            self.assertEqual(requests[-1]['body']['model'],'explicit-model')
            self.assertEqual(requests[-1]['authorization'],'Bearer runtime-secret')

    def test_connection_transport_blocks_redirect_origin_and_mixed_dns(self):
        import httpx
        from app.core.model_connections import ConnectionTransport, pinned_target
        from app.core.model_config import ModelConfigurationError
        async def check():
            transport=ConnectionTransport('https://example.com/v1')
            try:
                with self.assertRaises(ModelConfigurationError):
                    await transport.handle_async_request(httpx.Request('POST','https://other.example/v1/chat/completions'))
                loop=asyncio.get_running_loop()
                with patch.object(loop,'getaddrinfo',new=AsyncMock(return_value=[(2,1,6,'',('8.8.8.8',443)),(2,1,6,'',('127.0.0.1',443))])):
                    with self.assertRaises(ModelConfigurationError): await pinned_target('https://example.com/v1')
                with patch('app.core.model_connections.pinned_target',new=AsyncMock(return_value=httpx.URL('https://8.8.8.8/v1'))), patch.object(transport.transport,'handle_async_request',new=AsyncMock(return_value=httpx.Response(302,headers={'Location':'https://other.example'}))):
                    with self.assertRaises(ModelConfigurationError):
                        await transport.handle_async_request(httpx.Request('POST','https://example.com/v1'))
            finally: await transport.aclose()
        asyncio.run(check())
