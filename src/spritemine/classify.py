"""Name-to-category classification of library entries, with the evidence behind each answer.

A classification says what *kind of thing* an entry is (enemy, platform, power-up, fortress level, sound effect...), never
who it is: the name itself always comes from the ROM's own data or from the reference disassembly's labels. Each result
carries ``basis`` (how the category was reached) and ``confidence``:

- ``kind``: the stage that produced the entry already says it (a ``music`` audio entry, a ``terrain-map``). Confidence ``stated``.
- ``reference-name``: the entry's name is a label from the reference disassembly (object, routine and level labels) and
  an explicit table or a naming convention in this module maps it to a category. Confidence ``name-table`` for the
  explicit table, ``name-pattern`` for a convention (``_Boss``, ``Airship`` ...). Neither was checked against the game
  beyond the capture itself, so a category is a reading of the label, not proof of behaviour.
- ``none``: nothing in the evidence supports a category. The entry stays ``unclassified`` and says why.

Nothing here looks at pixels and nothing is guessed from similarity.
"""
from __future__ import annotations

import re

SCHEMA = 1
UNCLASSIFIED = "unclassified"

# --- sprites: explicit table, keyed by upper-case reference label (tile-set suffix removed) ------------------------------
# (category, subcategory)
_OBJECTS: dict[str, tuple[str, str]] = {}


def _add(category: str, sub: str, *names: str) -> None:
    for n in names:
        _OBJECTS[n] = (category, sub)


_add("enemy", "walker", "GOOMBA", "BIGGOOMBA", "GREENTROOPA", "REDTROOPA", "BIGGREENTROOPA", "BIGREDTROOPA", "BUZZYBEATLE",
     "SPINY", "DRYBONES", "BUSTERBEATLE", "BOBOMB", "BOBOMBEXPLODE", "NIPPER", "NIPPERHOPPING",
     "NIPPERFIREBREATHER", "GOOMBAINSHOE", "HOTFOOT_SHY", "SPIKE", "ROCKYWRENCH", "CHAINCHOMP", "FIRECHOMP", "BIGGREENHOPPER",
     "FIRESNAKE", "PILEDRIVER")
_add("enemy", "flyer", "PARAGOOMBA", "PARAGOOMBAWITHMICROS", "PARATROOPAGREENHOP", "FLYINGREDPARATROOPA",
     "FLYINGGREENPARATROOPA", "PARABEETLE", "LAKITU", "BOO", "BOOSTRETCH", "BOOSTRETCH_FLIP", "BULLETBILL",
     "BULLETBILLHOMING", "ENEMYSUN")
_add("enemy", "swimmer", "CHEEPCHEEPHOPPER", "JUMPINGCHEEPCHEEP", "GREENCHEEP", "CHARGINGCHEEPCHEEP", "TINYCHEEPCHEEP",
     "CHEEPCHEEPPOOL2POOL", "CHEEPCHEEPPOOL2POOL2", "BLOOPER", "BLOOPERWITHKIDS", "BLOOPERCHILDSHOOT", "BIGBERTHA",
     "BIGBERTHABIRTHER")
_add("enemy", "plant", "GREENPIRANHA", "GREENPIRANHA_FLIPPED", "REDPIRANHA", "REDPIRANHA_FLIPPED", "GREENPIRANHA_FIRE",
     "GREENPIRANHA_FIREC", "VENUSFIRETRAP", "VENUSFIRETRAP_CEIL", "BIGGREENPIRANHA", "BIGREDPIRANHA", "PIRANHASIDEWAYSLEFT",
     "PIRANHASIDEWAYSRIGHT", "PIRANHASPIKEBALL", "LAVALOTUS", "PATOOIE")
