"""Training sets for YOLO (boxes) and UNet (polygons -> masks) models.

Annotation geometry is stored in normalized image coordinates ([0, 1] of the image width and
height), so it does not depend on the resolution of the stored PNG or on an export format.
"""
from django.conf import settings
from django.db import models


class TrainingSet(models.Model):
    class TaskType(models.TextChoices):
        DETECTION = 'detection', 'Detection (boxes, YOLO)'
        SEGMENTATION = 'segmentation', 'Segmentation (polygons, UNet)'

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True, default='')
    task_type = models.CharField(max_length=20, choices=TaskType.choices, default=TaskType.DETECTION)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='training_sets')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']

    def __str__(self):
        return self.name


class LabelClass(models.Model):
    training_set = models.ForeignKey(TrainingSet, on_delete=models.CASCADE, related_name='classes')
    name = models.CharField(max_length=50)
    index = models.PositiveIntegerField(help_text='Class id written in YOLO labels / mask values')
    color = models.CharField(max_length=7, default='#0d6efd')
    default_box_um = models.FloatField(null=True, blank=True,
                                       help_text='Default side length of the fixed-size box tool, in microns')

    class Meta:
        ordering = ['training_set', 'index']
        constraints = [
            models.UniqueConstraint(fields=['training_set', 'index'], name='training_unique_class_index'),
            models.UniqueConstraint(fields=['training_set', 'name'], name='training_unique_class_name'),
        ]

    def __str__(self):
        return f'{self.training_set}: {self.index} {self.name}'


class TrainingImage(models.Model):
    class Level(models.TextChoices):
        ATLAS = 'atlas', 'Atlas'
        SQUARE = 'square', 'Square'
        HOLE = 'hole', 'Hole'

    class Status(models.TextChoices):
        UNLABELED = 'unlabeled', 'Unlabeled'
        IN_PROGRESS = 'in_progress', 'In progress'
        DONE = 'done', 'Done'

    training_set = models.ForeignKey(TrainingSet, on_delete=models.CASCADE, related_name='images')
    source_level = models.CharField(max_length=10, choices=Level.choices)
    source_id = models.CharField(max_length=50)
    source_name = models.CharField(max_length=200, blank=True, default='')
    grid = models.ForeignKey('API.AutoloaderGrid', null=True, blank=True, on_delete=models.SET_NULL,
                             related_name='+', db_constraint=False)
    image_path = models.CharField(max_length=500)
    width = models.PositiveIntegerField(help_text='Width of the stored PNG, in pixels')
    height = models.PositiveIntegerField(help_text='Height of the stored PNG, in pixels')
    shape_x = models.PositiveIntegerField(help_text='Height of the original image, in pixels (rows)')
    shape_y = models.PositiveIntegerField(help_text='Width of the original image, in pixels (columns)')
    pixel_size = models.FloatField(null=True, blank=True, help_text='Angstrom per pixel of the original image')
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.UNLABELED)
    notes = models.TextField(blank=True, default='')
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name='+')
    added_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['training_set', 'added_at']
        constraints = [
            models.UniqueConstraint(fields=['training_set', 'source_level', 'source_id'],
                                    name='training_unique_image_source'),
        ]

    def __str__(self):
        return f'{self.training_set}: {self.source_level} {self.source_name or self.source_id}'


class Annotation(models.Model):
    class Kind(models.TextChoices):
        BOX = 'box', 'Box'
        POLYGON = 'polygon', 'Polygon'

    image = models.ForeignKey(TrainingImage, on_delete=models.CASCADE, related_name='annotations')
    label_class = models.ForeignKey(LabelClass, on_delete=models.PROTECT, related_name='annotations')
    kind = models.CharField(max_length=10, choices=Kind.choices)
    geometry = models.JSONField(help_text='box: {x, y, w, h}; polygon: {points: [[x, y], ...]}; normalized')

    class Meta:
        ordering = ['image', 'id']


class TrainingRun(models.Model):
    """Placeholder for training jobs; the backend that executes them does not exist yet."""
    class ModelType(models.TextChoices):
        YOLO = 'yolo', 'YOLO (detection)'
        UNET = 'unet', 'UNet (segmentation)'

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        RUNNING = 'running', 'Running'
        DONE = 'done', 'Done'
        FAILED = 'failed', 'Failed'

    training_set = models.ForeignKey(TrainingSet, on_delete=models.CASCADE, related_name='runs')
    model_type = models.CharField(max_length=10, choices=ModelType.choices)
    params = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    log = models.TextField(blank=True, default='')

    class Meta:
        ordering = ['-created_at']
