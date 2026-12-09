"""Read polygonal geometry from text OBJ, PLY and FBX files."""

from app_language import tr

import math
import re
from pathlib import Path


def _vertex(values):
    point = tuple(map(float, values))
    if len(point) != 3 or not all(map(math.isfinite, point)):
        raise ValueError(tr('Coordinate del vertice non valide.', 'Invalid vertex coordinates.'))
    return point


def _obj(source):
    vertices, faces = [], []
    pending = ""
    for line in source:
        line = line.partition("#")[0].strip()
        if line.endswith("\\"):
            pending += line[:-1] + " "
            continue
        fields = (pending + line).split()
        pending = ""
        if fields and fields[0] == "v":
            vertices.append(_vertex(fields[1:4]))
        elif fields and fields[0] == "f":
            indices = [int(field.split("/")[0]) for field in fields[1:]]
            face = [index - 1 if index > 0 else len(vertices) + index for index in indices]
            if 0 in indices or any(index < 0 for index in face):
                raise ValueError(tr('Indice OBJ non valido.', 'Invalid OBJ index.'))
            faces.append(face)
    if pending:
        raise ValueError(tr('Riga OBJ incompleta.', 'Incomplete OBJ line.'))
    return [(vertices, faces)]


def _ply(source):
    if source.readline().strip() != "ply":
        raise ValueError(tr('Intestazione PLY mancante.', 'Missing PLY header.'))
    elements = []
    ascii_format = False
    for line in source:
        fields = line.split()
        if not fields:
            continue
        if fields[0] == "format":
            if fields != ["format", "ascii", "1.0"]:
                raise ValueError(tr('È supportato solo PLY ASCII 1.0.', 'Only PLY ASCII 1.0 is supported.'))
            ascii_format = True
        elif fields[0] == "element":
            _, name, count = fields
            elements.append((name, int(count), []))
        elif fields[0] == "property" and elements:
            elements[-1][2].append((fields[-1], fields[1] == "list"))
        elif fields[0] == "end_header":
            break
    else:
        raise ValueError(tr('Intestazione PLY incompleta.', 'Incomplete PLY header.'))
    if not ascii_format:
        raise ValueError(tr('Formato PLY ASCII non dichiarato.', 'PLY ASCII format was not declared.'))

    vertices, faces = [], []
    for name, count, properties in elements:
        if count < 0:
            raise ValueError(tr('Conteggio PLY non valido.', 'Invalid PLY element count.'))
        for _ in range(count):
            fields = source.readline().split()
            values = {}
            offset = 0
            for key, is_list in properties:
                if offset >= len(fields):
                    raise ValueError(tr('Riga PLY incompleta.', 'Incomplete PLY row.'))
                if is_list:
                    size = int(fields[offset])
                    offset += 1
                    if size < 0 or offset + size > len(fields):
                        raise ValueError(tr('Lista PLY non valida.', 'Invalid PLY list.'))
                    values[key] = fields[offset:offset + size]
                    offset += size
                else:
                    values[key] = fields[offset]
                    offset += 1
            if not fields or offset != len(fields):
                raise ValueError(tr('Riga PLY non valida.', 'Invalid PLY row.'))
            if name == "vertex":
                vertices.append(_vertex(values[key] for key in ("x", "y", "z")))
            elif name == "face":
                indices = values.get("vertex_indices", values.get("vertex_index"))
                if not isinstance(indices, list):
                    raise ValueError(tr('Indici delle facce PLY mancanti.', 'Missing PLY face indices.'))
                faces.append(list(map(int, indices)))
    return [(vertices, faces)]


_FBX_ARRAY = re.compile(
    r"(?m)^[ \t]*(Vertices|PolygonVertexIndex)\s*:[ \t]*"
    r"(?:\*(\d+)\s*\{\s*a\s*:\s*([^}]*)\}|([\d.,+eE\s-]+))"
)


