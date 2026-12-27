"""Refuse requests that are larger than anything CCR accepts.

A form is stored before the sign-in is checked, so without this limit anybody
could fill the disk or the memory of the server.
"""

from fastapi import HTTPException
from fastapi.responses import JSONResponse

# Two files of 10 MB, the most that one form holds, and the fields around them.
MAX_FORM_BYTES = 21 * 1024 * 1024
MAX_BODY_BYTES = 1024 * 1024


class BodyLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope["headers"])
        is_form = headers.get(b"content-type", b"").lower().startswith(
            b"multipart/form-data"
        )
        limit = MAX_FORM_BYTES if is_form else MAX_BODY_BYTES
        detail = (
            "File too large. Maximum size is 10 MB."
            if is_form else "The request is too large."
        )

        stated = headers.get(b"content-length", b"")
        if stated.isdigit() and int(stated) > limit:
            response = JSONResponse(status_code=413, content={"detail": detail})
            await response(scope, receive, send)
            return

        received = 0

        async def limited():
            # The stated size may be missing.
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise HTTPException(status_code=413, detail=detail)
            return message

        await self.app(scope, limited, send)
