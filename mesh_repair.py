"""Lightweight mesh inspection and conservative STL repair helpers."""

from __future__ import annotations

from app_language import tr

import math
from collections import defaultdict, deque
from typing import Iterable

from stl_3mf_preview import Triangle


def _vertex_key(point: tuple[float, float, float], tolerance: float) -> tuple[int, int, int]:
    return tuple(int(round(value / tolerance)) for value in point)


def _prepare(triangles: Iterable[Triangle]):
    faces = list(triangles)
    points = [p for tri in faces for p in (tri.a, tri.b, tri.c)]
    if not points:
        return faces, [], [], 1e-7, 1.0
    if any(not all(math.isfinite(value) for value in point) for point in points):
        raise ValueError(tr('La mesh contiene coordinate NaN o infinite; non posso analizzarla in sicurezza.', 'The mesh contains NaN or infinite coordinates and cannot be inspected safely.'))
    lows = [min(p[axis] for p in points) for axis in range(3)]
    highs = [max(p[axis] for p in points) for axis in range(3)]
    diagonal = math.sqrt(sum((highs[i] - lows[i]) ** 2 for i in range(3))) or 1.0
    tolerance = max(diagonal * 1e-8, 1e-7)
    keys = [tuple(_vertex_key(p, tolerance) for p in (tri.a, tri.b, tri.c)) for tri in faces]
    return faces, keys, points, tolerance, diagonal


def _face_area2(tri: Triangle) -> float:
    ax, ay, az = tri.a
    bx, by, bz = tri.b
    cx, cy, cz = tri.c
    ux, uy, uz = bx - ax, by - ay, bz - az
    vx, vy, vz = cx - ax, cy - ay, cz - az
    nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    return nx * nx + ny * ny + nz * nz


def _topology(faces: list[Triangle], keys: list[tuple]) -> tuple[int, int, int]:
    edges: dict[tuple, list[tuple[int, tuple, tuple]]] = defaultdict(list)
    for index, face in enumerate(keys):
        for start, end in ((face[0], face[1]), (face[1], face[2]), (face[2], face[0])):
            if start != end:
                edges[tuple(sorted((start, end)))].append((index, start, end))
    boundary = sum(1 for uses in edges.values() if len(uses) == 1)
    non_manifold = sum(1 for uses in edges.values() if len(uses) > 2)
    winding_conflicts = sum(
        1 for uses in edges.values()
        if len(uses) == 2 and uses[0][1] == uses[1][1] and uses[0][2] == uses[1][2]
    )
    return boundary, non_manifold, winding_conflicts


def inspect_mesh(triangles: Iterable[Triangle]) -> dict[str, int | bool]:
    faces, keys, _, _, diagonal = _prepare(triangles)
    if not faces:
        return {"triangles": 0, "degenerate": 0, "duplicate": 0, "boundary_edges": 0,
                "non_manifold_edges": 0, "winding_conflicts": 0, "needs_repair": True}
    area_threshold = max(diagonal ** 4 * 1e-24, 1e-28)
    degenerate = sum(1 for tri, key in zip(faces, keys) if len(set(key)) < 3 or _face_area2(tri) <= area_threshold)
    seen: set[tuple] = set()
    duplicate = 0
    valid_faces: list[Triangle] = []
    valid_keys: list[tuple] = []
    for tri, key in zip(faces, keys):
        if len(set(key)) < 3 or _face_area2(tri) <= area_threshold:
            continue
        canonical = tuple(sorted(key))
        if canonical in seen:
            duplicate += 1
            continue
        seen.add(canonical)
        valid_faces.append(tri)
        valid_keys.append(key)
    boundary, non_manifold, conflicts = _topology(valid_faces, valid_keys)
    return {
        "triangles": len(faces), "degenerate": degenerate, "duplicate": duplicate,
        "boundary_edges": boundary, "non_manifold_edges": non_manifold,
        "winding_conflicts": conflicts,
        "needs_repair": bool(degenerate or duplicate or boundary or non_manifold or conflicts),
    }


def repair_mesh(triangles: Iterable[Triangle]) -> tuple[list[Triangle], dict[str, int | bool]]:
    faces, keys, _, _, diagonal = _prepare(triangles)
    area_threshold = max(diagonal ** 4 * 1e-24, 1e-28)
    kept: list[Triangle] = []
    kept_keys: list[tuple] = []
    seen: set[tuple] = set()
    removed_degenerate = removed_duplicate = 0
    for tri, key in zip(faces, keys):
        if len(set(key)) < 3 or _face_area2(tri) <= area_threshold:
            removed_degenerate += 1
            continue
        canonical = tuple(sorted(key))
        if canonical in seen:
            removed_duplicate += 1
            continue
        seen.add(canonical)
        kept.append(tri)
        kept_keys.append(key)

    # Build constraints so every shared manifold edge runs in opposite directions.
    edges: dict[tuple, list[tuple[int, bool]]] = defaultdict(list)
    for index, face in enumerate(kept_keys):
        for start, end in ((face[0], face[1]), (face[1], face[2]), (face[2], face[0])):
            if start == end:
                continue
            edge = tuple(sorted((start, end)))
            edges[edge].append((index, start == edge[0]))
    adjacency: dict[int, list[tuple[int, bool]]] = defaultdict(list)
    for uses in edges.values():
        if len(uses) == 2:
            (left, left_forward), (right, right_forward) = uses
            must_differ = left_forward == right_forward
            adjacency[left].append((right, must_differ))
            adjacency[right].append((left, must_differ))

    flips: dict[int, bool] = {}
    for start in range(len(kept)):
        if start in flips:
            continue
        flips[start] = False
        pending = deque([start])
        while pending:
            current = pending.popleft()
            for other, must_differ in adjacency[current]:
                wanted = flips[current] ^ must_differ
                if other not in flips:
                    flips[other] = wanted
                    pending.append(other)

    repaired = [
        Triangle(tri.a, tri.c, tri.b, tri.color) if flips.get(index, False) else tri
        for index, tri in enumerate(kept)
    ]
    repaired, filled_holes = _fill_small_planar_holes(repaired, max(diagonal * 1e-6, 1e-7), diagonal)
    result = inspect_mesh(repaired)
    result["removed_degenerate"] = removed_degenerate
    result["removed_duplicate"] = removed_duplicate
    result["reoriented_faces"] = sum(flips.values())
    result["filled_holes"] = filled_holes
    result["repaired_triangles"] = len(repaired)
    return repaired, result


