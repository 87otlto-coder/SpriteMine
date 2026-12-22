import json

from spritemine import classify
from spritemine.unified import schema


def e(section, kind, name, meta=None, id="x:y"):
    return {"id": id, "section": section, "kind": kind, "name": name, "meta": meta or {}}


def test_object_from_name_table():
    c = classify.classify_entry(e("sprites", "object", "GOOMBA"))
    assert (c["category"], c["subcategory"], c["basis"], c["confidence"]) == ("enemy", "walker", "reference-name", "name-table")


def test_tile_set_suffix_is_ignored():
    assert classify.classify_entry(e("sprites", "object", "BOSSATTACK (tile set 1 of 2)"))["category"] == "boss"


def test_unknown_object_stays_unclassified_with_reason():
    c = classify.classify_entry(e("sprites", "object", "NOSUCHTHING"))
    assert c["category"] == classify.UNCLASSIFIED and c["basis"] == "none" and "NOSUCHTHING" in c["note"]


def test_level_patterns():
    sub = lambda n: classify.classify_entry(e("links", "area", n))["subcategory"]
    assert sub("W1AirshipL") == "airship" and sub("W3Airship_BossL") == "boss-room" and sub("W101_BonusL") == "bonus"
    assert sub("W10FL") == "fortress" and sub("W101L") == "course" and sub("W5T1L") == "special-course"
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
