import os
import sys
from pathlib import Path
from Smartscope.core.config import (
                                    get_active_plugins_list, 
                                    get_protocol_commands, 
                                    PluginFactory, 
                                    ProtocolsFactory,
                                    CollectionParameters
                                    )
# from Smartscope.core.ctf.ctf_fit_viewer import CTFFitViewer

PROTOCOLS_MINIMAL_VERSION = '0.1'

SCRATCH_DIR = Path(os.getenv('SCRATCH_DIR','/mnt/scratch/')).resolve()
assert SCRATCH_DIR.is_dir(), f'Scratch directory {SCRATCH_DIR} does not exist or is not a directory. Please create it and ensure it is writable.'

SMARTSCOPE_CUSTOM_CONFIG = Path(os.getenv('CONFIG',''))
SMARTSCOPE_DEFAULT_CONFIG = Path(__file__).parents[3] / 'config' / 'smartscope'

SMARTSCOPE_DEFAULT_PLUGINS = SMARTSCOPE_DEFAULT_CONFIG / 'plugins'
SMARTSCOPE_CUSTOM_PLUGINS = SMARTSCOPE_CUSTOM_CONFIG / 'plugins'
EXTERNAL_PLUGINS_DIRECTORY = Path(os.getenv('EXTERNAL_PLUGINS_DIRECTORY',''))
EXTERNAL_PLUGINS_LIST_FILE = SMARTSCOPE_CUSTOM_CONFIG / 'external_plugins.txt'
sys.path.append(str(EXTERNAL_PLUGINS_DIRECTORY))
EXTERNAL_PLUGINS_LIST:list = get_active_plugins_list(
    EXTERNAL_PLUGINS_DIRECTORY,
    EXTERNAL_PLUGINS_LIST_FILE
)

SMARTSCOPE_CUSTOM_PROTOCOLS = SMARTSCOPE_CUSTOM_CONFIG / 'protocols'
SMARTSCOPE_DEFAULT_PROTOCOLS = SMARTSCOPE_DEFAULT_CONFIG / 'protocols'

##Register plugins
PLUGINS_FACTORY = PluginFactory(SMARTSCOPE_DEFAULT_PLUGINS, SMARTSCOPE_CUSTOM_PLUGINS,external_plugins_list_file=EXTERNAL_PLUGINS_LIST_FILE ,external_plugins_directory=EXTERNAL_PLUGINS_DIRECTORY)
PROTOCOLS_FACTORY = ProtocolsFactory(SMARTSCOPE_DEFAULT_PROTOCOLS, SMARTSCOPE_CUSTOM_PROTOCOLS, external_plugins_list_file=EXTERNAL_PLUGINS_LIST_FILE, external_plugins_directory=EXTERNAL_PLUGINS_DIRECTORY)

# register_protocols([SMARTSCOPE_DEFAULT_PROTOCOLS, SMARTSCOPE_CUSTOM_PROTOCOLS], PROTOCOLS_FACTORY)
# register_external_protocols( EXTERNAL_PLUGINS_LIST, protocols_factory=PROTOCOLS_FACTORY )

##Register available protocol commands
PROTOCOL_COMMANDS_FACTORY = get_protocol_commands(EXTERNAL_PLUGINS_LIST)

## Classifier plugins that hold the curated quality. 'Micrographs curation' labels are set on the holes,
## 'nextPYP Curation' labels on the high-mag images (see data_manipulations.curation_labels).
CURATION_LABEL_METHODS = ('Micrographs curation', 'nextPYP Curation')

DEFAULT_PREPROCESSING_PIPELINE = [ SMARTSCOPE_CUSTOM_CONFIG / 'default_preprocessing.json', SMARTSCOPE_DEFAULT_CONFIG / 'default_preprocessing.json' ]
NEXTPYP_PREPROCESSING_PIPELINE = [ SMARTSCOPE_CUSTOM_CONFIG / 'nextpyp_preprocessing.json', SMARTSCOPE_DEFAULT_CONFIG / 'nextpyp_preprocessing.json' ]

NEXTPYP_HOST_ROOT = os.environ.get("NEXTPYP_HOST_ROOT", "/way/to/nextpyp/shared/sessions/")
NEXTPYP_CONTAINER_ROOT = "/mnt/nextpyp_sessions/"

FORCE_MDOC_TARGETING = eval(os.getenv('FORCE_MDOC_TARGETING','False'))
SKIP_WEBSOCKET_DURING_DATACOLLECTION = eval(os.getenv('SKIP_WEBSOCKET_DURING_DATACOLLECTION','False'))

## Register custom collection parameters
COLLECTION_PARAMETERS = CollectionParameters.create_library(SMARTSCOPE_DEFAULT_CONFIG, SMARTSCOPE_CUSTOM_CONFIG)