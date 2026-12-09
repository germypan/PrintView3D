"""Find model files below one or more filesystem roots."""

import ctypes
import os
import stat

from app_language import tr


def explorer_roots() -> list[tuple[str, str, bool]]:
    if os.name != "nt":
        return [("Computer", os.path.abspath(os.sep), True)]
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    return [(tr("Disco", "Drive") + f" {letter}:", f"{letter}:\\", True)
            for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if mask & (1 << (ord(letter) - ord("A")))]


def search_models(roots, query, extensions, cancelled, inaccessible):
    """Yield matching directories and model files without following junctions."""
    for root in roots:
        pending = [root]
        while pending and not cancelled.is_set():
            path = pending.pop()
            try:
                with os.scandir(path) as items:
                    for item in items:
                        if cancelled.is_set():
                            return
                        try:
                            is_dir = item.is_dir(follow_symlinks=False)
                            if is_dir:
                                if os.name == "nt":
                                    tag = item.stat(follow_symlinks=False).st_reparse_tag
                                    if tag == stat.IO_REPARSE_TAG_MOUNT_POINT:
                                        continue
                                pending.append(item.path)
                            name = item.name.casefold()
                            if query in name and (is_dir or (
                                name.endswith(extensions) and item.is_file(follow_symlinks=False)
                            )):
                                yield item.name, item.path, is_dir
                        except OSError:
                            inaccessible()
            except OSError:
                inaccessible()
