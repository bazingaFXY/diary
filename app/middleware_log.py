from __future__ import annotations

import logging
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

logger = logging.getLogger("diary.http")


class RequestLogMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        req_id = uuid.uuid4().hex[:8]
        request.state.req_id = req_id
        started = time.perf_counter()
        client = request.client.host if request.client else "-"
        path = request.url.path
        # skip noisy static polling
        quiet = path.startswith("/static/") or path == "/"
        try:
            response = await call_next(request)
        except Exception:
            ms = int((time.perf_counter() - started) * 1000)
            logger.exception(
                "req=%s method=%s path=%s client=%s status=500 duration_ms=%s",
                req_id,
                request.method,
                path,
                client,
                ms,
            )
            raise
        ms = int((time.perf_counter() - started) * 1000)
        if not quiet:
            logger.info(
                "req=%s method=%s path=%s client=%s status=%s duration_ms=%s",
                req_id,
                request.method,
                path,
                client,
                response.status_code,
                ms,
            )
        return response
