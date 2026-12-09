from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
import winreg


APP_NAME = "PrintView3D"
INSTALL_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Programs" / APP_NAME
THUMBNAIL_CLSID = "{7D1B70A5-8FE9-4A2D-AED7-FD4038A433D1}"
THUMBNAIL_HANDLER = "{E357FCCD-A995-4576-B01F-234630154E96}"


def bundled_app_dir() -> Path:
    bundle_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    return bundle_dir / APP_NAME


def bundled_thumbnail_provider() -> Path:
    bundle_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    return bundle_dir / "PrintView3D.Thumbnail.dll"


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
        f"$shortcut.IconLocation = {ps_quote(str(target) + ',0')}",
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


def set_user_registry_value(key_path: str, name: str, value: str, value_type: int = winreg.REG_SZ) -> None:
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{key_path}", 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, name, 0, value_type, value)


def register_file_types(target: Path) -> None:
    app_exe = target.name
    target_text = str(target)
    app_key = rf"Applications\{app_exe}"
    set_user_registry_value(app_key, "FriendlyAppName", APP_NAME)
    set_user_registry_value(app_key + r"\DefaultIcon", "", f'"{target_text}",0')
    set_user_registry_value(app_key + r"\shell\open\command", "", f'"{target_text}" "%1"')
    for extension in (".stl", ".3mf"):
        set_user_registry_value(app_key + rf"\SupportedTypes\{extension}", "", "")
        prog_id = f"{APP_NAME}{extension.upper().replace('.', '')}"
        set_user_registry_value(rf"{extension}\OpenWithProgids", prog_id, b"", winreg.REG_NONE)
        set_user_registry_value(prog_id, "", f"{APP_NAME} {extension.upper()} model")
        set_user_registry_value(prog_id + r"\DefaultIcon", "", f'"{target_text}",0')
        set_user_registry_value(prog_id + r"\shell\open\command", "", f'"{target_text}" "%1"')
        set_user_registry_value(prog_id + rf"\ShellEx\{THUMBNAIL_HANDLER}", "", THUMBNAIL_CLSID)
        set_user_registry_value(extension + rf"\ShellEx\{THUMBNAIL_HANDLER}", "", THUMBNAIL_CLSID)
        set_user_registry_value(rf"SystemFileAssociations\{extension}\ShellEx\{THUMBNAIL_HANDLER}", "", THUMBNAIL_CLSID)
        # Give Windows a real fallback icon even when another app remains the
        # default handler. Explorer will use the rendered model thumbnail when
        # available and this app icon when thumbnails are disabled/unavailable.
        set_user_registry_value(rf"SystemFileAssociations\{extension}\DefaultIcon", "", f'"{target_text}",0')

    capabilities = rf"Software\{APP_NAME}\Capabilities"
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, capabilities, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "ApplicationName", 0, winreg.REG_SZ, APP_NAME)
        winreg.SetValueEx(key, "ApplicationDescription", 0, winreg.REG_SZ, "Anteprima rapida di file STL e 3MF")
        winreg.SetValueEx(key, "ApplicationIcon", 0, winreg.REG_SZ, f'"{target_text}",0')
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, capabilities + r"\FileAssociations", 0, winreg.KEY_SET_VALUE) as key:
        for extension in (".stl", ".3mf"):
            prog_id = f"{APP_NAME}{extension.upper().replace('.', '')}"
            winreg.SetValueEx(key, extension, 0, winreg.REG_SZ, prog_id)
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, r"Software\RegisteredApplications", 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, rf"Software\{APP_NAME}\Capabilities")


def register_thumbnail_provider(dll_path: Path) -> None:
    clsid_key = rf"CLSID\{THUMBNAIL_CLSID}"
    inproc_key = clsid_key + r"\InprocServer32"
    assembly = "PrintView3D.Thumbnail, Version=1.0.0.0, Culture=neutral, PublicKeyToken=null"
    class_name = "PrintView3D.Thumbnail.ThumbnailProvider"
    set_user_registry_value(clsid_key, "", "PrintView3D.ThumbnailProvider")
    set_user_registry_value(clsid_key + r"\ProgID", "", "PrintView3D.ThumbnailProvider")
    set_user_registry_value(inproc_key, "", "mscoree.dll")
    set_user_registry_value(inproc_key, "ThreadingModel", "Apartment")
    set_user_registry_value(inproc_key, "Class", class_name)
    set_user_registry_value(inproc_key, "Assembly", assembly)
    set_user_registry_value(inproc_key, "RuntimeVersion", "v4.0.30319")
    set_user_registry_value(inproc_key, "CodeBase", dll_path.resolve().as_uri())
    try:
        import ctypes
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
    except Exception:
        pass


