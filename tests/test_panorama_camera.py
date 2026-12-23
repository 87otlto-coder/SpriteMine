import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "tools" / d) for d in ("m4_levels", "m4_sprites", "m5_objects")]
import asset_enemies as ae  # noqa: E402


SEEN = bytes([20, 0, 0, 0]) + bytes([0xF8, 0, 0, 0]) * 63         # one sprite drawn
HIDDEN = bytes([0xF8, 0, 0, 0]) * 64


def entry(y_tiles):
    return {"x": 10, "y": y_tiles, "id": 1, "name": "OBJ_X"}


def test_candidates_centre_the_object_then_the_top_and_never_the_usual_camera():
    assert ae.camera_candidates(entry(10), False) == [56, 0]            # 160 + 16 - 120
    assert ae.camera_candidates(entry(2), False) == [0]                 # centred height is already 0
    assert ae.camera_candidates(entry(26), False) == [0]                # centred height clamps to 239, the usual camera
    assert ae.camera_candidates(entry(10), True) == []                  # a vertical level's camera follows the object


def test_an_entry_drawn_the_usual_way_is_never_run_with_another_camera(monkeypatch):
    calls = []

    def fake_life(make_game, e, width, labels, trim=False, stomp_at=None, height=0, alone=False, camera_y=None):
        calls.append((alone, camera_y))
        return {"frames": [{"oam": SEEN}]}

    monkeypatch.setattr(ae, "life", fake_life)
    inst = ae.life_any_camera(None, entry(10), 3000, {}, True)
    assert inst == {"frames": [{"oam": SEEN}]} and calls == [(False, None)]


def test_a_missed_entry_falls_back_to_alone_then_to_other_cameras_in_order(monkeypatch):
    calls = []

    def fake_life(make_game, e, width, labels, trim=False, stomp_at=None, height=0, alone=False, camera_y=None):
        calls.append((alone, camera_y))
        return {"frames": [{"oam": SEEN}]} if camera_y == 0 and alone else None

    monkeypatch.setattr(ae, "life", fake_life)
    inst = ae.life_any_camera(None, entry(10), 3000, {}, True)
    assert calls == [(False, None), (True, None), (False, 56), (True, 56), (False, 0), (True, 0)]
    assert inst["camera_override"] == 0 and inst["alone"] is True


def test_the_world_1_1_path_without_trim_stays_a_single_run(monkeypatch):
    calls = []
    monkeypatch.setattr(ae, "life", lambda *a, **k: calls.append(1))
    assert ae.life_any_camera(None, entry(10), 3000, {}, False) is None and len(calls) == 1


def test_an_entry_never_drawn_at_any_camera_stays_missing(monkeypatch):
    monkeypatch.setattr(ae, "life", lambda *a, **k: None)
    assert ae.life_any_camera(None, entry(10), 3000, {}, True) is None


def test_a_recording_with_no_sprite_drawn_is_retried_and_replaced_only_by_one_that_shows_it(monkeypatch):
    calls = []

    def fake_life(make_game, e, width, labels, trim=False, stomp_at=None, height=0, alone=False, camera_y=None):
        calls.append((alone, camera_y))
        return {"frames": [{"oam": SEEN if camera_y == 56 and not alone else HIDDEN}]}

    monkeypatch.setattr(ae, "life", fake_life)
    inst = ae.life_any_camera(None, entry(10), 3000, {}, True)
    assert inst["camera_override"] == 56 and calls[-1] == (False, 56)
    calls.clear()
    monkeypatch.setattr(ae, "life", lambda *a, **k: {"frames": [{"oam": HIDDEN}]})
    inst = ae.life_any_camera(None, entry(10), 3000, {}, True)
    assert "camera_override" not in inst and drawn(inst) == 0        # no camera shows it: the usual recording is kept


def drawn(inst):
    return ae.drawn_frames(inst)


def test_an_object_close_to_the_top_of_the_view_is_recorded_again_with_a_centred_camera(monkeypatch):
    def frame(y, cam):
        return {"oam": SEEN, "y": y, "camera_y": cam}

    def fake_life(make_game, e, width, labels, trim=False, stomp_at=None, height=0, alone=False, camera_y=None):
        return {"frames": [frame(260, 239)]} if camera_y is None else {"frames": [frame(260, camera_y)]}

    monkeypatch.setattr(ae, "life", fake_life)
    inst = ae.life_any_camera(None, entry(16), 3000, {}, True)
    assert inst["moved_from_camera_239"] and inst["camera_override"] == 16 * 16 + 16 - 120 and not ae.screen_top_risk(inst)
