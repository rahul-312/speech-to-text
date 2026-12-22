from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from transcriptions.models import Transcription


class Command(BaseCommand):
    help = "Mark recordings left open by a crash or restart as interrupted."

    def handle(self, *args, **options):
        status = Transcription.Status
        # A rolling deployment may overlap an older worker still draining audio.
        now = timezone.now()
        cutoff = now - timedelta(
            milliseconds=settings.MAX_RECORDING_MS, seconds=settings.FLUSH_MAX_SECONDS + 60
        )
        n = Transcription.objects.filter(
            status=status.RECORDING, created_at__lt=cutoff
        ).update(status=status.INTERRUPTED, updated_at=now)
        self.stdout.write(f"Marked {n} recording(s) interrupted")
