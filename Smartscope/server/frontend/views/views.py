import os
import json
import subprocess as sub
import psutil
from datetime import datetime
from pathlib import Path
import logging
from urllib.parse import urlencode
import plotly.graph_objs as go


from django.shortcuts import render
from django.contrib.auth import logout, authenticate, login
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.decorators import login_required
from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse, HttpResponse
from django.template.response import TemplateResponse
from django.views.generic import TemplateView
from django.shortcuts import redirect
from django.utils.timezone import now

from ..forms import *
from Smartscope.core.db_manipulations import viewer_only
from Smartscope.core.utils.plot_utils import plot_histogram
from Smartscope.core.utils.file_manipulations import read_file
from Smartscope.core.stats import get_hole_count
from Smartscope.core.protocols import get_or_set_protocol
from Smartscope.core.grid.grid_io import GridIO
from Smartscope.lib.record_params import RecordParams
from Smartscope.lib.multishot import set_shots_per_hole
from Smartscope.core.grid.run_hole import RunHole
from Smartscope.core.cache import save_json_from_cache
from Smartscope.core.protocols import load_protocol, set_protocol
from Smartscope.core.preprocessing_pipelines import PREPROCESSING_PIPELINE_FACTORY, load_preprocessing_pipeline
from Smartscope.core.pipelines import PreprocessingPipelineCmd
from Smartscope.core.navigation import NAVIGATION_STRATEGIES, load_navigation_strategy
from Smartscope.server.service.collection_params import update_collection_params, update_grid
from Smartscope.server.service.multishot_presets import previous_session_params
from Smartscope.core.settings.worker import COLLECTION_PARAMETERS, DEFAULT_PREPROCESSING_PIPELINE, NEXTPYP_PREPROCESSING_PIPELINE
from Smartscope.lib.Datatypes.base_collection_params import Property

from Smartscope.core.models.grid import AutoloaderGrid
from Smartscope.core.models.grid_collection_params import GridCollectionParams
from Smartscope.core.models.screening_session import ScreeningSession
from Smartscope.core.target_history import TargetHistory
from Smartscope.core.utils.ws_channel_layer_msg import broadcast_session_status


logger =logging.getLogger(__name__)

# Field prefix for the preprocessing pipeline subform embedded in the run setup form.
PREPROCESS_PREFIX = 'preprocess'

def signup(request):
    if request.method == 'POST':
        form = UserCreateForm(request.POST)
        if form.is_valid():
            form.save()
            username = form.cleaned_data.get('username')
            raw_password = form.cleaned_data.get('password1')
            user = authenticate(username=username, password=raw_password)
            login(request, user)
            return redirect('/grid_inventory/grid_selection')
    else:
        form = UserCreateForm()
    return render(request, 'grid_inventory/signup.html', {'form': form})


def logout_view(request):
    logout(request)
    return redirect('%s?next=%s' % (settings.LOGIN_URL, request.path))


class AutoScreenViewer(LoginRequiredMixin, TemplateView):
    template_name = "autoscreenViewer/auto_screen_viewer.html"
    login_url = '/login'
    redirect_field_name = 'redirect_to'

    def get_context_data(self, **kwargs):
          context = super().get_context_data(**kwargs)
          from Smartscope.core.models.tags import SampleTypeTag, ProjectTag
          context['sample_type_tags'] = SampleTypeTag.objects.all()
          context['project_tags'] = ProjectTag.objects.filter(
              group_name__in=self.request.user.groups.values_list('name', flat=True))
          return context

