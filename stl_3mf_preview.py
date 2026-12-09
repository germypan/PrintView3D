"""Load polygon meshes and launch the PrintView3D viewer."""

from __future__ import annotations

from app_language import tr

import math
import os
import posixpath
import re
import struct
import sys
from urllib.parse import unquote
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from tkinter import filedialog, messagebox, ttk
import tkinter as tk

from ascii_mesh import read_ascii_mesh


DEFAULT_COLOR = "#8fb8d8"
MODEL_EXTENSIONS = (".stl", ".3mf", ".obj", ".ply", ".fbx")
MAX_DRAW_FACES = 2600
DRAG_DRAW_FACES = 520
UNIT_MM = {"micron": 0.001, "millimeter": 1.0, "centimeter": 10.0,
           "inch": 25.4, "foot": 304.8, "meter": 1000.0}


def model_file_types() -> list[tuple[str, str]]:
    return [
        (tr("Modelli 3D", "3D models"), " ".join(f"*{extension}" for extension in MODEL_EXTENSIONS)),
        *((extension[1:].upper(), f"*{extension}") for extension in MODEL_EXTENSIONS),
        (tr("Tutti i file", "All files"), "*.*"),
    ]


@dataclass
class Triangle:
    a: tuple[float, float, float]
    b: tuple[float, float, float]
    c: tuple[float, float, float]
    color: str = DEFAULT_COLOR


def parse_model(path: str) -> tuple[list[Triangle], int]:
    extension = os.path.splitext(path)[1].lower()
    if extension == ".stl":
        return parse_stl(path), 1
    if extension == ".3mf":
        return parse_3mf(path)
    if extension in MODEL_EXTENSIONS:
        faces, parts = read_ascii_mesh(path)
        return [Triangle(*face) for face in faces], parts
    raise ValueError(tr('Formato non supportato. Scegli STL, 3MF, OBJ, PLY o FBX.', 'Unsupported format. Choose STL, 3MF, OBJ, PLY, or FBX.'))


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def child(parent: ET.Element, name: str) -> ET.Element | None:
    return next((element for element in parent if local_name(element.tag) == name), None)


def attribute(element: ET.Element, name: str) -> str | None:
    return next((value for key, value in element.attrib.items() if local_name(key) == name), None)


def parse_stl(path: str) -> list[Triangle]:
    size = os.path.getsize(path)
    with open(path, "rb") as source:
        header = source.read(84)
        if len(header) >= 84:
            count = struct.unpack_from("<I", header, 80)[0]
            if 84 + count * 50 == size:
                result: list[Triangle] = []
                source.seek(84)
                for _ in range(count):
                    record = source.read(50)
                    values = struct.unpack("<12fH", record)
                    result.append(Triangle(tuple(values[3:6]), tuple(values[6:9]), tuple(values[9:12])))
                return result

        source.seek(0)
        data = source.read().decode("utf-8", errors="ignore")
    vertices = [tuple(float(value) for value in match) for match in re.findall(
        r"\bvertex\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)", data, re.IGNORECASE
    )]
    if len(vertices) < 3:
        raise ValueError(tr('Il file STL non contiene triangoli leggibili.', 'The STL file contains no readable triangles.'))
    return [Triangle(vertices[i], vertices[i + 1], vertices[i + 2]) for i in range(0, len(vertices) - 2, 3)]


