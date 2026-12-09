"""Shared language preference for PrintView3D and its installer."""

import os
from pathlib import Path
import tempfile


_FOLDER = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Programs" / "PrintView3D"
_PREFERENCE = _FOLDER / "language.txt"


def _read_language() -> str:
    try:
        value = _PREFERENCE.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return "it"
    return value if value in ("it", "en") else "it"


language = _read_language()


def set_language(value: str) -> None:
    global language
    if value not in ("it", "en"):
        raise ValueError(value)
    _FOLDER.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=_FOLDER, encoding="utf-8", delete=False) as handle:
        staged = Path(handle.name)
    try:
        staged.write_text(value + "\n", encoding="utf-8")
        os.replace(staged, _PREFERENCE)
    finally:
        staged.unlink(missing_ok=True)
    language = value


def tr(italian: str, english: str) -> str:
    return english if language == "en" else italian
