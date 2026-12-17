from django.contrib import admin

from .models import Annotation, LabelClass, TrainingImage, TrainingRun, TrainingSet


class LabelClassInline(admin.TabularInline):
    model = LabelClass
    extra = 0


@admin.register(TrainingSet)
class TrainingSetAdmin(admin.ModelAdmin):
    list_display = ('name', 'task_type', 'created_by', 'updated_at')
    inlines = [LabelClassInline]


@admin.register(TrainingImage)
class TrainingImageAdmin(admin.ModelAdmin):
    list_display = ('id', 'training_set', 'source_level', 'source_name', 'status', 'added_at')
    list_filter = ('training_set', 'source_level', 'status')


admin.site.register(Annotation)
admin.site.register(TrainingRun)