class AutoScreenSetup(LoginRequiredMixin, TemplateView):
    template_name = "smartscopeSetup/run_setup.html"
    login_url = '/login'
    redirect_field_name = 'redirect_to'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if not 'form_general' in kwargs.keys():
            form_general = ScreeningSessionForm()
            form_params = GridCollectionParamsForm()
            extra_params, _ = COLLECTION_PARAMETERS.get_collection_params("")
            form_params = form_auxiliary_update(form_params, extra_params)
            form_preprocess = PreprocessingPipelineIDForm()
            form_navigation = NavigationStrategyIDForm()
        else:
            form_general = kwargs['form_general']
            form_params = kwargs['form_params']
            form_preprocess = kwargs['form_preprocess']
            form_navigation = kwargs['form_navigation']

        grids = []
        form = AutoloaderGridForm(prefix=1)
        form.fields['position'].initial = 1

        grids.append(form)

        context = dict(form_general=form_general, form_params=form_params,form_preprocess=form_preprocess, form_navigation=form_navigation, grids=grids,
                       preprocess_extra=kwargs.get('preprocess_extra'), navigation_extra=kwargs.get('navigation_extra'))
        sessions = ScreeningSession.objects.all().order_by('-date')[:10]
        context['sessions'] = sessions
        return context

    def post(self, request, **kwargs):
        is_viewer_only = viewer_only(self.request.user)
        form_general = ScreeningSessionForm(request.POST)
        form_params = GridCollectionParamsForm(request.POST)
        form_preprocess = PreprocessingPipelineIDForm(request.POST)
        form_navigation = NavigationStrategyIDForm(request.POST)
        preprocess_extra, pipeline_json, preprocess_ok = self._get_preprocessing(request, form_preprocess)
        navigation_extra, navigation_json, navigation_ok = self._get_navigation(request, form_navigation)
        if not is_viewer_only:
            num_grids = set([k.split('-')[0] for k in request.POST.keys() if k.split('-')[0].isnumeric()])
            if form_general.is_valid() and form_params.is_valid() and preprocess_ok and navigation_ok:
                mode = form_general.cleaned_data.pop('mode','screening')
                preset = form_general.cleaned_data.pop('preset', '')
                session, created = ScreeningSession.objects.get_or_create(
                    **form_general.cleaned_data,
                    date=datetime.today().strftime('%Y%m%d')
                )
                if created:
                    write_sessionSetupFile(session)
                    logger.debug(f'{session} newly created')

                # multishot = form_params.cleaned_data.pop('multishot_per_hole')
                multishot_per_hole_id = form_params.cleaned_data.pop('multishot_per_hole_id')
                params, created = GridCollectionParams.objects.get_or_create(**form_params.cleaned_data)
                if created:
                    logger.debug(f'{params} newly created')

                for i in num_grids:
                    form = AutoloaderGridForm(request.POST, prefix=i)
                    if form.is_valid():
                        if form.cleaned_data['name'] != '':
                            protocol = form.cleaned_data.pop('protocol')
                            grid, created = AutoloaderGrid.objects.get_or_create(
                                **form.cleaned_data, session_id=session, params_id=params)
                            
                            if created:
                                logger.debug(f'{grid} newly created, creating directories')
                                GridIO.create_grid_directories(grid.directory)
                            else:
                                logger.debug(f'{grid} exists')
                            logger.debug(f'Setting protocol {protocol} for {grid}')
                            get_or_set_protocol(grid,protocol)
                            if params.multishot_per_hole:
                                save_json_from_cache(multishot_per_hole_id, grid.directory,'multishot')
                            if pipeline_json is not None:
                                Path(grid.directory, 'preprocessing.json').write_text(pipeline_json)
                            if navigation_json is not None:
                                Path(grid.directory, 'navigation.json').write_text(navigation_json)

                sess_params = urlencode({'group': session.group.id, 'tab': 'session', 'session_id': session.session_id})
                return redirect(f"{reverse('browser')}?{sess_params}")

        context = self.get_context_data(form_general=form_general, form_params=form_params, form_preprocess=form_preprocess,
                                        form_navigation=form_navigation, preprocess_extra=preprocess_extra, navigation_extra=navigation_extra)
        return render(request, self.template_name, context)

    @staticmethod
    def _get_preprocessing(request, form_preprocess):
        """Validate the inline preprocessing subform.

        Returns (extra_context, pipeline_json, is_valid). extra_context re-renders the open
        subform with the user's values/errors; pipeline_json is None when the default applies.
        """
        if not form_preprocess.is_valid() or not form_preprocess.cleaned_data.get('preprocessing_pipeline'):
            return None, None, form_preprocess.is_valid()
        pipeline = request.POST.get('pipeline', '')
        extra = dict(template='smartscopeSetup/preprocessing/preprocessing_pipeline.html',
                     form=SelectPeprocessingPipilelineForm(data={'pipeline': pipeline}))
        if pipeline not in PREPROCESSING_PIPELINE_FACTORY:
            return extra, None, False
        pipeline_obj = PREPROCESSING_PIPELINE_FACTORY[pipeline]
        pipeline_form = pipeline_obj.form(data=request.POST, prefix=PREPROCESS_PREFIX)
        extra.update(pipeline=pipeline, pipeline_form=pipeline_form, description=pipeline_obj.description)
        if not pipeline_form.is_valid():
            return extra, None, False
        pipeline_data = pipeline_obj.pipeline_data(pipeline_form.cleaned_data)
        return extra, pipeline_data.json(exclude={'cache_id'}), True

    @staticmethod
    def _get_navigation(request, form_navigation):
        """Validate the inline navigation strategy selector. Same return shape as _get_preprocessing."""
        if not form_navigation.is_valid() or not form_navigation.cleaned_data.get('navigation_strategy'):
            return None, None, form_navigation.is_valid()
        strategy = request.POST.get('strategy', '')
        extra = dict(template='smartscopeSetup/navigation/navigation_strategy.html',
                     form=SelectNavigationStrategyForm(data={'strategy': strategy}))
        if strategy not in NAVIGATION_STRATEGIES:
            return extra, None, False
        extra.update(strategy=strategy, description=getattr(NAVIGATION_STRATEGIES[strategy], 'description', ''))
        return extra, json.dumps({'strategy': strategy}), True


