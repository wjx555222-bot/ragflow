"""Native wire-format fixtures; records only synthetic test credentials."""
import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


@contextmanager
def native_provider(protocol, mode='ok'):
    requests = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args): pass
        def do_GET(self):
            requests.append({'path': self.path, 'headers': dict(self.headers)})
            self.send_response(200); self.end_headers()
            data = {'data': [{'id': 'claude-test'}]} if protocol == 'anthropic' else {'models': [
                {'name':'models/gemini-test','supportedGenerationMethods':['generateContent']},
                {'name':'models/embedding-test','supportedGenerationMethods':['embedContent']}]}
            self.wfile.write(json.dumps(data).encode())
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            requests.append({'path': self.path, 'headers': dict(self.headers), 'body': body})
            self.send_response(int(mode) if mode.isdigit() else 200)
            self.send_header('Content-Type','text/event-stream'); self.end_headers()
            def event(data):
                # Split UTF-8 bytes to exercise streaming decoding, rather than line-sized writes.
                raw = ('data: '+json.dumps(data,ensure_ascii=False)+'\r\n\r\n').encode()
                for start in range(0,len(raw),7): self.wfile.write(raw[start:start+7])
                self.wfile.flush()
            if mode.isdigit():
                self.wfile.write(b'{"error":"never-return-this-secret"}'); return
            if mode == 'error': event({'error':{'message':'never-return-this-secret'},'type':'error'}); return
            text = '原生回答：你好'
            if protocol == 'anthropic':
                tool_done = any(part.get('type')=='tool_result' for turn in body['messages'] for part in turn['content'])
                use_tool = mode=='tool' and bool(body.get('tools')) and not tool_done
                event({'type':'message_start','message':{'role':'assistant','content':[]}})
                if use_tool:
                    event({'type':'content_block_start','index':0,'content_block':{'type':'tool_use','id':'call-1','name':'calculator','input':{}}})
                    for value in ['{"expression":','"1+1"}']:
                        event({'type':'content_block_delta','index':0,'delta':{'type':'input_json_delta','partial_json':value}})
                else:
                    event({'type':'content_block_start','index':0,'content_block':{'type':'text','text':''}})
                    event({'type':'content_block_delta','index':0,'delta':{'type':'text_delta','text':text}})
                event({'type':'content_block_stop','index':0})
                if mode != 'truncated':
                    event({'type':'message_delta','delta':{'stop_reason':'tool_use' if use_tool else 'max_tokens' if mode=='length' else 'end_turn'}})
                    event({'type':'message_stop'})
            else:
                tool_done = any('functionResponse' in part for turn in body['contents'] for part in turn['parts'])
                use_tool = mode=='tool' and bool(body.get('tools')) and not tool_done
                parts = [{'functionCall':{'name':'calculator','args':{'expression':'1+1'}},'thoughtSignature':'signed-test-part'}] if use_tool else [{'text':text}]
                event({'candidates':[{'index':0,'content':{'role':'model','parts':parts}}]})
                if mode != 'truncated':
                    event({'candidates':[{'index':0,'finishReason':'MAX_TOKENS' if mode=='length' else 'STOP'}]})
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
    try: yield f'http://127.0.0.1:{server.server_port}/v1', requests
    finally: server.shutdown(); server.server_close(); thread.join(timeout=2)
