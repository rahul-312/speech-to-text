import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
http_app = get_asgi_application()  # must run before importing app code

from channels.auth import AuthMiddlewareStack  # noqa: E402
from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from channels.security.websocket import AllowedHostsOriginValidator  # noqa: E402
from django.conf import settings  # noqa: E402
from django.urls import path  # noqa: E402

from transcriptions.consumers import TranscribeConsumer  # noqa: E402


async def bounded_http(scope, receive, send):
    if not scope["path"].startswith("/api/"):
        return await http_app(scope, receive, send)
    # Decide before dispatch so exactly one application owns the response.
    limit = settings.MAX_API_BODY_BYTES
    for name, value in scope.get("headers", ()):
        if name.lower() == b"content-length" and value.isdigit():
            digits = value.lstrip(b"0") or b"0"
            if len(digits) > len(str(limit)) or int(digits) > limit:
                return await too_large(send)
    event = await receive()
    if event["type"] == "http.disconnect":
        return
    first = event.get("body", b"")
    if len(first) > limit:
        return await too_large(send)
    # Most requests arrive in one event. Allocate only for chunked bodies.
    if event.get("more_body", False):
        body = bytearray(first)
        while event.get("more_body", False):
            event = await receive()
            if event["type"] == "http.disconnect":
                return
            chunk = event.get("body", b"")
            if len(body) + len(chunk) > limit:
                return await too_large(send)
            body.extend(chunk)
        event = {"type": "http.request", "body": bytes(body), "more_body": False}
        del body

    async def replay():
        nonlocal event
        if event is None:
            return await receive()
        current, event = event, None
        return current

    await http_app(scope, replay, send)


async def too_large(send):
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [(b"content-type", b"application/json")],
        }
    )
    await send({"type": "http.response.body", "body": b'{"detail":"Request too large."}'})


application = ProtocolTypeRouter(
    {
        "http": bounded_http,
        "websocket": AllowedHostsOriginValidator(
            AuthMiddlewareStack(URLRouter([path("ws/transcribe", TranscribeConsumer.as_asgi())]))
        ),
    }
)
