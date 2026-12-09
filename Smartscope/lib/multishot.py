import cv2
import numpy as np
from numpy.typing import ArrayLike
import logging
from typing import List, Optional
from pydantic import BaseModel, Field
import io
import base64
import matplotlib.pyplot as plt
from matplotlib.patches import Circle, Rectangle, Ellipse, Polygon

from Smartscope.lib.Datatypes.models import generate_unique_id
from .mask_box import MaskBox
from .record_params import RecordParams

logger = logging.getLogger(__name__)



class MultiShot(BaseModel):
    n_shots:int
    shots: List
    in_hole: float
    coverage: float
    display: Optional[str] = Field(default=None, exclude=True)  # base64 PNG, regenerated from params, never saved
    params: Optional[RecordParams] = None
    cache_id:str = Field(default_factory=generate_unique_id)

    class Config:
        arbitrary_types_allowed =True

    @property
    def in_hole_percent(self):
        return round(self.in_hole * 100,1)
    
    @property
    def coverage_percent(self):
        return round(self.coverage * 100,1)
    
    def set_display(self,record_params: Optional[RecordParams]=None):
        record_params = record_params or self.params
        if record_params is None:
            return
        stream = display_multishot_matplotlib(self.shots,record_params.hole_size,record_params.beam_size_um,record_params.detector_size_um,
                                              tilt_angle=record_params.stage_tilt_angle, beam_shape=record_params.beam_shape,
                                              rotation_angle=record_params.rotation_angle)
        self.display=base64.b64encode(stream.getvalue()).decode()
        self.params = record_params


    
def beam_half_extent(beam_size, beam_shape='circle'):
    """Half of the beam extent along X/Y. For a square beam, beam_size is the diagonal."""
    if beam_shape == 'square':
        return beam_size / np.sqrt(2) / 2
    return beam_size / 2


def detector_angle_in_stage(rotation_angle:float) -> float:
    """Angle (deg) of the detector X axis in the stage frame, for a mdoc RotationAngle.

    Matches ProcessImage.pixel_to_stage: detector +x maps to the stage direction (-cos, sin)(RotationAngle),
    i.e. 180 - RotationAngle, which is -RotationAngle modulo 180 (enough for rectangles).
    """
    return -rotation_angle


def rotation_matrix(angle_deg:float) -> np.ndarray:
    theta = np.radians(angle_deg)
    c, s = np.cos(theta), np.sin(theta)
    return np.array([[c, -s], [s, c]])


def rotated_rect_corners(center, size, angle_deg:float=0) -> np.ndarray:
    """Corners (4x2, stage-frame um) of a rectangle of size (w,h) centered on center and rotated by angle_deg."""
    half = np.asarray(size, dtype=float) / 2
    local = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]]) * half
    return np.asarray(center, dtype=float) + local @ rotation_matrix(angle_deg).T


def display_multishot_matplotlib(shots, hole_size,beam_size_um,detector_size_um, tilt_angle=0, beam_shape='circle', rotation_angle=0):
    """Schematic in the stage frame (um): tilt axis horizontal, hole compressed along Y, detector rotated."""
    detector_angle = detector_angle_in_stage(rotation_angle)
    cos_t = abs(np.cos(np.radians(tilt_angle)))
    fig, ax = plt.subplots( nrows=1, ncols=1 )  # create figure & 1 axis
    ax.set_facecolor('#e6e6e6')  # outside of the hole
    hole = Ellipse([0,0],hole_size,hole_size*cos_t,facecolor='white', edgecolor='black',zorder=0,label='Hole')
    ax.add_patch(hole)
    limit = hole_size * 1.5 / 2
    ax.set_xlim([-limit,limit])
    ax.set_ylim([-limit,limit])
    ax.set_aspect('equal')
    for shot in shots:
        if beam_shape == 'square':
            side = 2*beam_half_extent(beam_size_um, beam_shape)
            ax.add_patch(Polygon(rotated_rect_corners(shot, [side, side], detector_angle), closed=True, fill=False,color='red',label='Beam'))
        else:
            ax.add_patch(Circle(shot,beam_size_um/2,fill=False,color='red',label='Beam'))
        ax.add_patch(Polygon(rotated_rect_corners(shot, detector_size_um, detector_angle), closed=True, label='Field of view'))
    ax.axhline(0, color='darkorange', linestyle='--', linewidth=1.2, zorder=0.5, label='Tilt axis')
    ax.set_title(f'Stage tilt: {tilt_angle:g}\N{DEGREE SIGN}; Detector rotation: {rotation_angle:g}\N{DEGREE SIGN}; {beam_shape} beam')
    output = io.BytesIO()
    fig.savefig(output, bbox_inches='tight')
    plt.close(fig)
    return output

