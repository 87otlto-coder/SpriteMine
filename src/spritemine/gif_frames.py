"""Frame counts for written GIFs.

Pillow's GIF writer merges a frame that is identical to the one before it and adds its duration to that frame. A GIF
written from N frames can therefore hold fewer than N frames while keeping the same total time. The count of frames that
were rendered (source frames) and the count that the file holds are different numbers; this module reads the second one
back from the file so reports do not claim the first.
"""
from __future__ import annotations

from pathlib import Path


def written_frame_count(path: Path) -> int | None:
    """Frames the GIF file really holds, or None when it cannot be read as an image."""
    from PIL import Image, UnidentifiedImageError
    try:
        with Image.open(path) as image:
            return int(getattr(image, "n_frames", 1))
    except (OSError, UnidentifiedImageError, ValueError):
        return None


def frame_count_fields(source_frames: int | None, written: int | None) -> dict:
    """Honest count fields for a report or catalog entry.

    ``source_frames`` is how many frames were rendered, ``frames_in_gif`` how many the file holds and
    ``merged_duplicate_frames`` the difference (identical neighbouring frames the writer folded together, their time kept).
    Fields that are not known are left out rather than guessed."""
    fields: dict = {}
    if source_frames is not None:
        fields["source_frames"] = source_frames
    if written is not None:
        fields["frames_in_gif"] = written
        if source_frames is not None and source_frames >= written:
            fields["merged_duplicate_frames"] = source_frames - written
    return fields
