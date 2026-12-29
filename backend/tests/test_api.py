import pytest
from rest_framework.test import APIClient

from transcriptions.models import Evaluation, Transcription

pytestmark = pytest.mark.django_db
URL = "/api/transcriptions"


def test_evaluation(api, django_user_model):
    item = Transcription.objects.create(owner=api.owner, title="Speech")
    url = f"/api/evaluations/{item.pk}"
    assert api.get(url).status_code == 404
    Evaluation.objects.create(
        transcription=item, model_version="v4", language="auto", latency_ms=52
    )
    segment = item.segments.create(seq=1, text="edited", original_text="आज very good")
    assert api.get("/api/evaluations").json()["count"] == 0
    for ref in ["", "  ", "x"*1501, "a "*301]:
        assert api.patch(url, {"reference": ref}).status_code == 400
    response = api.patch(url, {"reference":"आज  good", "prediction":"edited"}).json()
    assert response["prediction"] == "आज very good"
    assert response["result"]["wer"] == 0.5
    assert response["result"]["alignment"][1]["kind"] == "insertion"
    assert api.patch(url, {"reference":"आज"}).json()["result"]["wer"] == 2
    history = api.get("/api/evaluations").json()
    assert history["count"] == 1
    assert history["models"][0]["word_errors"] == 2
    assert history["models"][0]["latency_ms"] == 52
    api.force_authenticate(django_user_model.objects.create_user("other"))
    assert api.get("/api/evaluations").json()["models"] == []
    assert api.get(url).status_code == api.delete(url).status_code == 404
    assert api.patch(url, {"reference":"test"}).status_code == 404
    api.force_authenticate(api.owner)
    assert api.delete(url).status_code == 204
    assert api.get(url).json()["result"] is None
    result = api.patch(url, {"reference":"आज very nice day"}).json()["result"]
    assert {e["kind"] for e in result["alignment"]} == {"equal","substitution","deletion"}
    assert api.delete(f"{URL}/{item.pk}/segments/{segment.pk}").status_code == 204
    assert api.get(url).status_code == 404


def test_empty_prediction(api):
    item = Transcription.objects.create(owner=api.owner, title="Silence")
    Evaluation.objects.create(transcription=item, model_version="v4", language="hi")
    result = api.patch(f"/api/evaluations/{item.pk}", {"reference":"नमस्ते"}).json()["result"]
    assert result["wer"] == result["cer"] == 1
    assert result["alignment"][0]["kind"] == "deletion"


@pytest.fixture
def api(django_user_model):
    client = APIClient()
    client.owner = django_user_model.objects.create_user("owner")
    client.force_authenticate(client.owner)
    return client


def test_legacy_passcode_cannot_access_history():
    assert APIClient().get(URL, HTTP_X_PASSCODE="secret").status_code == 403


def test_crud(api):
    made = api.post(URL, {"title": "Note", "text": "मैं office जा रहा हूँ"}, format="json")
    assert made.status_code == 201
    one = f"{URL}/{made.json()['id']}"
    segment = api.get(one).json()["segments"][0]

    assert api.patch(one, {"title": "New"}, format="json").json()["title"] == "New"
    seg_url = f"{one}/segments/{segment['id']}"
    edited = api.patch(seg_url, {"text": "edited", "original_text": "x"}, format="json").json()
    assert edited["text"] == "edited"
    assert edited["original_text"] == "मैं office जा रहा हूँ"

    assert api.delete(one).status_code == 204
    assert api.get(one).status_code == 404


def test_validation_and_read_only(api):
    item = Transcription.objects.create(owner=api.owner, title="A")
    one = f"{URL}/{item.id}"
    assert api.patch(one, {"title": ""}, format="json").status_code == 400
    api.patch(one, {"status": "recording"}, format="json")
    item.refresh_from_db()
    assert item.status == "completed"


