"""GPU accelerated full mesh viewer used by PrintView3D."""

from __future__ import annotations

import ctypes
import hashlib
import json
import math
import os
import queue
import subprocess
import sys
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox
import threading
import urllib.request
import webbrowser

import numpy as np
import pygame
from OpenGL.GL import *
from OpenGL.GLU import gluUnProject

from stl_3mf_preview import parse_3mf, parse_stl
from mesh_repair import inspect_mesh, repair_mesh, write_ascii_stl

APP_NAME = "PrintView3D"
APP_VERSION = "1.0.18"
RELEASE_API = "https://api.github.com/repos/germypan/PrintView3D/releases/latest"
RELEASE_PAGE = "https://github.com/germypan/PrintView3D/releases/latest"


def resource_path(relative_path: str) -> str:
    bundle_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(bundle_dir, relative_path)


def _color_surface_patches(faces: np.ndarray, face_normals: np.ndarray) -> np.ndarray:
    """Color curved walls uniformly and distinguish flat planes by height."""
    colors = np.empty((len(faces), 3), dtype=np.uint8)
    wall_color = np.array((67, 196, 159), dtype=np.uint8)
    plane_palette = np.array((
        (169, 133, 230),
        (244, 209, 113),
        (245, 112, 121),
        (88, 173, 235),
        (244, 159, 78),
    ), dtype=np.uint8)

    horizontal = np.abs(face_normals[:, 2]) >= 0.92
    colors[~horizontal] = wall_color
    if np.any(horizontal):
        centers = faces.mean(axis=1)
        z_values = centers[horizontal, 2]
        z_extent = max(float(np.ptp(faces[:, :, 2])), 1.0)
        tolerance = z_extent * 1e-4
        levels = np.rint((z_values - float(z_values.min())) / tolerance).astype(np.int64)
        _, level_ids = np.unique(levels, return_inverse=True)
        colors[horizontal] = plane_palette[level_ids % len(plane_palette)]
    return colors


