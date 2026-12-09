import yaml
from typing import Optional, Dict, Any
from django import forms
from django.urls import reverse

from Smartscope.core.models import *
from Smartscope.core.settings.worker import (SMARTSCOPE_CUSTOM_CONFIG, 
                                             SMARTSCOPE_DEFAULT_CONFIG, 
                                             PROTOCOLS_FACTORY, 
                                             COLLECTION_PARAMETERS)
from Smartscope.core.preprocessing_pipelines import PREPROCESSING_PIPELINE_FACTORY
from Smartscope.core.navigation import NAVIGATION_STRATEGIES


def read_config_legacy(filename = 'default_collection_params.yaml'):
    collections_params = yaml.safe_load(Path(SMARTSCOPE_DEFAULT_CONFIG,filename).read_text())
    custom_collections_params = SMARTSCOPE_CUSTOM_CONFIG / filename
    if custom_collections_params.exists():
        collections_params.update(yaml.safe_load(custom_collections_params.read_text()))
    return collections_params

def read_config(filename = 'default_collection_params.yaml', detector_id = 'default', mode='screening'):
    try:
        collections_params = yaml.safe_load(Path(SMARTSCOPE_DEFAULT_CONFIG,filename).read_text())
        custom_collections_params = SMARTSCOPE_CUSTOM_CONFIG / filename
        if custom_collections_params.exists():
            yaml_data = yaml.safe_load(custom_collections_params.read_text())
            detector_specific_data = yaml_data.get(detector_id, {})
            mode_specific_data = detector_specific_data.get(mode, {})
            collections_params.update(mode_specific_data)
        return collections_params
    except Exception as e:
        logger.error(f'Error reading config file {filename}: {e}, trying legacy method.')
        return read_config_legacy()
    

class ScreeningSessionForm(forms.ModelForm):
    mode = forms.ChoiceField(choices=[('screening','Screening'),('collection','Collection')], initial='screening', label='Session Mode', 
                             help_text='Select the session mode. Screening mode will use screening parameters and collection mode will use data collection parameters.',
                             widget=forms.Select(attrs={"id": "id_mode"}))
    preset = forms.ChoiceField(choices=[('default', 'Default')], initial='default', label='Presets', 
                             help_text='Select the preset. Presets allows you to choose between default and custom data collection parameters.',
                             widget=forms.Select(attrs={"id": "id_preset"}))

    class Meta:
        from Smartscope.core.models.screening_session import ScreeningSession
        model = ScreeningSession
        fields = ("session", "group", "user", "microscope_id", "detector_id", )  # 'atlas_x', 'atlas_y', 'squares_num', 'holes_per_square', 'target_defocus'
        labels = {"session": 'Session Name',
                  "group": 'Group',
                  "user": "User",
                  "microscope_id": "Microscope",
                  "detector_id": "Detector",
                  }
        help_texts = {"session": 'Date will be automatically set. Use only [Aa-Zz], [1-9], _ and -',
                      "group": 'Field is required',
                      "user": "Optionally select a user.",
                      "microscope_id": "Field is required",
                      "detector_id": "Field is required",
                      }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields['session'].widget.attrs.update({
            "pattern": r"^[a-zA-Z0-9_\-]+$"
        })
        self.fields['group'].widget.attrs.update({
            "hx-get": reverse('getUsersInGroup'),
            "hx-target": "#id_user",
            "hx-trigger": "change",
            "hx-on:htmx:after-request": (
                            "htmx.ajax('GET', '{url}', {{target: '#id_preset', values: htmx.values(htmx.find('#id_group, #id_detector_id, #id_mode'))}}).then(() => "
                            "{{ const d = document.querySelector('#id_preset'); if (d) d.dispatchEvent(new Event('change', {{bubbles: true}})); }})"
                            ).format(url=reverse('getSetsNames'))
        })
        self.fields['user'].required = False
        self.fields['microscope_id'].widget.attrs.update({
            "hx-get": reverse('getMicroscopeDetectors'),
            "hx-target": "#id_detector_id",
            "hx-trigger": "change",
            "hx-on:htmx:after-request": "const d = document.querySelector('#id_detector_id'); console.log(d); if (d) d.dispatchEvent(new Event('change', { bubbles: true }));"
        })
        self.fields['detector_id'].widget.attrs.update({
            "hx-get": reverse('getSetsNames'),
            "hx-target": "#id_preset",
            "hx-trigger": "change",
            "hx-include": "#id_mode, #id_group",
            "hx-on:htmx:after-request": "const d = document.querySelector('#id_preset'); console.log(d); if (d) d.dispatchEvent(new Event('change', { bubbles: true }));"
        })
        self.fields['mode'].widget.attrs.update({
            "hx-get": reverse('getSetsNames'),
            "hx-target": "#id_preset",
            "hx-trigger": "change",
            "hx-include": "#id_detector_id, #id_group",
            "hx-on:htmx:after-request": "const d = document.querySelector('#id_preset'); console.log(d); if (d) d.dispatchEvent(new Event('change', { bubbles: true }));"
        })
        self.fields['preset'].widget.attrs.update({
            "hx-get": reverse('getCollectionParamsForm'),
            "hx-target":"#formParams",
            "hx-swap": "outerHTML",
            "hx-trigger":"change",
            "hx-include":"#id_group, #id_detector_id, #id_mode",
            # "hx-on::after-swap": "const d = document.querySelector('#id_preset'); console.log(d); if (d) d.dispatchEvent(new Event('change', { bubbles: true }));",
        })
        self.fields['preset'].validate = lambda value: None

        for visible in self.visible_fields():
            if visible.field.label != "Session Name":
                visible.field.widget.attrs['class'] = 'form-select'
            else:
                visible.field.widget.attrs['class'] = 'form-control'


