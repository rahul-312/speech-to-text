from django.db import transaction
from rest_framework import serializers

from .models import Segment, Transcription

MAX_TEXT_LENGTH = 100_000


class SegmentSerializer(serializers.ModelSerializer):
    text = serializers.CharField(max_length=MAX_TEXT_LENGTH)

    class Meta:
        model = Segment
        fields = ["id", "seq", "text", "original_text", "start_ms", "end_ms"]
        read_only_fields = ["seq", "original_text", "start_ms", "end_ms"]


class TranscriptionListSerializer(serializers.ModelSerializer):
    preview = serializers.CharField(read_only=True, allow_null=True)

    class Meta:
        model = Transcription
        fields = [
            "id", "title", "status", "duration_ms", "created_at", "updated_at", "preview",
        ]  # fmt: skip


class TranscriptionSerializer(serializers.ModelSerializer):
    can_evaluate = serializers.SerializerMethodField()

    def get_can_evaluate(self, obj) -> bool:
        return obj.status == Transcription.Status.COMPLETED and hasattr(obj, "evaluation")

    segments = SegmentSerializer(many=True, read_only=True)
    text = serializers.CharField(
        write_only=True, required=False, allow_blank=True, max_length=MAX_TEXT_LENGTH
    )

    class Meta:
        model = Transcription
        fields = [
            "id", "title", "status", "duration_ms", "created_at", "updated_at",
            "segments", "text", "can_evaluate",
        ]  # fmt: skip
        read_only_fields = ["status", "duration_ms"]

    def validate_text(self, value):
        if self.instance is not None:
            raise serializers.ValidationError("Edit text through the segment endpoint.")
        return value

    @transaction.atomic
    def create(self, validated_data):
        text = validated_data.pop("text", "").strip()
        item = super().create(validated_data)
        if text:
            item.segments.create(seq=1, text=text, original_text=text)
        return item

    def update(self, instance, validated_data):
        # A concurrent finalization owns duration and status.
        if "title" in validated_data:
            instance.title = validated_data["title"]
            instance.save(update_fields=["title", "updated_at"])
        return instance