_add("enemy", "jumper", "PODOBOO", "PODOBOOCEILING")
_add("enemy", "brother", "HAMMERBRO", "BOOMERANGBRO", "HEAVYBRO", "FIREBRO")
_add("enemy", "twirler", "TWIRLINGBUZZY", "TWIRLINGSPINY")
_add("boss", "boss", "BOSS_BOWSER", "BOSS_KOOPALING", "BOOMBOOMJUMP", "BOOMBOOMFLY")
_add("projectile", "projectile", "BOSSATTACK", "SPINYEGG", "SPINYEGGDUD")
_add("hazard", "crusher", "THWOMP", "THWOMPLEFTSLIDE", "THWOMPRIGHTSLIDE", "THWOMPDIAGONALDL")
_add("hazard", "fire", "FIREJET_UPWARD", "FIREJET_LEFT", "FIREJET_RIGHT", "FIREJET_UPSIDEDOWN")
_add("hazard", "rotating", "ROTODISCDUAL", "ROTODISCCLOCKWISE", "ROTODISCCCLOCKWISE", "ROTODISCDUALOPPOSE",
     "ROTODISCDUALOPPOSE2", "ROTODISCDUALCCLOCK")
_add("hazard", "projectile", "BIGCANNONBALL")
_add("hazard", "weather", "TORNADO")
_add("platform", "moving", "TILTINGPLATFORM", "OSCILLATING_H", "OSCILLATING_V", "OSCILLATING_HS", "OSCILLATING_VS",
     "CLOUDPLATFORM", "CLOUDPLATFORM_FAST", "WOODENPLATFORM", "WOODENPLATFORMFALL", "WOODENPLATFORMFLOAT",
     "WOODENPLATUNSTABLE", "WOODENPLAT_RIDER", "FALLINGPLATFORM", "DONUTLIFTSHAKEFALL", "BOLTLIFT", "INVISIBLELIFT",
     "TWIRLINGPLATCWNS", "TWIRLINGPLATCW", "TWIRLINGPERIODIC", "ARROWONE", "ARROWANY")
_add("powerup", "powerup", "POWERUP_STARMAN", "POWERUP_MUSHROOM", "POWERUP_FIREFLOWER", "POWERUP_SUPERLEAF")
_add("item", "block-or-switch", "BIGQBLOCK_TANOOKI", "TREASUREBOX", "ICEBLOCK", "PSWITCHDOOR", "BOUNCEDOWNUP",
     "BOUNCELEFTRIGHT")
_add("level-object", "machinery", "AIRSHIPPROP")
_add("scenery", "background", "FLOATINGBGCLOUD")
_add("level-object", "goal", "ENDLEVELCARD", "AIRSHIPANCHOR")

_ROUTINES = (
    (r"^Player_SuitLost_DoPoof|^Player_WaterOrWaterfallVizFX", ("effect", "visual-effect")),
    (r"^Player_|^Map_DrawPlayer|^Map_DoPlayer", ("player", "player-draw")),
    (r"^PlayerProj_|^SObj_Fireball|^SObj_Hammer|^Hammer_Draw|^SObj_Wrench|^SObj_WandBlast|^Laser_|^SObj_Spikeball|^SObj_Cannonball|^SObj_LavaLotusFire", ("projectile", "projectile")),
    (r"^BrickBust|^SObj_CoinOrDebris|^Bubble_|^SObj_Bubble|^Splash_|^SObj_Poof|^SObj_ExplodeStar|^Fireball_Poof", ("effect", "visual-effect")),
    (r"^Microgoomba", ("enemy", "walker")),
    (r"^SObj_BlooperKid", ("enemy", "swimmer")),
    (r"^CoinPUp", ("item", "coin")),
    (r"^SObj_KuriboShoe", ("item", "wearable")),
    (r"^KingToad_", ("npc", "map-object")),
    (r"^MapObj_", ("enemy", "map-object")),          # the Hammer Bros. on the map; the same routine draws the HELP bubble
    (r"^Gameplay_", ("effect", "visual-effect")),
)

