'''
Find multishot form parameters from the metadata of previous sessions on the same detector.
'''
import json
import logging
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd

logger = logging.getLogger(__name__)

FORM_FIELDS = ['detector_size_x', 'detector_size_y', 'pixel_size', 'beam_size', 'hole_size', 'stage_tilt_angle', 'rotation_angle']


def detector_size_from_metadata(meta_row) -> Optional[List[int]]:
    '''ImageSize (X Y), or abs(UncroppedSize) for frames mdocs that have no ImageSize.'''
    for key in ('ImageSize', 'UncroppedSize'):
        value = meta_row.get(key, None)
        if isinstance(value, (list, tuple)) and len(value) >= 2:
            return [abs(int(value[0])), abs(int(value[1]))]
    return None


def multishot_params_from_file(grid_directory) -> Optional[Dict]:
    '''Form values saved in a grid's multishot.json, or None if there is none or it has no beam size.

    multishot.json is the only place the beam size is recorded: the mdoc Intensity is a C2 lens setting,
    not a beam diameter.
    '''
    multishot_file = Path(grid_directory, 'multishot.json')
    if not multishot_file.exists():
        return None
    try:
        params = json.loads(multishot_file.read_text()).get('params') or {}
    except Exception as err:
        logger.warning(f'Could not read {multishot_file}: {err}')
        return None
    if params.get('beam_size') is None:
        return None
    return {key: params[key] for key in FORM_FIELDS + ['beam_shape'] if params.get(key) is not None}


def merge_params(saved: Dict, meta_row=None, tilt_angle: float = 0, grid_hole_size: Optional[float] = None) -> Dict:
    '''Saved multishot.json values, overridden by the actual high-mag metadata when available.

    Beam size and shape only come from multishot.json. Hole size comes from multishot.json, or the grid's
    hole type when not saved. Tilt comes from the collection parameters.
    '''
    params = {key: saved.get(key) for key in FORM_FIELDS}
    if params['hole_size'] is None and grid_hole_size is not None:
        params['hole_size'] = grid_hole_size
    if 'beam_shape' in saved:
        params['beam_shape'] = saved['beam_shape']
    if meta_row is not None:
        for key, value in params_from_metadata(meta_row, tilt_angle).items():
            if value is not None and key != 'beam_size':
                params[key] = value
    params['stage_tilt_angle'] = float(tilt_angle or 0)
    return params


def params_from_metadata(meta_row, tilt_angle: float = 0) -> Dict:
    '''Multishot form values from one row of a parsed mdoc (dict-like). Missing values are None.'''
    size = detector_size_from_metadata(meta_row)
    pixel_size = meta_row.get('PixelSpacing', None)
    rotation = meta_row.get('RotationAngle', None)
    return dict(
        detector_size_x=size[0] if size else None,
        detector_size_y=size[1] if size else None,
        pixel_size=round(float(pixel_size), 3) if pixel_size is not None else None,
        beam_size=None,  # Not in the metadata, see beam_from_multishot_file
        stage_tilt_angle=float(tilt_angle or 0),
        rotation_angle=round(float(rotation), 1) if rotation is not None else None,
    )


def _dedupe_key(params: Dict):
    def rnd(value, digits):
        return None if value is None else round(value, digits)
    return (
        params['detector_size_x'], params['detector_size_y'],
        rnd(params['pixel_size'], 2), rnd(params['stage_tilt_angle'], 0),
        rnd(params['beam_size'], -1), rnd(params['rotation_angle'], 0),
        rnd(params.get('hole_size'), 2),
    )


def deduplicate(rows: List[Dict], max_rows: int = 5) -> List[Dict]:
    '''Keep the first (most recent) row of each distinct parameter set.'''
    seen = set()
    output = []
    for row in rows:
        key = _dedupe_key(row['params'])
        if key in seen:
            continue
        seen.add(key)
        output.append(row)
        if len(output) >= max_rows:
            break
    return output


def _latest_highmag_metadata(grid) -> Optional[pd.Series]:
    from Smartscope.core.status import status
    highmag = grid.highmagmodel_set.filter(status=status.COMPLETED).order_by('-completion_time').first()
    if highmag is None:
        return None
    metadata_file = Path(grid.directory, highmag.name, f'{highmag.name}_metadata.pkl')
    if not metadata_file.exists():
        return None
    try:
        metadata = pd.read_pickle(metadata_file)
    except Exception as err:
        logger.warning(f'Could not read {metadata_file}: {err}')
        return None
    if metadata is None or metadata.empty:
        return None
    return metadata.iloc[0]


def previous_session_params(detector_id, max_rows: int = 5, max_grids: int = 30) -> List[Dict]:
    '''Distinct multishot parameters from the most recent multishot grids collected on this detector.'''
    from Smartscope.core.models import AutoloaderGrid
    grids = AutoloaderGrid.objects.filter(session_id__detector_id=detector_id, params_id__multishot_per_hole=True) \
        .select_related('session_id__detector_id', 'params_id', 'holeType') \
        .order_by('-session_id__creation_time', '-last_update')[:max_grids]
    rows = []
    for grid in grids:
        try:
            saved = multishot_params_from_file(grid.directory)
            if saved is None:
                continue
            meta_row = _latest_highmag_metadata(grid)
        except Exception as err:
            logger.warning(f'Could not read multishot parameters for grid {grid.grid_id}: {err}')
            continue
        session = grid.session_id
        tilt = grid.params_id.tilt_angle if grid.params_id is not None else 0
        grid_hole_size = grid.holeType.hole_size if grid.holeType is not None else None
        params = merge_params(saved, meta_row, tilt, grid_hole_size)
        rows.append(dict(
            date=session.date,
            detector=session.detector_id.name if session.detector_id is not None else '',
            params=params,
        ))
    return deduplicate(rows, max_rows=max_rows)
