from __future__ import annotations

from app_language import tr

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from tkinter import font as tkfont
import winreg


APP_NAME = "PrintView3D"
INSTALL_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Programs" / APP_NAME
THUMBNAIL_CLSID = "{7D1B70A5-8FE9-4A2D-AED7-FD4038A433D1}"
THUMBNAIL_HANDLER = "{E357FCCD-A995-4576-B01F-234630154E96}"


def bundle_dir() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).parent))


def bundled_app_dir() -> Path:
    return bundle_dir() / APP_NAME


def bundled_thumbnail_provider() -> Path:
    return bundle_dir() / "PrintView3D.Thumbnail.dll"


def bundled_release_info() -> tuple[str, str]:
    try:
        info = json.loads((bundle_dir() / "release-info.json").read_text(encoding="utf-8-sig"))
        version = str(info["version"]).strip()
        changelog = str(info["changelog"]).strip()
    except (OSError, ValueError, TypeError, KeyError):
        return tr('Versione non disponibile', 'Version unavailable'), tr('Nessuna nota di rilascio inclusa.', 'No release notes included.')
    italian, separator, english = changelog.partition("\n## English")
    if separator:
        changelog = tr(italian.strip(), english.strip())
    return tr("Versione ", "Version ") + version, changelog or tr(
        "Nessuna nota di rilascio inclusa.", "No release notes included."
    )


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
        winreg.SetValueEx(key, "ApplicationDescription", 0, winreg.REG_SZ, tr('Anteprima rapida di file STL e 3MF', 'Quick STL and 3MF preview'))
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
        tr("PrintView3D è ancora aperto. Salva eventuali modifiche e chiudilo per completare l'aggiornamento. Vuoi che provi a chiuderlo?", 'PrintView3D is still open. Save your changes before continuing. Should setup try to close it?'),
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
        status.configure(text=tr('Attendo la chiusura di PrintView3D...', 'Waiting for PrintView3D to close…'))
        root.update()
        time.sleep(0.25)
    if app_is_running():
        messagebox.showerror(
            tr('Chiudi PrintView3D', 'Close PrintView3D'),
            tr("Non sono riuscito a chiudere PrintView3D. Chiudilo manualmente e avvia di nuovo l'installatore.", "Setup couldn't close PrintView3D. Close it manually and run the installer again."),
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
        version, changelog = bundled_release_info()
        self.root = tk.Tk()
        self.root.title(tr('{0} | Installazione', '{0} | Setup').format(APP_NAME))
        self.root.geometry("650x505")
        self.root.minsize(540, 420)
        self.root.configure(bg="#10141c")
        installed_fonts = set(tkfont.families(self.root))
        family = next((name for name in ("Segoe UI Variable Text", "Segoe UI Variable")
                       if name in installed_fonts), "Segoe UI")
        icon = bundle_dir() / "assets" / "printview3d.ico"
        if icon.is_file():
            self.root.iconbitmap(str(icon))

        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("Install.TButton", background="#2669b5", foreground="#ffffff",
                        borderwidth=0, padding=(22, 11), font=(family, 10, "bold"))
        style.map("Install.TButton", background=[("disabled", "#253243"), ("active", "#347acc")],
                  foreground=[("disabled", "#a9b5c5")])
        style.configure("Setup.Vertical.TScrollbar", background="#3b4b60", troughcolor="#1a2433",
                        bordercolor="#1a2433", arrowcolor="#c5d5e7", lightcolor="#3b4b60",
                        darkcolor="#3b4b60", gripcount=0)

        content = tk.Frame(self.root, bg="#10141c", padx=28, pady=22)
        content.pack(fill="both", expand=True)
        header = tk.Frame(content, bg="#10141c")
        header.pack(fill="x", pady=(0, 20))
        tk.Label(header, text=APP_NAME, bg="#10141c", fg="#f0f5ff",
                 font=(family, 24, "bold")).pack(side="left")
        tk.Label(header, text=version, bg="#213b5d", fg="#cee4ff", padx=12, pady=5,
                 font=(family, 10, "bold")).pack(side="right")

        footer = tk.Frame(content, bg="#10141c")
        footer.pack(side="bottom", fill="x", pady=(16, 0))
        footer.columnconfigure(0, weight=1)
        self.status = tk.Label(footer, text=tr("Pronto per l'installazione", 'Ready to install'), bg="#10141c",
                               fg="#c3d3e6", font=(family, 10), anchor="w", justify="left")
        self.status.grid(row=0, column=0, sticky="ew", padx=(0, 14))
        self.status.bind("<Configure>", lambda event: self.status.configure(wraplength=event.width))
        self.install_button = ttk.Button(footer, text=tr('Installa', 'Install'), style="Install.TButton", command=self.install)
        self.install_button.grid(row=0, column=1, sticky="e")
        self.install_button.focus_set()

        path_label = tk.Label(content, text=tr('Destinazione  {0}', 'Destination  {0}').format(INSTALL_DIR), bg="#10141c",
                              fg="#a6b8cf", font=(family, 9), anchor="w", justify="left")
        path_label.pack(side="bottom", fill="x", pady=(10, 0))
        path_label.bind("<Configure>", lambda event: path_label.configure(wraplength=event.width))

        card = tk.Frame(content, bg="#1a2433", highlightbackground="#303f53",
                        highlightthickness=1, padx=17, pady=13)
        card.pack(fill="both", expand=True)
        card.columnconfigure(0, weight=1)
        card.rowconfigure(1, weight=1)
        tk.Label(card, text=tr('Novità di questa versione', "What's new in this version"), bg="#1a2433", fg="#eff5ff",
                 font=(family, 13, "bold"), anchor="w").grid(row=0, column=0, columnspan=2,
                                                                sticky="ew", pady=(0, 9))
        scrollbar = ttk.Scrollbar(card, orient="vertical", style="Setup.Vertical.TScrollbar")
        scrollbar.grid(row=1, column=1, sticky="ns")

        def update_scrollbar(first: str, last: str) -> None:
            scrollbar.set(first, last)
            if float(first) <= 0 and float(last) >= 1:
                scrollbar.grid_remove()
            else:
                scrollbar.grid()

        notes = tk.Text(card, width=1, height=1, wrap="word", bg="#1a2433", fg="#d0ddee",
                        selectbackground="#28598e", selectforeground="#ffffff", relief="flat",
                        borderwidth=0, highlightthickness=0, padx=0, pady=0,
                        font=(family, 10), yscrollcommand=update_scrollbar)
        notes.grid(row=1, column=0, sticky="nsew", padx=(0, 8))
        scrollbar.configure(command=notes.yview)
        notes.tag_configure("body", spacing1=2, spacing3=4)
        notes.tag_configure("heading", foreground="#eff5ff", font=(family, 11, "bold"),
                            spacing1=5, spacing3=3)
        notes.tag_configure("bullet", lmargin1=4, lmargin2=17, spacing1=2, spacing3=4)
        for line in changelog.splitlines():
            if re.match(r"^#{1,6}\s+", line):
                notes.insert("end", line.lstrip("# ").rstrip() + "\n", "heading")
            elif re.match(r"^[-*+]\s+", line):
                notes.insert("end", "•  " + line[2:].strip() + "\n", "bullet")
            else:
                notes.insert("end", line + "\n", "body")
        notes.configure(state="disabled")

    def install(self) -> None:
        source_dir = bundled_app_dir()
        if not source_dir.is_dir():
            messagebox.showerror(tr('File mancante', 'Missing file'), tr("Non trovo la cartella dell'app: {0}", 'The application folder was not found: {0}').format(source_dir), parent=self.root)
            return
        self.install_button.configure(state="disabled")
        self.status.configure(text=tr('Installazione in corso...', 'Installing…'))
        self.root.update_idletasks()
        app_dir = INSTALL_DIR / "app"
        staging_dir = INSTALL_DIR / ".app-staging"
        backup_dir = INSTALL_DIR / ".app-backup"
        try:
            if not close_running_app(self.root, self.status):
                self.status.configure(text=tr('Installazione annullata: chiudi PrintView3D e riprova.', 'Installation cancelled. Close PrintView3D and retry.'))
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
                raise FileNotFoundError(tr("Componente anteprime STL/3MF non incluso nell'installatore.", 'The installer is missing the STL/3MF thumbnail provider.'))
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
            self.status.configure(text=tr('Installazione completata: app e anteprime STL/3MF aggiornate.', 'Installation complete. The viewer and STL/3MF thumbnails are ready.'))
            self.install_button.configure(text=tr('Avvia PrintView3D', 'Launch PrintView3D'), state="normal", command=lambda: self.launch(target))
        except Exception as exc:
            self.status.configure(text=tr('Installazione non riuscita. Puoi riprovare.', 'Installation failed. You can try again.'))
            self.install_button.configure(state="normal")
            messagebox.showerror(tr('Installazione non riuscita', 'Installation failed'), str(exc), parent=self.root)
    def launch(self, target: Path) -> None:
        try:
            subprocess.Popen([str(target)], cwd=str(INSTALL_DIR))
            self.root.destroy()
        except Exception as exc:
            messagebox.showerror(tr('Avvio non riuscito', 'Launch failed'), str(exc), parent=self.root)

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    # Release any working directory inherited from the launcher before setup.
    os.chdir(tempfile.gettempdir())
    SetupWindow().run()

