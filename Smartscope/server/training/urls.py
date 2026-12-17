from django.urls import include, path
from rest_framework import routers

from . import api, views

router = routers.DefaultRouter()
router.register('sets', api.TrainingSetViewSet, basename='training-set')
router.register('classes', api.LabelClassViewSet, basename='training-class')
router.register('images', api.TrainingImageViewSet, basename='training-image')
router.register('runs', api.TrainingRunViewSet, basename='training-run')

urlpatterns = [
    path('', views.set_list, name='training-sets'),
    path('<int:set_id>/', views.set_detail, name='training-set-detail'),
    path('image/<int:image_id>/annotate/', views.annotate_page, name='training-annotate'),
    path('annotate-overlay/<int:image_id>/', views.annotate_overlay, name='training-annotate-overlay'),
    path('add-from-report/<str:level>/<str:pk>/', views.add_from_report, name='training-add-from-report'),
    path('api/', include(router.urls)),
]