# --- levels: naming conventions in the reference level labels ----------------------------------------------------
_LEVEL_RULES = (
    (r"^Unused|^EmptyAirship|^Vs_Unused|^WxHBx", ("unused-or-unreached", "Labelled unused or never reached by the map tables")),
    (r"^BonusLayout|^GenericW4L", ("bonus", "Shared layout the map tables reach")),
    (r"^Vs_", ("versus", "2-player Vs battlefield layout")),
    (r"^W\dTank\d_BossL$|^W\dBS_BossL$|Airship_BossL$|CoinShip_BossL$", ("boss-room", "Boss arena of an airship, tank or ship")),
    (r"Airship_IntroL$", ("airship-intro", "Approach to an airship")),
    (r"^W\dAirshipL$|^CoinShipL$", ("airship", "Airship course")),
    (r"^W8T\dL$", ("tank", "Label pattern T<n> in World 8 (tank); its picture shows tanks")),
    (r"^W8BSL$", ("battleship", "Label pattern BS (battleship); its picture shows battleships")),
    (r"^W5T\dL$|^W5TDL$", ("tower", "Label pattern T<n>/TD in World 5 (tower)")),
    (r"^W\dBCL$|^W\dBC_AltL$", ("bowser-castle", "Label pattern BC (Bowser castle); reading of the label only")),
    (r"^W\d\dF_AltL$|^W\dF\d_AltL$", ("fortress", "Second area of a fortress, label pattern F")),
    (r"^W\dPY_Inside", ("pyramid", "Area of the pyramid, label pattern PY")),
    (r"^KNG\dL$", ("king-room", "King's throne room")),
    (r"^TOAD", ("toad-house", "Toad house")),
    (r"^PJ", ("pipe-junction", "Pipe-junction area label (PJ)")),
    (r"^W\dHB[A-D]$|^W\dHBU$|^W\dHB[A-D]L$", ("hammer-bros", "Hammer Bros. encounter area label (HB)")),
    (r"^BigQBlock", ("bonus", "Big ? block area")),
    (r"_Bonus", ("bonus", "Bonus room label")),
    (r"_CoinHeav", ("coin-heaven", "Coin heaven label")),
    (r"_Prize", ("prize-room", "Prize room label")),
    (r"_End|_Exit", ("exit-area", "Area after the level end or exit label")),
    (r"^W1UNL$", ("course", "Label UN; its picture shows an open level over water")),
    (r"_Under", ("underground", "Underground label (Under)")),
    (r"_Inside|_Lower|_Alt|_Maze|_Water|_Main", ("sub-area", "Sub-area of another course (suffix label)")),
    (r"^W\d\dFL$|^W\d\dF_|^W\dF\dL|^W\dF\d_", ("fortress", "Name pattern F (fortress)")),
    (r"^W7I\dL$", ("piranha-plant", "Label pattern I<n> in World 7 (piranha plant stage)")),
    (r"^W\dPYL$|^W\dPY_", ("pyramid", "Name pattern PY (pyramid)")),
    (r"^W2STL$", ("desert", "Label ST in World 2; its picture shows a desert")),
    (r"^W\d\d\dL$|^W\d\d\d_|^W46[AB]L$|^W\d10L$", ("course", "Numbered main course label W<world><n>")),
    (r"^W8H\dL$", ("hand-trap", "Label pattern H<n> in World 8 (hand trap); reading of the label only")),
    (r"^W\d(T\d|TD|I\d|ST|H\d|H_\w+|UN|BS)L?$", ("special-course", "Special label pattern; meaning not determined")),
)

_AUDIO_KIND = {"music": ("music", "Audio stage kind"), "effect": ("sound-effect", "Audio stage kind"),
               "jingle": ("jingle", "Audio stage kind"), "channel": ("music-channel", "Audio stage kind")}


def _res(category: str, sub: str, basis: str, confidence: str, note: str = "") -> dict:
    return {"schema": SCHEMA, "category": category, "subcategory": sub, "basis": basis, "confidence": confidence,
            **({"note": note} if note else {})}


def _unclassified(why: str) -> dict:
    return {"schema": SCHEMA, "category": UNCLASSIFIED, "subcategory": "", "basis": "none", "confidence": "none", "note": why}


def _strip(name: str) -> str:
    return re.sub(r"\s*\(tile set \d of \d\)$", "", name).strip()


