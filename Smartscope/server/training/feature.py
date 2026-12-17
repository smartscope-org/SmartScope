from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import Http404


def training_enabled() -> bool:
    return bool(getattr(settings, 'TRAINING_ANNOTATOR_FEATURE_FLAG', False))


def training_view(view):
    """Login required, and 404 while the feature flag is off."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not training_enabled():
            raise Http404()
        return view(request, *args, **kwargs)
    return login_required(wrapper, redirect_field_name='redirect_to')