def hex_color(value: str | None) -> str:
    if not value:
        return DEFAULT_COLOR
    value = value.strip()
    if re.fullmatch(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", value):
        return "#" + value[1:7]
    return DEFAULT_COLOR


def parse_transform(text: str | None, unit_mm: float = 1.0) -> tuple[float, ...]:
    if not text:
        return (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)
    values = tuple(float(value) for value in text.split())
    if len(values) != 12:
        return (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)
    return values[:9] + tuple(value * unit_mm for value in values[9:])


def apply_transform(point: tuple[float, float, float], matrix: tuple[float, ...]) -> tuple[float, float, float]:
    x, y, z = point
    return (
        matrix[0] * x + matrix[3] * y + matrix[6] * z + matrix[9],
        matrix[1] * x + matrix[4] * y + matrix[7] * z + matrix[10],
        matrix[2] * x + matrix[5] * y + matrix[8] * z + matrix[11],
    )


def compose_transform(outer: tuple[float, ...], inner: tuple[float, ...]) -> tuple[float, ...]:
    basis = ((inner[0], inner[3], inner[6]), (inner[1], inner[4], inner[7]), (inner[2], inner[5], inner[8]))
    out = []
    for row in range(3):
        for col in range(3):
            out.append(sum(outer[row + k * 3] * basis[k][col] for k in range(3)))
    shift = apply_transform((inner[9], inner[10], inner[11]), outer)
    return tuple(out) + shift


def parse_3mf(path: str) -> tuple[list[Triangle], int]:
    with zipfile.ZipFile(path, "r") as archive:
        names = archive.namelist()
        # The package relationship identifies the primary payload. Do not rely
        # on ZIP member order: projects can contain extra .model parts first.
        by_lower_name = {name.replace("\\", "/").lower(): name for name in names}
        model_name = None
        root_rels = by_lower_name.get("_rels/.rels")
        if root_rels:
            try:
                relationships = ET.fromstring(archive.read(root_rels))
                for relationship in relationships:
                    if local_name(relationship.tag).lower() != "relationship":
                        continue
                    rel_type = relationship.get("Type", "").lower()
                    if not rel_type.endswith("/3dmodel") or relationship.get("TargetMode", "").lower() == "external":
                        continue
                    target = unquote(relationship.get("Target", "")).replace("\\", "/")
                    part_name = posixpath.normpath(target.lstrip("/"))
                    model_name = by_lower_name.get(part_name.lower())
                    if model_name:
                        break
            except ET.ParseError:
                model_name = None
        if model_name is None:
            model_name = by_lower_name.get("3d/3dmodel.model")
        if model_name is None:
            model_name = next((name for name in names if name.lower().endswith(".model") and name.lower().startswith("3d/")), None)
        if model_name is None:
            raise ValueError(tr('Nel file 3MF non trovo il modello 3D.', 'No 3D model was found in the 3MF file.'))
        def find_model_part(part_path: str | None) -> str:
            if not part_path:
                return model_name
            normalized = posixpath.normpath(unquote(part_path).replace("\\", "/").lstrip("/"))
            if normalized == ".." or normalized.startswith("../"):
                return ""
            return by_lower_name.get(normalized.lower(), "")

        model_cache: dict[str, tuple[dict[str, dict], dict[str, list[str]]]] = {}

        def load_model(part_name: str) -> tuple[dict[str, dict], dict[str, list[str]]]:
            cache_key = part_name.lower()
            if cache_key in model_cache:
                return model_cache[cache_key]
            root = ET.fromstring(archive.read(part_name))
            unit_mm = UNIT_MM.get(root.get("unit", "millimeter"), 1.0)
            resources = child(root, "resources")
            materials: dict[str, list[str]] = {}
            objects: dict[str, dict] = {}
            if resources is not None:
                for resource in resources:
                    kind = local_name(resource.tag)
                    rid = resource.get("id", "")
                    if kind in ("basematerials", "colorgroup"):
                        materials[rid] = [hex_color(attribute(entry, "displaycolor") or attribute(entry, "color")) for entry in resource]
                    elif kind == "object":
                        mesh = child(resource, "mesh")
                        comps = child(resource, "components")
                        vertices: list[tuple[float, float, float]] = []
                        faces: list[tuple[int, int, int, str, int]] = []
                        if mesh is not None:
                            vertex_list = child(mesh, "vertices")
                            triangle_list = child(mesh, "triangles")
                            if vertex_list is not None:
                                vertices = [tuple(float(v.get(axis, "0")) * unit_mm for axis in "xyz")
                                            for v in vertex_list]
                            if triangle_list is not None:
                                for tri in triangle_list:
                                    faces.append((int(tri.get("v1", "0")), int(tri.get("v2", "0")), int(tri.get("v3", "0")), tri.get("pid", ""), int(tri.get("p1", "0"))))
                        components = []
                        if comps is not None:
                            components = [
                                (comp.get("objectid", ""), parse_transform(comp.get("transform"), unit_mm),
                                 attribute(comp, "path"))
                                for comp in comps
                            ]
                        objects[rid] = {"vertices": vertices, "faces": faces, "components": components}
            model_cache[cache_key] = (objects, materials)
            return objects, materials

        root_objects, _ = load_model(model_name)
        root_xml = ET.fromstring(archive.read(model_name))
        build_unit_mm = UNIT_MM.get(root_xml.get("unit", "millimeter"), 1.0)
        build = child(root_xml, "build")
        build_items = [item for item in build if local_name(item.tag) == "item"] if build is not None else []

        def expand(
            object_id: str,
            transform: tuple[float, ...],
            part_name: str,
            stack: tuple[tuple[str, str], ...] = (),
        ) -> list[Triangle]:
            if len(stack) >= 32:
                return []
            objects, materials = load_model(part_name)
            key = (part_name.lower(), object_id)
            if key in stack or object_id not in objects:
                return []
            obj = objects[object_id]
            result: list[Triangle] = []
            a, b, c, d, e, f, g, h, i = transform[:9]
            mirrored = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g) < 0
            for i1, i2, i3, pid, material_index in obj["faces"]:
                vertices = obj["vertices"]
                if min(i1, i2, i3) < 0 or max(i1, i2, i3) >= len(vertices):
                    continue
                color = DEFAULT_COLOR
                colors = materials.get(pid, [])
                if colors and 0 <= material_index < len(colors):
                    color = colors[material_index]
                if mirrored:
                    i2, i3 = i3, i2
                result.append(Triangle(
                    apply_transform(vertices[i1], transform),
                    apply_transform(vertices[i2], transform),
                    apply_transform(vertices[i3], transform),
                    color,
                ))
            for child_id, child_transform, child_path in obj["components"]:
                target_model = find_model_part(child_path) if child_path else part_name
                if target_model:
                    result.extend(expand(child_id, compose_transform(transform, child_transform), target_model, stack + (key,)))
            return result

        triangles: list[Triangle] = []
        for item in build_items:
            item_model = find_model_part(attribute(item, "path")) if attribute(item, "path") else model_name
            if item_model:
                transform = parse_transform(item.get("transform"), build_unit_mm)
                triangles.extend(expand(item.get("objectid", ""), transform, item_model))
        if not triangles:
            for object_id, obj in root_objects.items():
                if obj["faces"]:
                    triangles.extend(expand(object_id, parse_transform(None), model_name))
    if not triangles:
        raise ValueError(tr('Il file 3MF non contiene triangoli leggibili. Verifica che il pacchetto includa modelli collegati validi.', 'The 3MF file contains no readable triangles. Check that the package includes valid linked models.'))
    return triangles, len(build_items) if build_items else len(root_objects)


class PreviewApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(tr('PrintView3D | Anteprima STL e 3MF', 'PrintView3D | STL and 3MF Preview'))
        self.root.geometry("1120x760")
        self.root.minsize(720, 480)
        self.root.configure(bg="#10151c")

        self.triangles: list[Triangle] = []
        self.draw_triangles: list[Triangle] = []
        self.drag_triangles: list[Triangle] = []
        self.center = (0.0, 0.0, 0.0)
        self.radius = 1.0
        self.yaw = -0.65
        self.pitch = 0.45
        self.zoom = 1.0
        self.drag_origin: tuple[int, int] | None = None
        self.is_dragging = False
        self.file_path = ""
        self.parts = 0
        self.after_id: str | None = None
        self._build_ui()
        self.root.bind("<Control-o>", lambda _event: self.open_file())
        self.root.bind("<Configure>", self._on_root_resize)

    def _build_ui(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TButton", padding=(12, 8), font=("Segoe UI", 9), relief="flat", borderwidth=0)
        style.configure("Accent.TButton", background="#52d1bd", foreground="#10201f", padding=(15, 9), font=("Segoe UI", 9, "bold"))
        style.map("TButton", background=[("active", "#364454"), ("!active", "#27313d")], foreground=[("!disabled", "#e9f0f7")])
        style.map("Accent.TButton", background=[("active", "#7ce4d5"), ("!active", "#52d1bd")], foreground=[("!disabled", "#10201f")])

        toolbar = tk.Frame(self.root, bg="#1a222c", height=66)
        toolbar.pack(fill="x")
        toolbar.pack_propagate(False)
        brand = tk.Frame(toolbar, bg="#1a222c")
        brand.pack(side="left", padx=(16, 20), pady=10)
        tk.Label(brand, text="?", bg="#1a222c", fg="#52d1bd", font=("Segoe UI Symbol", 20, "bold")).pack(side="left", padx=(0, 9))
        brand_text = tk.Frame(brand, bg="#1a222c")
        brand_text.pack(side="left")
        tk.Label(brand_text, text="PRINTVIEW3D", bg="#1a222c", fg="#f2f6fa", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        tk.Label(brand_text, text="STL  �  3MF", bg="#1a222c", fg="#8fa0b1", font=("Segoe UI", 8)).pack(anchor="w")
        ttk.Button(toolbar, text=tr('+  Apri modello', '+  Open model'), style="Accent.TButton", command=self.open_file).pack(side="left", padx=(0, 10), pady=11)
        ttk.Button(toolbar, text="Adatta", command=self.fit_view).pack(side="left", padx=4, pady=11)
        ttk.Button(toolbar, text="Isometrica", command=self.isometric_view).pack(side="left", padx=4, pady=11)
        ttk.Button(toolbar, text="Frontale", command=self.front_view).pack(side="left", padx=4, pady=11)
        self.file_label = tk.Label(toolbar, text=tr('Pronto per aprire un modello', 'Ready to open a model'), bg="#1a222c", fg="#b8c5d2", anchor="e", font=("Segoe UI", 9))
        self.file_label.pack(side="right", padx=16, fill="x", expand=True)

        stage = tk.Frame(self.root, bg="#10151c", padx=12, pady=12)
        stage.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(stage, bg="#111821", highlightthickness=1, highlightbackground="#293542", cursor="fleur")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _event: self.schedule_render())
        self.canvas.bind("<ButtonPress-1>", self._start_drag)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._end_drag)
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.canvas.bind("<Button-4>", lambda _event: self._zoom(1.12))
        self.canvas.bind("<Button-5>", lambda _event: self._zoom(1 / 1.12))

        bottom = tk.Frame(self.root, bg="#1a222c", height=36)
        bottom.pack(fill="x")
        bottom.pack_propagate(False)
        self.status_dot = tk.Label(bottom, text="?", bg="#1a222c", fg="#52d1bd", font=("Segoe UI", 8))
        self.status_dot.pack(side="left", padx=(14, 7))
        self.status = tk.Label(bottom, text="Apri STL o 3MF � trascina per ruotare � rotellina per zoom", bg="#1a222c", fg="#aeb9c7", anchor="w", font=("Segoe UI", 9))
        self.status.pack(side="left", fill="both", expand=True)
        menu = tk.Menu(self.root)
        file_menu = tk.Menu(menu, tearoff=False)
        file_menu.add_command(label="Apri.", accelerator="Ctrl+O", command=self.open_file)
        file_menu.add_separator()
        file_menu.add_command(label="Esci", command=self.root.destroy)
        menu.add_cascade(label="File", menu=file_menu)
        view_menu = tk.Menu(menu, tearoff=False)
        view_menu.add_command(label=tr('Adatta al modello', 'Fit to model'), command=self.fit_view)
        view_menu.add_command(label=tr('Vista isometrica', 'Isometric view'), command=self.isometric_view)
        view_menu.add_command(label=tr('Vista frontale', 'Front view'), command=self.front_view)
        menu.add_cascade(label="Vista", menu=view_menu)
        self.root.config(menu=menu)
        self._draw_empty()

    def _draw_empty(self) -> None:
        self.canvas.delete("all")
        width, height = max(self.canvas.winfo_width(), 1), max(self.canvas.winfo_height(), 1)
        cx, cy = width / 2, height / 2
        for x in range(0, width, 64):
            self.canvas.create_line(x, 0, x, height, fill="#18222d")
        for y in range(0, height, 64):
            self.canvas.create_line(0, y, width, y, fill="#18222d")
        self.canvas.create_rectangle(cx - 205, cy - 94, cx + 205, cy + 96, fill="#151f29", outline="#293846", width=1)
        self.canvas.create_oval(cx - 30, cy - 62, cx + 30, cy - 2, fill="#203c42", outline="#315b5e", width=1)
        self.canvas.create_text(cx, cy - 32, text="?", fill="#52d1bd", font=("Segoe UI Symbol", 22, "bold"))
        self.canvas.create_text(cx, cy + 20, text=tr('Anteprima 3D', '3D preview'), fill="#f2f6fa", font=("Segoe UI", 15, "bold"))
        self.canvas.create_text(cx, cy + 52, text=tr('Apri un modello STL o 3MF per iniziare', 'Open an STL or 3MF model to get started'), fill="#91a3b6", font=("Segoe UI", 9))

    def open_file(self) -> None:
        path = filedialog.askopenfilename(
            title=tr('Apri un modello 3D', 'Open a 3D model'),
            filetypes=model_file_types(),
        )
        if not path:
            return
        try:
            ext = os.path.splitext(path)[1].lower()
            triangles, parts = parse_model(path)
            self.triangles = triangles
            self.draw_triangles = self._reduce_for_display(triangles)
            self.drag_triangles = self._sample_faces(triangles, DRAG_DRAW_FACES)
            self.file_path = path
            self.parts = parts
            self._calculate_bounds()
            self.zoom = 1.0
            self.file_label.config(text=os.path.basename(path))
            dimensions = self._dimensions()
            shown = len(self.draw_triangles)
            suffix = f" | anteprima ridotta a {shown:,} facce" if shown < len(triangles) else ""
            self.status.config(text=f"{ext[1:].upper()} | {len(triangles):,} triangoli | {parts} parti | dimensioni {dimensions[0]:.1f} x {dimensions[1]:.1f} x {dimensions[2]:.1f}{suffix}")
            self.schedule_render()
        except Exception as exc:
            messagebox.showerror(tr('Impossibile aprire il file', 'Unable to open the file'), str(exc), parent=self.root)

    @staticmethod
    def _reduce_for_display(triangles: list[Triangle]) -> list[Triangle]:
        return PreviewApp._sample_faces(triangles, MAX_DRAW_FACES)

    @staticmethod
    def _sample_faces(triangles: list[Triangle], limit: int) -> list[Triangle]:
        if len(triangles) <= limit:
            return triangles
        stride = math.ceil(len(triangles) / limit)
        return triangles[::stride]

    def _calculate_bounds(self) -> None:
        if not self.triangles:
            return
        xs, ys, zs = [], [], []
        for tri in self.triangles:
            for point in (tri.a, tri.b, tri.c):
                xs.append(point[0]); ys.append(point[1]); zs.append(point[2])
        low = (min(xs), min(ys), min(zs))
        high = (max(xs), max(ys), max(zs))
        self.center = tuple((low[i] + high[i]) / 2 for i in range(3))
        self.radius = max(math.sqrt(sum((high[i] - low[i]) ** 2 for i in range(3))) / 2, 1e-6)

    def _dimensions(self) -> tuple[float, float, float]:
        xs, ys, zs = [], [], []
        for tri in self.triangles:
            for p in (tri.a, tri.b, tri.c):
                xs.append(p[0]); ys.append(p[1]); zs.append(p[2])
        return max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)

    def fit_view(self) -> None:
        self.zoom = 1.0
        self.schedule_render()

    def isometric_view(self) -> None:
        self.yaw, self.pitch = -0.65, 0.45
        self.zoom = 1.0
        self.schedule_render()

    def front_view(self) -> None:
        self.yaw, self.pitch = 0.0, 0.0
        self.zoom = 1.0
        self.schedule_render()

    def _start_drag(self, event: tk.Event) -> None:
        self.drag_origin = (event.x, event.y)
        self.is_dragging = True

    def _drag(self, event: tk.Event) -> None:
        if self.drag_origin is None:
            return
        x, y = self.drag_origin
        self.yaw += (event.x - x) * 0.009
        self.pitch = max(-1.5, min(1.5, self.pitch + (event.y - y) * 0.009))
        self.drag_origin = (event.x, event.y)
        self.schedule_render(10)

    def _end_drag(self, _event: tk.Event) -> None:
        self.drag_origin = None
        self.is_dragging = False
        self.schedule_render(100)

    def _wheel(self, event: tk.Event) -> None:
        self._zoom(1.12 if event.delta > 0 else 1 / 1.12)

    def _zoom(self, factor: float) -> None:
        self.zoom = max(0.08, min(20.0, self.zoom * factor))
        self.schedule_render()

    def _on_root_resize(self, _event: tk.Event) -> None:
        if self.triangles:
            self.schedule_render()

    def schedule_render(self, delay_ms: int = 24) -> None:
        if self.after_id is not None:
            self.root.after_cancel(self.after_id)
        self.after_id = self.root.after(delay_ms, self.render)

    @staticmethod
    def _shade(color: str, amount: float) -> str:
        value = tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
        factor = max(0.25, min(1.0, amount))
        return "#%02x%02x%02x" % tuple(int(channel * factor) for channel in value)

    def render(self) -> None:
        self.after_id = None
        if not self.triangles:
            self._draw_empty()
            return
        width, height = max(self.canvas.winfo_width(), 1), max(self.canvas.winfo_height(), 1)
        cx, cy = width / 2, height / 2
        scale = min(width, height) * 0.43 / self.radius * self.zoom
        cy += 10
        cyaw, syaw = math.cos(self.yaw), math.sin(self.yaw)
        cpitch, spitch = math.cos(self.pitch), math.sin(self.pitch)

        def camera(point: tuple[float, float, float]) -> tuple[float, float, float]:
            x, y, z = (point[i] - self.center[i] for i in range(3))
            x1, z1 = cyaw * x + syaw * z, -syaw * x + cyaw * z
            y1, z2 = cpitch * y - spitch * z1, spitch * y + cpitch * z1
            return x1, y1, z2

        projected = []
        active_triangles = self.drag_triangles if self.is_dragging else self.draw_triangles
        for tri in active_triangles:
            a, b, c = camera(tri.a), camera(tri.b), camera(tri.c)
            depth = (a[2] + b[2] + c[2]) / 3
            ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
            vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
            nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
            length = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
            light = abs((nx * -0.3 + ny * 0.55 + nz * 0.78) / length)
            color = self._shade(tri.color, 0.35 + light * 0.65)
            points = (cx + a[0] * scale, cy - a[1] * scale, cx + b[0] * scale, cy - b[1] * scale, cx + c[0] * scale, cy - c[1] * scale)
            projected.append((depth, points, color))

        projected.sort(key=lambda item: item[0])
        self.canvas.delete("all")
        for _, points, color in projected:
            self.canvas.create_polygon(points, fill=color, outline="", smooth=False)
        if len(self.draw_triangles) < len(self.triangles):
            note = "Rotazione fluida � dettagli ripristinati al rilascio" if self.is_dragging else f"Anteprima ottimizzata � {len(self.draw_triangles):,} facce visualizzate"
            self.canvas.create_text(14, 13, text=note, anchor="nw", fill="#91a3b6", font=("Segoe UI", 9))


def main() -> None:
    from meshview_gpu import GPUPreviewApp
    app = GPUPreviewApp()
    initial_file = next((arg for arg in sys.argv[1:] if os.path.splitext(arg)[1].lower() in MODEL_EXTENSIONS), None)
    if initial_file:
        try:
            app._load_model(os.path.abspath(initial_file))
        except Exception as exc:
            messagebox.showerror(tr('Impossibile aprire il file', 'Unable to open the file'), str(exc), parent=app.tk_root)
    app.run()


if __name__ == "__main__":
    main()

