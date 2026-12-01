from pathlib import Path

from django import forms
from nextpyp.client import Client
from nextpyp.client.credentials import Credentials
from nextpyp.client.jsonrpc import HttpError, RpcError

from .nextpyp_utils import resolve_group_id, REQUIRED_APP_PERMISSIONS
from .nextpyp_preprocessing_cmd_kwargs import NextpypClientConfigure


class MyCheckBox(forms.CheckboxInput):
    template_name = 'general/mycheckbox.html'


class NextPYPPreprocessingPipelineForm(forms.Form):
    # Names of fields that originate from NextpypClientConfigure.
    # Derived from the Pydantic model itself so the two stay in sync.
    CONFIG_FIELD_NAMES = set(NextpypClientConfigure.model_fields.keys())


    frames_directory = forms.CharField(
        label="Frames Directory",
        help_text="Path (from nextPYP perspective) to the frame data"
    )

    n_processes = forms.IntegerField(
        initial=1,
        min_value=1,
        max_value=1,
        help_text='Can only use 1 process for preprocessing.'
    )

    nextpyp_userid = forms.CharField(
        label="nextPYP User ID",
        help_text="User ID for nextPYP, e.g. netid@duke.edu"
    )

    path_to_token = forms.CharField(
        label="Path to nextPYP token",
        help_text="Path to the nextPYP token file inside the container, e.g. /root/.nextpyp_token. "
                  "To get a token, run: smartscope.py nextpyp_request_token <nextPYP URL> <nextPYP user ID>"
    )

    url_base = forms.CharField(
        label="nextPYP Server URL",
        help_text="Base URL of the nextPYP server, e.g. https://nextpyp.example.org"
    )

    group_id = forms.CharField(
        label="nextPYP Group",
        help_text="Name of the nextPYP group to create sessions under, as shown on the nextPYP website (the group ID also works)"
    )

    scp_copy = forms.BooleanField(
        label="Use SSH for ouput transfer",
        widget=MyCheckBox,
        help_text="Use SCP file tranfer if checked and local copy otherwise"
    )

    remote_user = forms.CharField(
        label="Remote SSH Username",
        help_text="Username for SCP file transfer from the HPC cluster"
    )

    remote_host = forms.CharField(
        label="Remote SSH Hostname",
        help_text="Hostname of the HPC cluster for SCP file transfer"
    )

    remote_key = forms.CharField(
            label="Remote SSH Key",
            help_text="SSH key for SCP file transfer"
        )

    # gain_reference = forms.CharField(
    #     label="Gain Reference Path",
    #     help_text="Path to the gain reference file (from nextPYP perspective)",
    #     required=False
    # )

    # SLURM settings
    slurm_tasks = forms.IntegerField(
        label="SLURM Tasks",
        initial=7,
        help_text="Number of CPU tasks per SLURM job"
    )

    slurm_memory = forms.IntegerField(
        label="SLURM Memory (GB)",
        initial=14,
        help_text="Memory per SLURM job in GB"
    )

    slurm_daemon_walltime = forms.CharField(
        label="SLURM Walltime",
        initial="0-01:00:00",
        help_text="Walltime for the SLURM daemon job, e.g. 0-01:00:00"
    )

    # Particle picking settings
    detect_rad = forms.FloatField(
        label="Particle Radius (Å)",
        initial=65.0,
        help_text="Expected particle radius in Angstroms"
    )

    detect_method = forms.CharField(
        label="Detection Method",
        initial="all",
        help_text="Particle detection method (e.g. 'all', 'none', 'pyp-train')"
    )

    detect_dist = forms.IntegerField(
        label="Min Particle Distance",
        initial=40,
        help_text="Minimum distance between picked particles (in pixels)"
    )

    # 2D Classification settings
    class2d_num = forms.IntegerField(
        label="Number of 2D Classes",
        initial=50,
        help_text="Number of 2D classes to compute"
    )

    class2d_box = forms.IntegerField(
        label="2D Class Box Size",
        initial=96,
        help_text="Box size in pixels for 2D classification"
    )

    class2d_bin = forms.IntegerField(
        label="2D Class Binning",
        initial=4,
        help_text="Binning factor for 2D classification"
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for visible in self.visible_fields():
            if isinstance(visible.field.widget, MyCheckBox):
                visible.field.widget.attrs['class'] = 'form-check-input'
            else:
                visible.field.widget.attrs['class'] = 'form-control'
            visible.field.required = False

            if visible.name in self.CONFIG_FIELD_NAMES:
                visible.field.widget.attrs['data_advanced'] = 'true'
        
    def clean(self):
        """Check the nextPYP group against the server so a bad name is caught on save, not at pipeline start."""
        cleaned = super().clean()
        group = (cleaned.get('group_id') or '').strip()
        url_base = (cleaned.get('url_base') or '').strip()
        userid = (cleaned.get('nextpyp_userid') or '').strip()
        token_path = (cleaned.get('path_to_token') or '').strip()
        if not (group and url_base and userid and token_path):
            # Every field is optional on this form; without all four there's nothing to check against.
            return cleaned

        try:
            token = Path(token_path).read_text().strip()
        except OSError as e:
            self.add_error('path_to_token', f"Can't read the nextPYP token file: {e}")
            return cleaned

        client = Client(url_base=url_base, credentials=Credentials(userid=userid, token=token))
        try:
            resolve_group_id(client, group)
        except ValueError as e:
            self.add_error('group_id', str(e))
        except HttpError as e:
            self.add_error('url_base', f"nextPYP server at {url_base} returned HTTP {e.code} ({e.args[0]}); it may be down.")
        except RpcError as e:
            self.add_error(
                'path_to_token',
                f"nextPYP refused to list groups ({e.args[0]}). The token may be invalid or missing permissions; "
                f"it needs: {', '.join(REQUIRED_APP_PERMISSIONS)}."
            )
        except Exception as e:
            self.add_error('url_base', f"Couldn't reach nextPYP at {url_base}: {e}")
        return cleaned