def test_search_and_pagination(api):
    for i in range(12):
        item = Transcription.objects.create(owner=api.owner, title=f"T{i}")
        for seq in (1, 2):
            item.segments.create(seq=seq, text="नमस्ते world", original_text="x")
    page = api.get(URL).json()
    assert page["count"] == 12 and len(page["results"]) == 10
    assert page["results"][0]["preview"] == "नमस्ते world"
    assert api.get(URL, {"search": "नमस्ते"}).json()["count"] == 12  # no duplicates
    assert api.get(URL, {"search": "T11"}).json()["count"] == 1


def test_segment_must_belong_to_transcription(api):
    a, b = (Transcription.objects.create(owner=api.owner, title=t) for t in "ab")
    seg = a.segments.create(seq=1, text="x", original_text="x")
    r = api.patch(f"{URL}/{b.id}/segments/{seg.id}", {"text": "y"}, format="json")
    assert r.status_code == 404


def test_history_is_private_and_access_check_reads_no_rows(api, django_assert_num_queries):
    assert APIClient().options(URL).status_code == 403
    with django_assert_num_queries(0):
        assert api.options(URL).status_code == 200
    assert "no-store" in api.get(URL)["Cache-Control"]


def test_rename_preserves_concurrent_finalization(api, django_assert_num_queries):
    from transcriptions.serializers import TranscriptionSerializer

    item = Transcription.objects.create(owner=api.owner, title="Old", status="recording")
    serializer = TranscriptionSerializer(item, data={"title": "New"}, partial=True)
    serializer.is_valid(raise_exception=True)
    Transcription.objects.filter(pk=item.pk).update(status="completed", duration_ms=500)
    serializer.save()
    item.refresh_from_db()
    assert (item.title, item.status, item.duration_ms) == ("New", "completed", 500)
    item.segments.create(seq=1, text="x", original_text="x")
    with django_assert_num_queries(3):
        response = api.patch(f"{URL}/{item.pk}", {"title": "Title"}, format="json")
    assert response.json()["segments"][0]["text"] == "x"


def test_owner_isolation(api, django_user_model):
    other = django_user_model.objects.create_user("other")
    for owner in [other, None]:
        hidden = Transcription.objects.create(owner=owner, title="hidden")
        seg = hidden.segments.create(seq=1, text="hidden", original_text="hidden")
        one = f"{URL}/{hidden.id}"
        assert api.get(URL, {"search": "hidden"}).json()["count"] == 0
        assert api.get(one).status_code == 404
        for path in [one, f"{one}/segments/{seg.id}"]:
            assert api.patch(path, {"title": "x", "text": "x"}, format="json").status_code == 404
            assert api.delete(path).status_code == 404
    row = api.post(URL, {"title": "mine", "owner": other.pk}, format="json").json()
    assert Transcription.objects.get(pk=row["id"]).owner == api.owner


@pytest.mark.parametrize("origin", ["http://localhost:5173", "http://127.0.0.1:5173"])
def test_vite_login_requires_trusted_origin_and_token(django_user_model, origin):
    credentials = {"username": "test", "password": "test-password"}
    django_user_model.objects.create_user(**credentials)
    client = APIClient(enforce_csrf_checks=True)
    url = "/api/session"
    client.get(url)
    token = client.cookies["csrftoken"].value
    assert client.post(url, credentials, HTTP_ORIGIN=origin).status_code == 403
    assert client.post(
        url, credentials, HTTP_ORIGIN="http://localhost:9999", HTTP_X_CSRFTOKEN=token
    ).status_code == 403
    response = client.post(url, credentials, HTTP_ORIGIN=origin, HTTP_X_CSRFTOKEN=token)
    assert response.status_code == 200
    assert response.json()["username"] == "test"


