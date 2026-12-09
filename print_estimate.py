"""Geometry-based estimates for the model alone, prior to slicing."""

import math
from dataclasses import dataclass

import numpy as np


PLA_DENSITY = 1.24  # g/cm³
FILAMENT_DIAMETER = 1.75  # mm
SHELL_THICKNESS = 0.8  # mm
INFILL = 0.15


@dataclass(frozen=True)
class PrintEstimate:
    volume_cm3: float
    pla_grams: float
    filament_metres: float


def estimate_print(faces, vertex_indices, vertex_count, radius) -> PrintEstimate | None:
    """Estimate material from centered, scaled triangles and their welded vertex indices."""
    if len(faces) < 4 or len(faces) % 2:
        return None

    # Encode the undirected edge and its direction as an integer. A closed,
    # consistently oriented surface has one edge of each direction per pair.
    corners = vertex_indices.reshape(-1, 3)
    codes = np.empty(3 * len(faces), dtype=np.int64)
    for i in range(3):
        start, end = corners[:, i], corners[:, (i + 1) % 3]
        if np.any(start == end):
            return None
        codes[i::3] = 2 * (np.minimum(start, end) * vertex_count + np.maximum(start, end)) + (start > end)
    codes.sort()
    forward, reverse = codes[::2], codes[1::2]
    if (np.any(forward & 1) or np.any(reverse != forward + 1)
            or np.any(forward[:-1] == forward[1:])):
        return None

    # The origin lies near the mesh center to reduce cancellation.
    a, b, c = np.moveaxis(faces.astype(np.float64), 1, 0)
    volume = abs(float(np.einsum("ij,ij->", a, np.cross(b, c)))) * radius ** 3 / 6
    if volume <= 0 or not math.isfinite(volume):
        return None
    double_areas = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    if np.any(double_areas == 0):
        return None
    area = float(double_areas.sum()) * radius ** 2 / 2
    if not math.isfinite(area):
        return None
    # Surface area × thickness is a first-order estimate. Cap overlapping
    # walls at the solid volume before applying infill to the remaining core.
    shell = min(volume, area * SHELL_THICKNESS)
    pla_volume = shell + (volume - shell) * INFILL
    filament_area = math.pi * (FILAMENT_DIAMETER / 2) ** 2
    return PrintEstimate(volume / 1000, pla_volume / 1000 * PLA_DENSITY, pla_volume / filament_area / 1000)