class AutoScreenRun(LoginRequiredMixin, TemplateView):
    template_name = "autoscreenViewer/auto_screen_viewer.html"
    login_url = '/login'
    redirect_field_name = 'redirect_to'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if 'session_id' in kwargs:
            self.session = ScreeningSession.objects.get(session_id=kwargs['session_id'])
            context['session'] = self.session
            try:
                process = Process.objects.get(session_id=self.session.session_id)
            except Process.DoesNotExist:
                process = None

        context['process'] = process


        sessions = ScreeningSession.objects.all().order_by('-date')[:10]
        context['sessions'] = sessions

        return context

    def post(self, request, **kwargs):
        context = self.get_context_data(**kwargs)
        proc = context['process']
        body = json.loads(request.body)
        if 'start' in body:
            logger.debug('starting process')
            pid = self.start_process()
            if proc is None:
                proc = Process(session_id=context['session'], PID=pid, status='Running')
            else:
                proc.PID = pid
                proc.status = 'Running'
            proc.save()
        return JsonResponse(dict(status='yay!'))

    def put(self, request, **kwargs):
        context = self.get_context_data(**kwargs)
        body = json.loads(request.body)
        if 'start' in body:
            logger.debug('Stop process')
            self.stop_process(context['process'])
            return JsonResponse(dict(status='yay!'))

        if 'pause' in body:
            pause_file = os.path.join(os.getenv('MOUNTLOC'), '.pause')
            if os.path.isfile(pause_file):
                os.remove(pause_file)
                return JsonResponse(dict(pause=False))
            else:
                open(pause_file, 'w').close()
                return JsonResponse(dict(pause=True))

        if 'continue' in body:
            value = body['continue']
            if value == 'next':
                open(os.path.join(os.getenv('MOUNTLOC'), 'next'), 'w').close()
            os.remove(os.path.join(os.getenv('MOUNTLOC'), 'paused'))
            return JsonResponse(dict(paused=value))

    def get(self, request, **kwargs):
        context = self.get_context_data(**kwargs)
        if 'getarg' in kwargs:
            if kwargs['getarg'] == 'logs':
                logger.debug('GOT REQUEST!')
                pause = os.path.isfile(os.path.join(os.getenv('MOUNTLOC'), '.pause'))
                paused = os.path.isfile(os.path.join(os.getenv('MOUNTLOC'), 'paused'))
                try:
                    out = read_file(self.working_dir, 'run.out')
                    err = read_file(self.working_dir, 'run.err')
                    queue = read_file(self.working_dir, 'queue.txt')
                except FileNotFoundError:
                    out = ''
                    err = ''
                    queue = ''

                return JsonResponse(dict(out=out, err=err, queue=queue, reload=context['reload'], pause=pause, paused=paused))

        return render(request, self.template_name, context)

    def start_process(self):
        logger.debug(' '.join(['nohup', 'python',
            os.path.join(settings.BASE_DIR, 'autoscreen.py'),
            self.session.session_id])
        )
        proc = sub.Popen(['nohup', 'python',
            os.path.join(settings.BASE_DIR, 'autoscreen.py'),
            self.session.session_id],
            stdin=None, stdout=None, stderr=None, preexec_fn=os.setpgrp)
        return proc.pid

    def stop_process(self, process):
        sub.run(['kill', str(process.PID)])
        process.status = 'Stopped'
        process.end_time = now()
        process.save()

    def check_status(self, process):
        to_reload = False
        try:
            proc = psutil.Process(process.PID)
        except psutil.NoSuchProcess:
            return False, to_reload
        is_running = proc.is_running()
        logger.debug('Is_running: ', is_running)
        logger.debug('status: ', proc.status())
        if len(self.read_file('run.err')) > 0 and is_running is False:
            process.status = 'Error'
            process.end_time = now()
            process.save()
            to_reload = True
        elif process.status == 'Running' and is_running is False:
            process.status = 'Finished'
            process.end_time = now()
            process.save()
            to_reload = True
        elif process.status == 'Running' and proc.status() == 'zombie':
            process.status = 'Killed'
            process.end_time = now()
            process.save()
            to_reload = True

        return is_running, to_reload


class EvaluateMicrographs(LoginRequiredMixin, TemplateView):
    template_name = "autoscreenViewer/micrograph_evaluation.html"
    login_url = '/login'
    redirect_field_name = 'redirect_to'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        context['quality_choices'] = HoleModel.QUALITY_CHOICES

        return context

    def get(self, request, *args, **kwargs):
        context = self.get_context_data(**kwargs)
        return render(request, self.template_name, context)

@login_required(login_url='/login')
def multishotPreviousSessions(request):
    """List distinct multishot parameters from recent sessions on the same detector (HTMX partial)."""
    template = 'smartscopeSetup/multishot/previous_sessions.html'
    detector_id = request.GET.get('detector_id') or None
    grid_id = request.GET.get('grid_id') or None
    if detector_id is None and grid_id is not None:
        grid = AutoloaderGrid.objects.filter(grid_id=grid_id).select_related('session_id').first()
        if grid is not None and grid.session_id is not None:
            detector_id = grid.session_id.detector_id_id
    if detector_id is None:
        return HttpResponse('<div class="text-secondary small">Select a detector first.</div>')
    try:
        rows = previous_session_params(detector_id)
    except Exception as err:
        logger.exception(err)
        return HttpResponse('<div class="text-danger small">Could not read previous sessions.</div>')
    for row in rows:
        row['params_json'] = json.dumps(row['params'])
    return render(request, template, {'rows': rows})


