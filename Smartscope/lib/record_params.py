'''
'''

import numpy as np
from typing import Literal
from pydantic import BaseModel, Field
import logging

logger = logging.getLogger(__name__)

 
class RecordParams(BaseModel):
    detector_size_x:int
    detector_size_y:int
    pixel_size:float
    beam_size:int
    hole_size:float
    stage_tilt_angle:float = 0
    beam_shape:Literal['circle','square'] = 'circle'
    rotation_angle:float = 0  # mdoc RotationAngle of the Record mag (detector vs. stage), degrees
    # Search settings from the multishot form, saved so the form can be refilled from multishot.json
    min_number_of_shots:int = 2
    max_number_of_shots:int = 2
    max_efficiency:float = 85  # Minimum % of the field of view inside the hole

    @property
    def detector_size(self):
        return np.array([self.detector_size_x,self.detector_size_y])

    @property
    def pixel_size_um(self):
        return self.pixel_size / 10_000
    
    @property
    def detector_size_um(self):
        return self.detector_size * self.pixel_size_um
    
    @property
    def beam_size_um(self):
        return self.beam_size / 1_000

    @property
    def cos_tilt(self):
        return abs(np.cos(np.radians(self.stage_tilt_angle)))
