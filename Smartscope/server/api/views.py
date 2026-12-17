from pathlib import Path
from urllib.parse import urlencode
from django.http import HttpResponse
from django.conf import settings
from django.contrib.auth.models import User, Group
from django.contrib.auth import login, logout
from django.shortcuts import resolve_url
from django.shortcuts import redirect
from django.contrib.contenttypes.models import ContentType

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import permissions
from rest_framework.renderers import TemplateHTMLRenderer

from Smartscope.server.api.permissions import HasGroupPermission
from Smartscope.lib.image.smartscope_storage import SmartscopeStorage
from Smartscope.server.frontend.forms import *
from Smartscope.server.lib.worker_jobs import send_to_worker
from Smartscope.core.db_manipulations import update_target_selection, update_target_label, update_target_status
from Smartscope.core.main_commands import list_plugins, reload_plugins, list_protocols, reload_protocols
from Smartscope.core.protocols import load_protocol
from Smartscope.core.preprocessing_pipelines import load_preprocessing_pipeline
from Smartscope.core.navigation import NAVIGATION_STRATEGIES, load_navigation_strategy
from Smartscope.core.models import *
from .serializers import *


import jwt
import logging


logger = logging.getLogger(__name__)
# smartscopeServerLog = logging.getLogger('smartscope.server')

# class ScreeningSessionsListView(generics.ListAPIView):
#     queryset = ScreeningSession.objects.all()
#     serializer_class = SessionSerializer
#     filter_backends = [DjangoFilterBackend]
#     filterset_fields = ['session', 'group', 'date', 'microscope_id', 'detector_id']


# class AutoloaderGridListView(generics.ListAPIView):
#     queryset = AutoloaderGrid.objects.all()
#     serializer_class = AutoloaderGridSerializer
#     filter_backends = [DjangoFilterBackend]
#     filterset_fields = ['session_id', 'holeType', 'meshSize', 'meshMaterial', 'quality']


# class AtlasListView(generics.ListAPIView):
#     queryset = AtlasModel.objects.all()
#     serializer_class = AtlasSerializer
#     filter_backends = [DjangoFilterBackend]
#     filterset_fields = ['grid_id', 'grid_id__meshMaterial', 'grid_id__holeType', 'grid_id__meshSize', 'grid_id__quality']


# class SquareListView(generics.ListAPIView):
#     queryset = SquareModel.objects.all()
#     serializer_class = AtlasSerializer
#     filter_backends = [DjangoFilterBackend]
#     filterset_fields = ['grid_id', 'grid_id__meshMaterial', 'grid_id__holeType', 'grid_id__meshSize', 'grid_id__quality',
#                         'atlas_id', 'quality', ]


class SidepanelErrorItem:
    """Placeholder item rendered when a group/session no longer exists."""
    def __init__(self, message):
        self.pk = ""
        self.quality = None
        self.message = message.upper()

    def __str__(self):
        return self.message
    

class AlternateLoginView(APIView):
    permission_classes = [permissions.AllowAny]

    def get(self,request):
        encrypted_user = request.query_params.get('user')
        logger.debug(f"Encrypted user: {encrypted_user}")
        decrypted_user = jwt.decode(encrypted_user, settings.SECRET_KEY, algorithms=["HS256"])
        logger.debug(f"Decrypted user: {decrypted_user}")
        user = User.objects.filter(username=decrypted_user['username']).first()
        if user is None:
            return redirect(settings.ALTERNATE_LOGIN_URL + '/login/usernotfound')
        # if not user.is_authenticated:
        logger.debug(f"User {user} is not authenticated")
        if (expiry:=request.query_params.get('expiry',None)) is not None:
            logger.debug(f"Setting session expiry to {expiry}")
            request.session.set_expiry(int(expiry))
        login(request, user)
        return redirect(resolve_url(settings.LOGIN_REDIRECT_URL))
        
class AlternateLogoutView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self,request):
        logger.debug(f'Alternate Logout request received from {request.user}')
        logout(request)
        url = settings.ALTERNATE_LOGIN_URL + '/logoutcallback'
        logger.debug('Returning to ' + url)
        return redirect(url)



class AssingBisGroupsView(APIView):
    pass


class ConvertAWS(APIView):

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, format=None):
        """
        Return a list of all users.
        """
        storage = SmartscopeStorage()
        res = storage.url(request.query_params['key'])
        return Response(res)


