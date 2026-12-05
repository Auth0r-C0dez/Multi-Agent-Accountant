"""Mint or propagate an ``x-request-id`` so every API response is traceable.

The header is echoed verbatim when the caller supplies one (proxying, load
generators, the SPA) and replaced with a fresh UUID otherwise, which gives the
SPA, the simulator and ``curl`` a common correlation key in server logs.
"""

from uuid import uuid4

from starlette.middleware.base import BaseHTTPMiddleware


class RequestIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        request_id = request.headers.get("x-request-id") or str(uuid4())
        response = await call_next(request)
        response.headers["x-request-id"] = request_id
        return response
