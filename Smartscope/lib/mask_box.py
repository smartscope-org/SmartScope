'''
'''
import cv2
import numpy as np
import logging
logger = logging.getLogger(__name__)


class MaskBox:
    
    def __init__(self,hole_size:float,box_size:int=100,padding_fraction=0.2, cos_tilt:float=1):
        self.hole_size = hole_size
        self.box_size = box_size
        self.cos_tilt = cos_tilt
        self.pix_size = (self.hole_size*(1+padding_fraction))/self.box_size
        self.center = (np.array(self.box().shape) /2).astype(int)
    
    def box(self):
        return np.zeros([self.box_size]*2)
    
    @property
    def hole_mask(self):
        """Projected hole: an ellipse compressed by cos(tilt) along Y (tilt axis along X)."""
        radius = int(self.hole_size/2//self.pix_size)
        mask = self.box()
        if self.cos_tilt == 1:
            return cv2.circle(mask,self.center,radius,1,cv2.FILLED)
        axes = (radius, int(round(radius*self.cos_tilt)))
        return cv2.ellipse(mask,tuple(int(c) for c in self.center),axes,0,0,360,1,cv2.FILLED)
