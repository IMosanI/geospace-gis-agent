"""Geometry projection through Shapely 2's vectorised coordinate API."""
import numpy as np
import shapely


def transform(project, geometry):
    """Adapt pyproj's separate coordinate arrays, preserving the source dimension."""
    def apply(coordinates):
        return np.column_stack(project(*coordinates.T))

    return shapely.transform(geometry, apply, include_z=geometry.has_z)
