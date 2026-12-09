
from typing import List
import logging
import numpy as np

from .base_image import BaseImage
from .target import Target
from .process_image import ProcessImage


logger = logging.getLogger(__name__)

class Targets:

    @staticmethod
    def create_targets_from_box(
            targets: List,
            montage: BaseImage,
            target_type: str = 'square',
            convert_to_stage: bool = True,
            force_mdoc=False
        ):
        output_targets = []
        if isinstance(targets, tuple) or len(targets) == 2:
            targets, labels = targets
        else:
            labels = [None] * len(targets)
        for target, label in zip(targets, labels):
            t = Target(target, quality=label)
            if convert_to_stage:
                t.convert_image_coords_to_stage(montage, force_legacy=force_mdoc)
            t.set_area_radius(target_type)
            output_targets.append(t)

        output_targets.sort(key=lambda x: (x.stage_x, x.stage_y))
        return output_targets

    @staticmethod
    def create_targets_from_center(targets: List, montage: BaseImage, force_mdoc=False, convert_to_stage: bool=True):
        output_targets = []
        for target in targets:
            t = Target(target,from_center=True)
            if convert_to_stage:
                t.convert_image_coords_to_stage(montage, force_legacy=force_mdoc)
            output_targets.append(t)

        output_targets.sort(key=lambda x: (x.stage_x, x.stage_y))
        return output_targets

    @staticmethod
    def create_targets_from_stage_offsets(center: Target, offsets_um: List, montage: BaseImage, tilt_angle: float = 0):
        """Create targets offset from center in stage coordinates.

        offsets_um are in the stage frame as seen by the beam (projected), so the Y offset is divided by
        cos(tilt) to get specimen stage coordinates. The image-shift at acquisition multiplies it back.
        Pixel coordinates are derived from the stage offsets only for display.
        """
        cos_t = np.cos(np.radians(tilt_angle))
        output_targets = []
        for offset in np.asarray(offsets_um, dtype=float).reshape(-1, 2):
            stage_offset = offset / np.array([1, cos_t])
            pixel_offset = ProcessImage.stage_offset_to_pixel(
                stage_offset, montage.rotation_angle, montage.pixel_size_micron, tilt_angle
            )
            t = Target(np.round(center.coords + pixel_offset).astype(int).tolist(), from_center=True)
            t.stage_x, t.stage_y = (center.stage_coords + stage_offset).tolist()
            t.stage_z = center.stage_z
            output_targets.append(t)

        output_targets.sort(key=lambda x: (x.stage_x, x.stage_y))
        return output_targets
