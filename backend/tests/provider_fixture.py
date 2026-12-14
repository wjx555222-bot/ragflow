"""Loopback-only OpenAI-compatible fixture; never contacts a real provider."""
import json
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


@contextmanager
def provider(mode='ok'):
    requests = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            requests.append({'path': self.path, 'body': body, 'authorization': self.headers.get('Authorization')})
            status = int(mode) if mode.isdigit() else 200
            self.send_response(status)
            self.send_header('Content-Type', 'text/event-stream' if body.get('stream') and status == 200 else 'application/json')
            self.send_header('Connection', 'close')
            self.end_headers()
            if mode == 'timeout':
                time.sleep(0.5)
                self.close_connection = True
                return
            if status != 200:
                self.wfile.write(json.dumps({'error':{'message':'private-key-and-provider-body','type':'error','code':'invalid'}}).encode())
            elif body.get('stream'):
                def send(delta, finish=None):
                    chunk = {'id':'fixture','object':'chat.completion.chunk','created':1,'model':body['model'],
                             'choices':[{'index':0,'delta':delta,'finish_reason':finish}]}
                    self.wfile.write(('data: '+json.dumps(chunk)+'\n\n').encode())
                    self.wfile.flush()
                send({'role':'assistant','content':'中文验收回答'})
                if mode != 'truncated':
                    send({}, 'length' if mode == 'length' else 'stop')
                    self.wfile.write(b'data: [DONE]\n\n')
            else:
                self.wfile.write(json.dumps({'id':'fixture','object':'chat.completion','created':1,'model':body['model'],
                    'choices':[{'index':0,'message':{'role':'assistant','content':'' if mode=='empty' else '中文验收回答'},'finish_reason':'length' if mode in ('length', 'empty') else 'stop'}]}).encode())
            self.close_connection = True
    server = ThreadingHTTPServer(('127.0.0.1',0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_port}/v1', requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
