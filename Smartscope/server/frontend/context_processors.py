from django.conf import settings  # import the settings file
from pathlib import Path

def get_version():
    # return the value you want as a dictionnary. you may add multiple values in there.
    return {'VERSION': Path('VERSION').read_text()}


def base_settings(request):
    # return the value you want as a dictionnary. you may add multiple values in there.
    return {'USE_MICROSCOPE': settings.USE_MICROSCOPE,} | get_version()


def sso(request):
    if not settings.SSO_ENABLED:
        return {"sso_apps": []}
    from allauth.socialaccount.adapter import get_adapter
    return {"sso_apps": get_adapter().list_apps(request)} 
