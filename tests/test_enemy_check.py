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


def test_driven_moves_object_sprites_to_simulated_position():
    import copy
    from types import SimpleNamespace
    import world11_playback as pb
    oam = bytearray(256)
    oam[0:4] = bytes([100, 1, 0, 50])            # y, tile, attributes, x of sprite 0 (slot 3)
    oam[4:8] = bytes([10, 2, 0, 20])             # sprite 1 belongs to no object slot
    owners = [(3, 0, 0), (255, 0, 0)] + [(255, 0, 0)] * 62
    record = SimpleNamespace(frame=7, oam=bytes(oam), owners=owners)
    row = SimpleNamespace(slots=[(0, 0, 0, 0)] * 3 + [(2, 114, 300, 400)] + [(0, 0, 0, 0)] * 4)
    moved, biggest = pb.driven(record, {"7": {"3": [303, 398]}}, {7: row})
    assert (moved.oam[0], moved.oam[3]) == (98, 53) and biggest == 3
    assert moved.oam[4:8] == bytes(oam[4:8]) and record.oam == bytes(oam)
    same, none = pb.driven(record, {}, {7: row})
    assert same is record and none == 0


def test_asset_rebuild_compare_matches_by_id_and_position_not_slot():
    ar = pytest.importorskip("asset_rebuild")
    sim = [(0, 0, 0, 0)] * 3 + [(2, 114, 100, 400), (2, 109, 50, 300)] + [(0, 0, 0, 0)] * 3
    captured = ((0, 0, 0, 0), (2, 114, 100, 400), (2, 160, 8, 8), (0, 0, 0, 0)) + ((0, 0, 0, 0),) * 4
    out = ar.compare(sim, captured)
    assert out["exact"] == 1                  # the Goomba, although in another slot
    assert out["missing_in_rebuild"] == 1     # the piranha plant is not in the rebuild
    assert out["extra_in_rebuild"] == 1       # the red Koopa Mario would have removed