class UpdateTargetsView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    _MODELS = {'holes': HoleModel,
               'squares': SquareModel}
    
    _KEYS = {'selected': update_target_selection,
             'status': update_target_status,
                'label': update_target_label}

    response = dict(success=False, error=None)

    def patch(self, request, format=None):
        data = request.data
        logger.debug(request.user)
        logger.debug(data)
        model = self._MODELS.get(data.pop('type'),False)
        function = self._KEYS.get(data.pop('key'),False)
        method = data.pop('method',None)
        if not model or not function:
            self.response['error'] = f'Model or method invalid.'
            return Response(self.response)
        objects_ids = data.pop('ids',[])
        function(model=model,objects_ids=objects_ids,value=data.pop('new_value'),method=method)
        # The update is saved: report it even if the map can't be redrawn for this display
        # (e.g. a curation label set while the map shows the SimSiam embeddings).
        response = dict(success=True)
        try:
            instance = model.objects.get(pk=objects_ids[0]).parent
            response = SvgSerializer(instance=instance, display_type=data.pop('display_type','classifiers'), method=method).data
            response['success'] = True
        except Exception as err:
            logger.exception(f"An error occured while updating the page. {err}")
        return Response(response)


class AddTargets(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, format=None):
        data = request.data
        microscope_id = ScreeningSession.objects.get(pk=data['session_id']).microscope_id
        logger.debug('Adding targets')
        try:
            out, err = send_to_worker(microscope_id.worker_hostname, microscope_id.executable,
                                      arguments=['add_single_targets', data['square_id'], ' '.join([f'{i[0]},{i[1]}' for i in data['targets']])], communicate=True, timeout=30)
            success = True
        except Exception as err:
            logger.exception(err)
            success = False
        logger.debug(out.decode("utf-8"))
        logger.debug(err.decode("utf-8"))
        response = dict(success=success, targets_added=len(data['targets']))
        return Response(response)


class SidePanel(APIView):
    permission_classes = [permissions.IsAuthenticated]
    renderer_classes = [TemplateHTMLRenderer]
    template_name = 'sidepanel.html'
    jsfunction = 'loadSidePanel'

    def get(self, request):
        logger.debug(request.query_params)
        group = request.query_params.get('group')
        session = request.query_params.get('session_id')
        own_flag = request.query_params.get('own_sessions', default='false') == 'true'
        user = request.user
        field = None

        if group is not None and (user.is_staff or user.groups.filter(pk=group).exists()):

            try:
                group_obj = Group.objects.get(pk=group)
            except Group.DoesNotExist:
                return Response(dict(
                    items=[SidepanelErrorItem("Elements not found")],
                    nextsection=None,
                    field="error",
                    jsfunction="noop",
                ))
            
            if own_flag:
                sessions = ScreeningSession.objects.filter(user=user.username, group=group_obj)
            else:
                sessions = ScreeningSession.objects.filter(group=group_obj)
                  
            st = request.query_params.getlist('sample_type_tag')
            pr = request.query_params.getlist('project_tag')
            ct_st = ContentType.objects.get_for_model(SampleTypeTag)
            for pk in st:
                sessions = sessions.filter(autoloadergrid__taggrid__content_type=ct_st, autoloadergrid__taggrid__object_id=pk)
            ct_pr = ContentType.objects.get_for_model(ProjectTag)
            for pk in pr:
                sessions = sessions.filter(autoloadergrid__taggrid__content_type=ct_pr, autoloadergrid__taggrid__object_id=pk)
            if st or pr:
                sessions = sessions.distinct()
                  
            items = list(sessions.order_by('-creation_time'))
            items.sort(key=lambda x: x.creation_time, reverse=True)
            nextsection = 'sidebarGrids'
            field = 'session_id'
            self.jsfunction = "loadSession"

        if session is not None:

            try:
                session_obj = ScreeningSession.objects.get(pk=session)
            except ScreeningSession.DoesNotExist:
                return Response(dict(
                    items=[SidepanelErrorItem("Elements not found")],
                    nextsection=None,
                    field="error",
                    jsfunction="noop",
                ))
            
            if user.is_staff or user.groups.filter(name=session_obj.group).exists():
                grids = AutoloaderGrid.objects.filter(session_id=session_obj)
                st = request.query_params.getlist('sample_type_tag')
                pr = request.query_params.getlist('project_tag')
                ct_st = ContentType.objects.get_for_model(SampleTypeTag)
                for pk in st:
                    grids = grids.filter(taggrid__content_type=ct_st, taggrid__object_id=pk)
                ct_pr = ContentType.objects.get_for_model(ProjectTag) 
                for pk in pr:
                    grids = grids.filter(taggrid__content_type=ct_pr, taggrid__object_id=pk)
                if st or pr:
                    grids = grids.distinct()
                    
                items = list(grids.order_by('position'))
                nextsection = None
                field = 'grid_id'
                self.jsfunction = "loadReport"

        if field is None:
            if user.is_staff:
                items = Group.objects.all().exclude(name='viewer_only')
            else:
                items = list(user.groups.all().exclude(name='viewer_only'))
            nextsection = 'sidebarSessions'
            field = 'group'

        for item in items:
            if not hasattr(item, 'quality') or item.quality is None:
                item.quality = ''

        return Response(dict(items=items, nextsection=nextsection, field=field, jsfunction=self.jsfunction))


