import logging
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from allauth.account.adapter import DefaultAccountAdapter
from allauth.socialaccount.models import SocialAccount, SocialLogin
from django.contrib.auth import get_user_model
from django.http import HttpRequest
from django.contrib.auth.models import Group

logger = logging.getLogger(__name__)

class SSOAdapter(DefaultSocialAccountAdapter):

    def populate_user(self, request: HttpRequest, sociallogin: SocialLogin, data):
        logger.warning("SSO claims: %s", sociallogin.account.extra_data)
        # new users: set username from the claim
        user = super().populate_user(request, sociallogin, data)
        username = self._username(sociallogin)
        if username:
            user.username = username
        return user

    def pre_social_login(self, request: HttpRequest, sociallogin: SocialLogin):
        super().pre_social_login(request, sociallogin)
        request.session["sso_provider"] = sociallogin.account.provider
        # Check if social account exist for the user. User can be registred before SSO has been implemented
        if not sociallogin.is_existing:
            self._link_existing_user(request, sociallogin)
        self._sync_staff(sociallogin)
        if sociallogin.user.pk:
            self._staff_groups_assign(sociallogin.user)

    def save_user(self, request: HttpRequest, sociallogin: SocialLogin, form=None):
        user = super().save_user(request, sociallogin, form)
        self._staff_groups_assign(user)
        return user

    def is_open_for_signup(self, request, sociallogin):
        return True

    def _custom_settings(self, sociallogin: SocialLogin):
        return sociallogin.account.get_provider().app.settings or {}

    def _claims(self, sociallogin: SocialLogin) -> dict:
        connect_data = sociallogin.account.extra_data or {}
        if "id_token" in connect_data or "userinfo" in connect_data:
            return {**(connect_data.get("userinfo") or {}), **(connect_data.get("id_token") or {})}
        return connect_data

    def _username(self, sociallogin: SocialLogin):
        custom_settings = self._custom_settings(sociallogin)
        claim = custom_settings.get("match_by_name", "preferred_username")
        connect_data = self._claims(sociallogin)
        name_value = connect_data.get(claim) or sociallogin.user.email or ""
        return name_value.split("@")[0].lower()

    def _link_existing_user(self, request: HttpRequest, sociallogin: SocialLogin):
        username = self._username(sociallogin)
        logger.warning("SSO link: username=%r", username)
        if not username:
            return
        user = get_user_model().objects.filter(username__iexact=username).first()
        # if user existed before but not registered with social account - do it. otherwise user will be 
        # registered on signup
        if user:
            sociallogin.connect(request, user)
            
    def _sync_staff(self, sociallogin: SocialLogin):
        custom_settings = self._custom_settings(sociallogin)
        claim = custom_settings.get("roles_claim")
        # if provider doesn't send 'group' attribute or similar, just assign it in the admin portal
        if not claim:
            return                               
        user = sociallogin.user
        # never touch admin user
        if user.is_superuser:
            return
        roles = self._claims(sociallogin).get(claim) or []
        is_staff = bool(set(roles) & set(custom_settings.get("staff_roles", [])))
        if user.is_staff != is_staff:
            user.is_staff = is_staff
            # update for existing user, otherwise user going to be saved on the next step
            if user.pk:
                user.save(update_fields=["is_staff"])

    def _staff_groups_assign(self, user):
        if user.is_staff:
            user.groups.add(*Group.objects.all())


class NoSignupAccountAdapter(DefaultAccountAdapter):
    def is_open_for_signup(self, request):
        return False