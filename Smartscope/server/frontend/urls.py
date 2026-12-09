from django.urls import path, re_path
from django.conf.urls.static import static
from django.conf import settings
from django.views.static import serve
from django.views.generic import RedirectView


from .views import views, tags, long_actions

urlpatterns = [
    path('', RedirectView.as_view(url='browse/'), name=''),
    path('browse/', views.AutoScreenViewer.as_view(), name='browser'),
    path('evaluatemicrographs/', views.EvaluateMicrographs.as_view(), name='evaluatemicrographs'),
    path('multishot/', views.MultiShotView.as_view(),name='setMultishot'),
    path('multishot/previous/', views.multishotPreviousSessions, name='multishotPreviousSessions'),
    # path('multishot/<grid_id>', views.MultiShotView.as_view(),name='setMultishot'),
    path('protocol/<grid_id>',views.ProtocolView.as_view(), name='protocol'),
    path('microscopes/status/', views.MicroscopeStatus.as_view(), name='microscopeStatus'),
    path('microscopes/live/<grid_id>/', views.microscopeLiveView, name='microscopeLiveView'),
    path('microscopes/live/<grid_id>/<name>', views.microscopeLiveFrame, name='microscopeLiveFrame'),
    path('collectionparams/<grid_id>', views.CollectionParams.as_view(), name='collectionParams'),
    path('preprocessing/',views.PreprocessingPipeline.as_view(),name='preprocessingPipeline'),
    path('preprocessing/getpipeline/',views.PreprocessingPipeline().get_pipeline,name='getPreprocessingPipeline'),
    path('preprocessing/<grid_id>',views.PreprocessingPipeline().get_grid_pipeline,name='getGridPreprocessingPipeline'),
    path('preprocessing/setpipeline/<pipeline>/',views.PreprocessingPipeline().set_pipeline,kwargs={'grid_id': ''},name='setPreprocessingPipeline'),
    path('preprocessing/setpipeline/<pipeline>/<grid_id>',views.PreprocessingPipeline().set_pipeline,name='setPreprocessingPipeline'),
    path('preprocessing/<grid_id>/start',views.PreprocessingPipeline().start,name='startPreprocessingPipeline'),
    path('preprocessing/<grid_id>/stop',views.PreprocessingPipeline().stop,name='stopPreprocessingPipeline'),
    path('navigation/',views.NavigationStrategyView.as_view(),name='navigationStrategy'),
    path('navigation/getstrategy/',views.NavigationStrategyView().get_strategy,name='getNavigationStrategy'),
    path('navigation/<grid_id>',views.NavigationStrategyView().get_grid_strategy,name='getGridNavigationStrategy'),
    path('navigation/setstrategy/<strategy>/',views.NavigationStrategyView().set_strategy,kwargs={'grid_id': ''},name='setNavigationStrategy'),
    path('navigation/setstrategy/<strategy>/<grid_id>',views.NavigationStrategyView().set_strategy,name='setNavigationStrategy'),
    path('collectionstats/<grid_id>/',views.CollectionStatsView.as_view(),name='collectionStats'),
    path('gallery/<grid_id>/',views.GalleryView.as_view(),name='collectionGallery'),
    path('targethistory/<grid_id>/',views.targetHistory,name='targetHistory'),
    path('tags/<grid_id>/',tags.tag_manager,name='tagsManager'),
    path('tags/addsampletypetag/<grid_id>/',tags.add_sample_type_tag,name='addSampleTypeTag'),
    path('tags/addprojecttag/<grid_id>/', tags.add_project_tag, name='addProjectTag'),
    path('tags/createprojecttag/<grid_id>/', tags.create_project_tag, name='createProjectTag'),
    path('tags/deleteprojecttag/<grid_id>/', tags.delete_project_tag, name='deleteProjectTag'),
    path('tags/searchtags/<tag_type>/',tags.search_tags,name='searchTags'),
    path('tags/removetag/<object_id>/',tags.remove_tag_from_grid,name='removeTagFromGrid'),
    path('longactions/start_job/', long_actions.start_job, name='start_long_action_job'),
    path('longactions/regroup_bis_select/<grid_id>/', long_actions.regroup_bis_and_select_htmx, name='regroup_bis_select_job'),
    path('longactions/regroup_bis_select/<grid_id>/<square_id>/', long_actions.regroup_bis_and_select_htmx, name='regroup_bis_select_job'),
    path('longactions/extend_lattice_global/<grid_id>/', long_actions.extend_lattice_global_htmx, name='extend_lattice_global_job'),
]
if settings.USE_MICROSCOPE:
    urlpatterns += [
        path('run/', RedirectView.as_view(url='setup/'), name='run'),
        path('run/setup/', views.AutoScreenSetup.as_view(), name='setup_autoscreen'),
        path('run/setup/getusers/', views.getUsersInGroup, name='getUsersInGroup'),
        path('run/setup/getdetectors/', views.getMicroscopeDetectors, name='getMicroscopeDetectors'),
        path('run/setup/getpresetnames/', views.getSetsNames, name='getSetsNames'),
        path('run/setup/getcollectionparamsform/', views.getCollectionParamsForm, name='getCollectionParamsForm'),
    ]