class GPUPreviewApp:
    def __init__(self) -> None:
        pygame.init()
        pygame.font.init()
        pygame.display.gl_set_attribute(pygame.GL_DEPTH_SIZE, 24)
        pygame.display.gl_set_attribute(pygame.GL_DOUBLEBUFFER, 1)
        try:
            pygame.display.gl_set_attribute(pygame.GL_CONTEXT_MAJOR_VERSION, 2)
            pygame.display.gl_set_attribute(pygame.GL_CONTEXT_MINOR_VERSION, 1)
            pygame.display.gl_set_attribute(pygame.GL_CONTEXT_PROFILE_MASK, pygame.GL_CONTEXT_PROFILE_COMPATIBILITY)
        except pygame.error:
            pass
        self.width, self.height = 1120, 760
        pygame.display.set_mode((self.width, self.height), pygame.OPENGL | pygame.DOUBLEBUF | pygame.RESIZABLE)
        try:
            pygame.display.set_icon(pygame.image.load(resource_path(os.path.join("assets", "printview3d.png"))))
        except (pygame.error, OSError):
            pass
        pygame.display.set_caption(f"{APP_NAME} | STL e 3MF")
        self.clock = pygame.time.Clock()
        self.font = pygame.font.SysFont("Segoe UI", 15)
        self.small_font = pygame.font.SysFont("Segoe UI", 12)
        self.brand_font = pygame.font.SysFont("Segoe UI", 15, bold=True)
        self.triangle_count = 0
        self.parts = 0
        self.dimensions = (0.0, 0.0, 0.0)
        self.model_radius = 1.0
        self.file_path = ""
        self.vbo = 0
        self.color_vbo = 0
        self.base_color_bytes: np.ndarray | None = None
        self.surface_face_colors: np.ndarray | None = None
        self.surface_colors = False
        self.yaw, self.pitch, self.zoom = -37.0, 26.0, 1.0
        self.dragging = False
        self.mouse_pos = (0, 0)
        self.measure_mode = False
        self.show_dimensions = False
        self.measure_points: list[np.ndarray] = []
        self.sidebar_open = True
        self.sidebar_width = 320
        self.explorer_current_dir = ""
        self.explorer_entries: list[tuple[str, str, bool]] = []
        self.explorer_scroll = 0
        self.explorer_search = ""
        self.search_focused = False
        self.explorer_loading = False
        self.explorer_generation = 0
        self.explorer_queue: queue.Queue[dict] = queue.Queue()
        self.mesh_action_queue: queue.Queue[dict] = queue.Queue()
        self.mesh_action_running = False
        self.repaired_triangles = None
        self.update_queue: queue.Queue[dict] = queue.Queue()
        self.update_check_running = False
        self.update_available: str | None = None
        self.update_url = RELEASE_PAGE
        self.update_asset_url = ""
        self.update_digest = ""
        self.update_download_running = False
        self.restart_for_update = False
        self.last_mouse = (0, 0)
        self.status = "Premi O o Ctrl+O per aprire un file STL o 3MF"
        self.tk_root = tk.Tk()
        self.tk_root.withdraw()
        self._init_gl()
        self._refresh_explorer("")
        self._start_update_check()

    def _init_gl(self) -> None:
        glClearColor(0.055, 0.075, 0.095, 1.0)
        glEnable(GL_DEPTH_TEST)
        glDepthFunc(GL_LEQUAL)
        glEnable(GL_MULTISAMPLE)
        glEnable(GL_LIGHTING)
        glEnable(GL_LIGHT0)
        glEnable(GL_COLOR_MATERIAL)
        glColorMaterial(GL_FRONT_AND_BACK, GL_AMBIENT_AND_DIFFUSE)
        glLightModeli(GL_LIGHT_MODEL_TWO_SIDE, GL_TRUE)
        glShadeModel(GL_SMOOTH)
        glEnable(GL_NORMALIZE)
        glLightfv(GL_LIGHT0, GL_POSITION, (0.35, 0.65, 1.0, 0.0))
        glLightModelfv(GL_LIGHT_MODEL_AMBIENT, (0.10, 0.11, 0.13, 1.0))
        glLightfv(GL_LIGHT0, GL_DIFFUSE, (0.78, 0.81, 0.86, 1.0))
        glLightfv(GL_LIGHT0, GL_AMBIENT, (0.18, 0.19, 0.22, 1.0))
        glMaterialfv(GL_FRONT_AND_BACK, GL_SPECULAR, (0.0, 0.0, 0.0, 1.0))
        glMaterialf(GL_FRONT_AND_BACK, GL_SHININESS, 0.0)
        self._set_projection()

    def _set_projection(self) -> None:
        view_width = self.width - (self.sidebar_width if self.sidebar_open else 0)
        aspect = max(view_width / max(self.height, 1), 0.1)
        glMatrixMode(GL_PROJECTION)
        glLoadIdentity()
        glOrtho(-1.35 * aspect, 1.35 * aspect, -1.35, 1.35, -8.0, 8.0)
        glMatrixMode(GL_MODELVIEW)

    def _load_model(self, path: str) -> None:
        ext = os.path.splitext(path)[1].lower()
        if ext == ".stl":
            triangles, parts = parse_stl(path), 1
        elif ext == ".3mf":
            triangles, parts = parse_3mf(path)
        else:
            raise ValueError("Formato non supportato. Scegli STL o 3MF.")
        if not triangles:
            raise ValueError("Il modello non contiene facce leggibili.")

        self.repaired_triangles = None
        self._set_model_triangles(triangles, path, parts)

    def _set_model_triangles(self, triangles, path: str, parts: int = 1) -> None:
        if not triangles:
            raise ValueError("Il modello non contiene facce leggibili.")
        ext = os.path.splitext(path)[1].lower()

        # Keep every face; use the GPU depth buffer instead of dropping or sorting faces.
        faces = np.asarray([(t.a, t.b, t.c) for t in triangles], dtype=np.float32)
        low = faces.min(axis=(0, 1))
        high = faces.max(axis=(0, 1))
        center = (low + high) * 0.5
        radius = max(float(np.linalg.norm(high - low)) * 0.5, 1e-8)
        self.model_radius = radius
        self.dimensions = tuple(float(v) for v in (high - low))
        faces = (faces - center) / radius

        flat = faces.reshape(-1, 3)
        face_normals = np.cross(faces[:, 1] - faces[:, 0], faces[:, 2] - faces[:, 0])
        lengths = np.linalg.norm(face_normals, axis=1)
        face_normals /= np.maximum(lengths[:, None], 1e-12)
        # STL usually repeats each vertex per face. Weld equal positions temporarily
        # so the GPU receives smooth vertex normals instead of visible triangle edges.
        unique, inverse = np.unique(flat, axis=0, return_inverse=True)
        accum = np.zeros((len(unique), 3), dtype=np.float32)
        np.add.at(accum, inverse, np.repeat(face_normals, 3, axis=0))
        accum /= np.maximum(np.linalg.norm(accum, axis=1)[:, None], 1e-12)
        normals = accum[inverse]

        colors = np.empty((len(flat), 3), dtype=np.float32)
        color_cache: dict[str, tuple[float, float, float]] = {}
        for i, tri in enumerate(triangles):
            rgb = color_cache.get(tri.color)
            if rgb is None:
                rgb = tuple(int(tri.color[j:j + 2], 16) / 255 for j in (1, 3, 5))
                color_cache[tri.color] = rgb
            colors[i * 3:i * 3 + 3] = rgb

        # Keep curved/vertical walls in one color. Separate horizontal
        # surfaces by their height, so stepped and recessed planes remain visible
        # even when their normals point in the same direction.
        surface_face_colors = _color_surface_patches(faces, face_normals)
        base_color_bytes = np.clip(colors * 255.0, 0, 255).astype(np.uint8)
        use_surface_colors = True
        active_colors = (
            np.repeat(surface_face_colors, 3, axis=0).astype(np.float32) / 255.0
            if use_surface_colors else colors
        )

        geometry = np.empty((len(flat), 6), dtype=np.float32)
        geometry[:, 0:3] = flat
        geometry[:, 3:6] = normals
        new_vbo = glGenBuffers(1)
        glBindBuffer(GL_ARRAY_BUFFER, new_vbo)
        glBufferData(GL_ARRAY_BUFFER, geometry.nbytes, geometry, GL_STATIC_DRAW)
        new_color_vbo = glGenBuffers(1)
        glBindBuffer(GL_ARRAY_BUFFER, new_color_vbo)
        glBufferData(GL_ARRAY_BUFFER, active_colors.nbytes, active_colors, GL_DYNAMIC_DRAW)
        glBindBuffer(GL_ARRAY_BUFFER, 0)
        if self.vbo:
            glDeleteBuffers(1, [self.vbo])
        if self.color_vbo:
            glDeleteBuffers(1, [self.color_vbo])
        self.vbo = new_vbo
        self.color_vbo = new_color_vbo
        self.base_color_bytes = base_color_bytes
        self.surface_face_colors = surface_face_colors
        self.surface_colors = use_surface_colors
        self.triangle_count = len(triangles)
        self.parts = parts
        self.file_path = path
        self.zoom, self.yaw, self.pitch = 1.0, -37.0, 26.0
        dims = high - low
        self.measure_points.clear()
        self.status = f"{ext[1:].upper()}  |  {self.triangle_count:,} facce complete  |  {parts} parti"
        pygame.display.set_caption(f"{APP_NAME} | {os.path.basename(path)}")
        del geometry, active_colors, colors, normals, accum, unique, inverse, flat, faces

    def _toggle_surface_colors(self) -> None:
        if not self.vbo or self.color_vbo == 0:
            return
        self.surface_colors = not self.surface_colors
        if self.surface_colors:
            colors = np.repeat(self.surface_face_colors, 3, axis=0).astype(np.float32) / 255.0
            self.status = "Pareti curve color menta; piani orizzontali distinti per altezza"
        else:
            colors = self.base_color_bytes.astype(np.float32) / 255.0
            self.status = "Colori originali del modello"
        glBindBuffer(GL_ARRAY_BUFFER, self.color_vbo)
        glBufferData(GL_ARRAY_BUFFER, colors.nbytes, colors, GL_DYNAMIC_DRAW)
        glBindBuffer(GL_ARRAY_BUFFER, 0)

    def _open_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Apri un modello 3D",
            filetypes=[("Modelli 3D", "*.stl *.3mf"), ("STL", "*.stl"), ("3MF", "*.3mf"), ("Tutti i file", "*.*")],
        )
        if not path:
            return
        try:
            self._load_model(path)
        except Exception as exc:
            messagebox.showerror("Impossibile aprire il file", str(exc), parent=self.tk_root)

    def _start_mesh_action(self, action: str) -> None:
        if not self.file_path:
            self.status = "Apri prima un modello STL o 3MF"
            return
        if self.mesh_action_running:
            return
        self.mesh_action_running = True
        self.status = "Controllo della mesh in corso..." if action == "inspect" else "Riparazione base in corso..."
        path = self.file_path
        current = self.repaired_triangles

        def work() -> None:
            try:
                if current is not None:
                    triangles = current
                    parts = self.parts
                elif path.lower().endswith(".stl"):
                    triangles, parts = parse_stl(path), 1
                else:
                    triangles, parts = parse_3mf(path)
                if len(triangles) > 200_000:
                    raise ValueError("Il controllo automatico è limitato a 200.000 triangoli per contenere l'uso di memoria. Il file originale resta invariato.")
                if action == "inspect":
                    self.mesh_action_queue.put({"action": action, "path": path, "report": inspect_mesh(triangles)})
                else:
                    repaired, report = repair_mesh(triangles)
                    self.mesh_action_queue.put({"action": action, "path": path, "triangles": repaired, "parts": parts, "report": report})
            except Exception as exc:
                self.mesh_action_queue.put({"action": action, "path": path, "error": str(exc)})

        threading.Thread(target=work, daemon=True).start()

    def _handle_mesh_action_results(self) -> None:
        while True:
            try:
                result = self.mesh_action_queue.get_nowait()
            except queue.Empty:
                return
            self.mesh_action_running = False
            if result.get("path") and result["path"] != self.file_path:
                continue
            if result.get("error"):
                self.status = "Controllo mesh non riuscito"
                messagebox.showerror("Controllo mesh", result["error"], parent=self.tk_root)
                continue
            report = result["report"]
            if result["action"] == "inspect":
                self.status = "Controllo mesh completato"
                details = (
                    f"Triangoli: {report['triangles']:,}\n"
                    f"Triangoli degeneri: {report['degenerate']:,}\n"
                    f"Facce duplicate: {report['duplicate']:,}\n"
                    f"Bordi aperti: {report['boundary_edges']:,}\n"
                    f"Bordi non-manifold: {report['non_manifold_edges']:,}\n"
                    f"Conflitti di orientamento: {report['winding_conflicts']:,}\n\n"
                )
                if report["needs_repair"]:
                    details += "La mesh presenta problemi rilevabili. Usa Ripara per rimuovere degeneri e duplicati, uniformare l'orientamento e chiudere piccoli fori planari convessi. Le aperture più complesse restano segnalate per evitare modifiche geometriche incerte."
                else:
                    details += "Non ho trovato difetti topologici comuni."
                messagebox.showinfo("Controllo mesh", details, parent=self.tk_root)
            else:
                repaired = result["triangles"]
                self.repaired_triangles = repaired
                self._set_model_triangles(repaired, self.file_path, result["parts"])
                self.status = (
                    f"Riparata: rimossi {report['removed_degenerate']} degeneri, "
                    f"{report['removed_duplicate']} duplicati; chiusi {report['filled_holes']} fori"
                )
                remaining = report["boundary_edges"]
                message = (
                    "Riparazione base completata.\n\n"
                    f"Facce rimosse: {report['removed_degenerate'] + report['removed_duplicate']:,}\n"
                    f"Facce riorientate: {report['reoriented_faces']:,}\n"
                    f"Piccoli fori piani chiusi: {report['filled_holes']:,}\n"
                    f"Bordi aperti rimasti: {remaining:,}\n\n"
                    "Sono stati chiusi solo piccoli fori planari convessi; quelli ambigui restano segnalati. La riparazione non modifica ancora il file su disco. Premi Salva come STL per esportare la mesh riparata."
                )
                if self.file_path.lower().endswith(".3mf"):
                    message += "\n\nL'esportazione STL appiattisce il progetto e non mantiene parti o colori 3MF."
                messagebox.showinfo("Riparazione mesh", message, parent=self.tk_root)

    def _save_repaired_model(self) -> None:
        if self.repaired_triangles is None:
            self.status = "Ripara prima la mesh per poter salvare una copia riparata"
            messagebox.showinfo("Salva modello", self.status, parent=self.tk_root)
            return
        base = os.path.splitext(os.path.basename(self.file_path))[0] or "modello"
        path = filedialog.asksaveasfilename(
            parent=self.tk_root,
            title="Salva mesh riparata",
            initialfile=f"{base}_riparato.stl",
            defaultextension=".stl",
            filetypes=[("STL", "*.stl")],
        )
        if not path:
            return
        try:
            write_ascii_stl(path, self.repaired_triangles, os.path.splitext(os.path.basename(path))[0])
            self.status = f"Mesh riparata salvata: {os.path.basename(path)}"
            self.file_path = path
            self._refresh_explorer(os.path.dirname(path))
        except Exception as exc:
            messagebox.showerror("Salvataggio non riuscito", str(exc), parent=self.tk_root)

    def _refresh_explorer(self, path: str | None = None) -> None:
        if path is not None:
            self.explorer_current_dir = path
        self.explorer_generation += 1
        generation = self.explorer_generation
        target = self.explorer_current_dir
        self.explorer_loading = True
        self.explorer_scroll = 0

        def scan() -> None:
            entries: list[tuple[str, str, bool]] = []
            error = ""
            try:
                if not target:
                    if os.name == "nt":
                        mask = ctypes.windll.kernel32.GetLogicalDrives()
                        entries = [(f"Disco {chr(65 + i)}:", f"{chr(65 + i)}:\\", True)
                                   for i in range(26) if mask & (1 << i)]
                    else:
                        entries = [("Computer", os.path.abspath(os.sep), True)]
                else:
                    with os.scandir(target) as iterator:
                        for item in iterator:
                            if item.name.startswith(".") or item.name in ("$RECYCLE.BIN", "System Volume Information"):
                                continue
                            try:
                                is_dir = item.is_dir(follow_symlinks=True)
                            except OSError:
                                continue
                            if is_dir or item.name.lower().endswith((".stl", ".3mf")):
                                entries.append((item.name, item.path, is_dir))
                    entries.sort(key=lambda row: (not row[2], row[0].casefold()))
            except (OSError, PermissionError) as exc:
                error = str(exc)
            self.explorer_queue.put({"generation": generation, "entries": entries, "error": error})

        threading.Thread(target=scan, daemon=True).start()

    def _handle_explorer_results(self) -> None:
        while True:
            try:
                result = self.explorer_queue.get_nowait()
            except queue.Empty:
                return
            if result["generation"] != self.explorer_generation:
                continue
            self.explorer_loading = False
            self.explorer_entries = result["entries"]
            if result["error"]:
                self.status = "Cartella non accessibile: " + result["error"][:100]

    def _panel_button(self, x: int, y: int, width: int, height: int, label: str,
                      active: bool = False, primary: bool = False) -> None:
        hovered = x <= self.mouse_pos[0] < x + width and y <= self.mouse_pos[1] < y + height
        fill = (0.10, 0.39, 0.36, 1.0) if primary and hovered else (0.08, 0.31, 0.30, 1.0) if primary else (
            (0.15, 0.25, 0.29, 1.0) if hovered or active else (0.10, 0.15, 0.19, 1.0))
        border = (0.22, 0.70, 0.64, 1.0) if active or primary else (0.25, 0.34, 0.39, 1.0)
        self._rounded_rect(x, y, width, height, 7, fill, fill)
        rendered = self.small_font.render(label, True, (225, 238, 240))
        self._draw_text(label, (x + (width - rendered.get_width()) // 2, y + (height - rendered.get_height()) // 2),
                        (225, 238, 240), self.small_font)

    def _draw_sidebar(self) -> None:
        panel_x = self.width - self.sidebar_width
        self._rect_top(panel_x, 58, self.sidebar_width, self.height - 100, (0.055, 0.075, 0.095, 0.98))
        self._draw_text("Esplora file", (panel_x + 16, 68), (232, 242, 245), self.brand_font)
        self._panel_button(panel_x + self.sidebar_width - 44, 64, 30, 28, "X")
        self._draw_text("MODELLO", (panel_x + 14, 101), (122, 169, 180), self.small_font)
        actions = (("Controlla", 14), ("Ripara", 111), ("Salva", 208))
        for label, offset in actions:
            self._panel_button(panel_x + offset, 119, 88, 30, label,
                               active=(label == "Salva" and self.repaired_triangles is not None),
                               primary=(label == "Ripara"))
        search_fill = (0.09, 0.14, 0.18, 1.0) if self.search_focused else (0.07, 0.11, 0.14, 1.0)
        self._rounded_rect(panel_x + 12, 158, self.sidebar_width - 24, 32, 7, search_fill, search_fill)
        query = self.explorer_search or "Cerca file STL o 3MF..."
        color = (226, 238, 242) if self.explorer_search else (123, 151, 164)
        shown_query = query[:36]
        self._draw_text(shown_query, (panel_x + 22, 167), color, self.small_font)
        self._panel_button(panel_x + 12, 198, 92, 26, "Questo PC", active=not self.explorer_current_dir)
        if self.explorer_current_dir:
            self._panel_button(panel_x + 111, 198, 32, 26, "UP")
            path_label = self.explorer_current_dir
        else:
            path_label = "Unita disponibili"
        available = max(6, (self.sidebar_width - 168) // 7)
        if len(path_label) > available:
            path_label = "." + path_label[-(available - 1):]
        self._draw_text(path_label, (panel_x + 151, 205), (145, 169, 180), self.small_font)
        visible = [entry for entry in self.explorer_entries if not self.explorer_search or self.explorer_search.casefold() in entry[0].casefold()]
        list_top, row_height = 232, 27
        list_bottom = self.height - 52
        max_rows = max(0, (list_bottom - list_top) // row_height)
        if self.explorer_loading:
            self._draw_text("Lettura cartella...", (panel_x + 16, list_top + 9), (145, 169, 180), self.small_font)
        elif not visible:
            self._draw_text("Nessun file o cartella", (panel_x + 16, list_top + 9), (145, 169, 180), self.small_font)
        else:
            rows = visible[self.explorer_scroll:self.explorer_scroll + max_rows]
            for index, (name, _, is_dir) in enumerate(rows):
                y = list_top + index * row_height
                hovered = panel_x + 8 <= self.mouse_pos[0] < self.width - 8 and y <= self.mouse_pos[1] < y + row_height
                if hovered:
                    self._rect_top(panel_x + 8, y, self.sidebar_width - 16, row_height, (0.12, 0.20, 0.24, 1.0))
                extension = os.path.splitext(name)[1].lower()
                marker = "DIR" if is_dir else "3MF" if extension == ".3mf" else "STL"
                color = (127, 210, 192) if is_dir else (190, 207, 216)
                label = name[:34]
                self._draw_text(f"{marker}  {label}", (panel_x + 18, y + 7), color, self.small_font)
            if len(visible) > max_rows and max_rows > 0:
                self._draw_text(f"{self.explorer_scroll + 1}-{min(self.explorer_scroll + max_rows, len(visible))} di {len(visible)}",
                                (panel_x + 16, list_bottom - 15), (114, 142, 154), self.small_font)

    def _sidebar_click(self, position: tuple[int, int]) -> bool:
        if not self.sidebar_open:
            if self.width - 92 <= position[0] <= self.width - 12 and 62 <= position[1] <= 96:
                self.sidebar_open = True
                self.search_focused = False
                self._refresh_explorer()
                return True
            return False
        x, y = position
        if y < 58:
            if self.search_focused:
                self.search_focused = False
                pygame.key.stop_text_input()
            return False
        panel_x = self.width - self.sidebar_width
        if x < panel_x:
            if self.search_focused:
                self.search_focused = False
                pygame.key.stop_text_input()
            return False
        if not 158 <= y <= 190 and self.search_focused:
            self.search_focused = False
            pygame.key.stop_text_input()
        if 64 <= y <= 92 and x >= self.width - 54:
            self.sidebar_open = False
            self.search_focused = False
            pygame.key.stop_text_input()
        elif 119 <= y <= 149:
            if panel_x + 14 <= x < panel_x + 102:
                self._start_mesh_action("inspect")
            elif panel_x + 111 <= x < panel_x + 199:
                self._start_mesh_action("repair")
            elif panel_x + 208 <= x < panel_x + 296:
                self._save_repaired_model()
        elif 158 <= y <= 190:
            self.search_focused = True
            pygame.key.start_text_input()
        elif 198 <= y <= 224:
            if panel_x + 12 <= x < panel_x + 104:
                self.explorer_search = ""
                self.search_focused = False
                pygame.key.stop_text_input()
                self._refresh_explorer("")
            elif panel_x + 111 <= x < panel_x + 143 and self.explorer_current_dir:
                parent = os.path.dirname(os.path.normpath(self.explorer_current_dir))
                if parent == self.explorer_current_dir or (os.name == "nt" and len(parent) == 2):
                    parent = ""
                self._refresh_explorer(parent)
        elif y >= 232:
            visible = [entry for entry in self.explorer_entries if not self.explorer_search or self.explorer_search.casefold() in entry[0].casefold()]
            index = self.explorer_scroll + (y - 232) // 27
            if 0 <= index < len(visible):
                _, path, is_dir = visible[index]
                if is_dir:
                    self.explorer_search = ""
                    self.search_focused = False
                    pygame.key.stop_text_input()
                    self._refresh_explorer(path)
                else:
                    try:
                        self._load_model(path)
                    except Exception as exc:
                        messagebox.showerror("Impossibile aprire il file", str(exc), parent=self.tk_root)
        return True

    def _sidebar_scroll(self, amount: int) -> None:
        visible = [entry for entry in self.explorer_entries if not self.explorer_search or self.explorer_search.casefold() in entry[0].casefold()]
        row_count = max(1, (self.height - 284) // 27)
        self.explorer_scroll = max(0, min(max(0, len(visible) - row_count), self.explorer_scroll - amount))

    def _draw_text(self, text: str, pos: tuple[int, int], color: tuple[int, int, int], font: pygame.font.Font) -> None:
        surface = font.render(text, True, color)
        data = pygame.image.tostring(surface, "RGBA", True)
        glWindowPos2i(pos[0], self.height - pos[1] - surface.get_height())
        glDrawPixels(surface.get_width(), surface.get_height(), GL_RGBA, GL_UNSIGNED_BYTE, data)

    def _rect_top(self, x: int, y: int, width: int, height: int, color: tuple[float, float, float, float]) -> None:
        glColor4f(*color)
        bottom = self.height - y - height
        glBegin(GL_QUADS)
        glVertex2f(x, bottom); glVertex2f(x + width, bottom)
        glVertex2f(x + width, bottom + height); glVertex2f(x, bottom + height)
        glEnd()

    def _rounded_rect(self, x: int, y: int, width: int, height: int, radius: int,
                      fill: tuple[float, float, float, float],
                      border: tuple[float, float, float, float]) -> None:
        corners = (
            (x + width - radius, y + radius, -90, 0),
            (x + width - radius, y + height - radius, 0, 90),
            (x + radius, y + height - radius, 90, 180),
            (x + radius, y + radius, 180, 270),
        )
        vertices: list[tuple[float, float]] = []
        for cx, cy, start, end in corners:
            for step in range(7):
                angle = math.radians(start + (end - start) * step / 6)
                px = cx + math.cos(angle) * radius
                py = cy + math.sin(angle) * radius
                vertices.append((px, self.height - py))
        glColor4f(*fill)
        glBegin(GL_TRIANGLE_FAN)
        glVertex2f(x + width / 2, self.height - (y + height / 2))
        for vertex in vertices:
            glVertex2f(*vertex)
        glVertex2f(*vertices[0])
        glEnd()

    def _button(self, x: int, width: int, label: str, active: bool = False,
                primary: bool = False, update: bool = False) -> None:
        y, height = 11, 36
        hovered = x <= self.mouse_pos[0] < x + width and y <= self.mouse_pos[1] < y + height
        if primary:
            fill = (0.32, 0.82, 0.73, 1.0) if hovered else (0.25, 0.72, 0.64, 1.0)
            border = (0.57, 0.96, 0.88, 1.0)
            text_color = (10, 34, 35)
        elif update:
            fill = (0.40, 0.31, 0.15, 1.0) if hovered else (0.30, 0.24, 0.13, 1.0)
            border = (0.86, 0.67, 0.30, 1.0)
            text_color = (255, 224, 159)
        elif active:
            fill = (0.09, 0.29, 0.29, 1.0) if not hovered else (0.11, 0.37, 0.35, 1.0)
            border = (0.25, 0.72, 0.64, 1.0)
            text_color = (145, 245, 220)
        else:
            fill = (0.12, 0.17, 0.22, 1.0) if not hovered else (0.18, 0.25, 0.31, 1.0)
            border = (0.22, 0.30, 0.36, 1.0) if not hovered else (0.33, 0.55, 0.58, 1.0)
            text_color = (215, 226, 236)
        self._rounded_rect(x, y, width, height, 9, fill, fill)
        text_surface = self.small_font.render(label, True, text_color)
        tx = x + (width - text_surface.get_width()) // 2
        ty = y + (height - text_surface.get_height()) // 2
        self._draw_text(label, (tx, ty), text_color, self.small_font)

    def _draw_overlay(self) -> None:
        glViewport(0, 0, self.width, self.height)
        glDisable(GL_LIGHTING)
        glDisable(GL_DEPTH_TEST)
        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        glMatrixMode(GL_PROJECTION)
        glPushMatrix()
        glLoadIdentity()
        glOrtho(0, self.width, 0, self.height, -1, 1)
        glMatrixMode(GL_MODELVIEW)
        glPushMatrix()
        glLoadIdentity()
        glColor4f(0.08, 0.11, 0.14, 0.96)
        glBegin(GL_QUADS)
        glVertex2f(0, self.height - 58); glVertex2f(self.width, self.height - 58)
        glVertex2f(self.width, self.height); glVertex2f(0, self.height)
        glVertex2f(0, 0); glVertex2f(self.width, 0); glVertex2f(self.width, 42); glVertex2f(0, 42)
        glEnd()
        self._button(170, 88, "Apri modello", primary=True)
        self._button(266, 84, "Adatta")
        self._button(358, 102, "Isometrica")
        self._button(468, 96, "Frontale")
        self._button(572, 118, "Dimensioni", self.show_dimensions)
        self._button(698, 86, "Misura", self.measure_mode)
        self._button(792, 80, "Azzera", bool(self.measure_points))
        self._button(880, 98, "Superfici", self.surface_colors)
        self._button(986, 120, f"v{self.update_available} pronta" if self.update_available else "Aggiornamenti",
                     bool(self.update_available), update=bool(self.update_available))
        self._draw_text(APP_NAME, (18, 16), (238, 246, 250), self.brand_font)
        self._draw_text("STL / 3MF", (18, 36), (125, 160, 174), self.small_font)
        if not self.sidebar_open:
            self._panel_button(self.width - 92, 63, 80, 31, "File  >", primary=True)
        self._draw_text(self.status[:max(20, self.width // 9)], (18, self.height - 28), (174, 190, 204), self.small_font)
        if self.surface_colors and self.triangle_count:
            lx = max(270, self.width - 205)
            self._rect_top(lx, 70, 190, 148, (0.08, 0.11, 0.14, 0.94))
            self._draw_text("SUPERFICI", (lx + 12, 80), (218, 228, 237), self.small_font)
            legend = (
                ((67, 196, 159), "Pareti curve"),
                ((169, 133, 230), "Piano orizzontale 1"),
                ((244, 209, 113), "Piano orizzontale 2"),
                ((245, 112, 121), "Piano orizzontale 3"),
                ((88, 173, 235), "Piano orizzontale 4"),
                ((244, 159, 78), "Piano orizzontale 5"),
            )
            for i, (color, label) in enumerate(legend):
                row_y = 101 + i * 18
                self._rect_top(lx + 12, row_y + 2, 12, 12, (*[c / 255.0 for c in color], 1.0))
                self._draw_text(label, (lx + 34, row_y), (218, 228, 237), self.small_font)
        if self.show_dimensions and self.triangle_count:
            self._rect_top(16, 70, 235, 108, (0.08, 0.11, 0.14, 0.94))
            self._draw_text("DIMENSIONI MODELLO", (29, 82), (115, 235, 216), self.small_font)
            labels = ("Larghezza", "Profondità", "Altezza")
            for i, label in enumerate(labels):
                self._draw_text(f"{label}: {self.dimensions[i]:.2f} mm", (29, 108 + i * 19), (218, 228, 237), self.small_font)
        if self.measure_mode:
            prompt = "Clicca due o più punti sul modello; premi Azzera per ricominciare" if self.measure_points else "Clicca un punto visibile del modello, poi il secondo punto"
            self._rect_top(16, 188, 440, 32, (0.08, 0.22, 0.22, 0.94))
            self._draw_text(prompt, (28, 197), (150, 238, 221), self.small_font)
        if self.sidebar_open:
            self._draw_sidebar()
        glPopMatrix()
        glMatrixMode(GL_PROJECTION)
        glPopMatrix()
        glMatrixMode(GL_MODELVIEW)
        glDisable(GL_BLEND)
        glEnable(GL_DEPTH_TEST)
        glEnable(GL_LIGHTING)

    def _render(self) -> None:
        view_width = self.width - (self.sidebar_width if self.sidebar_open else 0)
        glViewport(0, 0, self.width, self.height)
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        glViewport(0, 0, view_width, self.height)
        self._set_projection()
        glLoadIdentity()
        glScalef(self.zoom, self.zoom, self.zoom)
        glRotatef(self.pitch, 1, 0, 0)
        glRotatef(self.yaw, 0, 1, 0)
        if self.vbo:
            glBindBuffer(GL_ARRAY_BUFFER, self.vbo)
            glEnableClientState(GL_VERTEX_ARRAY)
            glEnableClientState(GL_NORMAL_ARRAY)
            glEnableClientState(GL_COLOR_ARRAY)
            stride = 6 * 4
            glVertexPointer(3, GL_FLOAT, stride, ctypes.c_void_p(0))
            glNormalPointer(GL_FLOAT, stride, ctypes.c_void_p(12))
            glBindBuffer(GL_ARRAY_BUFFER, self.color_vbo)
            glColorPointer(3, GL_FLOAT, 0, ctypes.c_void_p(0))
            glDrawArrays(GL_TRIANGLES, 0, self.triangle_count * 3)
            glDisableClientState(GL_COLOR_ARRAY)
            glDisableClientState(GL_NORMAL_ARRAY)
            glDisableClientState(GL_VERTEX_ARRAY)
            glBindBuffer(GL_ARRAY_BUFFER, 0)
        if self.measure_points:
            glDisable(GL_LIGHTING)
            glLineWidth(2.5)
            glPointSize(11.0)
            glColor3f(0.2, 1.0, 0.78)
            glBegin(GL_LINE_STRIP)
            for point in self.measure_points:
                glVertex3f(float(point[0]), float(point[1]), float(point[2]))
            glEnd()
            glBegin(GL_POINTS)
            for point in self.measure_points:
                glVertex3f(float(point[0]), float(point[1]), float(point[2]))
            glEnd()
            glEnable(GL_LIGHTING)
        self._draw_overlay()
        pygame.display.flip()

    def _pick_point(self, pos: tuple[int, int]) -> None:
        if not self.vbo:
            return
        px, py = pos
        if self.sidebar_open and px >= self.width - self.sidebar_width:
            return
        if self.show_dimensions and 16 <= px <= 251 and 70 <= py <= 178:
            return
        if self.measure_mode and 16 <= px <= 456 and 188 <= py <= 220:
            return
        # Render to the back buffer immediately so the depth value corresponds
        # exactly to the current view before converting the clicked pixel to 3D.
        self._render_no_flip()
        x, y = pos
        glReadBuffer(GL_BACK)
        depth = glReadPixels(x, self.height - 1 - y, 1, 1, GL_DEPTH_COMPONENT, GL_FLOAT)
        depth_value = float(np.frombuffer(depth, dtype=np.float32)[0])
        if depth_value >= 0.999999:
            return
        model = glGetDoublev(GL_MODELVIEW_MATRIX)
        projection = glGetDoublev(GL_PROJECTION_MATRIX)
        viewport = glGetIntegerv(GL_VIEWPORT)
        point = gluUnProject(x, self.height - 1 - y, depth_value, model, projection, viewport)
        self.measure_points.append(np.asarray(point, dtype=np.float32))
        self._update_measure_status()

    def _render_no_flip(self) -> None:
        """Draw one frame without swapping buffers, for reliable depth picking."""
        view_width = self.width - (self.sidebar_width if self.sidebar_open else 0)
        glViewport(0, 0, view_width, self.height)
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        self._set_projection()
        glLoadIdentity()
        glScalef(self.zoom, self.zoom, self.zoom)
        glRotatef(self.pitch, 1, 0, 0)
        glRotatef(self.yaw, 0, 1, 0)
        if self.vbo:
            glBindBuffer(GL_ARRAY_BUFFER, self.vbo)
            glEnableClientState(GL_VERTEX_ARRAY); glEnableClientState(GL_NORMAL_ARRAY); glEnableClientState(GL_COLOR_ARRAY)
            stride = 6 * 4
            glVertexPointer(3, GL_FLOAT, stride, ctypes.c_void_p(0))
            glNormalPointer(GL_FLOAT, stride, ctypes.c_void_p(12))
            glBindBuffer(GL_ARRAY_BUFFER, self.color_vbo)
            glColorPointer(3, GL_FLOAT, 0, ctypes.c_void_p(0))
            glDrawArrays(GL_TRIANGLES, 0, self.triangle_count * 3)
            glDisableClientState(GL_COLOR_ARRAY); glDisableClientState(GL_NORMAL_ARRAY); glDisableClientState(GL_VERTEX_ARRAY)
            glBindBuffer(GL_ARRAY_BUFFER, 0)

    def _update_measure_status(self) -> None:
        if not self.measure_points:
            self.status = "Nessuna misura: clicca due o più punti sul modello"
            return
        segments = [float(np.linalg.norm(self.measure_points[i] - self.measure_points[i - 1])) * self.model_radius for i in range(1, len(self.measure_points))]
        total = sum(segments)
        segment_text = " / ".join(f"{i + 1}-{i + 2}: {d:.2f}" for i, d in enumerate(segments))
        self.status = f"Misura {len(self.measure_points)} punti | Totale: {total:.2f} mm | Tratti: {segment_text} mm"

    def _toolbar_click(self, x: int) -> bool:
        if 170 <= x < 258:
            self._open_file()
        elif 266 <= x < 350:
            self.zoom = 1.0
        elif 358 <= x < 460:
            self.yaw, self.pitch, self.zoom = -37.0, 26.0, 1.0
        elif 468 <= x < 564:
            self.yaw, self.pitch, self.zoom = 0.0, 0.0, 1.0
        elif 572 <= x < 690:
            self.show_dimensions = not self.show_dimensions
        elif 698 <= x < 784:
            self.measure_mode = not self.measure_mode
        elif 792 <= x < 872:
            self.measure_points.clear()
            self.status = f"{os.path.splitext(self.file_path)[1][1:].upper()}  |  {self.triangle_count:,} facce complete  |  {self.parts} parti" if self.file_path else "Nessuna misura"
        elif 880 <= x < 978:
            self._toggle_surface_colors()
        elif 986 <= x < 1106:
            if self.update_available:
                if getattr(sys, "frozen", False) and self.update_asset_url and self.update_digest:
                    self._start_update_download()
                else:
                    webbrowser.open(self.update_url)
            else:
                self._start_update_check()
        else:
            return False
        return True

    @staticmethod
    def _version_tuple(value: str) -> tuple[int, ...]:
        parts = value.strip().lstrip("vV").split(".")
        try:
            return tuple(int(part.split("-")[0]) for part in parts)
        except ValueError:
            return (0,)

    def _start_update_check(self) -> None:
        if self.update_check_running:
            return
        self.update_check_running = True

        def check() -> None:
            try:
                request = urllib.request.Request(
                    RELEASE_API,
                    headers={"Accept": "application/vnd.github+json", "User-Agent": f"{APP_NAME}/{APP_VERSION}"},
                )
                with urllib.request.urlopen(request, timeout=6) as response:
                    release = json.loads(response.read().decode("utf-8"))
                latest = str(release.get("tag_name", "")).strip()
                if latest and self._version_tuple(latest) > self._version_tuple(APP_VERSION):
                    asset = next((item for item in release.get("assets", []) if item.get("name") == "PrintView3D-Setup.exe"), {})
                    self.update_queue.put({
                        "state": "available",
                        "version": latest.lstrip("vV"),
                        "url": release.get("html_url", RELEASE_PAGE),
                        "asset_url": asset.get("browser_download_url", ""),
                        "digest": asset.get("digest", ""),
                    })
                else:
                    self.update_queue.put({"state": "current"})
            except Exception:
                self.update_queue.put({"state": "offline"})

        threading.Thread(target=check, daemon=True).start()

    def _start_update_download(self) -> None:
        if self.update_download_running:
            return
        self.update_download_running = True
        self.status = f"Scarico PrintView3D v{self.update_available}..."

        def download() -> None:
            path = os.path.join(tempfile.gettempdir(), f"PrintView3D-Setup-{self.update_available}.exe")
            try:
                request = urllib.request.Request(
                    self.update_asset_url,
                    headers={"User-Agent": f"{APP_NAME}/{APP_VERSION}"},
                )
                digest = hashlib.sha256()
                with urllib.request.urlopen(request, timeout=180) as response, open(path, "wb") as output:
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        output.write(chunk)
                        digest.update(chunk)
                expected = self.update_digest.removeprefix("sha256:").lower()
                if not expected or digest.hexdigest().lower() != expected:
                    raise ValueError("Il controllo di integrità del file non è riuscito.")
                self.update_queue.put({"state": "downloaded", "path": path})
            except Exception as exc:
                try:
                    if os.path.exists(path):
                        os.remove(path)
                except OSError:
                    pass
                self.update_queue.put({"state": "download_error", "error": str(exc)})

        threading.Thread(target=download, daemon=True).start()

    def _launch_installed_update(self, installer_path: str) -> bool:
        if not getattr(sys, "frozen", False):
            webbrowser.open(self.update_url)
            return False
        helper = os.path.join(tempfile.gettempdir(), f"PrintView3D-updater-{os.getpid()}.ps1")
        script = r"""param([int]$TargetPid, [string]$InstallerPath)
$ErrorActionPreference = 'Stop'
$LogFile = [Environment]::GetEnvironmentVariable('TEMP') + '\PrintView3D-updater-' + $TargetPid + '.log'
function Write-UpdateLog([string]$Message) {
    Add-Content -LiteralPath $LogFile -Value "$(Get-Date -Format o) $Message" -Encoding UTF8
}
try {
    Write-UpdateLog "Waiting for PrintView3D PID=$TargetPid to close."
    $deadline = (Get-Date).AddSeconds(180)
    while (Get-Process -Id $TargetPid -ErrorAction SilentlyContinue) {
        if ((Get-Date) -gt $deadline) { throw 'PrintView3D did not close in time.' }
        Start-Sleep -Milliseconds 250
    }
    if (-not (Test-Path -LiteralPath $InstallerPath -PathType Leaf)) { throw 'The downloaded installer is missing.' }
    Write-UpdateLog "Starting installer $InstallerPath"
    $started = Start-Process -FilePath $InstallerPath -WorkingDirectory (Split-Path -Parent $InstallerPath) -PassThru
    if (-not $started) { throw 'Windows could not start the PrintView3D installer.' }
    $started.WaitForExit()
    Write-UpdateLog 'Installer closed.'
    Remove-Item -LiteralPath $InstallerPath -Force -ErrorAction SilentlyContinue
} catch {
    $errorText = $_.Exception.Message
    try { Write-UpdateLog "UPDATE FAILED: $errorText" } catch { }
    try {
        Add-Type -AssemblyName System.Windows.Forms
        $message = "Non riesco ad avviare l'installatore di PrintView3D." + [Environment]::NewLine + $errorText + [Environment]::NewLine + [Environment]::NewLine + "Dettagli: $LogFile"
        [System.Windows.Forms.MessageBox]::Show($message, 'PrintView3D', 'OK', 'Error') | Out-Null
    } catch { }
}
finally { Remove-Item -LiteralPath $MyInvocation.MyCommand.Path -Force -ErrorAction SilentlyContinue }
"""
        try:
            with open(helper, "w", encoding="utf-8-sig") as file:
                file.write(script)
            subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", helper,
                 str(os.getpid()), installer_path],
                # The helper stays alive until setup exits. Its working directory
                # must be outside the app directory that setup replaces.
                cwd=os.path.dirname(helper),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                close_fds=True,
            )
            return True
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"Non riesco ad avviare l'installatore.\\n\\n{exc}", parent=self.tk_root)
            return False
    def _handle_update_results(self) -> None:
        while True:
            try:
                result = self.update_queue.get_nowait()
            except queue.Empty:
                return
            self.update_check_running = False
            if result["state"] == "available":
                self.update_available = result["version"]
                self.update_url = result["url"] or RELEASE_PAGE
                self.update_asset_url = result.get("asset_url", "")
                self.update_digest = result.get("digest", "")
                if self.file_path:
                    self.status = f"v{self.update_available} disponibile: clicca Aggiornamenti per installare"
                else:
                    self.status = f"v{self.update_available} disponibile: clicca Aggiornamenti per installare"
            elif result["state"] == "downloaded":
                self.update_download_running = False
                if messagebox.askyesno(
                    APP_NAME,
                    f"Il setup di PrintView3D v{self.update_available} è pronto. L'app si chiuderà e verrà aperto l'installatore per completare l'aggiornamento. Procedo?",
                    parent=self.tk_root,
                ):
                    if self._launch_installed_update(result["path"]):
                        self.restart_for_update = True
                else:
                    try:
                        os.remove(result["path"])
                    except OSError:
                        pass
            elif result["state"] == "download_error":
                self.update_download_running = False
                self.status = "Download aggiornamento non riuscito"
                messagebox.showerror(APP_NAME, f"Non sono riuscito a scaricare l'aggiornamento.\n\n{result.get('error', '')}", parent=self.tk_root)
            elif result["state"] == "current":
                self.status = f"PrintView3D e aggiornato (v{APP_VERSION})"
            else:
                self.status = "Controllo aggiornamenti non riuscito; verifica la connessione"

    def run(self) -> None:
        running = True
        while running:
            self.width, self.height = pygame.display.get_window_size()
            self.mouse_pos = pygame.mouse.get_pos()
            self._handle_update_results()
            self._handle_explorer_results()
            self._handle_mesh_action_results()
            if self.restart_for_update:
                running = False
                continue
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.TEXTINPUT and self.search_focused:
                    self.explorer_search = (self.explorer_search + event.text)[:120]
                    self.explorer_scroll = 0
                elif event.type == pygame.DROPFILE:
                    try:
                        self._load_model(event.file)
                    except Exception as exc:
                        messagebox.showerror("Impossibile aprire il file", str(exc), parent=self.tk_root)
                elif event.type == pygame.VIDEORESIZE:
                    self.width, self.height = event.size
                elif event.type == pygame.KEYDOWN:
                    if self.search_focused and event.key == pygame.K_ESCAPE:
                        self.search_focused = False
                        pygame.key.stop_text_input()
                    elif self.search_focused and event.key == pygame.K_BACKSPACE:
                        self.explorer_search = self.explorer_search[:-1]
                        self.explorer_scroll = 0
                    elif self.search_focused and event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                        self.search_focused = False
                        pygame.key.stop_text_input()
                    elif self.search_focused:
                        continue
                    elif event.key == pygame.K_ESCAPE:
                        running = False
                    elif event.key == pygame.K_o:
                        self._open_file()
                    elif event.key == pygame.K_f:
                        self.zoom = 1.0
                    elif event.key == pygame.K_1:
                        self.yaw, self.pitch, self.zoom = -37.0, 26.0, 1.0
                    elif event.key == pygame.K_2:
                        self.yaw, self.pitch, self.zoom = 0.0, 0.0, 1.0
                    elif event.key == pygame.K_m:
                        self.measure_mode = not self.measure_mode
                    elif event.key == pygame.K_d:
                        self.show_dimensions = not self.show_dimensions
                    elif event.key == pygame.K_a:
                        self.measure_points.clear()
                    elif event.key == pygame.K_c:
                        self._start_mesh_action("inspect")
                    elif event.key == pygame.K_r:
                        self._start_mesh_action("repair")
                    elif event.key == pygame.K_s:
                        self._save_repaired_model()
                elif event.type == pygame.MOUSEBUTTONDOWN:
                    if event.button == 1:
                        if self._sidebar_click(event.pos):
                            pass
                        elif event.pos[1] < 58:
                            self._toolbar_click(event.pos[0])
                        elif self.measure_mode:
                            self._pick_point(event.pos)
                        else:
                            self.dragging = True
                            self.last_mouse = event.pos
                    elif event.button == 4:
                        self.zoom = min(self.zoom * 1.12, 20.0)
                    elif event.button == 5:
                        self.zoom = max(self.zoom / 1.12, 0.08)
                elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                    self.dragging = False
                elif event.type == pygame.MOUSEMOTION and self.dragging:
                    dx, dy = event.pos[0] - self.last_mouse[0], event.pos[1] - self.last_mouse[1]
                    self.yaw += dx * 0.45
                    self.pitch = max(-89.0, min(89.0, self.pitch + dy * 0.45))
                    self.last_mouse = event.pos
                elif event.type == pygame.MOUSEMOTION:
                    self.mouse_pos = event.pos
                elif event.type == pygame.MOUSEWHEEL:
                    mouse_x, mouse_y = getattr(event, "pos", pygame.mouse.get_pos())
                    if self.sidebar_open and mouse_x >= self.width - self.sidebar_width:
                        self._sidebar_scroll(event.y)
                    else:
                        self.zoom = min(20.0, max(0.08, self.zoom * (1.12 ** event.y)))
            self._render()
            self.clock.tick(90)
        if self.vbo:
            glDeleteBuffers(1, [self.vbo])
        if self.color_vbo:
            glDeleteBuffers(1, [self.color_vbo])
        self.tk_root.destroy()
        pygame.quit()