def _fbx(source):
    text = re.sub(r'("(?:[^"\\]|\\.)*")|;[^\r\n]*', r"\1", source.read())
    if text.startswith("Kaydara FBX Binary"):
        raise ValueError(tr('Il file FBX è binario. Esportalo come FBX ASCII.', 'This FBX is binary. Export it as ASCII FBX.'))
    meshes = []
    vertices = None
    for name, count, array, legacy in _FBX_ARRAY.findall(text):
        fields = (array or legacy).replace(",", " ").split()
        if count and len(fields) != int(count):
            raise ValueError(tr('Array FBX incompleto.', 'Incomplete FBX array.'))
        if name == "Vertices":
            if len(fields) % 3:
                raise ValueError(tr('Coordinate FBX incomplete.', 'Incomplete FBX coordinates.'))
            vertices = [_vertex(fields[i:i + 3]) for i in range(0, len(fields), 3)]
            continue
        if vertices is None:
            raise ValueError(tr('Vertici della mesh FBX mancanti.', 'Missing FBX mesh vertices.'))
        faces, face = [], []
        for index in map(int, fields):
            face.append(index if index >= 0 else -index - 1)
            if index < 0:
                faces.append(face)
                face = []
        if face:
            raise ValueError(tr('Poligono FBX incompleto.', 'Incomplete FBX polygon.'))
        meshes.append((vertices, faces))
        vertices = None
    return meshes


def _triangulate(points):
    if len(points) == 3:
        yield tuple(points)
        return
    # Project onto the coordinate plane with the largest signed area.
    planes = ((0, 1), (1, 2), (2, 0))
    projections = [[(point[x], point[y]) for point in points] for x, y in planes]
    areas = [
        sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(poly, poly[1:] + poly[:1]))
        for poly in projections
    ]
    axis = max(range(3), key=lambda i: abs(areas[i]))
    polygon = projections[axis]
    winding = 1 if areas[axis] > 0 else -1

    def side(a, b, c):
        x, y = polygon[a]
        bx, by = polygon[b]
        cx, cy = polygon[c]
        return winding * ((bx - x) * (cy - y) - (by - y) * (cx - x))

    remaining = list(range(len(points)))
    while len(remaining) > 3:
        for i, b in enumerate(remaining):
            a, c = remaining[i - 1], remaining[(i + 1) % len(remaining)]
            if side(a, b, c) <= 0:
                continue
            if any(side(a, b, p) >= 0 and side(b, c, p) >= 0 and side(c, a, p) >= 0
                   for p in remaining if p not in (a, b, c)):
                continue
            yield points[a], points[b], points[c]
            del remaining[i]
            break
        else:
            raise ValueError(tr('Impossibile triangolare una faccia del modello.', 'Unable to triangulate a model face.'))
    yield tuple(points[i] for i in remaining)


def read_ascii_mesh(path):
    extension = Path(path).suffix.lower()
    parser = {".obj": _obj, ".ply": _ply, ".fbx": _fbx}[extension]
    try:
        with open(path, encoding="utf-8-sig") as source:
            meshes = parser(source)
        triangles = []
        parts = 0
        for vertices, faces in meshes:
            if faces:
                parts += 1
            for face in faces:
                if len(face) > 3 and face[0] == face[-1]:
                    face = face[:-1]
                if len(face) < 3 or any(index < 0 or index >= len(vertices) for index in face):
                    raise ValueError(tr('Indice o faccia non valida.', 'Invalid index or face.'))
                triangles.extend(_triangulate([vertices[index] for index in face]))
    except UnicodeDecodeError as exc:
        raise ValueError(tr('Il file {0} deve essere in formato ASCII.', 'The {0} file must use ASCII format.').format(extension.upper()[1:])) from exc
    except KeyError as exc:
        raise ValueError(tr('Proprietà della mesh mancante.', 'Missing mesh property.')) from exc
    if not triangles:
        raise ValueError(tr('Il modello non contiene facce leggibili.', 'The model contains no readable faces.'))
    return triangles, parts
