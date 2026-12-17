from django.apps import AppConfig


class TrainingConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'Smartscope.server.training'
    label = 'training'
    verbose_name = 'Training sets'
