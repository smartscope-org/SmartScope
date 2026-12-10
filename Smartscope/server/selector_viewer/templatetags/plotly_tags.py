from django import template
from django.urls import reverse
from plotly.offline import get_plotlyjs_version

register = template.Library()


@register.simple_tag
def plotly_js_url():
    """URL of the cached plotly.js bundle matching the installed plotly.py (see views.plotly_js)."""
    return reverse('plotly_js', kwargs={'version': get_plotlyjs_version()})
