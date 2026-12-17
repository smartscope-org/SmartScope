import json
import logging

from django.db import IntegrityError
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from . import services
from .feature import training_view
from .models import LabelClass, TrainingImage, TrainingRun, TrainingSet
from .serializers import annotate_set_counts

logger = logging.getLogger(__name__)

LEVELS = [choice for choice, _ in TrainingImage.Level.choices]


def _report_url(grid):
    if grid is None:
        return None
    try:
        session = grid.session_id
        return reverse('browser') + f'?group={session.group_id}&session_id={session.pk}&grid_id={grid.pk}'
    except Exception:
        return None


def _thumbnail_shapes(image):
    shapes = []
    for annotation in image.annotations.all():
        color = annotation.label_class.color
        g = annotation.geometry
        if annotation.kind == 'box':
            shapes.append(dict(kind='box', color=color, x=g['x'], y=g['y'], w=g['w'], h=g['h']))
        else:
            points = ' '.join(f'{x:.5f},{y:.5f}' for x, y in g['points'])
            shapes.append(dict(kind='polygon', color=color, points=points))
    return shapes


@training_view
def set_list(request):
    error = None
    if request.method == 'POST':
        try:
            training_set = services.create_set(
                name=request.POST.get('name', ''),
                task_type=request.POST.get('task_type', TrainingSet.TaskType.DETECTION),
                description=request.POST.get('description', ''),
                class_names=request.POST.get('classes', ''),
                user=request.user,
            )
            return redirect('training-set-detail', set_id=training_set.pk)
        except services.TrainingDataError as err:
            error = str(err)
    sets = annotate_set_counts(TrainingSet.objects.all()).select_related('created_by')
    return render(request, 'training/set_list.html', dict(
        sets=sets, error=error, task_types=TrainingSet.TaskType.choices))


@training_view
def set_detail(request, set_id):
    training_set = get_object_or_404(annotate_set_counts(TrainingSet.objects.all()), pk=set_id)
    images = (training_set.images.select_related('grid__session_id')
              .prefetch_related('annotations__label_class')
              .annotate(annotation_count=Count('annotations')))
    status_filter = request.GET.get('status', '')
    level_filter = request.GET.get('level', '')
    if status_filter:
        images = images.filter(status=status_filter)
    if level_filter:
        images = images.filter(source_level=level_filter)
    image_rows = [dict(image=image, shapes=_thumbnail_shapes(image), report_url=_report_url(image.grid))
                  for image in images]
    classes = LabelClass.objects.filter(training_set=training_set).annotate(usage=Count('annotations'))
    return render(request, 'training/set_detail.html', dict(
        training_set=training_set,
        image_rows=image_rows,
        classes=classes,
        runs=TrainingRun.objects.filter(training_set=training_set).select_related('created_by'),
        status_choices=TrainingImage.Status.choices,
        level_choices=TrainingImage.Level.choices,
        task_types=TrainingSet.TaskType.choices,
        model_types=TrainingRun.ModelType.choices,
        status_filter=status_filter,
        level_filter=level_filter,
        active_tab=request.GET.get('tab', 'images'),
    ))


def _api_base():
    return reverse('training-set-list').rsplit('sets/', 1)[0]


def _editor_context(image):
    return dict(image=image, training_set=image.training_set, api_base=_api_base(),
                status_choices_json=json.dumps(TrainingImage.Status.choices))


@training_view
def annotate_page(request, image_id):
    image = get_object_or_404(TrainingImage.objects.select_related('training_set'), pk=image_id)
    siblings = list(image.training_set.images.values_list('id', 'source_name', 'source_level', 'status'))
    ids = [s[0] for s in siblings]
    position = ids.index(image.pk)
    context = _editor_context(image)
    context.update(
        siblings=siblings,
        prev_id=ids[position - 1] if position > 0 else None,
        next_id=ids[position + 1] if position < len(ids) - 1 else None,
        position=position + 1,
        total=len(ids),
    )
    return render(request, 'training/annotate.html', context)


@training_view
def annotate_overlay(request, image_id):
    image = get_object_or_404(TrainingImage.objects.select_related('training_set'), pk=image_id)
    return render(request, 'training/annotate_overlay.html', _editor_context(image))


@training_view
def add_from_report(request, level, pk):
    # Errors are rendered into the modal with status 200: htmx does not swap error responses.
    def modal_error(message):
        return render(request, 'training/modal_error.html',
                      dict(error=message, modal_title='Cannot add to a training set', modal_size='modal-md'))

    if level not in LEVELS:
        return modal_error(f'Images of level "{level}" cannot be added to training sets.')
    try:
        source = services.get_source(level, pk)
    except services.TrainingDataError as err:
        return modal_error(str(err))

    error = None
    if request.method == 'POST':
        try:
            set_id = request.POST.get('training_set')
            if set_id == 'new':
                training_set = services.create_set(
                    name=request.POST.get('name', ''),
                    task_type=request.POST.get('task_type', TrainingSet.TaskType.DETECTION),
                    description='',
                    class_names=request.POST.get('classes', ''),
                    user=request.user,
                )
            else:
                training_set = get_object_or_404(TrainingSet, pk=set_id)
            image, _ = services.add_image_to_set(training_set, level, pk, user=request.user)
            response = render(request, 'training/annotate_overlay.html', _editor_context(image))
            response['HX-Trigger'] = 'trainingImageAdded'
            return response
        except services.TrainingDataError as err:
            error = str(err)
        except IntegrityError as err:
            logger.exception(err)
            error = 'Could not add the image, please retry.'
        # Re-render the modal body with the error and keep the modal open.
        response = render(request, 'training/add_from_report.html', _add_context(level, source, error, request.POST))
        response['HX-Retarget'] = '#modalShell'
        response['HX-Reswap'] = 'innerHTML'
        return response

    return render(request, 'training/add_from_report.html', _add_context(level, source, error, {}))


def _add_context(level, source, error, data):
    sets = annotate_set_counts(TrainingSet.objects.all())
    in_sets = set(TrainingImage.objects.filter(source_level=level, source_id=str(source.pk))
                  .values_list('training_set_id', flat=True))
    return dict(
        modal_title=f'Add {source.name} to a training set',
        modal_size='modal-md',
        level=level,
        source=source,
        sets=sets,
        in_sets=in_sets,
        error=error,
        data=data,
        task_types=TrainingSet.TaskType.choices,
        has_pixel_size=bool(source.pixel_size),
    )
