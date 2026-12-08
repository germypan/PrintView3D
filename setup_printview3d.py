from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk


APP_NAME = "PrintView3D"
INSTALL_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Programs" / APP_NAME


def bundled_exe() -> Path:
    bundle_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    return bundle_dir / f"{APP_NAME}.exe"


def ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def create_shortcut(target: Path) -> None:
    start_menu = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    start_menu.mkdir(parents=True, exist_ok=True)
    shortcut = start_menu / f"{APP_NAME}.lnk"
    script = "\n".join((
        "$shell = New-Object -ComObject WScript.Shell",
        f"$shortcut = $shell.CreateShortcut({ps_quote(str(shortcut))})",
        f"$shortcut.TargetPath = {ps_quote(str(target))}",
        f"$shortcut.WorkingDirectory = {ps_quote(str(target.parent))}",
        f"$shortcut.Description = {ps_quote('Quick STL and 3MF preview')}",
        "$shortcut.Save()",
    ))
    with tempfile.NamedTemporaryFile("w", suffix=".ps1", encoding="utf-8", delete=False) as handle:
        handle.write(script)
        script_path = Path(handle.name)
    try:
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script_path)],
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    finally:
        script_path.unlink(missing_ok=True)


class SetupWindow:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title(f"Installa {APP_NAME}")
        self.root.geometry("460x260")
        self.root.resizable(False, False)
        self.root.configure(bg="#111821")
        tk.Label(self.root, text=APP_NAME, bg="#111821", fg="#f2f6fa", font=("Segoe UI", 18, "bold")).pack(pady=(24, 4))
        tk.Label(self.root, text="Anteprima rapida di file STL e 3MF", bg="#111821", fg="#aeb9c7", font=("Segoe UI", 10)).pack()
        self.path_label = tk.Label(self.root, text=f"Cartella: {INSTALL_DIR}", bg="#111821", fg="#91a3b6", font=("Segoe UI", 9))
        self.path_label.pack(pady=(16, 8))
        self.status = tk.Label(self.root, text="Pronto per l'installazione", bg="#111821", fg="#aeb9c7", font=("Segoe UI", 9))
        self.status.pack(pady=5)
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("Install.TButton", background="#52d1bd", foreground="#10201f", padding=(18, 10), font=("Segoe UI", 10, "bold"))
        style.map("Install.TButton", background=[("active", "#7ce4d5"), ("!active", "#52d1bd")])
        self.install_button = ttk.Button(self.root, text="Installa", style="Install.TButton", command=self.install)
        self.install_button.pack(pady=15)

    def install(self) -> None:
        source = bundled_exe()
        if not source.is_file():
            messagebox.showerror("File mancante", f"Non trovo {APP_NAME}.exe nei file dell'installatore.", parent=self.root)
            return
        self.install_button.configure(state="disabled")
        self.status.configure(text="Installazione in corso...")
        self.root.update_idletasks()
        try:
            INSTALL_DIR.mkdir(parents=True, exist_ok=True)
            target = INSTALL_DIR / f"{APP_NAME}.exe"
            shutil.copy2(source, target)
            create_shortcut(target)
            self.status.configure(text="Installazione completata. Collegamento creato nel menu Start.")
            self.install_button.configure(text="Avvia PrintView3D", state="normal", command=lambda: self.launch(target))
        except Exception as exc:
            self.install_button.configure(state="normal")
            messagebox.showerror("Installazione non riuscita", str(exc), parent=self.root)

    def launch(self, target: Path) -> None:
        try:
            subprocess.Popen([str(target)], cwd=str(target.parent))
            self.root.destroy()
        except Exception as exc:
            messagebox.showerror("Avvio non riuscito", str(exc), parent=self.root)

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    SetupWindow().run()

