from datetime import timedelta

import pytest
from channels.testing import WebsocketCommunicator
from django.contrib.auth.models import User
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient

from transcriptions.consumers import TranscribeConsumer
from transcriptions.models import Transcription


def test_tls_and_proxy_spoofing(client, settings):
    settings.SECURE_SSL_REDIRECT = True
    settings.SECURE_HSTS_SECONDS = 3600
    response = client.get("/api/health", HTTP_X_FORWARDED_PROTO="https")
    assert response.status_code == 301
    assert response.url == "https://testserver/api/health"
    secure = client.get("/api/health", secure=True)
    assert secure.status_code == 200
    assert secure["Strict-Transport-Security"] == "max-age=3600"


@pytest.mark.django_db(transaction=True)
async def test_secure_websocket_required(settings):
    settings.SECURE_SSL_REDIRECT = True
    for scheme, allowed in [("ws", False), ("wss", True)]:
        ws = WebsocketCommunicator(TranscribeConsumer.as_asgi(), "/ws/transcribe")
        ws.scope["scheme"] = scheme
        ws.scope["user"] = User(username="test")
        assert (await ws.connect())[0] is allowed
        await ws.disconnect()


@pytest.mark.django_db
def test_shared_login_budget(settings):
    from transcriptions.models import LoginBudget

    settings.LOGIN_ATTEMPTS = 1
    api = APIClient()
    url = "/api/session"
    bad = {"username": "alice", "password": "wrong"}
    assert api.post(url, bad).status_code == 401
    assert APIClient().post(url, bad, REMOTE_ADDR="192.0.2.2").status_code == 429
    blocked = api.post(url, {**bad, "username": "bob"}, HTTP_X_FORWARDED_FOR="192.0.2.2")
    assert blocked.status_code == 429 and int(blocked["Retry-After"]) > 0
    LoginBudget.objects.update(expires=timezone.now() - timedelta(seconds=1))
    assert api.post(url, bad).status_code == 401


@pytest.mark.django_db
def test_startup_preserves_other_workers_recordings():
    live = Transcription.objects.create(title="active", status="recording")
    old = Transcription.objects.create(title="stale", status="recording")
    Transcription.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(hours=1))
    call_command("mark_interrupted")
    live.refresh_from_db()
    old.refresh_from_db()
    assert live.status == "recording"
    assert old.status == "interrupted"
