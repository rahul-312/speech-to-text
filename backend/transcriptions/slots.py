"""Shared recording slots. A crashed worker loses its lease after 45 seconds."""

import uuid
from datetime import timedelta

from channels.db import database_sync_to_async
from django.conf import settings
from django.db.models.functions import Now

from .db import retry_reservation
from .models import RecordingSlot

LEASE = timedelta(seconds=45)
RENEW_SECONDS = 15


@database_sync_to_async
@retry_reservation
def acquire(token: uuid.UUID):
    # A unique slot number arbitrates concurrent inserts. An expired slot
    # changes hands only if the expiry predicate still holds at UPDATE time.
    busy = set(RecordingSlot.objects.filter(expires__gt=Now()).values_list("slot", flat=True))
    for number in range(settings.MAX_CONCURRENT_RECORDINGS):
        if number in busy:
            continue
        _, created = RecordingSlot.objects.get_or_create(
            slot=number, defaults={"token": token, "expires": Now() + LEASE}
        )
        if created or RecordingSlot.objects.filter(slot=number, expires__lte=Now()).update(
            token=token, expires=Now() + LEASE
        ):
            return True
    return False


@database_sync_to_async
def renew(token):
    return RecordingSlot.objects.filter(token=token, expires__gt=Now()).update(
        expires=Now() + LEASE
    )


@database_sync_to_async
def release(token):
    RecordingSlot.objects.filter(token=token).delete()