class MultiShotView(TemplateView):
    template_name = 'smartscopeSetup/multishot/multishot.html'
    results_template = 'smartscopeSetup/multishot/multishot_results.html'
    login_url = '/login'
    redirect_field_name = 'redirect_to'

    def get_context_data(self, grid_id, initials={}, **kwargs):
        context = super().get_context_data(**kwargs)
        context['form'] = SetMultiShotForm(initial=initials)
        context['current'] = None
        context['grid_id'] = grid_id
        if grid_id is not None:
            grid = AutoloaderGrid.objects.get(grid_id=grid_id)
            mutlishot_file = Path(grid.directory,'multishot.json')
            multishot = RunHole.load_multishot_from_file(mutlishot_file)
            if multishot:
                multishot.set_display()  # The plot is not saved in multishot.json, redraw it from the saved form data
                context['current'] = multishot
                context['form'] = SetMultiShotForm(initial=multishot.params.model_dump())
                logger.debug(f'MultiShotViewGrid with {grid_id}')
        return context
    
    def get(self,request, *args, **kwargs):
        grid_id = request.GET.get('grid_id')
        initials = {}
        if request.GET and grid_id is None:
            initials = request.GET
        context = self.get_context_data(grid_id=grid_id, initials=initials, **kwargs)
        logger.debug(f"Multishot initials {initials}, request query params {request.GET}")
        return render(request,self.template_name, context)
    
    def post(self, request, *args, **kwargs):
        try:
            form = SetMultiShotForm(request.POST)

            if form.is_valid(): 
                logger.debug(form.cleaned_data)
                params = RecordParams(**form.cleaned_data)
                max_efficiency = params.max_efficiency / 100
                results = []
                for n_shots in range(params.min_number_of_shots,params.max_number_of_shots+1):
                    shot = set_shots_per_hole(number_of_shots=n_shots,
                                                hole_size=params.hole_size,
                                                beam_size=params.beam_size_um,
                                                image_size=params.detector_size_um,
                                                min_efficiency=max_efficiency,
                                                tilt_angle=params.stage_tilt_angle,
                                                beam_shape=params.beam_shape,
                                                rotation_angle=params.rotation_angle)
                    if shot is None:
                        continue
                    shot.set_display(params)
                    cache.set(shot.cache_id,shot.model_dump_json(exclude={'cache_id'}),timeout=30*60)
                    results.append(shot) 
                logger.debug(results)
                context={'results':results} 
                return render(request,template_name=self.results_template,context=context)  
            
            return HttpResponse("<div>INVALID!</div>")
        except Exception as err:
            logger.exception(err)
            return HttpResponse(f"<div>{err}</div>")
        
class ProtocolView(TemplateView):
    template_name = "autoscreenViewer/protocol.html"

    def get_context_data(self, grid_id, **kwargs):
        context = super().get_context_data(**kwargs)
        grid= AutoloaderGrid.objects.get(pk=grid_id)
        protocol = load_protocol(file=grid.protocol)
        context['grid'] = grid
        context['protocol'] = protocol
        context['protocolDetails'] = yaml.dump(context['protocol'].dict())
        context['form'] = SelectProtocolForm(dict(protocol=protocol.name))
        context['modal_title'] = "Protocol Details"
        return context
    
    def get(self,request, grid_id, *args, **kwargs):
        context = self.get_context_data(grid_id, **kwargs)
        return render(request,self.template_name, context)    
    
    def post(self, request, grid_id, *args, **kwargs):
        context = self.get_context_data(grid_id, **kwargs)
        try:
            form = SelectProtocolForm(request.POST)
            if form.is_valid(): 
                logger.debug(form.cleaned_data)
                data=form.cleaned_data
                protocol = set_protocol(data['protocol'],context['grid'].protocol)
                context = self.get_context_data(grid_id, **kwargs)
                context['success'] = True
                response = render(request,self.template_name, context) 
                response["HX-Trigger"] = json.dumps({'protocolSelected': {'label': context['protocol'].name},})
                return response 
            return HttpResponse("<div>INVALID!</div>")
        except Exception as err:
            logger.exception(err)
            return HttpResponse(f"<div>{err}</div>")  
        
class MicroscopeStatus(TemplateView):
    template_name= "autoscreenViewer/microscopes_status.html"
    # template_full_name="autoscreenViewer/auto_screen_viewer.html"

    def get_context_data(self,*args, **kwargs):
        context = super().get_context_data(**kwargs)
        microscopes = Microscope.objects.all()
        context['microscopes'] = microscopes
        return context
    
    def get(self,request, *args, **kwargs):
        context = self.get_context_data(*args, **kwargs)
        # if request.headers.get('HX-Request'):
        #     return render(request, self.template_name, context)
        return render(request, self.template_name, context)
    