class AutoloaderGridForm(forms.ModelForm):
    protocol = forms.ChoiceField(choices=[('auto','auto')] + [(protocol,protocol) for protocol in PROTOCOLS_FACTORY.get_protocols()])

    class Meta:
        from Smartscope.core.models.grid import AutoloaderGrid
        model = AutoloaderGrid
        fields = ('name', 'position', 'holeType', 'meshSize', 'meshMaterial')
        labels = dict(name='Name', position='Position', holeType='Hole Type', meshSize='Mesh Size', meshMaterial='Mesh Material')
        exclude = ['session_id', 'quality', 'notes', 'last_update', 'status', 'params_id', 'hole_angle', 'mesh_angle', 'start_time']
        help_texts = dict(name='Use only [Aa-Zz], [1-9], _ and -', position='number must be between 1 and 12 for TFS microscope. For JEOL, number must match the grid ID in the loader')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        
        for visible in self.visible_fields():
            visible.field.widget.attrs['class'] = 'form-select col-7'
            # visible.label = ''
            visible.field.required = False
        
        self.fields['position'].widget.attrs.update({
            'class': 'form-control',
            'min': 0,
            'max': 99999
        })

        self.fields['name'].widget.attrs.update({'class': 'form-control',
                                                'placeholder': self.fields['name'].label, 'aria-label': "...",
                                                 "pattern": r"^[a-zA-Z0-9_\-]+$"})
        self.fields['name'].label = ''

        # visible.field.widget.attrs['placeholder'] = visible.field.label


class AutoloaderGridReportForm(forms.ModelForm):
    class Meta:
        from Smartscope.core.models.grid import AutoloaderGrid
        model = AutoloaderGrid
        exclude = ['session_id', 'position', 'name', 'quality', 'notes', 'last_update',
                   'status', 'params_id', 'hole_angle', 'mesh_angle', 'start_time', 
                   'loading_time', 'unloading_time']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.form_labels = ('Hole Type', 'Mesh Size', 'Mesh Material')
        for visible in self.visible_fields():

            visible.field.widget.attrs['class'] = 'form-select'
            visible.field.required = False

class MyCheckBox(forms.CheckboxInput):
    template_name = 'general/mycheckbox.html'

class MultishotCheckBox(MyCheckBox):
    template_name = 'smartscopeSetup/multishot/multishot_form_fied.html'

    def __init__(self, attrs = None, check_test = None, grid_id=None) -> None:
        self.grid_id = grid_id if grid_id is not None else ""
        super().__init__(attrs, check_test)

    def get_context(self, name: str, value: Any, attrs: Optional[Any]) -> Dict[str, Any]:
        context = super().get_context(name, value, attrs)
        context['grid_id'] = self.grid_id
        return context

