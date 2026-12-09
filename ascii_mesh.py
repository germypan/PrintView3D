"""Read polygonal geometry from text OBJ, PLY and FBX files."""

import math
import re
from pathlib import Path


def _vertex(values):
    point = tuple(map(float, values))
    if len(point) != 3 or not all(map(math.isfinite, point)):
        raise ValueError("Coordinate del vertice non valide.")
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
                raise ValueError("Indice OBJ non valido.")
            faces.append(face)
    if pending:
        raise ValueError("Riga OBJ incompleta.")
    return [(vertices, faces)]


def _ply(source):
    if source.readline().strip() != "ply":
        raise ValueError("Intestazione PLY mancante.")
    elements = []
    ascii_format = False
    for line in source:
        fields = line.split()
        if not fields:
            continue
        if fields[0] == "format":
            if fields != ["format", "ascii", "1.0"]:
                raise ValueError("È supportato solo PLY ASCII 1.0.")
            ascii_format = True
        elif fields[0] == "element":
            _, name, count = fields
            elements.append((name, int(count), []))
        elif fields[0] == "property" and elements:
            elements[-1][2].append((fields[-1], fields[1] == "list"))
        elif fields[0] == "end_header":
            break
    else:
        raise ValueError("Intestazione PLY incompleta.")
    if not ascii_format:
        raise ValueError("Formato PLY ASCII non dichiarato.")

    vertices, faces = [], []
    for name, count, properties in elements:
        if count < 0:
            raise ValueError("Conteggio PLY non valido.")
        for _ in range(count):
            fields = source.readline().split()
            values = {}
            offset = 0
            for key, is_list in properties:
                if offset >= len(fields):
                    raise ValueError("Riga PLY incompleta.")
                if is_list:
                    size = int(fields[offset])
                    offset += 1
                    if size < 0 or offset + size > len(fields):
                        raise ValueError("Lista PLY non valida.")
                    values[key] = fields[offset:offset + size]
                    offset += size
                else:
                    values[key] = fields[offset]
                    offset += 1
            if not fields or offset != len(fields):
                raise ValueError("Riga PLY non valida.")
            if name == "vertex":
                vertices.append(_vertex(values[key] for key in ("x", "y", "z")))
            elif name == "face":
                indices = values.get("vertex_indices", values.get("vertex_index"))
                if not isinstance(indices, list):
                    raise ValueError("Indici delle facce PLY mancanti.")
                faces.append(list(map(int, indices)))
    return [(vertices, faces)]


_FBX_ARRAY = re.compile(
    r"(?m)^[ \t]*(Vertices|PolygonVertexIndex)\s*:[ \t]*"
    r"(?:\*(\d+)\s*\{\s*a\s*:\s*([^}]*)\}|([\d.,+eE\s-]+))"
)


def _fbx(source):
    text = re.sub(r'("(?:[^"\\]|\\.)*")|;[^\r\n]*', r"\1", source.read())
    if text.startswith("Kaydara FBX Binary"):
        raise ValueError("Il file FBX è binario. Esportalo come FBX ASCII.")
    meshes = []
    vertices = None
    for name, count, array, legacy in _FBX_ARRAY.findall(text):
        fields = (array or legacy).replace(",", " ").split()
        if count and len(fields) != int(count):
            raise ValueError("Array FBX incompleto.")
        if name == "Vertices":
            if len(fields) % 3:
                raise ValueError("Coordinate FBX incomplete.")
            vertices = [_vertex(fields[i:i + 3]) for i in range(0, len(fields), 3)]
            continue
        if vertices is None:
            raise ValueError("Vertici della mesh FBX mancanti.")
        faces, face = [], []
        for index in map(int, fields):
            face.append(index if index >= 0 else -index - 1)
            if index < 0:
                faces.append(face)
                face = []
        if face:
            raise ValueError("Poligono FBX incompleto.")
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
            raise ValueError("Impossibile triangolare una faccia del modello.")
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
                    raise ValueError("Indice o faccia non valida.")
                triangles.extend(_triangulate([vertices[index] for index in face]))
    except UnicodeDecodeError as exc:
        raise ValueError(f"Il file {extension.upper()[1:]} deve essere in formato ASCII.") from exc
    except KeyError as exc:
        raise ValueError("Proprietà della mesh mancante.") from exc
    if not triangles:
        raise ValueError("Il modello non contiene facce leggibili.")
    return triangles, parts