class CollectionParams(TemplateView):
    template_name= "smartscopeSetup/collection_parameters.html"
    template_form= "forms/formFieldsBase.html"
    template_form_extended= "forms/expand_form.html"

    def get_context_data(self, grid_id, **kwargs):
        context = dict()
        grid = AutoloaderGrid.objects.get(pk=grid_id)
        context['grid'] = grid
        context['gridform'] = AutoloaderGridReportForm(instance=grid)
        collection_params_form = GridCollectionParamsForm(
                                                            instance=grid.params_id, 
                                                            grid_id=grid.grid_id, 
                                                        )
        extra_params, _ = COLLECTION_PARAMETERS.get_collection_params(
                                                                        "", 
                                                                        detector_id=grid.session_id.detector_id, 
                                                                        mode=grid.collection_mode
                                                                    )
        # logger.debug(f"Collection parameters {extra_params}")
        context['gridCollectionParamsForm'] = form_auxiliary_update(collection_params_form, extra_params)
        context['values'] = json.dumps({'grid_id': grid_id})
        context['modal_title'] = "Collection Parameters"
        context['modal_size'] = "modal-xl"
        return context
    
    def get(self, request, grid_id, **kwargs):
        context = self.get_context_data(grid_id, **kwargs)
        return render(request, self.template_name, context)
    
    def post(self, request, grid_id):
        form_type = request.POST.get("form_type")
        if form_type == 'grid':
            form_params = AutoloaderGridReportForm(request.POST)
            template = self.template_form
            extra_context= {}
            
        elif form_type == 'collection_params':
            grid = AutoloaderGrid.objects.get(pk=grid_id)
            form_params = GridCollectionParamsForm(request.POST)
            extra_params, _ = COLLECTION_PARAMETERS.get_collection_params(
                                                                        "", 
                                                                        detector_id=grid.session_id.detector_id, 
                                                                        mode=grid.collection_mode
                                                                    )
            form_params = form_auxiliary_update(form_params, extra_params)
            template = self.template_form_extended
            extra_context = {
                        'trigger': 'multishot_per_hole',
                        'id': 'formParamsEdit',
                        'url': reverse('setMultishot'),
                        'values': json.dumps({'grid_id': grid_id})
                    }
            
        context = {
            'form': form_params,
            'row': True,
            'includeSubmitButton': True
            }
        if form_params.is_valid():
            data = form_params.cleaned_data
            result = self.update_params(request, data, grid_id, form_type)
            context.update({'success': result['success'], **extra_context})
        return render(request, template, context)
    
    def update_params(self, request, data, grid_id, form_type):
        # here the custom logic can be applied. If we want to call external app, call it here, otherwise 
        # use internal tool to make an update
        grid = AutoloaderGrid.objects.get(pk=grid_id)
        if form_type == 'collection_params':
            result = update_collection_params(grid, data)
        elif form_type == 'grid':
            result = update_grid(grid, data)
        return result

        # uri = f'/api/grids/{grid_id}/'  -- form_type == 'grid'
        # uri = f'/api/grids/{grid_id}/editcollectionparams/'  --  form_type == 'collection_params'
        # url = request.build_absolute_uri(uri)
        # data.pop('multishot_per_hole_id')
        # logger.debug(data)
        # response = requests.patch(
        #                             url, 
        #                             json=data, 
        #                             headers={
        #                                 'Content-Type': 'application/json',
        #                                 'Accept': 'application/json',
        #                                 'mode': 'same-origin',
        #                                 'X-CSRFToken': request.COOKIES.get('csrftoken', ''),
        #                             },
        #                             cookies=request.COOKIES,
        #                         )
        # logger.debug(response.ok)
        # return {'success': response.ok, 'data': response.json()}

    
