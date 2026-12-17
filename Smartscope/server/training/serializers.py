import re

from django.db.models import Count, Q
from rest_framework import serializers

from .models import Annotation, LabelClass, TrainingImage, TrainingRun, TrainingSet

HEX_COLOR = re.compile(r'^#[0-9a-fA-F]{6}$')
# Shapes may touch the border; allow a hair of floating point slack.
EPS = 1e-6


class LabelClassSerializer(serializers.ModelSerializer):
    usage = serializers.IntegerField(read_only=True, required=False)

    class Meta:
        model = LabelClass
        fields = ['id', 'training_set', 'name', 'index', 'color', 'default_box_um', 'usage']

    def validate_color(self, value):
        if not HEX_COLOR.match(value):
            raise serializers.ValidationError('Use a #rrggbb color')
        return value.lower()

    def validate_training_set(self, value):
        if self.instance is not None and value != self.instance.training_set:
            raise serializers.ValidationError('A class cannot be moved to another training set')
        return value

    def validate_default_box_um(self, value):
        if value is not None and value <= 0:
            raise serializers.ValidationError('Must be greater than 0')
        return value


class TrainingSetSerializer(serializers.ModelSerializer):
    image_count = serializers.IntegerField(read_only=True, required=False)
    done_count = serializers.IntegerField(read_only=True, required=False)
    annotation_count = serializers.IntegerField(read_only=True, required=False)
    classes = LabelClassSerializer(many=True, read_only=True)
    created_by = serializers.StringRelatedField(read_only=True)

    class Meta:
        model = TrainingSet
        fields = ['id', 'name', 'description', 'task_type', 'created_by', 'created_at', 'updated_at',
                  'image_count', 'done_count', 'annotation_count', 'classes']


def annotate_set_counts(queryset):
    return queryset.annotate(
        image_count=Count('images', distinct=True),
        done_count=Count('images', filter=Q(images__status=TrainingImage.Status.DONE), distinct=True),
        annotation_count=Count('images__annotations', distinct=True),
    )


class TrainingImageSerializer(serializers.ModelSerializer):
    annotation_count = serializers.IntegerField(read_only=True, required=False)
    file_url = serializers.SerializerMethodField()

    class Meta:
        model = TrainingImage
        fields = ['id', 'training_set', 'source_level', 'source_id', 'source_name', 'grid', 'width', 'height',
                  'shape_x', 'shape_y', 'pixel_size', 'status', 'notes', 'added_at', 'updated_at',
                  'annotation_count', 'file_url']
        read_only_fields = [f for f in fields if f not in ('status', 'notes')]

    def get_file_url(self, obj):
        from django.urls import reverse
        return reverse('training-image-file', kwargs={'pk': obj.pk})


class AnnotationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Annotation
        fields = ['id', 'label_class', 'kind', 'geometry']
        read_only_fields = ['id']

    @staticmethod
    def _coord(value, name):
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise serializers.ValidationError(f'{name} must be a number')
        if value < -EPS or value > 1 + EPS:
            raise serializers.ValidationError(f'{name} must be within [0, 1]')
        return min(max(float(value), 0.0), 1.0)

    def validate(self, attrs):
        image = self.context['image']
        label_class = attrs['label_class']
        if label_class.training_set_id != image.training_set_id:
            raise serializers.ValidationError('Class does not belong to this training set')
        geometry = attrs['geometry']
        if not isinstance(geometry, dict):
            raise serializers.ValidationError('geometry must be an object')
        if attrs['kind'] == Annotation.Kind.BOX:
            box = {k: self._coord(geometry.get(k), k) for k in ('x', 'y', 'w', 'h')}
            if box['w'] <= 0 or box['h'] <= 0:
                raise serializers.ValidationError('Box width and height must be positive')
            if box['x'] + box['w'] > 1 + EPS or box['y'] + box['h'] > 1 + EPS:
                raise serializers.ValidationError('Box extends outside the image')
            attrs['geometry'] = box
        else:
            points = geometry.get('points')
            if not isinstance(points, list) or len(points) < 3:
                raise serializers.ValidationError('A polygon needs at least 3 points')
            clean = []
            for point in points:
                if not isinstance(point, (list, tuple)) or len(point) != 2:
                    raise serializers.ValidationError('Polygon points must be [x, y] pairs')
                clean.append([self._coord(point[0], 'x'), self._coord(point[1], 'y')])
            attrs['geometry'] = {'points': clean}
        return attrs


class TrainingRunSerializer(serializers.ModelSerializer):
    created_by = serializers.StringRelatedField(read_only=True)

    class Meta:
        model = TrainingRun
        fields = ['id', 'training_set', 'model_type', 'params', 'status', 'created_by', 'created_at', 'log']
        read_only_fields = ['id', 'status', 'created_by', 'created_at', 'log']
