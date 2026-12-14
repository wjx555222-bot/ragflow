import asyncio
import inspect
from functools import wraps
from contextlib import AsyncExitStack, asynccontextmanager
from weakref import WeakValueDictionary

_locks = WeakValueDictionary()


@asynccontextmanager
async def lock_indexes(ids):
    async with AsyncExitStack() as stack:
        for key in sorted(set(ids)):
            lock = _locks.setdefault(key, asyncio.Lock())
            await stack.enter_async_context(lock)
        yield


def index_locked(*names):
    def decorate(function):
        signature = inspect.signature(function)
        @wraps(function)
        async def wrapped(*args, **kwargs):
            values = signature.bind(*args, **kwargs).arguments
            ids = []
            for name in names:
                value = values[name]
                ids.extend(value if isinstance(value, list) else [value])
            async with lock_indexes(ids):
                return await function(*args, **kwargs)
        return wrapped
    return decorate