class PreprocessingPipeline(TemplateView):
    template_name= "smartscopeSetup/preprocessing/preprocessing_pipeline.html"
    template_name_modal = "smartscopeSetup/preprocessing/preprocessing_pipeline_modal.html"

    def get(self,request, *args, **kwargs):
        context = self.get_context_data(**kwargs)
        return render(request,self.template_name, context)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['form'] = SelectPeprocessingPipilelineForm()
        return context
    
    def get_grid_context_data(self,grid_id):
        context = dict()
        grid = AutoloaderGrid.objects.get(pk=grid_id)
        pipeline_data = load_preprocessing_pipeline(Path(grid.directory, 'preprocessing.json'))
        pipeline = PREPROCESSING_PIPELINE_FACTORY[pipeline_data.pipeline]
        context['grid'] = grid
        context['form'] = SelectPeprocessingPipilelineForm(data={'pipeline':pipeline_data.pipeline})
        context['pipeline_form'] = pipeline.form(data=pipeline_data.kwargs)
        context['pipeline'] = pipeline_data.pipeline
        context['description'] = pipeline.description
        context['pipeline_data'] = pipeline_data
        context['modal_title'] = "Preprocessing Pipeline"
        return context

    def get_grid_pipeline(self, request, grid_id, success=False, **kwargs):
        context = self.get_grid_context_data(grid_id)
        context["success"] = success
        return render(request,self.template_name_modal, context)
    
    def get_pipeline(self, request, *args, **kwargs,):
        try:
            context = {}
            pipeline = request.GET.get('pipeline',None)
            initial = get_preprocess_default(pipeline)
            pipeline_obj = PREPROCESSING_PIPELINE_FACTORY[pipeline]
            logger.debug(pipeline)
            context['pipeline'] = pipeline
            context['description'] = pipeline_obj.description
            context['grid_id'] = request.GET.get('grid_id', None)
            prefix = None if context['grid_id'] else PREPROCESS_PREFIX
            context['form'] = pipeline_obj.form(initial=initial, prefix=prefix)
            return TemplateResponse(request=request,template="smartscopeSetup/preprocessing/preprocessing_pipeline_form.html",context=context)
        except Exception as err:
            logger.exception(err)
    
    def set_pipeline(self, request,pipeline, *args, grid_id=None, **kwargs):
        try:
            logger.debug(request.POST)
            pipeline_obj = PREPROCESSING_PIPELINE_FACTORY[pipeline]
            form = pipeline_obj.form(data=request.POST)
            logger.debug(f'Updating pipeline for {grid_id}')
            if form.is_valid():
                # initial = get_preprocess_default(pipeline)
                # logger.info(f"initial data {initial}")
                # full_data = initial | form.cleaned_data
                # logger.info(f"new input data {full_data}")
                pipeline_data = pipeline_obj.pipeline_data(form.cleaned_data)
                if not grid_id:
                    # Run setup submits the pipeline inline with the main form (RunSetup.post).
                    return HttpResponse(status=400)
                context = self.get_grid_context_data(grid_id)
                pipeline_data.process_pid = context['pipeline_data'].process_pid
                Path(context['grid'].directory,'preprocessing.json').write_text(pipeline_data.json(exclude={'cache_id'}))
                logger.info('Updated pipeline for existing grid')
                response = self.get_grid_pipeline(request, grid_id=grid_id, success=True)
                response["HX-Trigger"] = json.dumps({
                                                    'pipelineSelected': {'label': PREPROCESSING_PIPELINE_FACTORY[pipeline].verbose_name},
                                                })
                return response
            else:
                logger.info(form.errors.as_json())
                # Send the form back with its errors. Save normally swaps #formPreprocess (setup page)
                # or #modalShell (grid modal); both contain #preprocessingPipelineForm, so retarget there
                # to replace only the pipeline form.
                response = TemplateResponse(request=request,
                                            template="smartscopeSetup/preprocessing/preprocessing_pipeline_form.html",
                                            context=dict(form=form, pipeline=pipeline,
                                                         description=pipeline_obj.description, grid_id=grid_id))
                response['HX-Retarget'] = '#preprocessingPipelineForm'
                response['HX-Reswap'] = 'innerHTML'
                return response
        except Exception as err:
            logger.exception(err)

    def start(self, request, grid_id, *args, **kwargs):
        context = self.get_grid_context_data(grid_id)
        context['pipeline_data'].start(context['grid'])
        return self.get_grid_pipeline(request, grid_id=grid_id)

    def stop(self, request, grid_id, *args, **kwargs):
        context = self.get_grid_context_data(grid_id)
        context['pipeline_data'].stop(context['grid'])
        return self.get_grid_pipeline(request, grid_id=grid_id)


class NavigationStrategyView(TemplateView):
    template_name = "smartscopeSetup/navigation/navigation_strategy.html"
    template_name_modal = "smartscopeSetup/navigation/navigation_strategy_modal.html"

    def get(self,request, *args, **kwargs):
        context = self.get_context_data(**kwargs)
        return render(request,self.template_name, context)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['form'] = SelectNavigationStrategyForm()
        return context

    def get_grid_context_data(self,grid_id):
        context = dict()
        grid = AutoloaderGrid.objects.get(pk=grid_id)
        strategy_name = load_navigation_strategy(Path(grid.directory, 'navigation.json'))
        strategy = NAVIGATION_STRATEGIES[strategy_name]
        context['grid'] = grid
        context['form'] = SelectNavigationStrategyForm(data={'strategy':strategy_name})
        context['strategy'] = strategy_name
        context['description'] = getattr(strategy, 'description', '')
        context['modal_title'] = "Navigation Strategy"
        return context

    def get_grid_strategy(self, request, grid_id, success=False, **kwargs):
        context = self.get_grid_context_data(grid_id)
        context["success"] = success
        return render(request,self.template_name_modal, context)

    def get_strategy(self, request, *args, **kwargs,):
        try:
            context = {}
            strategy = request.GET.get('strategy',None)
            strategy_obj = NAVIGATION_STRATEGIES[strategy]
            context['strategy'] = strategy
            context['description'] = getattr(strategy_obj,'description','')
            context['grid_id'] = request.GET.get('grid_id', None)
            return TemplateResponse(request=request,template="smartscopeSetup/navigation/navigation_strategy_form.html",context=context)
        except Exception as err:
            logger.exception(err)

    def set_strategy(self, request,strategy, *args, grid_id=None, **kwargs):
        try:
            if strategy not in NAVIGATION_STRATEGIES:
                raise ValueError(f'Unknown navigation strategy {strategy}')
            data = json.dumps({'strategy': strategy})
            if not grid_id:
                # Run setup submits the strategy inline with the main form (RunSetup.post).
                return HttpResponse(status=400)
            grid = AutoloaderGrid.objects.get(pk=grid_id)
            Path(grid.directory,'navigation.json').write_text(data)
            logger.info('Updated navigation strategy for existing grid')
            response = self.get_grid_strategy(request, grid_id=grid_id, success=True)
            response["HX-Trigger"] = json.dumps({
                                                'navigationStrategySelected': {'label': getattr(NAVIGATION_STRATEGIES[strategy],'verbose_name',strategy)},
                                            })
            return response
        except Exception as err:
            logger.exception(err)


