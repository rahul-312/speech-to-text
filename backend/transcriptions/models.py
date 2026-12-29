import uuid

from django.conf import settings
from django.db import models


class Transcription(models.Model):
    class Status(models.TextChoices):
        RECORDING = "recording"
        COMPLETED = "completed"
        INTERRUPTED = "interrupted"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Legacy records stay private until explicitly assigned by an administrator.
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    title = models.CharField(max_length=200)
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.COMPLETED
    )
    duration_ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "id"]
        indexes = [models.Index(fields=["owner", "-created_at", "id"], name="history_owner_date")]

    def __str__(self):
        return self.title


class Evaluation(models.Model):
    transcription = models.OneToOneField(
        Transcription, primary_key=True, on_delete=models.CASCADE, related_name="evaluation"
    )
    model_version = models.CharField(max_length=160)
    language = models.CharField(max_length=4)
    latency_ms = models.PositiveIntegerField(null=True)
    reference = models.TextField(blank=True)
    result = models.JSONField(null=True)
    scored_at = models.DateTimeField(null=True)


class Segment(models.Model):
    transcription = models.ForeignKey(
        Transcription, on_delete=models.CASCADE, related_name="segments"
    )
    seq = models.PositiveIntegerField()
    text = models.TextField()
    original_text = models.TextField(help_text="What the engine produced; never edited")
    start_ms = models.PositiveIntegerField(default=0)
    end_ms = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["seq"]
        constraints = [
            models.UniqueConstraint(
                fields=["transcription", "seq"], name="unique_segment_seq"
            )
        ]

    def __str__(self):
        return self.text[:60]


class RecordingSlot(models.Model):
    slot = models.PositiveIntegerField(primary_key=True)
    token = models.UUIDField()
    expires = models.DateTimeField()


class LoginBudget(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    attempts = models.PositiveIntegerField(default=0)
    expires = models.DateTimeField(db_index=True)
