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
    size = 0

    async def read():
        nonlocal size
        message = await receive()
        size += len(message.get("body", b""))
        if size > settings.MAX_API_BODY_BYTES:
            # Stop Django spooling the request, including chunked uploads.
            return {"type": "http.disconnect"}
        return message

    await http_app(scope, read, send)
    if size > settings.MAX_API_BODY_BYTES:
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