def _fill_small_planar_holes(triangles: list[Triangle], tolerance: float, diagonal: float) -> tuple[list[Triangle], int]:
    """Cap only small, planar, convex boundary loops; leave ambiguous holes untouched."""
    faces, keys, _, _, _ = _prepare(triangles)
    representatives: dict[tuple, tuple[float, float, float]] = {}
    edges: dict[tuple, list[tuple[tuple, tuple, str]]] = defaultdict(list)
    for tri, key in zip(faces, keys):
        for vertex_key, point in zip(key, (tri.a, tri.b, tri.c)):
            representatives.setdefault(vertex_key, point)
        for start, end in ((key[0], key[1]), (key[1], key[2]), (key[2], key[0])):
            if start != end:
                edges[tuple(sorted((start, end)))].append((start, end, tri.color))

    boundary = [(uses[0][0], uses[0][1], uses[0][2]) for uses in edges.values() if len(uses) == 1]
    outgoing: dict[tuple, list[tuple[tuple, str]]] = defaultdict(list)
    incoming: dict[tuple, int] = defaultdict(int)
    for start, end, color in boundary:
        outgoing[start].append((end, color))
        incoming[end] += 1
    eligible = {vertex for vertex, values in outgoing.items() if len(values) == 1 and incoming.get(vertex, 0) == 1}
    used: set[tuple[tuple, tuple]] = set()
    additions: list[Triangle] = []
    filled = 0

    for start, _, _ in boundary:
        if start not in eligible or (start, outgoing[start][0][0]) in used:
            continue
        loop = [start]
        colors: list[str] = []
        current = start
        valid = True
        for _ in range(41):
            if current not in eligible or len(outgoing.get(current, ())) != 1:
                valid = False
                break
            nxt, color = outgoing[current][0]
            used.add((current, nxt))
            colors.append(color)
            if nxt == start:
                break
            if nxt in loop:
                valid = False
                break
            loop.append(nxt)
            current = nxt
        else:
            valid = False
        if not valid or len(loop) < 3 or len(loop) > 40 or current == start and len(colors) != len(loop):
            continue

        points = [representatives[key] for key in loop]
        center = tuple(sum(point[axis] for point in points) / len(points) for axis in range(3))
        nx = ny = nz = 0.0
        for i, point in enumerate(points):
            nxt = points[(i + 1) % len(points)]
            nx += (point[1] - nxt[1]) * (point[2] + nxt[2])
            ny += (point[2] - nxt[2]) * (point[0] + nxt[0])
            nz += (point[0] - nxt[0]) * (point[1] + nxt[1])
        normal_length = math.sqrt(nx * nx + ny * ny + nz * nz)
        if normal_length <= diagonal * diagonal * 1e-12:
            continue
        normal = (nx / normal_length, ny / normal_length, nz / normal_length)
        if max(abs(sum((point[axis] - center[axis]) * normal[axis] for axis in range(3))) for point in points) > tolerance:
            continue
        drop_axis = max(range(3), key=lambda axis: abs(normal[axis]))
        projected = [tuple(point[axis] for axis in range(3) if axis != drop_axis) for point in points]
        turns = []
        for i, p0 in enumerate(projected):
            p1, p2 = projected[(i + 1) % len(projected)], projected[(i + 2) % len(projected)]
            turns.append((p1[0] - p0[0]) * (p2[1] - p1[1]) - (p1[1] - p0[1]) * (p2[0] - p1[0]))
        nonzero = [turn for turn in turns if abs(turn) > tolerance * tolerance]
        if not nonzero or any((turn > 0) != (nonzero[0] > 0) for turn in nonzero):
            continue

        color = colors[0] if colors else "#8fb8d8"
        for i, point in enumerate(points):
            nxt = points[(i + 1) % len(points)]
            # Reverse the existing boundary direction so the cap shares opposed edges.
            additions.append(Triangle(center, nxt, point, color))
        filled += 1
    return triangles + additions, filled


def write_ascii_stl(path: str, triangles: Iterable[Triangle], solid_name: str = "PrintView3D_repaired") -> None:
    safe_name = "".join(c if c.isalnum() or c in "_-" else "_" for c in solid_name) or "repaired_mesh"
    with open(path, "w", encoding="ascii", newline="\n") as output:
        output.write(f"solid {safe_name}\n")
        for tri in triangles:
            ax, ay, az = tri.a
            bx, by, bz = tri.b
            cx, cy, cz = tri.c
            ux, uy, uz = bx - ax, by - ay, bz - az
            vx, vy, vz = cx - ax, cy - ay, cz - az
            nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
            length = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
            nx, ny, nz = nx / length, ny / length, nz / length
            output.write(f"  facet normal {nx:.9g} {ny:.9g} {nz:.9g}\n    outer loop\n")
            for x, y, z in (tri.a, tri.b, tri.c):
                output.write(f"      vertex {x:.9g} {y:.9g} {z:.9g}\n")
            output.write("    endloop\n  endfacet\n")
        output.write(f"endsolid {safe_name}\n")