def test_session_csrf_and_logout(django_user_model):
    django_user_model.objects.create_user("test", password="password")
    client = APIClient(enforce_csrf_checks=True)
    url = "/api/session"
    assert client.get(url).json()["username"] is None
    credentials = {"username": "test", "password": "password"}
    assert client.post(url, credentials).status_code == 403
    token = client.cookies["csrftoken"].value
    assert client.post(url, credentials, HTTP_X_CSRFTOKEN=token).json()["username"] == "test"
    assert client.get(URL).status_code == 200
    assert client.post(URL, {"title": "x"}).status_code == 403
    assert client.delete(url).status_code == 403
    rotated = client.cookies["csrftoken"].value
    assert rotated != token
    assert client.post(URL, {"title": "x"}, HTTP_X_CSRFTOKEN=rotated).status_code == 201
    assert client.delete(url, HTTP_X_CSRFTOKEN=rotated).status_code == 200
    assert client.get(URL).status_code == 403


def test_text_bounds_and_patch_contract(api):
    item = Transcription.objects.create(owner=api.owner, title="old")
    segment = item.segments.create(seq=1, text="a", original_text="a")
    one = f"{URL}/{item.pk}"
    large = "a" * 100_001
    assert api.post(URL, {"title": "x", "text": large}, format="json").status_code == 400
    assert api.patch(one, {"text": "ignored"}, format="json").status_code == 400
    url = f"{one}/segments/{segment.pk}"
    assert api.patch(url, {"text": large}, format="json").status_code == 400


async def test_chunked_api_size_limit(settings):
    from asgiref.testing import ApplicationCommunicator

    from config.asgi import application

    settings.MAX_API_BODY_BYTES = 10
    app = ApplicationCommunicator(
        application,
        {
            "type": "http",
            "path": URL,
            "method": "POST",
            "headers": [],
        },
    )
    for more in [True, False]:
        await app.send_input({"type": "http.request", "body": b"x" * 6, "more_body": more})
    assert (await app.receive_output())["status"] == 413
    await app.wait()


@pytest.mark.parametrize("declared", [True, False])
async def test_oversized_json_never_dispatches(declared, settings, monkeypatch):
    from unittest.mock import AsyncMock

    from config import asgi

    settings.MAX_API_BODY_BYTES = 8
    headers = [(b"content-type", b"application/json")]
    if declared:
        headers.append((b"content-length", b"14"))
    django = AsyncMock()
    monkeypatch.setattr(asgi, "http_app", django)
    receive = AsyncMock(return_value={"type": "http.request", "body": b'{"text":"abc"}'})
    send = AsyncMock()
    await asgi.bounded_http({"path": URL, "headers": headers}, receive, send)
    assert receive.await_count == (0 if declared else 1)
    django.assert_not_awaited()
    assert [c.args[0]["type"] for c in send.await_args_list] == [
        "http.response.start",
        "http.response.body",
    ]
    assert send.await_args_list[0].args[0]["status"] == 413


async def test_exact_limit_replays_once_and_preserves_started_response(settings, monkeypatch):
    from unittest.mock import AsyncMock

    from config import asgi

    settings.MAX_API_BODY_BYTES = 4
    receive = AsyncMock(
        side_effect=[
            {"type": "http.request", "body": b"ab", "more_body": True},
            {"type": "http.request", "body": b"cd"},
            {"type": "http.disconnect"},
        ]
    )

    async def early_response(scope, read, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        assert (await read())["body"] == b"abcd"
        assert (await read())["type"] == "http.disconnect"
        await send({"type": "http.response.body", "body": b"ok"})

    monkeypatch.setattr(asgi, "http_app", early_response)
    send = AsyncMock()
    await asgi.bounded_http({"path": URL}, receive, send)
    assert send.await_count == 2
    assert send.await_args_list[0].args[0]["status"] == 200


@pytest.mark.parametrize("body", [b"", b"test"])
async def test_single_event_is_forwarded_without_copying(body, monkeypatch):
    from unittest.mock import AsyncMock

    from config import asgi

    event = {"type": "http.request", "body": body}

    async def consume(scope, read, send):
        assert await read() is event
        assert (await read())["type"] == "http.disconnect"

    monkeypatch.setattr(asgi, "http_app", consume)
    receive = AsyncMock(side_effect=[event, {"type": "http.disconnect"}])
    await asgi.bounded_http({"path": URL, "method": "GET"}, receive, AsyncMock())
