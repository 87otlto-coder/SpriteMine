import json

from spritemine import classify
from spritemine.unified import schema


def e(section, kind, name, meta=None, id="x:y"):
    return {"id": id, "section": section, "kind": kind, "name": name, "meta": meta or {}}


def test_object_from_name_table():
    c = classify.classify_entry(e("sprites", "object", "GOOMBA"))
    assert (c["category"], c["subcategory"], c["basis"], c["confidence"]) == ("enemy", "walker", "reference-name", "name-table")


def test_tile_set_suffix_is_ignored():
    assert classify.classify_entry(e("sprites", "object", "BOSSATTACK (tile set 1 of 2)"))["category"] == "projectile"


def test_unknown_object_stays_unclassified_with_reason():
    c = classify.classify_entry(e("sprites", "object", "NOSUCHTHING"))
    assert c["category"] == classify.UNCLASSIFIED and c["basis"] == "none" and "NOSUCHTHING" in c["note"]


def test_level_patterns():
    sub = lambda n: classify.classify_entry(e("links", "area", n))["subcategory"]
    assert sub("W1AirshipL") == "airship" and sub("W3Airship_BossL") == "boss-room" and sub("W101_BonusL") == "bonus"
    assert sub("W10FL") == "fortress" and sub("W101L") == "course" and sub("W5T1L") == "tower"
    assert sub("KNG3L") == "king-room" and sub("PJALL") == "pipe-junction"


def test_panorama_uses_level_name():
    c = classify.classify_entry(e("levels", "panorama", "W1AirshipL enemy panorama", {"level": "W1AirshipL"}))
    assert c["subcategory"] == "airship"


def test_audio_kind_is_stated():
    assert classify.classify_entry(e("audio", "effect", "Coin"))["category"] == "sound-effect"


def test_schema_accepts_and_checks_classification():
    ent = {"id": "sprite:a", "section": "sprites", "kind": "object", "name": "A", "label": "captured", "files": [], "tags": [],
           "meta": {"object_id": 1}, "provenance": {"rom_sha256": "0" * 64, "builder_commit": None, "stage": "sprites", "source_file": "s"},
           "classification": {"category": "unclassified", "basis": "none"}}
    assert any("must say why" in p for p in schema.validate_entry(ent))
    ent["classification"] = classify.classify_entry(ent | {"name": "GOOMBA"})
    assert not [p for p in schema.validate_entry(ent) if "classification" in p]


def test_catalog_summary_counts():
    cat = {"entries": [e("sprites", "object", "GOOMBA", id="a:1"), e("sprites", "object", "ZZZ", id="a:2")]}
    t = classify.classify_catalog(cat)
    assert t["_summary"]["unclassified"] == 1 and t["a:1"]["category"] == "enemy"
    json.dumps(t)


def test_names_that_mislead_a_pattern():
    of = lambda kind, name: tuple(classify.classify_entry(e("sprites", kind, name))[k] for k in ("category", "subcategory"))
    assert of("object", "TWIRLINGPERIODIC") == of("object", "ARROWANY") == ("platform", "moving")
    assert of("object", "ENEMYSUN") == ("enemy", "flyer") and of("object", "LAVALOTUS") == ("enemy", "plant")
    assert of("object", "SPINYEGG") == of("object", "SPINYEGGDUD") == ("projectile", "projectile")
    assert of("routine", "Microgoomba_Draw") == ("enemy", "walker") and of("routine", "SObj_BlooperKid") == ("enemy", "swimmer")
    assert of("routine", "Player_SuitLost_DoPoof")[0] == "effect" and of("routine", "Player_Draw")[0] == "player"
    assert of("routine", "CoinPUp_UpdateAndDraw") == ("item", "coin") and of("routine", "MapObj_DrawAndEnter")[0] == "enemy"


def test_special_levels_and_second_areas():
    sub = lambda n: classify.classify_entry(e("levels", "terrain", n))["subcategory"]
    assert [sub(n) for n in ("W8BSL", "W8T1L", "W5TDL", "W7I2L", "W8H3L", "W2STL")] == [
        "battleship", "tank", "tower", "piranha-plant", "hand-trap", "desert"]
    assert sub("W10F_AltL") == sub("W3F2_AltL") == "fortress" and sub("W2PY_InsideL") == "pyramid"
    assert sub("W1UNL") == "course" and sub("W102_UnderL") == "underground" and sub("W8BCL") == "bowser-castle"
    assert sub("W3T1L") == sub("W4I1L") == "special-course"          # the same letters in another world are not read


def test_export_uses_todays_rules_not_the_librarys(tmp_path, monkeypatch):
    from spritemine import animbundle
    row = {**e("sprites", "object", "ENEMYSUN", id="sprite:sun"), "classification": {"category": "hazard"}}
    (tmp_path / "catalog.json").write_text(json.dumps({"schema": 2, "rom_sha256": "0" * 64, "entries": [row]}))
    monkeypatch.setattr(animbundle, "_export_row", lambda library, catalog, path, row, out, *rest: [out / "sun"])
    (tmp_path / "out").mkdir()
    animbundle.export_all_bundles(tmp_path, tmp_path / "out")
    table = json.loads((tmp_path / "out" / "classification.json").read_text())["entries"]
    assert table["sprite:sun"]["category"] == "enemy"


def test_combined_classification_gives_a_composed_room_its_terrain_rooms_record():
    from spritemine.classify import combined_classification
    table = {"level:terrain:W1_1L_ab_ts1": {"category": "level"}, "sprite:object:1:X": {"category": "enemy"}}
    got = combined_classification(["level:composed:W1_1L_ab_ts1", "level:terrain-animated:W1_1L_ab_ts1", "sprite:object:1:X",
                                   "level:composed:Other_cd_ts2"], [table])
    assert set(got) == {"level:composed:W1_1L_ab_ts1", "level:terrain-animated:W1_1L_ab_ts1", "sprite:object:1:X"}