def _draw_rect(mask, shot_um, size_um, angle_deg, box:MaskBox):
    """Fill a (possibly rotated) rectangle given in stage-frame um into a MaskBox mask."""
    if angle_deg % 90 == 0:
        # Axis-aligned: keep the original integer rectangle drawing
        size_um = np.asarray(size_um, dtype=float)
        if angle_deg % 180 != 0:
            size_um = size_um[::-1]
        half = (size_um/box.pix_size//2).astype(int)
        s = np.asarray(shot_um)/box.pix_size + box.center
        cv2.rectangle(mask,(s-half).astype(int),(s+half).astype(int),1,cv2.FILLED)
        return mask
    corners = rotated_rect_corners(shot_um, size_um, angle_deg)/box.pix_size + box.center
    cv2.fillPoly(mask, [np.round(corners).astype(np.int32)], 1)
    return mask


def make_beam_and_fov_masks(shots,beam_size,fov_size,box:MaskBox, beam_padding=1.1, beam_shape='circle', rotation_angle=0):
    radius = int(beam_size*beam_padding/2//box.pix_size)
    beam_side = 2*beam_half_extent(beam_size, beam_shape)*beam_padding
    detector_angle = detector_angle_in_stage(rotation_angle)
    beam_masks=[]
    fov_masks=[]
    for shot in shots:
        beam_mask = box.box()
        fov_mask = box.box()
        if beam_shape == 'square':
            _draw_rect(beam_mask, shot, [beam_side, beam_side], detector_angle, box)
        else:
            s = shot/box.pix_size + box.center
            cv2.circle(beam_mask,s.astype(int),radius,1,cv2.FILLED)
        _draw_rect(fov_mask, shot, fov_size, detector_angle, box)
        beam_masks.append(beam_mask)
        fov_masks.append(fov_mask)
    return beam_masks, fov_masks


def check_for_beam_fov_overlap(beam_masks,fov_masks,box):
    for i,f in enumerate(fov_masks):
        sum_box=box.box()
        sum_box+=f
        bm = beam_masks.copy()
        bm.pop(i)
        for j in bm:
            sum_box += j
        sum_box*=f
        if np.any(sum_box[sum_box>1]):
            # logger.info('Found beam overlap')
            return True

def check_fov_overlap(fov_masks,box):
    sum_box = box.box()
    for fov in fov_masks:
        sum_box += fov
    if np.any(sum_box[sum_box>1]):
        return True
        
def check_fraction_in_hole(fov_masks,box):
    sum_box = box.box()
    for fov in fov_masks:
        sum_box = sum_box + fov
    init_sum = sum_box.sum()
    if init_sum == 0:
        return 0, 0, 0
    masked_sum = sum_box * box.hole_mask
    sum_in_hole= masked_sum.sum()
    return sum_in_hole/init_sum, sum_in_hole, init_sum


def set_shots_per_hole(
        number_of_shots:int,
        hole_size:float,
        beam_size:float,
        image_size:np.ndarray,
        starting_angle:float=0,
        # consider_aspect=True,
        min_efficiency=0.85,
        tilt_angle:float=0,
        beam_shape:str='circle',
        rotation_angle:float=0,
    ):
    """Shot offsets are returned in the stage frame (um, as seen by the beam): x along the tilt axis, +y = stage +y."""
    # Work in the projected (image) frame: with the stage tilted around the X axis,
    # the hole appears compressed by cos(tilt) along Y. Beam and field of view are not affected.
    cos_t = abs(np.cos(np.radians(tilt_angle)))
    hole_area = np.pi*(hole_size/2)**2 * cos_t
    min_allowed_coverage = np.prod(image_size)/hole_area
    angle_between_shots = 2*np.pi / number_of_shots
    aspect= image_size[0]/image_size[1] 
    aspect_step = 1
    steps=1
    if aspect > 1:
        
        # aspect = image_size[0]/image_size[1] 
        aspect_step = 0.1
        steps=int((aspect-1)//aspect_step)
        logger.info(f'Not a square detector. Will run {steps} step of aspect ratio optimization.')

    # start_radius = (hole_size/2 - np.sqrt(np.sum(image_size**2))/2)
    #  if number_of_shots != 1 else 0
    start_radius = beam_size/2000 if number_of_shots != 1 else 0
    max_radius = hole_size/2
    box = MaskBox(hole_size=hole_size, cos_tilt=cos_t)
    beam_half = beam_half_extent(beam_size, beam_shape)
    # The aspect-ratio squash of the ring follows the detector axes, then the tilt squashes stage Y.
    ring_transform = np.diag([1, cos_t]) @ rotation_matrix(detector_angle_in_stage(rotation_angle))
    best_shots = None
    best_fraction_in_hole = 0
    best_hole_coverage = 0
    best_aspect_val = 0
    best_extra_rotation = 0
    best_radius = start_radius
    coarse_search = True

    initial_radius_step  = hole_size/10

    
    while True:
        if coarse_search:
            radius_step = initial_radius_step
            
            num_aspect_steps = 1
            radius=start_radius
            end_radius = max_radius
            angle_range = int(np.degrees(angle_between_shots/2)*1.2)
            initial_angle_step = int(angle_range/10)
            rotation_range = range(0,angle_range,initial_angle_step)
            logger.info(f'Coarse search with radius step: {radius_step:.2f} and angle step: {initial_angle_step:.2f}')
        else:
            radius_step = 0.02
            num_aspect_steps = steps
            
            radius = best_radius - initial_radius_step*2
            start_radius = radius
            end_radius = best_radius + initial_radius_step*2
            rotation_range = range(best_extra_rotation-initial_angle_step*2, best_extra_rotation+initial_angle_step*2+1)
            logger.info(f'Fine search with radius: {best_radius} +/- {initial_radius_step*2} and angle step: {best_extra_rotation} +/- {initial_angle_step*2}')

        for extra_rotation in rotation_range:
            center_shot = False
            hole_coverage=1
            in_hole=1
            
            running=True
            while running:
                
                for i in range(num_aspect_steps):

                    aspect_val = 1+i*aspect_step
                    # logger.debug(f'Radius: {radius:.2f}. Rotation: {extra_rotation}. Aspect: {aspect_val}')
                    shots = []
                    remaining_number_of_shots = number_of_shots
                    new_angle_between_shots = angle_between_shots
                    if radius >= beam_half+np.max(image_size)/2:
                        shots.append(np.array([0,0]))
                        remaining_number_of_shots -= 1
                        new_angle_between_shots = 2*np.pi / remaining_number_of_shots
                        center_shot=True
                    for j in range(remaining_number_of_shots):
                        angle = j*new_angle_between_shots + np.radians(extra_rotation+starting_angle)
                        shots.append(ring_transform @ np.array([np.cos(angle),np.sin(angle)/(aspect_val)])*radius)
                    beam_masks, fov_masks = make_beam_and_fov_masks(shots,beam_size,image_size,box,beam_shape=beam_shape,rotation_angle=rotation_angle)
                    if check_fov_overlap(fov_masks,box) or check_for_beam_fov_overlap(beam_masks,fov_masks,box):
                        continue
                    in_hole, init_in_hole, sum_in_hole = check_fraction_in_hole(fov_masks,box)
                    hole_coverage = (np.prod(image_size)*in_hole*number_of_shots)/hole_area
                    # print(f'Coverage: {hole_coverage:.2f}; Radius: {radius:.2f}; In Hole: {in_hole:.2f}; Init in Hole: {init_in_hole}; Sum in Hole: {sum_in_hole} ;Center hole: {center_shot};', end='\r')
                    if hole_coverage<=min_allowed_coverage and running:
                        # print('Stoppign iteration')
                        running=False
                    if in_hole > best_fraction_in_hole and in_hole > min_efficiency and hole_coverage > best_hole_coverage:
                        best_fraction_in_hole = in_hole
                        best_hole_coverage = hole_coverage
                        best_shots = shots.copy()
                        best_aspect_val=aspect_val
                        best_extra_rotation = extra_rotation
                        best_radius = radius
                        logger.debug(f'New Best Shot! Shots: {number_of_shots}; Rotation: {extra_rotation}; Radius: {radius}; Efficiency: {best_fraction_in_hole*100:.1f} %; Hole coverage: {best_hole_coverage} %; In Hole: {in_hole:.2f}; Init in Hole: {init_in_hole}; Sum in Hole: {sum_in_hole} ;Center hole: {center_shot}; Aspect val: {best_aspect_val}')

                    # time.sleep(0.2)
                if radius >= end_radius:
                    radius = start_radius
                    break
                radius += radius_step
                # print('Breaking out of loop', end='\r')
        if coarse_search:
            coarse_search=False
        elif best_shots is not None:
            logger.info(f'Shots: {number_of_shots}; Efficiency: {best_fraction_in_hole*100:.1f} %; Hole coverage: {best_hole_coverage*100:.1f} %; Aspect val: {best_aspect_val}')
            return MultiShot(n_shots=number_of_shots,
                        shots=[s.tolist() for s in best_shots],
                        in_hole= best_fraction_in_hole,
                        coverage= best_hole_coverage,
                        )
        else:
            logger.info(f'Shots: {number_of_shots}; No pattern statisfying the {min_efficiency*100:.1f} % minimum effeciency found')
            return


