from types import SimpleNamespace

import numpy as np
import pytest

from ..image.process_image import ProcessImage
from ..image.target import Target
from ..image.targets import Targets
from ..multishot import detector_angle_in_stage, rotated_rect_corners, set_shots_per_hole


def _tile(rotation_angle, tilt_angle=0, pixel_size=20.0):
    return SimpleNamespace(PixelSpacing=pixel_size, RotationAngle=rotation_angle,
                           StagePosition=np.array([100.0, -50.0]), TiltAngle=tilt_angle)


def _pixel_offset_to_stage(pixel_offset, tile):
    # pixel_to_stage takes dist = tile_center - coords
    return ProcessImage.pixel_to_stage(-np.asarray(pixel_offset, dtype=float), tile, tile.TiltAngle) - tile.StagePosition


@pytest.mark.parametrize('rotation_angle', [-88.1, 0, 30, 90, 135])
@pytest.mark.parametrize('tilt_angle', [0, 30])
def test_stage_offset_to_pixel_inverts_pixel_to_stage(rotation_angle, tilt_angle):
    tile = _tile(rotation_angle, tilt_angle)
    stage_offset = np.array([0.4, -0.25])
    pixel = ProcessImage.stage_offset_to_pixel(stage_offset, rotation_angle, tile.PixelSpacing / 10_000, tilt_angle)
    np.testing.assert_allclose(_pixel_offset_to_stage(pixel, tile), stage_offset, atol=2e-3)


@pytest.mark.parametrize('rotation_angle', [-88.1, 0, 30, 90, 135])
def test_detector_long_edge_matches_pixel_to_stage(rotation_angle):
    tile = _tile(rotation_angle)
    detector_x_in_stage = _pixel_offset_to_stage([1000, 0], tile)
    corners = rotated_rect_corners([0, 0], [2, 1], detector_angle_in_stage(rotation_angle))
    long_edge = corners[1] - corners[0]
    cross = detector_x_in_stage[0] * long_edge[1] - detector_x_in_stage[1] * long_edge[0]
    assert abs(cross) / (np.linalg.norm(detector_x_in_stage) * np.linalg.norm(long_edge)) < 1e-3


@pytest.mark.parametrize('tilt_angle', [0, 30])
def test_targets_from_stage_offsets(tilt_angle):
    montage = SimpleNamespace(rotation_angle=-88.1, pixel_size_micron=0.002)
    center = Target([2000, 1500], from_center=True)
    center.stage_x, center.stage_y, center.stage_z = 10.0, 20.0, -5.0
    offsets = [[0.3, 0.0], [0.0, 0.3]]
    targets = Targets.create_targets_from_stage_offsets(center, offsets, montage, tilt_angle=tilt_angle)
    cos_t = np.cos(np.radians(tilt_angle))
    expected = sorted([(10.3, 20.0), (10.0, 20.0 + 0.3 / cos_t)])
    np.testing.assert_allclose(sorted(tuple(t.stage_coords) for t in targets), expected)
    assert all(t.stage_z == -5.0 for t in targets)
    tile = _tile(montage.rotation_angle, tilt_angle, pixel_size=montage.pixel_size_micron * 10_000)
    for t in targets:
        back = _pixel_offset_to_stage(t.coords - center.coords, tile)
        np.testing.assert_allclose(back, t.stage_coords - center.stage_coords, atol=montage.pixel_size_micron * 1.5 / cos_t)


def test_rotation_90_swaps_detector_aspect():
    det = np.array([5760, 4096]) * 0.83 / 10_000
    shot_0 = set_shots_per_hole(2, 1.2, 0.6, det, rotation_angle=0)
    shot_90 = set_shots_per_hole(2, 1.2, 0.6, det, rotation_angle=90)
    assert shot_0 is not None and shot_90 is not None
    assert shot_90.in_hole == pytest.approx(shot_0.in_hole, abs=0.02)
    # Pattern rotated by 90 degrees: the axis the shots spread along swaps
    spread_0 = np.abs(np.array(shot_0.shots)).max(axis=0)
    spread_90 = np.abs(np.array(shot_90.shots)).max(axis=0)
    assert np.argmax(spread_0) != np.argmax(spread_90)
