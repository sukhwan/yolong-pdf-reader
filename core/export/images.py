"""Pages as PNG/JPEG files (session 10), rendered like the screen (edits and unsaved annotations included)."""
from __future__ import annotations

import os

from core.export import IMAGE_DPI, Cancelled, remove_quietly, write_temp


def image_paths(target: str, pages) -> list[str]:
    """One page -> target itself; several -> name_001.ext, ... numbered by 1-based page number."""
    if len(pages) == 1:
        return [target]
    stem, ext = os.path.splitext(target)
    width = max(3, len(str(max(pages) + 1)))
    return [f"{stem}_{p + 1:0{width}d}{ext}" for p in pages]


def write_images(doc, pages, target: str, fmt: str, step) -> list[str]:
    """Every page goes to a temp file first; they replace the targets only once all are rendered, so a
    cancel or error leaves existing files of the same names untouched (session 12)."""
    paths = image_paths(target, pages)
    temps = []
    try:
        for i, index in enumerate(pages):
            if not step(i):
                raise Cancelled
            temps.append(write_temp(target, doc.page_image(index, IMAGE_DPI / 72, fmt)))
        for tmp, path in zip(temps, paths):
            os.replace(tmp, path)
    except BaseException:
        for tmp in temps:      # temp files not moved yet (a moved one no longer exists there)
            remove_quietly(tmp)
        raise
    return paths
