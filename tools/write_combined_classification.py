"""Write classification.json beside a folder of bundles that came from several export runs.

usage: python tools/write_combined_classification.py <bundles folder's parent> <earlier classification.json> [...]
Prints how many bundles stay without a class."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from spritemine import classify  # noqa: E402


def main(argv):
    home = Path(argv[1])
    docs = [json.loads(Path(p).read_text("utf-8")) for p in argv[2:]]
    rom = docs[0]["rom_sha256"]
    found = [*(home / "bundles").glob("*/bundle.json"), *(home / "bundles").glob("*/sound.json")]
    entries = sorted({json.loads(p.read_text("utf-8"))["source"]["catalog_entry"] for p in found})
    table = classify.combined_classification(entries, [d["entries"] for d in docs if d["rom_sha256"] == rom])
    (home / "classification.json").write_text(json.dumps({"schema": classify.SCHEMA, "rom_sha256": rom,
                                                           "entries": table}, indent=1) + "\n", "utf-8")
    print(f"{len(table)} classified, {len(entries) - len(table)} without a class")


if __name__ == "__main__":
    main(sys.argv)