class CollectionStatsView(TemplateView):
    template_name = "autoscreenViewer/collection_stats.html"

    def ctfGraph(self,grid_id):
        ### NEED TO MOVE THE GRAPHING LOGIC OUTSIDE OF HERE
        all_data = list(HighMagModel.objects.filter(status='completed', grid_id=grid_id, ctffit__isnull=False).order_by('completion_time').values_list('ctffit', flat=True)) # replace with your own data source
        graph = plot_histogram(
            all_data,
            15,
            'CTF fit distribution',
            'CTF fit resolution (Angstrom)'
        )
        return graph
    
    def ice_thickness_graph(self,grid_id):
        ### NEED TO MOVE THE GRAPHING LOGIC OUTSIDE OF HERE
        all_data = list(HighMagModel.objects.filter(status='completed', grid_id=grid_id, ice_thickness__isnull=False).order_by('completion_time').values_list('ice_thickness', flat=True)) # replace with your own data source
        graph = plot_histogram(
            all_data,
            1000,
            'Ice thickness distribution',
            'Estimated ice thickness (nm)'
        )
        return graph

    def get_context_data(self, grid_id, **kwargs):
        context = super().get_context_data(**kwargs)
        grid= AutoloaderGrid.objects.get(pk=grid_id)
        context.update(get_hole_count(grid))
        context['graph'] = self.ctfGraph(grid_id)
        context['ice_thickness_graph'] = self.ice_thickness_graph(grid_id)
        return context
    
    def get(self,request, grid_id, *args, **kwargs):
        context = self.get_context_data(grid_id, **kwargs)
        return render(request,self.template_name, context)
    
class GalleryView(LoginRequiredMixin, TemplateView):
    """Gallery tab of the grid report: the page shell only, data is fetched as JSON by gallery.js."""
    template_name = "autoscreenViewer/gallery.html"

    def get(self, request, grid_id, *args, **kwargs):
        grid = AutoloaderGrid.objects.get(pk=grid_id)
        return render(request, self.template_name, dict(grid=grid))

def getUsersInGroup(request):
    group = request.GET.get('group',None)
    if group is None:
        return HttpResponse('Group not specified')
    users = User.objects.filter(groups__name=group)
    options = [{"value": None, "field": "----------"}] + [{"value":u.username,"field":u.username} for u in users]

    return render(request, "general/options_fields.html", {"options": options})

def getMicroscopeDetectors(request):
    microscope = request.GET.get('microscope_id',None)
    if microscope is None:
        return HttpResponse('Microscope not specified')
    detectors = Detector.objects.filter(microscope_id=microscope, deprecated=False)
    options = [{"value":d.pk,"field":d} for d in detectors]
    return render(request, "general/options_fields.html", {"options": options})

def getSetsNames(request):
    logger.debug(f"Request: {request.GET}")
    group = request.GET.get('group', '')
    detector_id = request.GET.get('detector_id', 'default')
    mode = request.GET.get('mode', 'screening')
    logger.debug(f"Parameters received: {group} {detector_id} {mode}")
    preset_names = COLLECTION_PARAMETERS.get_presets(group, detector_id=detector_id, mode=mode)
    options = [{"value":d,"field":d.capitalize()} for d in ['default'] + preset_names]
    return render(request, "general/options_fields.html", {"options": options})

def getCollectionParamsForm(request):
    group = request.GET.get('group', '')
    detector = request.GET.get('detector_id', '')
    mode = request.GET.get('mode', 'screening')
    preset = request.GET.get('preset',' default')
    extra_params, initials_values = COLLECTION_PARAMETERS.get_collection_params(group, detector_id=detector, mode=mode, name=preset)
    logger.debug(f"Collection parameters {extra_params}")
    form = GridCollectionParamsForm(initial=initials_values)
    form_update = form_auxiliary_update(form, extra_params)
    context = dict(form=form_update, row=True, id='formParams', trigger='multishot_per_hole', url=reverse('setMultishot'))
    if initials_values.get("multishot_per_hole", False):
        multishot_properties = extra_params.get("multishot_per_hole").bound_form_params
        # multishot_properties['multishot_initials'] = True
        context['values'] = json.dumps(multishot_properties)
    return TemplateResponse(
                            request=request, 
                            template="forms/expand_form.html",
                            context=context
                            )


