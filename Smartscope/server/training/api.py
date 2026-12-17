import os

from django.db import transaction
from django.db.models import Count, ProtectedError
from django.http import FileResponse
from rest_framework import mixins, permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from . import services
from .feature import training_enabled
from .models import Annotation, LabelClass, TrainingImage, TrainingRun, TrainingSet
from .serializers import (AnnotationSerializer, LabelClassSerializer, TrainingImageSerializer,
                          TrainingRunSerializer, TrainingSetSerializer, annotate_set_counts)


class TrainingFeatureEnabled(permissions.BasePermission):
    """Hide the whole API (404) while the feature flag is off."""

    def has_permission(self, request, view):
        if not training_enabled():
            raise NotFound()
        return True


class TrainingViewSetMixin:
    permission_classes = [TrainingFeatureEnabled, permissions.IsAuthenticated]

    def filter_by_set(self, queryset):
        training_set = self.request.query_params.get('set')
        if training_set:
            queryset = queryset.filter(training_set=training_set)
        return queryset


class TrainingSetViewSet(TrainingViewSetMixin, viewsets.ModelViewSet):
    serializer_class = TrainingSetSerializer

    def get_queryset(self):
        return annotate_set_counts(TrainingSet.objects.all()).prefetch_related('classes')

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    def perform_destroy(self, instance):
        services.delete_set(instance)


class LabelClassViewSet(TrainingViewSetMixin, viewsets.ModelViewSet):
    serializer_class = LabelClassSerializer

    def get_queryset(self):
        return self.filter_by_set(LabelClass.objects.annotate(usage=Count('annotations')))

    def destroy(self, request, *args, **kwargs):
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response({'detail': 'This class is used by annotations; reassign or delete them first.'},
                            status=status.HTTP_409_CONFLICT)


class TrainingImageViewSet(TrainingViewSetMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin,
                           mixins.UpdateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    serializer_class = TrainingImageSerializer

    def get_queryset(self):
        queryset = self.filter_by_set(TrainingImage.objects.annotate(annotation_count=Count('annotations')))
        for field in ('status', 'source_level'):
            value = self.request.query_params.get(field)
            if value:
                queryset = queryset.filter(**{field: value})
        return queryset

    def perform_destroy(self, instance):
        services.delete_image(instance)

    @action(detail=True, methods=['get'], url_name='file')
    def file(self, request, pk=None):
        image = self.get_object()
        if not os.path.isfile(image.image_path):
            raise NotFound('Image file is missing from the training set folder')
        content_type = 'image/webp' if image.image_path.lower().endswith('.webp') else 'image/png'
        response = FileResponse(open(image.image_path, 'rb'), content_type=content_type)
        response['Cache-Control'] = 'private, max-age=86400'
        return response

    @action(detail=True, methods=['get', 'put'])
    def annotations(self, request, pk=None):
        image = self.get_object()
        if request.method == 'GET':
            return Response(AnnotationSerializer(image.annotations.all(), many=True).data)

        serializer = AnnotationSerializer(data=request.data, many=True, context={'image': image})
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            image.annotations.all().delete()
            Annotation.objects.bulk_create([Annotation(image=image, **item) for item in serializer.validated_data])
            if image.status == TrainingImage.Status.UNLABELED and serializer.validated_data:
                image.status = TrainingImage.Status.IN_PROGRESS
            image.save()
            image.training_set.save(update_fields=['updated_at'])
        return Response({
            'annotations': AnnotationSerializer(image.annotations.all(), many=True).data,
            'status': image.status,
        })

    @action(detail=True, methods=['get'])
    def detections(self, request, pk=None):
        image = self.get_object()
        try:
            return Response(services.import_detections(image))
        except services.TrainingDataError as err:
            return Response({'detail': str(err)}, status=status.HTTP_404_NOT_FOUND)


class TrainingRunViewSet(TrainingViewSetMixin, mixins.CreateModelMixin, mixins.ListModelMixin,
                         mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = TrainingRunSerializer

    def get_queryset(self):
        return self.filter_by_set(TrainingRun.objects.all())

    def perform_create(self, serializer):
        # The training backend is not available yet: just record the request.
        serializer.save(created_by=self.request.user, status=TrainingRun.Status.PENDING,
                        log='Training backend not yet available; run recorded as a placeholder.')
