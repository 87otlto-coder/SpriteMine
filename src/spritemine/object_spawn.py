"""Which object-list entries the game's spawn walk can reach at all (pure logic, no ROM or emulator).

On a new area the game builds ``Level_ObjIdxStartByScreen`` (the code at PRG005_BEB6 in the disassembly): for screens
0 to 15 it takes consecutive entries from the list for as long as they are on that screen, so it assumes the list is
ordered by screen. The spawn routines (``Level_ObjectsSpawnByScroll`` and ``...ByScrollV``) then start at a screen's
index and stop at the first entry on another screen. An entry that is out of screen order can therefore be in no
screen's walk, and the game never spawns it wherever the camera goes. The screen is the column (horizontal levels) or
the row (vertical levels) divided by 16.
"""
from __future__ import annotations

SCREENS = 16


def screen_starts(screens: list[int]) -> list[int | None]:
    """The first entry index of each screen as the game builds it; None for a screen with no entries (the game's $FF)."""
    starts: list[int | None] = [0] + [None] * (SCREENS - 1)
    taken = 0
    for screen in range(SCREENS):
        while taken < len(screens) and screens[taken] == screen:
            taken += 1
        if screen < SCREENS - 1:
            starts[screen + 1] = taken
        if starts[screen] == taken:
            starts[screen] = None
    return starts


def reachable(objects: list[dict], vertical: bool) -> set[int]:
    """Indexes of the entries (dicts with "x" and "y" in tiles, in list order) that some screen's walk visits."""
    screens = [o["y" if vertical else "x"] >> 4 for o in objects]
    found: set[int] = set()
    for screen, start in enumerate(screen_starts(screens)):
        index = start
        while index is not None and index < len(screens) and screens[index] == screen:
            found.add(index)
            index += 1
    return found


def unreachable(objects: list[dict], vertical: bool) -> list[int]:
    return sorted(set(range(len(objects))) - reachable(objects, vertical))