class GridCollectionParamsForm(forms.ModelForm):
    class Meta:
        from Smartscope.core.models.grid_collection_params import GridCollectionParams
        model = GridCollectionParams
        exclude = ['square_x','square_y']
        help_texts = dict(
            atlas_x='Number of tiles in X for the Atlas',
            atlas_y='Number of tiles in Y for the Atlas',
            squares_num='Number of squares to pick. Use -1 to select all, 0 for none.',
            holes_per_square='Number of holes per square. Use -1 to select all, 0 for none.',
            bis_max_distance='Max image-shift distance in microns. 0 to disable image-shift.',
            min_bis_group_size='Smaller group size for image-shift. Will be considered is distance is not 0',
            afis='Use astigmatism and beam-tilt compensation during beam-image shift. **Coma vs Image-shift calibration must be performed to use this option**',
            target_defocus_min='Lower defocus limit (closest to 0), must be negative',
            target_defocus_max='Higher defocus limit (highest defocus), must be negative',
            step_defocus='Step to take while cycling defocus values',
            drift_crit='Drift threshold before taking acquision in A/s. Use -1 to disable',
            tilt_angle='Tilt angle. For tilted data collection.',
            save_frames='Save the frames for high-mag acquisition or just the aligned sum if unchecked. The Session needs to be stopped and restarted for this change to take effect',
            zeroloss_delay='Delay in hours for the zero loss peak refinement procedure. Only takes effect if detector has an energy filter. Use -1 to deactivate',
            hardwaredark_delay= 'Delay in hours for the hardware dark acquisition. Use -1 to deactivate',
            offset_targeting='Enable targeting off-center to sample the ice gradient and carbon mesh particles. Use the Offset Distance setting to change behavior. Disabled in data collection mode unless offset distance is set.',
            offset_distance='Set a fixed offset value in microns. During screening, use -1 for a random offset dependent of the hole size. During data collection, only fixed values are allowed.',
            multishot_per_hole='Enable multishot per hole. A setup form will appear after checking it'
        )

    # multishot_per_hole = forms.BooleanField(label='Multishot per hole', initial=False,help_text='Enable multishot per hole. The mutlishot menu will need to be filled.')
    multishot_per_hole_id = forms.CharField(label='Multishot per hole ID', required=False, help_text='Applied automatically after setting up Multishot per hole settings')


    def __init__(self, *args, grid_id=None, detector_id=None, **kwargs):

        super().__init__(*args, **kwargs)

        self.fields['target_defocus_min'].widget.attrs.update({
            "max": 0,
            "step": 0.05
        })
        self.fields['target_defocus_max'].widget.attrs.update({
            "max": 0,
            "step": 0.05
        })
        self.fields['step_defocus'].widget.attrs.update({
            "min": 0,
            "step": 0.05
        })
        self.fields['bis_max_distance'].widget.attrs.update({
            "min": 0,
            "step": 0.1
        })
        self.fields['squares_num'].widget.attrs.update({
            "min": -1,
        })
        self.fields['holes_per_square'].widget.attrs.update({
            "min": -1,
        })
        self.fields['atlas_x'].widget.attrs.update({
            "min": 1,
        })
        self.fields['atlas_y'].widget.attrs.update({
            "min": 1,
        })
        self.fields['offset_distance'].widget.attrs.update({
            "min": -1,
            "step": 0.05
        })
        self.fields['multishot_per_hole'].widget = MyCheckBox()
        self.fields['afis'].widget = MyCheckBox()

        for visible in self.visible_fields():
            if isinstance(visible.field.widget, forms.CheckboxInput ):
                if not isinstance(visible.field.widget, MyCheckBox ):
                    visible.field.widget = MyCheckBox()
                visible.field.widget.attrs['class'] = 'form-check-input'
            else:    
                visible.field.widget.attrs['class'] = 'form-control'
            visible.field.required = False

    def _clean_n_targets(self, field):
        value = self.cleaned_data.get(field)
        if value is not None and value < -1:
            raise forms.ValidationError('Use -1 to select all, 0 for none, or a positive number.')
        return value

    def clean_squares_num(self):
        return self._clean_n_targets('squares_num')

    def clean_holes_per_square(self):
        return self._clean_n_targets('holes_per_square')


