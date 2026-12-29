from django.db import transaction
from django.db.models import OuterRef, Subquery
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import mixins, viewsets
from rest_framework.filters import SearchFilter

from .models import Evaluation, Segment, Transcription
from .serializers import (
    SegmentSerializer,
    TranscriptionListSerializer,
    TranscriptionSerializer,
)


@method_decorator(never_cache, name="dispatch")
class TranscriptionViewSet(viewsets.ModelViewSet):
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]
    queryset = Transcription.objects.all()
    filter_backends = [SearchFilter]
    search_fields = ["title", "segments__text"]

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return self.queryset.none()
        owned = self.queryset.filter(owner=self.request.user)
        if self.action == "list":
            first = Segment.objects.filter(transcription=OuterRef("pk")).order_by("seq")
            return owned.annotate(preview=Subquery(first.values("text")[:1]))
        return owned.select_related("evaluation")

    def get_serializer_class(self):
        if self.action == "list":
            return TranscriptionListSerializer
        return TranscriptionSerializer


@method_decorator(never_cache, name="dispatch")
class SegmentViewSet(
    mixins.UpdateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet
):
    http_method_names = ["patch", "delete", "options"]
    serializer_class = SegmentSerializer
    queryset = Segment.objects.all()

    @transaction.atomic
    def perform_destroy(self, instance):
        Evaluation.objects.filter(transcription_id=instance.transcription_id).delete()
        instance.delete()

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return self.queryset.none()
        return self.queryset.filter(
            transcription_id=self.kwargs["transcription_pk"], transcription__owner=self.request.user
        )
