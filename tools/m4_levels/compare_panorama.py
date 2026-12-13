"""Compare a reconstructed level's terrain with the static layer of an M1 stage recipe.

Only layer 0 (terrain and static background blocks) is compared. The recipe's other
layers hold enemies whose placement and movement were authored, so they are ignored.
Both inputs are private files; nothing is written.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def compare(recipe: dict, level: dict) -> dict:
    layer = recipe["layers"][0]["tiles"]
    grid = level["tiles"]
    if len(layer) != len(grid) or any(len(a) != len(b) for a, b in zip(layer, grid)):
        raise ValueError("Recipe and level differ in size")
    differing = [{"x": x, "y": y, "recipe": name, "level": f"tile_{value:02x}"}
                 for y, (names, values) in enumerate(zip(layer, grid))
                 for x, (name, value) in enumerate(zip(names, values))
                 if name != f"tile_{value:02x}"]
    return {"cells": sum(map(len, grid)), "differing": len(differing), "examples": differing[:20]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("recipe", type=Path, help="M1 stage recipe.json")
    parser.add_argument("level", type=Path, help="Level JSON written by spritemine.level_build")
    args = parser.parse_args(argv)
    result = compare(json.loads(args.recipe.read_text("utf-8")), json.loads(args.level.read_text("utf-8")))
    print(json.dumps(result, indent=1))
    return 0 if not result["differing"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
