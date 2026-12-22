"""Exercise first-insert contention with independent PostgreSQL connections."""

import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from asgiref.sync import async_to_sync
from django.db import connection, connections
from rest_framework.test import APIClient

from transcriptions import slots
from transcriptions.models import RecordingSlot

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(connection.vendor != "postgresql", reason="requires PostgreSQL row locks"),
]


def parallel(work, count=16):
    barrier = Barrier(count, timeout=20)

    def run(index):
        try:
            connection.ensure_connection()
            barrier.wait()
            return work(index)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=count) as pool:
        return list(pool.map(run, range(count)))


@pytest.mark.parametrize("same_ip", [True, False])
def test_parallel_first_login(settings, same_ip):
    settings.LOGIN_ATTEMPTS = 3
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

    def attempt(i):
        address = "192.0.2.1" if same_ip else f"192.0.2.{i + 1}"
        username = f"user{i}" if same_ip else "same-account"
        response = APIClient().post(
            "/api/session", {"username": username, "password": "invalid"}, REMOTE_ADDR=address
        )
        return response.status_code

    assert Counter(parallel(attempt)) == {401: 3, 429: 13}


def test_parallel_slot_claims(settings):
    settings.MAX_CONCURRENT_RECORDINGS = 4

    def claim(_):
        token = uuid.uuid4()
        return token if async_to_sync(slots.acquire)(token) else None

    winners = {token for token in parallel(claim, count=24) if token}
    assert len(winners) == 4
    assert set(RecordingSlot.objects.values_list("token", flat=True)) == winners