class SessionRun(APIView):
    permission_classes = [permissions.IsAuthenticated, HasGroupPermission]
    renderer_classes = [TemplateHTMLRenderer]
    template_name = 'autoscreenViewer/session_page.html'

    def get(self, request):
        session_id = request.query_params.get('session_id')
        try:
            session = ScreeningSession.objects.get(pk=session_id)
            cur_session = session.microscope_id.currentSession
            cur_session_url = None
            if cur_session and cur_session.pk != session.pk:            
                cur_session_url = session_url(cur_session)
        except ScreeningSession.DoesNotExist:
            return Response(
                {"not_found": True, "message": "Sesion not found."},
                template_name='session_not_found.html',
            )
        return Response({'session': session, 'cur_session_url': cur_session_url, 'useMicroscope': settings.USE_MICROSCOPE})


class ReportPanel(APIView):
    permission_classes = [permissions.IsAuthenticated]
    renderer_classes = [TemplateHTMLRenderer]
    template_name = 'report.html'

    def get(self, request):
        # smartscopeServerLog.info(request.query_params)
        grid_id = request.query_params.get('grid_id')
        try:
            grid = AutoloaderGrid.objects.get(grid_id=grid_id)
        except:
            return Response(
                {"not_found": True, "message": "This grid no longer exists."},
                template_name='report_not_found.html',
            )
        user = request.user
        user_groups = list(user.groups.values_list('pk', flat=True))
        group = grid.session_id.group
        logger.debug(f"Group={group.pk}, {user_groups}")

        if not os.path.isdir(grid.directory):
            return Response(
                            {"not_found": True, "message": "No data for this grid exists."},
                            template_name='report_not_found.html',
                        )
        elif user.is_staff or group.pk in user_groups:
            context = dict()
            context['grid'] = grid
            context['tagsFeatureFlag'] = settings.TAGS_FEATURE_FLAG
            protocol = load_protocol(file=grid.protocol)
            context['protocol'] = protocol.name
            pipeline_data = load_preprocessing_pipeline(Path(grid.directory, 'preprocessing.json'))
            context['pipeline'] = PREPROCESSING_PIPELINE_FACTORY[pipeline_data.pipeline].verbose_name
            strategy_name = load_navigation_strategy(Path(grid.directory, 'navigation.json'))
            context['navigation_strategy'] = getattr(NAVIGATION_STRATEGIES[strategy_name], 'verbose_name', strategy_name)
            context['useMicroscope'] = settings.USE_MICROSCOPE
            try:
                context['atlas_id'] = context['grid'].atlasmodel_set.all().first().atlas_id
            except:
                context['atlas_id'] = None
            # self.directory = context['grid'].directory

            return Response(context, content_type='html')
        else:
            return Response(
                            {"not_found": True, "message": f'Sorry, {user} is not allowed to view this content.'},
                            template_name='report_not_found.html',
                        )

class PluginView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        logger.debug('PluginView')
        plugins = list_plugins()
        logger.debug(plugins)
        return Response(plugins.keys())

    def post(self, request):
        logger.debug('Reloading plugins')
        reload_plugins()
        return Response('Plugins reloaded')
    
class ProtocolView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, additional_message=''):
        logger.debug('PluginView')
        protocols = list_protocols()
        logger.debug(protocols)
        return Response([additional_message] + list(protocols.keys()))

    def post(self, request):
        logger.debug('Reloading plugins')
        reload_protocols()
        return self.get(request, 'Protocols reloaded')


def session_url(session):
    params = {'tab': 'session', 'session_id': session.session_id, 'group': session.group.id}
    return f"{reverse('browser')}?{urlencode(params)}"