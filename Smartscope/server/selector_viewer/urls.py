from django.urls import path

from . import views

urlpatterns = [
    path('plotly-<str:version>.js', views.plotly_js, name='plotly_js'),
    path('<grid_id>/<selector>/<maglevel>', views.selector_view, name='selector_view'),
    path('<grid_id>/<selector>/save/', views.save_selector_limits, name='save_selector_limits'),
    path('api/<grid_id>/<selector>/save/', views.save_selector_limits_json, name='save_selector_limits_json'),
    path('api/<grid_id>/<selector>/<maglevel>/', views.get_selector_limits, name='get_selector_limits'),
]
