"""Pure parts of tools/m5_objects/enemy_check.py (the emulator and ROM runs need private data)."""
import struct
import sys
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "tools" / d) for d in ("m5_objects", "m4_sprites", "m4_levels")]
enemy_check = pytest.importorskip("enemy_check")


def test_read_ram_log_indexes_frames(tmp_path):
    blob = b"".join(struct.pack("<I", f) + bytes([f]) * enemy_check.RAM for f in (5, 6))
    path = tmp_path / "ram.bin"
    path.write_bytes(blob)
    ram = enemy_check.read_ram_log(path)
    assert sorted(ram) == [5, 6] and ram[6][0] == 6 and len(ram[5]) == enemy_check.RAM


def test_read_ram_log_rejects_truncated(tmp_path):
    path = tmp_path / "ram.bin"
    path.write_bytes(b"\x00" * 10)
    with pytest.raises(ValueError):
        enemy_check.read_ram_log(path)


def test_finish_reports_rollout_fields():
    live = {"slot": 2, "start": 10, "frames": 5, "exact": 5, "first_divergence": None, "max_error_px": 0}
    out = enemy_check.finish(live)
    assert out["frames_exact"] == 5 and out["first_divergence_after"] is None