def app_is_running() -> bool:
    result = subprocess.run(
        ["tasklist.exe", "/FI", "IMAGENAME eq PrintView3D.exe", "/NH", "/FO", "CSV"],
        capture_output=True,
        text=True,
        errors="replace",
        check=True,
        timeout=10,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return any(line.strip().lower().startswith('"printview3d.exe"') for line in result.stdout.splitlines())


def close_running_app(root: tk.Tk, status: tk.Label) -> bool:
    if not app_is_running():
        return True
    if not messagebox.askyesno(
        APP_NAME,
        "PrintView3D è ancora aperto. Salva eventuali modifiche e chiudilo per completare l'aggiornamento. Vuoi che provi a chiuderlo?",
        parent=root,
    ):
        return False

    close_script = (
        "Get-Process -Name 'PrintView3D' -ErrorAction SilentlyContinue | "
        "Where-Object { $_.MainWindowHandle -ne 0 } | "
        "ForEach-Object { [void]$_.CloseMainWindow() }"
    )
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", close_script],
        capture_output=True,
        text=True,
        timeout=15,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    deadline = time.monotonic() + 30
    while app_is_running() and time.monotonic() < deadline:
        status.configure(text="Attendo la chiusura di PrintView3D...")
        root.update()
        time.sleep(0.25)
    if app_is_running():
        messagebox.showerror(
            "Chiudi PrintView3D",
            "Non sono riuscito a chiudere PrintView3D. Chiudilo manualmente e avvia di nuovo l'installatore.",
            parent=root,
        )
        return False
    # Let Windows release the executable and its loaded libraries before the directory swap.
    time.sleep(0.75)
    return True


def replace_with_retry(source: Path, destination: Path, attempts: int = 10) -> None:
    for attempt in range(attempts):
        try:
            os.replace(source, destination)
            return
        except OSError as exc:
            if attempt + 1 >= attempts or (not isinstance(exc, PermissionError) and getattr(exc, "winerror", None) not in (5, 32)):
                raise
            time.sleep(0.5)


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
        source_dir = bundled_app_dir()
        if not source_dir.is_dir():
            messagebox.showerror("File mancante", f"Non trovo la cartella dell'app: {source_dir}", parent=self.root)
            return
        self.install_button.configure(state="disabled")
        self.status.configure(text="Installazione in corso...")
        self.root.update_idletasks()
        app_dir = INSTALL_DIR / "app"
        staging_dir = INSTALL_DIR / ".app-staging"
        backup_dir = INSTALL_DIR / ".app-backup"
        try:
            if not close_running_app(self.root, self.status):
                self.status.configure(text="Installazione annullata: chiudi PrintView3D e riprova.")
                self.install_button.configure(state="normal")
                return
            INSTALL_DIR.mkdir(parents=True, exist_ok=True)
            if not app_dir.exists() and backup_dir.exists():
                replace_with_retry(backup_dir, app_dir)
            if staging_dir.exists():
                shutil.rmtree(staging_dir)
            if backup_dir.exists():
                shutil.rmtree(backup_dir)
            shutil.copytree(source_dir, staging_dir)
            if app_dir.exists():
                replace_with_retry(app_dir, backup_dir)
            try:
                replace_with_retry(staging_dir, app_dir)
            except Exception:
                if backup_dir.exists() and not app_dir.exists():
                    replace_with_retry(backup_dir, app_dir)
                raise
            if backup_dir.exists():
                shutil.rmtree(backup_dir)
            target = app_dir / f"{APP_NAME}.exe"
            thumbnail_source = bundled_thumbnail_provider()
            thumbnail_target = INSTALL_DIR / thumbnail_source.name
            if not thumbnail_source.is_file():
                raise FileNotFoundError("Componente anteprime STL/3MF non incluso nell'installatore.")
            shutil.copy2(thumbnail_source, thumbnail_target)
            register_file_types(target)
            register_thumbnail_provider(thumbnail_target)
            create_shortcut(target)
            legacy_exe = INSTALL_DIR / f"{APP_NAME}.exe"
            if legacy_exe.exists():
                try:
                    legacy_exe.unlink()
                except OSError:
                    pass
            self.status.configure(text="Installazione completata: app e anteprime STL/3MF aggiornate.")
            self.install_button.configure(text="Avvia PrintView3D", state="normal", command=lambda: self.launch(target))
        except Exception as exc:
            self.install_button.configure(state="normal")
            messagebox.showerror("Installazione non riuscita", str(exc), parent=self.root)
    def launch(self, target: Path) -> None:
        try:
            subprocess.Popen([str(target)], cwd=str(INSTALL_DIR))
            self.root.destroy()
        except Exception as exc:
            messagebox.showerror("Avvio non riuscito", str(exc), parent=self.root)

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    # Release any working directory inherited from the launcher before setup.
    os.chdir(tempfile.gettempdir())
    SetupWindow().run()