def classify_entry(entry: dict) -> dict:
    """The classification of one catalog entry (a dict with section, kind, name and meta)."""
    section, kind, name = entry.get("section"), entry.get("kind"), _strip(entry.get("name", ""))
    meta = entry.get("meta", {})
    if section == "sprites":
        if kind == "player":
            return _res("player", "player-suit", "kind", "stated", "Mario suit sheet; suit name is the library's own label")
        if kind == "routine":
            for pat, (c, s) in _ROUTINES:
                if re.search(pat, name):
                    return _res(c, s, "reference-name", "name-pattern", f"Routine label {name!r}")
            return _unclassified(f"routine label {name!r} matches no rule")
        hit = _OBJECTS.get(name.upper())
        if hit:
            return _res(hit[0], hit[1], "reference-name", "name-table", f"Object label {name!r}")
        return _unclassified(f"object label {name!r} is not in the name table")
    if section == "audio":
        hit = _AUDIO_KIND.get(kind)
        if hit:
            return _res(hit[0], kind, "kind", "stated", hit[1])
        return _unclassified(f"audio kind {kind!r} unknown")
    if section in ("levels", "links"):
        base = meta.get("level") or meta.get("name") or name
        base = re.sub(r"( enemy panorama|~\d+)$", "", str(base))
        if kind == "special-block":
            if meta.get("category") == "reached_by_table":
                return _res("special-layout", "reached", "kind", "stated", "Layout block the map tables reach")
            return _res("special-layout", "not-reached", "kind", "stated", "Layout block the map tables do not reach")
        for pat, (sub, note) in _LEVEL_RULES:
            if re.search(pat, base):
                c = "level" if sub not in ("unused-or-unreached", "versus") else sub
                return _res(c, sub, "reference-name", "name-pattern", f"{note}; label {base!r}")
        return _unclassified(f"level label {base!r} matches no rule")
    if section == "graphics":
        if kind in ("chr-bank", "chr-page"):
            return _res("chr", kind, "kind", "stated", "Raw CHR ROM bank/page")
        if kind == "map-layout":
            return _res("world-map", "layout", "kind", "stated")
        ident = entry.get("id", "").split(":", 1)[-1]
        if ident.startswith("anim_tile_"):
            return _res("stage-tile", "animated-tile", "kind", "stated", "World 1-1 stage background tile animation phase")
        if ident.startswith("tile_"):
            return _res("stage-tile", "tile", "kind", "stated", "World 1-1 stage background tile render")
        if ident.startswith("actor_"):
            return _res("stage-actor", "actor-frame", "kind", "stated", "World 1-1 stage actor frame (name is the stage package's)")
        if ident.startswith("plant_"):
            return _res("stage-actor", "plant-frame", "kind", "stated", "World 1-1 stage plant frame (name is the stage package's)")
        if ident.startswith("end_level_card"):
            return _res("stage-actor", "end-card", "kind", "stated", "World 1-1 end-of-level card face")
        if ident == "panorama":
            return _res("composite", "panorama", "kind", "stated", "Composed World 1-1 panorama")
        if kind in ("graphic", "animation") and "world" in meta:
            if name.startswith("actor "):
                return _res("world-map", "map-actor", "reference-name", "name-pattern", f"Map actor label {name!r}")
            return _res("world-map", "map-render", "kind", "stated", "Overworld map render")
        return _unclassified(f"graphics kind {kind!r}")
    return _unclassified(f"section {section!r}")


def classify_catalog(catalog: dict) -> dict:
    """{entry id: classification} for every entry, plus a summary under the key ``_summary``."""
    out, counts = {}, {}
    for e in catalog["entries"]:
        c = classify_entry(e)
        out[e["id"]] = c
        key = (e["section"], c["category"])
        counts[key] = counts.get(key, 0) + 1
    out["_summary"] = {"entries": len(catalog["entries"]),
                       "unclassified": sum(v for (s, c), v in counts.items() if c == UNCLASSIFIED),
                       "by_section_category": {f"{s}/{c}": v for (s, c), v in sorted(counts.items())}}
    return out


def combined_classification(bundle_entries, tables: list[dict]) -> dict:
    """Entries for a folder of bundles built in several runs: ``{catalog entry: record}``.

    ``tables`` are the ``entries`` of earlier classification.json files (later ones win). A composed or animated-terrain room
    has no entry of its own; it takes the record of the terrain room of the same name and hash suffix, which is the same level.
    Entries that match nothing are left out (ScummBucket then shows them as unclassified, and the caller can count them)."""
    merged: dict = {}
    for table in tables:
        merged.update(table)
    out: dict = {}
    for entry in bundle_entries:
        if entry in merged:
            out[entry] = merged[entry]
            continue
        parts = entry.split(":", 2)
        if len(parts) == 3 and parts[0] == "level" and parts[1] in ("composed", "terrain-animated"):
            twin = merged.get(f"level:terrain:{parts[2]}")
            if twin:
                out[entry] = twin
    return out