def targetHistory(request, grid_id):
    # grid_id = request.GET.get('grid_id',None)
    if grid_id is None:
        return HttpResponse('Grid not specified')
    grid = AutoloaderGrid.objects.get(pk=grid_id)
    target_history = TargetHistory(grid)
    target_history.get_past_targets()
    target_history.get_current_target()
    target_history.get_next_targets()
    return render(request, "autoscreenViewer/target_history.html", {"target_history": target_history})

def _live_view_microscope(request, grid_id):
    """The microscope a grid was collected on, for users allowed to see that grid."""
    user = request.user
    if not user.is_authenticated:
        return None
    grid = AutoloaderGrid.objects.select_related('session_id__microscope_id', 'session_id__group').filter(pk=grid_id).first()
    if grid is None:
        return None
    if not user.is_staff and not user.groups.filter(pk=grid.session_id.group.pk).exists():
        return None
    return grid.session_id.microscope_id


def microscopeLiveView(request, grid_id):
    from Smartscope.core import live_view

    microscope = _live_view_microscope(request, grid_id)
    if microscope is None:
        return HttpResponse(status=403)
    live = live_view.read_frames(microscope.pk, microscope.scope_path)
    frames = live['frames'] if live else []
    latest = frames[-1] if frames else None
    idle_minutes = int(live['age'] // 60) if live and live['age'] is not None else 0
    stopped = live is not None and live['running'] is False
    # The panel polls with what it is showing; leaving it alone avoids redrawing the same image.
    shown = f"{latest['sequence'] if latest else ''}.{idle_minutes}.{int(stopped)}"
    if request.GET.get('shown') == shown:
        return HttpResponse(status=204)
    context = dict(
        grid_id=grid_id,
        latest=latest,
        previous=frames[-2:-8:-1],
        idle_minutes=idle_minutes,
        stopped=stopped,
        shown=shown,
        watcher_found=live is not None,
    )
    return render(request, "autoscreenViewer/microscope_live_view.html", context)


def microscopeLiveFrame(request, grid_id, name):
    from django.http import FileResponse
    from Smartscope.core import live_view

    microscope = _live_view_microscope(request, grid_id)
    if microscope is None:
        return HttpResponse(status=403)
    frame = live_view.frame_file(microscope.scope_path, name)
    if frame is None:
        return HttpResponse(status=404)
    response = FileResponse(open(frame, 'rb'), content_type='image/jpeg')
    # Frame names are never reused.
    response['Cache-Control'] = 'private, max-age=3600, immutable'
    return response


def deleteSquares(request, grid_id):
    if request.method != 'POST':
        return HttpResponse('Invalid request method')
    square_ids = request.POST.getlist('square_ids',None)
    squares = SquareModel.objects.filter(square_id__in=square_ids, grid_id=grid_id, status_isnull=True)
    if len(squares) != len(square_ids):
        logger.debug('Some squares could not be deleted')
    logger.debug(f'Deleting squares: {squares}')
    squares.delete()


def form_auxiliary_update(form: forms.Form, extra_params: dict):
    for field, data in extra_params.items():
        if field not in form.fields:
            continue
        if "multishot" not in field:
            form.fields[field].widget.attrs['data_advanced'] = 'true' if data.advanced else 'false'
        print(f"Field: {field}, hidden: {data.hidden}")
        if data.hidden:
            form.fields[field].widget = forms.HiddenInput()
            form.fields[field].widget.attrs['hidden'] = True
        
        form.fields[field].widget.attrs.update(data.css_attr)
    
    multishot = extra_params.get("multishot_per_hole", Property(initial=False))
    form.fields["multishot_per_hole"].widget.attrs['data_advanced'] = 'true' if multishot.advanced else 'false'
    form.fields["multishot_per_hole_id"].widget.attrs['data_advanced'] = 'true' if multishot.advanced else 'false'

    form.order_fields(sorted(
        form.fields.keys(),
        key=lambda name: form.fields[name].widget.attrs.get('data_advanced') == 'true'
    ))

    return form

def get_preprocess_default(pipeline: str) -> dict:
    initial = None

    if pipeline == 'nextpypPipeline': 
        files = NEXTPYP_PREPROCESSING_PIPELINE
    else:
        files = DEFAULT_PREPROCESSING_PIPELINE
    for f in files:
        if f.exists():
            initial = PreprocessingPipelineCmd.parse_file(f).kwargs
            break
    return initial


def write_sessionSetupFile(session):
    path = session.setupFile
    if path.exists():
        previous_session = path.read_text().strip()
        broadcast_session_status(previous_session, session.session_id, 'manage')
        path.unlink(missing_ok=True)
    with open(path, 'w') as f:
        f.write(session.session_id)
