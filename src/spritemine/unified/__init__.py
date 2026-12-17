"""One searchable SMB3 asset library: graphics, sprites, levels, links and audio under one catalog.

The producers (level_build, sprite_run, enemy_batch, level_links, audio_catalog, build_library) stay as they are.
This package assembles their output folders into a single self-contained library and can run them in order.
See docs/UNIFIED_LIBRARY.md.
"""
from .catalog import LABELS, SCHEMA, SECTIONS, Builder  # noqa: F401
