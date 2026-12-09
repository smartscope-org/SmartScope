
import numpy as np
from math import radians, cos
from scipy.spatial.distance import cdist

class ProcessImage:

    @staticmethod
    def closest_node(node, nodes, num=1):
        nodes = np.stack((nodes))
        cd = cdist(node, nodes)
        index = cd.argmin()
        dist = nodes[index] - node
        return index, dist

    @staticmethod
    def pixel_to_stage(dist, tile, tiltAngle=0, return_vector=False):
        apix = tile.PixelSpacing / 10_000
        dist *= apix
        if return_vector:
            specimen_dist, vector = ProcessImage.rotate_axis(dist, tile.RotationAngle, return_vector=True)
            vector = np.append(vector, tile.StagePosition)
        specimen_dist = ProcessImage.rotate_axis(dist,tile.RotationAngle)
        coords = tile.StagePosition + specimen_dist / \
            np.array([1, cos(radians(round(tiltAngle, 1)))])
        if return_vector:
            return np.around(coords, decimals=3), vector
        return np.around(coords, decimals=3)

    @staticmethod
    def stage_offset_to_pixel(stage_offset, rotation_angle, pixel_size_um, tilt_angle=0):
        """Inverse of pixel_to_stage for an offset: stage offset (um) -> image pixel offset.

        pixel_to_stage computes stage = StagePosition + rotate_axis(-pixel_offset * apix, RotationAngle) / [1, cos(tilt)].
        """
        specimen = np.asarray(stage_offset, dtype=float) * np.array([1, cos(radians(round(tilt_angle, 1)))])
        return -ProcessImage.rotate_axis(specimen, -rotation_angle) / pixel_size_um

    @staticmethod
    def rotate_axis(coord, angle, return_vector=False):
        theta = np.radians(angle)
        c, s = np.cos(theta), np.sin(theta)
        R = np.array(((c, -s), (s, c)))
        rotated = np.sum(R * np.reshape(coord, (-1, 1)), axis=0)
        if return_vector:
            return rotated, R
        return rotated
    
    @staticmethod
    def pixel_to_stage_from_vectors(coord, transform_vector:str):
        # transform_vector = np.array(transform_vector.split(' ')).astype(float)
        x = np.sum(coord * transform_vector[:2]) + transform_vector[-2]
        y = np.sum(coord * transform_vector[2:4]) + transform_vector[-1]
        return np.array([x, y])
    
    @staticmethod
    def pixel_spacing_from_vectors(transform_vector:str):
        spacing_x = np.sqrt(np.sum(np.power(transform_vector[:2],2)))
        spacing_y = np.sqrt(np.sum(np.power(transform_vector[2:4],2)))
        return np.mean([spacing_x,spacing_y]) * 10_000