class PreprocessingPipelineIDForm(forms.Form):
    preprocessing_pipeline = forms.BooleanField(label='Set up preprocessing pipeline ', required=False, help_text='Check it up to set up Preprocess pipeline')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['preprocessing_pipeline'].widget = MyCheckBox()


class AssingBisGroupsForm(forms.Form):
    directory = forms.CharField(max_length=100, empty_value='Micrographs', help_text='Relative directory from the root of the relion project')
    extension = forms.CharField(max_length=30, empty_value=None,
                                help_text='If changing the extension is needed. Default will be the movie extension. (i.e. _DW.mrc)')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for visible in self.visible_fields():
            visible.field.widget.attrs['class'] = 'form-control'


class SetMultiShotForm(forms.Form):
    detector_size_x= forms.IntegerField(label='Detector size X (pix)' ,initial=5760,min_value=0,required=True,help_text='Detector Size along the horizontal axis') #np.array([5760,4092])
    detector_size_y= forms.IntegerField(label='Detector size Y (pix)' ,initial=4096, min_value=0,required=True,help_text='Detector Size along the vertical axis')
    pixel_size= forms.FloatField(label='Pixel Size (A/pix)',min_value=0,required=True,help_text='Pixel size of the Record preset')
    beam_size = forms.IntegerField(label='Beam size (nm)', min_value=0, required=True, help_text='Beam diameter in nm. For a square beam, the diagonal of the square.')
    beam_shape = forms.ChoiceField(label='Beam shape', choices=[('circle','Circular'),('square','Square')], initial='circle', required=True,
                                   help_text='Shape of the illuminated area. Square beams are assumed aligned with the detector, with the beam size being the diagonal.')
    hole_size = forms.FloatField(label='Hole Size (um)', min_value=0, required=True, help_text='Grid hole size in micrometers')
    stage_tilt_angle = forms.FloatField(label='Stage tilt angle (deg)', initial=0, min_value=-70, max_value=70, required=True,
                                  help_text='Stage tilt used for collection. The hole appears compressed by cos(tilt) along Y.')
    rotation_angle = forms.FloatField(label='Detector rotation (deg)', initial=0, min_value=-180, max_value=180, required=True,
                                      help_text='RotationAngle from the Record image mdoc (detector vs. stage). Rotates the field of view and square beam in the schematic.')
    min_number_of_shots = forms.IntegerField(label='Minimum shots', min_value=2,initial=2,help_text='Minimum number of shots per hole to try.')
    max_number_of_shots = forms.IntegerField(label='Maximum shots', min_value=2,initial=2,help_text='Maxmimum number of shots per hole to try.')
    max_efficiency = forms.FloatField(label='Mininum field of view in hole (%)',initial=85, min_value=0, max_value=100,help_text="Minimum percentage of the total field of view accross all shots to fall within the hole.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for visible in self.visible_fields():
            visible.field.widget.attrs['class'] = 'form-control'   


class SelectProtocolForm(forms.Form):
    protocol = forms.ChoiceField(choices=[(protocol,protocol) for protocol in PROTOCOLS_FACTORY.get_protocols()],
                                 label="Protocol",
                                 help_text='Select a different protocol. The session will need to be restarted to take effect')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['protocol'].widget.attrs.update({
            'class': 'form-select'
        })

class SelectPeprocessingPipilelineForm(forms.Form):
    pipeline = forms.ChoiceField( choices=[('', '----')]+[(key,val.verbose_name) for key,val in PREPROCESSING_PIPELINE_FACTORY.items()], label='Pipeline', help_text='Select from the available preprocessing pipelines.')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['pipeline'].widget.attrs.update({
            'class': 'form-select',
        })


class SelectNavigationStrategyForm(forms.Form):
    strategy = forms.ChoiceField(choices=[('', '----')]+[(key, getattr(val, 'verbose_name', key)) for key,val in NAVIGATION_STRATEGIES.items()],
                                 label='Navigation Strategy',
                                 help_text='Select the algorithm used to decide which hole/square to visit next.')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['strategy'].widget.attrs.update({
            'class': 'form-select',
        })


class NavigationStrategyIDForm(forms.Form):
    navigation_strategy = forms.BooleanField(label='Set up navigation strategy ', required=False, help_text='Check it to choose a custom navigation strategy (defaults to Original when unchecked)')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['navigation_strategy'].widget = MyCheckBox()
