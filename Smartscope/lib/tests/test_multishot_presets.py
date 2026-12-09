import json
from pathlib import Path

import pytest

from ..image.image_file import parse_mdoc
from Smartscope.server.service.multishot_presets import params_from_metadata, deduplicate, multishot_params_from_file, merge_params

TESTFILES = Path(__file__).resolve().parents[4] / 'testfiles'
HIGHMAG_MDOC = TESTFILES / 'highmag' / '0.mrc.mdoc'
FRAMES_MDOC = TESTFILES / 'highmagframes' / '20230321_AB_0317_2_1330_0.0.tif.mdoc'


@pytest.mark.skipif(not HIGHMAG_MDOC.exists(), reason='test files not available')
def test_params_from_200kv_highmag_mdoc():
    row = parse_mdoc(str(HIGHMAG_MDOC), movie=False).iloc[0]
    params = params_from_metadata(row, tilt_angle=30)
    assert params['detector_size_x'] == 3708 and params['detector_size_y'] == 3838
    assert params['pixel_size'] == pytest.approx(1.187)
    assert params['rotation_angle'] == pytest.approx(-88.5)
    assert params['stage_tilt_angle'] == 30
    assert params['beam_size'] is None  # Beam size is not in the metadata


@pytest.mark.skipif(not FRAMES_MDOC.exists(), reason='test files not available')
def test_params_from_300kv_frames_mdoc():
    row = parse_mdoc(str(FRAMES_MDOC), movie=True).iloc[0]
    params = params_from_metadata(row)
    assert (params['detector_size_x'], params['detector_size_y']) == (5760, 4092)  # from UncroppedSize
    assert params['beam_size'] is None


def test_multishot_params_from_file(tmp_path):
    assert multishot_params_from_file(tmp_path) is None
    (tmp_path / 'multishot.json').write_text(json.dumps({'n_shots': 2, 'params': None}))
    assert multishot_params_from_file(tmp_path) is None
    (tmp_path / 'multishot.json').write_text(json.dumps({'n_shots': 2, 'params': {
        'detector_size_x': 4096, 'detector_size_y': 4096, 'pixel_size': 1.01, 'beam_size': 700, 'hole_size': 1.2}}))
    assert multishot_params_from_file(tmp_path) == {
        'detector_size_x': 4096, 'detector_size_y': 4096, 'pixel_size': 1.01, 'beam_size': 700, 'hole_size': 1.2}


def test_merge_params_prefers_metadata_but_keeps_saved_beam():
    saved = {'detector_size_x': 4096, 'detector_size_y': 4096, 'pixel_size': 1.01, 'beam_size': 700, 'beam_shape': 'square'}
    meta_row = {'PixelSpacing': 1.015, 'ImageSize': [4096, 4096], 'RotationAngle': 169.41, 'Intensity': 0.16, 'Voltage': 300}
    params = merge_params(saved, meta_row, tilt_angle=30)
    assert params == {'detector_size_x': 4096, 'detector_size_y': 4096, 'pixel_size': 1.015, 'beam_size': 700,
                      'hole_size': None, 'stage_tilt_angle': 30.0, 'rotation_angle': 169.4, 'beam_shape': 'square'}
    # Without metadata, the saved values are used (no rotation known); hole size falls back to the grid's hole type
    params = merge_params(saved, None, tilt_angle=0, grid_hole_size=2.0)
    assert params['pixel_size'] == 1.01 and params['rotation_angle'] is None and params['hole_size'] == 2.0
    # A saved hole size wins over the grid's hole type
    assert merge_params({**saved, 'hole_size': 1.2}, None, grid_hole_size=2.0)['hole_size'] == 1.2


def _row(session, **params):
    base = dict(detector_size_x=5760, detector_size_y=4092, pixel_size=0.83, beam_size=600,
                stage_tilt_angle=0, rotation_angle=-88.1)
    base.update(params)
    return dict(session=session, params=base)


def test_deduplicate_keeps_most_recent_distinct_rows():
    rows = [
        _row('s1'),
        _row('s2', pixel_size=0.831, beam_size=602),  # same as s1 once rounded
        _row('s3', stage_tilt_angle=30),
        _row('s4', beam_size=None),
        _row('s5', pixel_size=1.06),
        _row('s6', pixel_size=1.3),
    ]
    result = deduplicate(rows, max_rows=3)
    assert [r['session'] for r in result] == ['s1', 's3', 's4']
