import logging
import shutil
from pathlib import Path

from django.conf import settings
from django.db import transaction
from PIL import Image

from .models import LabelClass, TrainingImage, TrainingSet

logger = logging.getLogger(__name__)


class TrainingDataError(Exception):
    """A problem the user can act on; its message is shown in the UI."""


CLASS_COLORS = ['#0d6efd', '#dc3545', '#198754', '#fd7e14', '#6f42c1', '#20c997', '#ffc107', '#d63384',
                 '#0dcaf0', '#6c757d']


def next_class_color(index: int) -> str:
    return CLASS_COLORS[index % len(CLASS_COLORS)]


@transaction.atomic
def create_set(name: str, task_type: str, description: str = '', class_names: str | list = '', user=None) -> TrainingSet:
    """Create a set with its classes. class_names is a list or a comma separated string."""
    name = name.strip()
    if not name:
        raise TrainingDataError('A training set needs a name')
    if TrainingSet.objects.filter(name=name).exists():
        raise TrainingDataError(f'A training set named "{name}" already exists')
    if task_type not in TrainingSet.TaskType.values:
        raise TrainingDataError(f'Unknown task type "{task_type}"')
    if isinstance(class_names, str):
        class_names = class_names.split(',')
    names = []
    for class_name in (c.strip() for c in class_names):
        if class_name and class_name not in names:
            names.append(class_name)
    if not names:
        names = ['target']
    training_set = TrainingSet.objects.create(
        name=name, task_type=task_type, description=description.strip(),
        created_by=user if user is not None and user.is_authenticated else None)
    LabelClass.objects.bulk_create([
        LabelClass(training_set=training_set, name=class_name, index=i, color=next_class_color(i))
        for i, class_name in enumerate(names)])
    return training_set


def level_model(level: str):
    from Smartscope.core.models import AtlasModel, HoleModel, SquareModel
    models = {'atlas': AtlasModel, 'square': SquareModel, 'hole': HoleModel}
    if level not in models:
        raise TrainingDataError(f'Unsupported image level "{level}"')
    return models[level]


def get_source(level: str, pk: str):
    model = level_model(level)
    try:
        return model.objects.get(pk=pk)
    except model.DoesNotExist:
        raise TrainingDataError(f'No {level} with id {pk}')


def training_root() -> Path:
    return Path(settings.TRAINING_DATA_ROOT)


def set_directory(training_set: TrainingSet) -> Path:
    return training_root() / str(training_set.pk)


def add_image_to_set(training_set: TrainingSet, level: str, pk: str, user=None) -> tuple[TrainingImage, bool]:
    """Copy the source image into the set and record it. Returns (image, created)."""
    existing = TrainingImage.objects.filter(training_set=training_set, source_level=level, source_id=str(pk)).first()
    if existing is not None:
        return existing, False

    obj = get_source(level, pk)
    if obj.is_aws:
        raise TrainingDataError('Images on remote (AWS) storage cannot be added to training sets yet')
    src = Path(str(obj.png))
    if not src.is_file():
        raise TrainingDataError(f'Image file not found for {obj.name}')
    if not obj.shape_x or not obj.shape_y:
        raise TrainingDataError(f'{obj.name} has no image dimensions recorded')

    dest_dir = set_directory(training_set) / 'images'
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f'{level}_{obj.pk}{src.suffix}'
    shutil.copy2(src, dest)
    with Image.open(dest) as img:
        width, height = img.size

    try:
        with transaction.atomic():
            image = TrainingImage.objects.create(
                training_set=training_set,
                source_level=level,
                source_id=str(obj.pk),
                source_name=obj.name,
                grid_id=obj.grid_id_id,
                image_path=str(dest),
                width=width,
                height=height,
                shape_x=obj.shape_x,
                shape_y=obj.shape_y,
                pixel_size=obj.pixel_size,
                added_by=user if user is not None and user.is_authenticated else None,
            )
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    training_set.save(update_fields=['updated_at'])
    logger.info(f'Added {level} {obj.pk} to training set {training_set}')
    return image, True


def delete_image(image: TrainingImage):
    path = Path(image.image_path)
    image.delete()
    if path.is_relative_to(training_root()):
        path.unlink(missing_ok=True)


def delete_set(training_set: TrainingSet):
    directory = set_directory(training_set)
    training_set.delete()
    if directory.is_dir() and directory.parent == training_root():
        shutil.rmtree(directory, ignore_errors=True)


def _classifier_label(target, method_name):
    label = target.classifiers.filter(method_name=method_name).values_list('label', flat=True).first()
    if label is None:
        label = target.classifiers.filter(method_name='Micrographs curation').values_list('label', flat=True).first()
    return label


def import_detections(image: TrainingImage) -> list[dict]:
    """Targets found on the source image, as normalized boxes.

    Mirrors core/utils/training_data.py: the box is the finder position +- the target radius.
    Targets without a radius (high-mag targets on a hole image) are returned with w = h = None,
    so the editor sizes them with the fixed-box size.
    """
    obj = get_source(image.source_level, image.source_id)
    targets = obj.targets
    width_px, height_px = image.shape_y, image.shape_x
    detections = []
    for target in targets:
        finder = target.finders.first()
        if finder is None:
            continue
        radius = getattr(target, 'radius', None)
        cx, cy = finder.x / width_px, finder.y / height_px
        if radius:
            w, h = 2 * radius / width_px, 2 * radius / height_px
            x, y = max(cx - w / 2, 0), max(cy - h / 2, 0)
            w, h = min(w, 1 - x), min(h, 1 - y)
        else:
            x, y, w, h = cx, cy, None, None
        detections.append(dict(
            target=str(target.pk),
            x=x, y=y, w=w, h=h,
            centered=radius is None or radius == 0,
            label=_classifier_label(target, finder.method_name),
        ))
    return detections
