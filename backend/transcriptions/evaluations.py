from django.db import transaction
from django.db.models import Avg, Count, IntegerField, Sum
from django.db.models.functions import Cast
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import mixins, serializers, viewsets
from rest_framework.response import Response
from speech_engine.data import normalize
from speech_engine.evaluation import score

from .models import Evaluation, Transcription


def align(reference, prediction):
    """Trace a minimum edit path, preferring matches and substitutions on ties."""
    a, b = reference.split(), prediction.split()
    costs = [list(range(len(b) + 1))]
    for i, word in enumerate(a, 1):
        row = [i]
        for j, other in enumerate(b, 1):
            row.append(min(row[-1] + 1, costs[-1][j] + 1, costs[-1][j - 1] + (word != other)))
        costs.append(row)
    i, j = len(a), len(b)
    edits = []
    while i or j:
        expected = actual = ""
        if i and j and costs[i][j] == costs[i - 1][j - 1] + (a[i - 1] != b[j - 1]):
            i, j = i - 1, j - 1
            expected, actual = a[i], b[j]
            kind = "equal" if expected == actual else "substitution"
        elif i and costs[i][j] == costs[i - 1][j] + 1:
            i -= 1
            expected, kind = a[i], "deletion"
        else:
            j -= 1
            actual, kind = b[j], "insertion"
        edits.append(dict(kind=kind, expected=expected, actual=actual))
    return edits[::-1]


class EvaluationSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="transcription_id", read_only=True)
    title = serializers.CharField(source="transcription.title", read_only=True)
    prediction = serializers.SerializerMethodField()
    reference = serializers.CharField(max_length=1500)

    class Meta:
        model = Evaluation
        fields = [
            "id",
            "title",
            "model_version",
            "language",
            "latency_ms",
            "scored_at",
            "reference",
            "prediction",
            "result",
        ]
        read_only_fields = ["model_version", "language", "latency_ms", "scored_at", "result"]

    def get_prediction(self, obj) -> str:
        return normalize(
            " ".join(obj.transcription.segments.values_list("original_text", flat=True))
        )

    def update(self, instance, validated_data):
        ref = normalize(validated_data["reference"])
        hyp = self.get_prediction(instance)
        if max(len(ref), len(hyp)) > 1500 or max(len(ref.split()), len(hyp.split())) > 300:
            raise serializers.ValidationError(
                "Use a shorter clip and reference (300 words, 1500 characters each)."
            )
        result = score([(instance.language, ref, hyp)])[instance.language]
        result["alignment"] = align(ref, hyp)
        return super().update(
            instance, dict(reference=ref, result=result, scored_at=timezone.now())
        )


@method_decorator(never_cache, name="dispatch")
class EvaluationViewSet(mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = EvaluationSerializer
    queryset = Evaluation.objects.select_related("transcription")
    lookup_value_regex = (
        "[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    )

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return self.queryset.none()
        qs = self.queryset.filter(
            transcription__owner=self.request.user,
            transcription__status=Transcription.Status.COMPLETED,
        )
        return qs.select_for_update() if self.action in ("partial_update", "destroy") else qs

    def list(self, request):
        scored = self.get_queryset().filter(scored_at__isnull=False)
        page = self.paginate_queryset(scored.order_by("-scored_at", "pk"))
        rows = [
            dict(
                id=item.pk,
                title=item.transcription.title,
                scored_at=item.scored_at,
                model_version=item.model_version,
                language=item.language,
                wer=item.result["wer"],
                cer=item.result["cer"],
            )
            for item in page
        ]
        response = self.get_paginated_response(rows)
        # Pool counts so each reference word has equal weight across clips.
        totals = {
            key: Sum(Cast("result__" + key, IntegerField()))
            for key in ("words", "word_errors", "characters", "character_errors")
        }
        response.data["models"] = list(
            scored.values("model_version", "language")
            .annotate(clips=Count("pk"), latency_ms=Avg("latency_ms"), **totals)
            .order_by("language", "model_version")
        )
        return response

    @transaction.atomic
    def partial_update(self, request, pk=None):
        serializer = self.get_serializer(self.get_object(), data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    @transaction.atomic
    def destroy(self, request, pk=None):
        item = self.get_object()
        item.reference = ""
        item.result = item.scored_at = None
        item.save(update_fields=["reference", "result", "scored_at"])
        return Response(status=204)
