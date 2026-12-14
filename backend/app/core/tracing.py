"""Shared request correlation contract; trace IDs never grant access."""
from contextvars import ContextVar
from uuid import UUID,uuid4
import logging
logger=logging.getLogger("flow.trace")
from starlette.middleware.base import BaseHTTPMiddleware

trace_context=ContextVar('flow_trace_id',default=None)

def current_trace_id():
    return trace_context.get() or str(uuid4())

class TraceMiddleware(BaseHTTPMiddleware):
    async def dispatch(self,request,call_next):
        try: trace=str(UUID(request.headers.get('X-Trace-ID','')))
        except (ValueError,TypeError,AttributeError): trace=str(uuid4())
        request.state.trace_id=trace
        token=trace_context.set(trace)
        try:
            response=await call_next(request)
            response.headers['X-Trace-ID']=trace
            logger.info('trace=%s %s %s %s',trace,request.method,request.url.path,response.status_code)
            return response
        finally: trace_context.reset(token)
