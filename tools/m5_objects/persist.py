"""Enemies that stay in the Mario replay panorama (authored, from the game's own routines).

The game keeps only the objects near its 256 pixel view; an enemy Mario has passed is deleted, and one he has not reached
does not exist yet. A panorama shows the whole level, so this module adds, around the captured sprites:

* **Idle before first seen.** An enemy the capture has not spawned yet stands at its spawn point. Its picture is the
  game's own draw routine run once on the captured state of the frame it first appeared, with the camera centred on it.
* **Persisting after it left view.** An enemy the game deleted off screen (state back to empty, never stomped or killed)
  carries on from its last captured state: the game's own object routine runs on the 6502 core with Mario's position and the
  frame counter from the capture and the camera following the enemy so the game does not delete it. It stops when the game
  removes it (it fell down a hole) or when the capture spawns it again.
* An enemy the capture shows being stomped, kicked, killed or changing into another object is not continued.

Mario's code is not run, so a continued enemy that Mario would have stomped when passing it simply ends (the game's own
collision code changes its state) instead of showing the kill. Everything here is authored to suit a panorama.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]

import enemy_check as ec  # noqa: E402

from spritemine import cpu6502, object_check as oc  # noqa: E402

CARD = 65
PLANTS = {160, 164, 166}            # piranha plants: they keep to their cycle wherever Mario is
CYCLE_KEY = ("Objects_YHi", "Objects_Y", "Objects_DetStat", "Objects_Var5")


class Layers:
    """{frame: [(oam, banks, camera_x, camera_y)]} sprites to draw under the captured ones."""

    def __init__(self):
        self.by_frame: dict[int, list] = {}
        self.report: list[dict] = []
        self.suppress: dict[int, set] = {}      # frame -> object slots whose captured sprites are replaced

    def add(self, frame: int, oam: bytes, banks: bytes, cx: int, cy: int, palette_frame: int) -> None:
        """``palette_frame``: the captured frame whose palette colours the sprite (the one the enemy first appeared on:
        the game loads an enemy's palette when it spawns, so earlier frames still hold another colour set)."""
        self.by_frame.setdefault(frame, []).append((oam, banks, cx, cy, palette_frame))


class Runner:
    def __init__(self, worker, labels, offsets, snapshots, ram: dict, rows_by_frame: dict, width: int):
        self.L, self.ram, self.rows, self.width = labels, ram, rows_by_frame, width
        self.stepper = ec.Stepper(worker.rom.prg, labels, offsets, snapshots)
        self.stepper.halt_from_next = True

    def _isolate(self, slot: int) -> None:
        m, L = self.stepper.machine, self.L
        for s in range(8):
            if s != slot:
                m.ram[L["Objects_State"] + s] = 0
        for i in range(256):
            m.ram[L["Sprite_RAM"] + i] = 0xF8 if i % 4 == 0 else 0

    def _follow(self, slot: int):
        """Centre the camera on the enemy, both ways, so the game draws all of it."""
        m, L = self.stepper.machine, self.L
        x = m.ram[L["Objects_XHi"] + slot] << 8 | m.ram[L["Objects_X"] + slot]
        y = m.ram[L["Objects_YHi"] + slot] << 8 | m.ram[L["Objects_Y"] + slot]
        cx = max(0, min(self.width - 256, x - 128))
        cy = max(0, min(239, y - 96))
        m.ram[L["Horz_Scroll"]], m.ram[L["Horz_Scroll_Hi"]] = cx & 0xFF, cx >> 8
        m.ram[L["Vert_Scroll"]], m.ram[L["Vert_Scroll_Hi"]] = cy & 0xFF, cy >> 8
        m.ram[L["Level_VertScroll"]] = cy & 0xFF
        return cx, cy

    def _snapshot(self, slot: int, cx: int, cy: int):
        m, L = self.stepper.machine, self.L
        oam = bytes(m.ram[L["Sprite_RAM"] + i] for i in range(256))
        banks = bytes(m.ram[L["PatTable_BankSel"] + i] for i in range(8))
        return oam, banks, cx, cy

    def pose(self, frame: int, slot: int):
        """The enemy's picture on one captured frame with the camera centred on it, or None."""
        if frame not in self.ram or frame + 1 not in self.ram:
            return None
        self.stepper.load(frame, self.ram[frame], self.ram[frame + 1])
        self._isolate(slot)
        cx, cy = self._follow(slot)
        try:
            self.stepper.step()
        except cpu6502.CpuError:
            return None
        m = self.stepper.machine
        if m.ram[self.L["Objects_State"] + slot] == 0:
            return None
        return self._snapshot(slot, cx, cy)

    def carry_on(self, start: int, slot: int, stop: int, far_mario: bool = False, keys: list | None = None,
                 states: tuple = (2,)):
        """Frames after ``start`` (until ``stop`` or the game removes the enemy): (frame, oam, banks, cx, cy)."""
        L = self.L
        out = []
        self.stepper.load(start, self.ram[start], self.ram[start + 1])
        m = self.stepper.machine
        ident = m.ram[L["Level_ObjectID"] + slot]
        self._isolate(slot)
        for frame in range(start + 1, stop):
            nxt = self.ram.get(frame + 1)
            row = self.rows.get(frame)
            if nxt is None or row is None:
                break
            for name in ("Counter_1", "Counter_7to0", "Player_HaltGame"):
                m.ram[L[name]] = nxt[L[name]]
            mx, my = row.mario_x, row.mario_y
            if far_mario:                       # plants cycle as if Mario were standing a little way off
                ox = m.ram[L["Objects_XHi"] + slot] << 8 | m.ram[L["Objects_X"] + slot]
                mx = ox + 100 if ox + 100 < self.width - 16 else ox - 100     # near enough to matter, not on the pipe
            for name, value in (("Player_X", mx & 0xFF), ("Player_XHi", mx >> 8),
                                ("Player_Y", my & 0xFF), ("Player_YHi", my >> 8)):
                m.ram[L[name]] = value
            for i in range(256):
                m.ram[L["Sprite_RAM"] + i] = 0xF8 if i % 4 == 0 else 0
            cx, cy = self._follow(slot)
            try:
                self.stepper.step()
            except cpu6502.CpuError:
                break
            if m.ram[L["Objects_State"] + slot] not in states or m.ram[L["Level_ObjectID"] + slot] != ident:
                break
            oam, banks, _, _ = self._snapshot(slot, cx, cy)
            out.append((frame, oam, banks, cx, cy))
            if keys is not None:
                keys.append(tuple(m.ram[L[n] + slot] for n in CYCLE_KEY))
        return out


def palette_by_tile(records: dict, spans: list) -> dict:
    """tile -> palette select the capture used for these (slot, frames) sprites (the most common one)."""
    from collections import Counter, defaultdict
    seen: dict = defaultdict(Counter)
    for slot, frames in spans:
        for f in frames:
            r = records.get(f)
            if r is None:
                continue
            for i in range(64):
                if r.oam[4 * i] < 0xEF and r.owners[i][0] == slot:
                    seen[r.oam[4 * i + 1]][r.oam[4 * i + 2] & 3] += 1
    return {t: c.most_common(1)[0][0] for t, c in seen.items()}


def recolour(oam: bytes, mapping: dict) -> bytes:
    out = bytearray(oam)
    for k in range(64):
        t = out[4 * k + 1]
        if out[4 * k] < 0xEF and t in mapping:
            out[4 * k + 2] = (out[4 * k + 2] & ~3) | mapping[t]
    return bytes(out)


def build(worker, level: dict, capture: Path, rows: list, first: int, last: int, labels: dict, offsets: dict,
          snapshots: list, width: int, records: dict) -> Layers:
    ram = ec.read_ram_log(capture / "ram.bin")
    by_frame = {r.frame: r for r in rows}
    runner = Runner(worker, labels, offsets, snapshots, ram, by_frame, width)
    entries = level["object_lists"][0]["objects"]
    seen = oc.instances([r for r in rows if r.frame <= last])
    pairs = oc.match(entries, seen)["pairs"]
    layers = Layers()
    # one palette map for every entry of the same kind: a single stomped or flashing frame must not recolour a Goomba
    by_kind: dict = {}
    for index, found in pairs.items():
        kind = entries[index]["id"]
        for inst in found:
            by_kind.setdefault(kind, []).append((inst.slot, range(inst.first_frame, min(inst.last_frame + 1, inst.first_frame + 400))))
    for index, found in pairs.items():
        entry = entries[index]
        if entry["id"] not in ec.ROUTINES or not found:
            continue
        found = sorted(found, key=lambda i: i.first_frame)
        pal = found[0].normal_frame or found[0].first_frame
        note = {"entry": index, "object": entry.get("name"), "idle_until": None, "continued": [], "ended_by": None}
        plant = entry["id"] in PLANTS
        # The plants' palette bits differ in a rerun from a mid-cycle state (the draw routine reads state this tool does
        # not carry); keep the palette the capture itself drew each tile with.
        # The same goes for the others: the idle Goombas came out red because a rerun from a spawn-time state leaves
        # the palette bits unset. Every enemy keeps the palette its own tiles had in the capture.
        recolour_map = palette_by_tile(records, by_kind.get(entry["id"], []))
        if plant:
            # Idle plants cycle like living ones: run the cycle from the first captured frame and repeat it backwards.
            # a little after it spawned: the first frames still carry the spawn-time palette bits
            start = min(found[0].last_frame - 1, (found[0].normal_frame or found[0].first_frame) + 30)
            keys: list = []
            cycle = runner.carry_on(start, found[0].slot, min(last, start + 900), far_mario=True, keys=keys)
            if cycle:
                ys = [k[1] for k in keys]
                sign = lambda v: (v > 0) - (v < 0)
                period = next((j for j in range(100, len(keys) - 2)
                               if abs(ys[j] - ys[0]) <= 1 and sign(ys[j + 1] - ys[j]) == sign(ys[1] - ys[0])
                               and keys[j][2] == keys[0][2]),
                              len(cycle))     # same height, same direction, same state: the cycle can wrap here
                for f in range(first, found[0].first_frame):
                    _, oam, banks, cx, cy = cycle[(f - start - 1) % period]
                    layers.add(f, recolour(oam, recolour_map), banks, cx, cy, pal)
                note["idle_until"] = found[0].first_frame
                note["cycle_frames"] = period
                note["attrs_seen"] = sorted({cycle[i][1][4 * k + 2] for i in range(0, len(cycle), 7) for k in range(64) if cycle[i][1][4 * k] < 0xEF})
                note["tiles_seen"] = sorted({cycle[i][1][4 * k + 1] for i in range(0, len(cycle), 7) for k in range(64) if cycle[i][1][4 * k] < 0xEF})
                note["y_trace_every_10"] = [k[1] for k in keys[:400:10]]
                note["var5_trace_every_10"] = [k[3] for k in keys[:400:10]]
        note["palette_by_tile"] = {str(t): v for t, v in sorted(recolour_map.items())}
        pose = None
        for f in range(found[0].normal_frame or found[0].first_frame, found[0].first_frame + 40):
            if plant:
                break
            pose = runner.pose(f, found[0].slot)
            if pose:
                break
        if pose:
            oam, banks, cx, cy0 = pose
            for f in range(first, found[0].first_frame):
                layers.add(f, recolour(oam, recolour_map), banks, cx, cy0, pal)
            note["idle_until"] = found[0].first_frame
        for n, inst in enumerate(found):
            nxt_row = by_frame.get(inst.last_frame + 1)
            if set(inst.states) - {2} or entry["id"] == CARD:
                note["ended_by"] = "killed, kicked or changed by Mario"
                break
            if nxt_row is None or nxt_row.slots[inst.slot][0] != 0:
                note["ended_by"] = "replaced by another object"
                break
            stop = found[n + 1].first_frame if n + 1 < len(found) else last + 1
            frames = runner.carry_on(inst.last_frame, inst.slot, stop, far_mario=plant)
            for frame, oam, banks, cx, cy in frames:
                layers.add(frame, recolour(oam, recolour_map), banks, cx, cy, pal)
            note["continued"].append({"from": inst.last_frame, "frames": len(frames),
                                      "ended": "removed by the game" if frames and frames[-1][0] + 1 < stop else
                                               ("spawned again by the capture" if n + 1 < len(found) else "end of run")})
        if entry["id"] == CARD:
            note["ended_by"] = note["ended_by"] or "level end card"
        # Where the game's 256 pixel view cuts an enemy at its edge, the capture holds only the visible part. On those
        # frames use the full picture from the routine instead (same position, camera centred on it).
        swapped = 0
        for inst in found:
            for f in range(inst.first_frame, inst.last_frame + 1):
                row = by_frame.get(f)
                if row is None or row.slots[inst.slot][1] != inst.ident or row.slots[inst.slot][0] not in (
                        (2, 5) if "TROOPA" in (entry.get("name") or "") else (2,)):
                    continue
                rel = row.slots[inst.slot][2] - row.camera_x
                height = row.slots[inst.slot][3] - row.camera_y
                if 56 < rel < 184 and 40 < height < 150:   # (a kicked shell is also drawn past the view's edge or down a pit)
                    continue
                record, shown = records.get(f), runner.pose(f - 1, inst.slot)
                if record is None or shown is None:
                    continue
                full = sum(1 for k in range(64) if shown[0][4 * k] < 0xEF)
                got = sum(1 for k in range(64) if record.oam[4 * k] < 0xEF and record.owners[k][0] == inst.slot)
                if full > got:
                    layers.add(f, recolour(shown[0], recolour_map), shown[1], shown[2],
                               shown[3], pal)
                    layers.suppress.setdefault(f, set()).add(inst.slot)
                    swapped += 1
        note["frames_swapped_for_the_full_picture"] = swapped
        layers.report.append(note)
    return layers
