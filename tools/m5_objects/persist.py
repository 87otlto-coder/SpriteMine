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


class Layers:
    """{frame: [(oam, banks, camera_x, camera_y)]} sprites to draw under the captured ones."""

    def __init__(self):
        self.by_frame: dict[int, list] = {}
        self.report: list[dict] = []

    def add(self, frame: int, oam: bytes, banks: bytes, cx: int, cy: int) -> None:
        self.by_frame.setdefault(frame, []).append((oam, banks, cx, cy))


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

    def _follow(self, slot: int) -> int:
        m, L = self.stepper.machine, self.L
        x = m.ram[L["Objects_XHi"] + slot] << 8 | m.ram[L["Objects_X"] + slot]
        cx = max(0, min(self.width - 256, x - 128))
        m.ram[L["Horz_Scroll"]], m.ram[L["Horz_Scroll_Hi"]] = cx & 0xFF, cx >> 8
        return cx

    def _snapshot(self, slot: int, cx: int):
        m, L = self.stepper.machine, self.L
        oam = bytes(m.ram[L["Sprite_RAM"] + i] for i in range(256))
        banks = bytes(m.ram[L["PatTable_BankSel"] + i] for i in range(8))
        return oam, banks, cx

    def pose(self, frame: int, slot: int):
        """The enemy's picture on one captured frame with the camera centred on it, or None."""
        if frame not in self.ram or frame + 1 not in self.ram:
            return None
        self.stepper.load(frame, self.ram[frame], self.ram[frame + 1])
        self._isolate(slot)
        cx = self._follow(slot)
        try:
            self.stepper.step()
        except cpu6502.CpuError:
            return None
        m = self.stepper.machine
        if m.ram[self.L["Objects_State"] + slot] == 0:
            return None
        return self._snapshot(slot, cx)

    def carry_on(self, start: int, slot: int, stop: int):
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
            for name, value in (("Player_X", row.mario_x & 0xFF), ("Player_XHi", row.mario_x >> 8),
                                ("Player_Y", row.mario_y & 0xFF), ("Player_YHi", row.mario_y >> 8)):
                m.ram[L[name]] = value
            for i in range(256):
                m.ram[L["Sprite_RAM"] + i] = 0xF8 if i % 4 == 0 else 0
            cx = self._follow(slot)
            try:
                self.stepper.step()
            except cpu6502.CpuError:
                break
            if m.ram[L["Objects_State"] + slot] != 2 or m.ram[L["Level_ObjectID"] + slot] != ident:
                break
            oam, banks, _ = self._snapshot(slot, cx)
            out.append((frame, oam, banks, cx, row.camera_y))
        return out


def build(worker, level: dict, capture: Path, rows: list, first: int, last: int, labels: dict, offsets: dict,
          snapshots: list, width: int) -> Layers:
    ram = ec.read_ram_log(capture / "ram.bin")
    by_frame = {r.frame: r for r in rows}
    runner = Runner(worker, labels, offsets, snapshots, ram, by_frame, width)
    entries = level["object_lists"][0]["objects"]
    seen = oc.instances([r for r in rows if r.frame <= last])
    pairs = oc.match(entries, seen)["pairs"]
    layers = Layers()
    for index, found in pairs.items():
        entry = entries[index]
        if entry["id"] not in ec.ROUTINES or not found:
            continue
        found = sorted(found, key=lambda i: i.first_frame)
        note = {"entry": index, "object": entry.get("name"), "idle_until": None, "continued": [], "ended_by": None}
        pose = None
        for f in range(found[0].normal_frame or found[0].first_frame, found[0].first_frame + 40):
            pose = runner.pose(f, found[0].slot)
            if pose:
                break
        if pose:
            oam, banks, cx = pose
            for f in range(first, found[0].first_frame):
                layers.add(f, oam, banks, cx, 239)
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
            frames = runner.carry_on(inst.last_frame, inst.slot, stop)
            for frame, oam, banks, cx, cy in frames:
                layers.add(frame, oam, banks, cx, cy)
            note["continued"].append({"from": inst.last_frame, "frames": len(frames),
                                      "ended": "removed by the game" if frames and frames[-1][0] + 1 < stop else
                                               ("spawned again by the capture" if n + 1 < len(found) else "end of run")})
        if entry["id"] == CARD:
            note["ended_by"] = note["ended_by"] or "level end card"
        layers.report.append(note)
    return layers
