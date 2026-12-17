import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image
from rest_framework.test import APIClient

from . import services
from .models import Annotation, LabelClass, TrainingImage, TrainingSet


def make_image(training_set, **kwargs):
    defaults = dict(source_level='square', source_id='sq1', source_name='square_1', image_path='/nonexistent.png',
                    width=512, height=512, shape_x=4096, shape_y=4096, pixel_size=100.0)
    defaults.update(kwargs)
    return TrainingImage.objects.create(training_set=training_set, **defaults)


@override_settings(TRAINING_ANNOTATOR_FEATURE_FLAG=True)
class TrainingTestBase(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('annotator', password='pw')
        self.client.force_login(self.user)
        self.api = APIClient()
        self.api.force_authenticate(self.user)
        self.set = services.create_set('holes', 'detection', class_names='good, bad', user=self.user)
        self.good, self.bad = self.set.classes.order_by('index')


class ModelTests(TrainingTestBase):
    def test_create_set_makes_classes_in_order(self):
        self.assertEqual([(c.index, c.name) for c in self.set.classes.all()], [(0, 'good'), (1, 'bad')])

    def test_create_set_defaults_to_one_class(self):
        s = services.create_set('other', 'segmentation')
        self.assertEqual(list(s.classes.values_list('name', flat=True)), ['target'])

    def test_duplicate_set_name_rejected(self):
        with self.assertRaises(services.TrainingDataError):
            services.create_set('holes', 'detection')

    def test_class_index_unique_per_set(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabelClass.objects.create(training_set=self.set, name='other', index=0)

    def test_image_source_unique_per_set(self):
        make_image(self.set)
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_image(self.set)


class AddImageTests(TrainingTestBase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        src = Path(self.tmp.name) / 'pngs' / 'square_1.png'
        src.parent.mkdir()
        Image.new('L', (300, 200)).save(src)
        self.source = SimpleNamespace(pk='sq1', name='square_1', png=src, is_aws=False, shape_x=2000, shape_y=3000,
                                      pixel_size=55.0, grid_id_id=None)
        self.root = Path(self.tmp.name) / 'training'

    def test_copies_file_and_is_idempotent(self):
        with override_settings(TRAINING_DATA_ROOT=str(self.root)), \
                mock.patch.object(services, 'get_source', return_value=self.source):
            image, created = services.add_image_to_set(self.set, 'square', 'sq1', user=self.user)
            again, created_again = services.add_image_to_set(self.set, 'square', 'sq1', user=self.user)
        self.assertTrue(created)
        self.assertFalse(created_again)
        self.assertEqual(image.pk, again.pk)
        self.assertEqual(Path(image.image_path), self.root / str(self.set.pk) / 'images' / 'square_sq1.png')
        self.assertTrue(Path(image.image_path).is_file())
        self.assertEqual((image.width, image.height, image.shape_x, image.shape_y, image.pixel_size),
                         (300, 200, 2000, 3000, 55.0))

    def test_aws_images_rejected(self):
        self.source.is_aws = True
        with mock.patch.object(services, 'get_source', return_value=self.source):
            with self.assertRaises(services.TrainingDataError):
                services.add_image_to_set(self.set, 'square', 'sq1')

    def test_delete_set_removes_folder(self):
        with override_settings(TRAINING_DATA_ROOT=str(self.root)), \
                mock.patch.object(services, 'get_source', return_value=self.source):
            services.add_image_to_set(self.set, 'square', 'sq1')
            folder = self.root / str(self.set.pk)
            self.assertTrue(folder.is_dir())
            services.delete_set(self.set)
        self.assertFalse(folder.exists())


class AnnotationApiTests(TrainingTestBase):
    def setUp(self):
        super().setUp()
        self.image = make_image(self.set)
        self.url = reverse('training-image-annotations', kwargs={'pk': self.image.pk})

    def test_put_replaces_annotations_and_round_trips(self):
        payload = [
            {'label_class': self.good.pk, 'kind': 'box', 'geometry': {'x': 0.1, 'y': 0.2, 'w': 0.3, 'h': 0.4}},
            {'label_class': self.bad.pk, 'kind': 'polygon', 'geometry': {'points': [[0, 0], [1, 0], [0.5, 1]]}},
        ]
        response = self.api.put(self.url, payload, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['status'], 'in_progress')
        response = self.api.put(self.url, payload[:1], format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Annotation.objects.filter(image=self.image).count(), 1)
        data = self.api.get(self.url).data
        self.assertEqual(data[0]['geometry'], {'x': 0.1, 'y': 0.2, 'w': 0.3, 'h': 0.4})

    def test_rejects_out_of_range_coordinates(self):
        payload = [{'label_class': self.good.pk, 'kind': 'box', 'geometry': {'x': 0.9, 'y': 0.2, 'w': 0.3, 'h': 0.4}}]
        self.assertEqual(self.api.put(self.url, payload, format='json').status_code, 400)
        payload = [{'label_class': self.good.pk, 'kind': 'polygon', 'geometry': {'points': [[0, 0], [1.5, 0], [0, 1]]}}]
        self.assertEqual(self.api.put(self.url, payload, format='json').status_code, 400)

    def test_rejects_class_from_another_set(self):
        other = services.create_set('other', 'detection')
        payload = [{'label_class': other.classes.first().pk, 'kind': 'box',
                    'geometry': {'x': 0.1, 'y': 0.1, 'w': 0.1, 'h': 0.1}}]
        self.assertEqual(self.api.put(self.url, payload, format='json').status_code, 400)
        self.assertFalse(Annotation.objects.exists())

    def test_cannot_delete_class_in_use(self):
        Annotation.objects.create(image=self.image, label_class=self.good, kind='box',
                                  geometry={'x': 0, 'y': 0, 'w': 0.1, 'h': 0.1})
        response = self.api.delete(reverse('training-class-detail', kwargs={'pk': self.good.pk}))
        self.assertEqual(response.status_code, 409)
        self.assertTrue(LabelClass.objects.filter(pk=self.good.pk).exists())
        response = self.api.delete(reverse('training-class-detail', kwargs={'pk': self.bad.pk}))
        self.assertEqual(response.status_code, 204)

    def test_run_is_recorded_as_pending(self):
        response = self.api.post(reverse('training-run-list'),
                                 {'training_set': self.set.pk, 'model_type': 'yolo', 'params': {'epochs': 5}},
                                 format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data['status'], 'pending')


class PageTests(TrainingTestBase):
    def test_pages_render(self):
        image = make_image(self.set)
        for url in (reverse('training-sets'), reverse('training-set-detail', kwargs={'set_id': self.set.pk}),
                    reverse('training-annotate', kwargs={'image_id': image.pk}),
                    reverse('training-annotate-overlay', kwargs={'image_id': image.pk})):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)

    def test_create_set_from_list_page(self):
        response = self.client.post(reverse('training-sets'),
                                    {'name': 'new', 'task_type': 'segmentation', 'classes': 'ice'})
        new = TrainingSet.objects.get(name='new')
        self.assertRedirects(response, reverse('training-set-detail', kwargs={'set_id': new.pk}))

    @override_settings(TRAINING_ANNOTATOR_FEATURE_FLAG=False)
    def test_hidden_when_flag_off(self):
        self.assertEqual(self.client.get(reverse('training-sets')).status_code, 404)
        self.assertEqual(self.api.get(reverse('training-set-list')).status_code, 404)
