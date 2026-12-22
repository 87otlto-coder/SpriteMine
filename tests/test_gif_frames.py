import io
import json

from PIL import Image

from spritemine import gif_frames
from spritemine.unified.assemble import assemble

from test_unified_library import rom, rom_sha, stages  # noqa: F401  (fixtures)


def write_gif(path, colours, durations):
    """A GIF from one flat 8x8 frame per colour, written the way the panorama stage writes it."""
    frames = [Image.new("P", (8, 8), c) for c in colours]
    for f in frames:
        f.putpalette([0, 0, 0, 255, 0, 0, 0, 255, 0] + [0] * 759)
    path.parent.mkdir(parents=True, exist_ok=True)
    frames[0].save(path, format="GIF", save_all=True, append_images=frames[1:], duration=durations, loop=0, optimize=False)
    return len(frames)


def test_written_count_is_lower_than_source_when_neighbours_repeat(tmp_path):
    gif = tmp_path / "a.gif"
    source = write_gif(gif, [0, 0, 0, 1, 1], [10, 20, 30, 40, 50])      # 5 rendered frames, 2 distinct runs
    written = gif_frames.written_frame_count(gif)
    assert (source, written) == (5, 2)
    with Image.open(gif) as image:                                      # the time of the merged frames is kept
        durations = []
        for i in range(image.n_frames):
            image.seek(i)
            durations.append(image.info["duration"])
    assert durations == [60, 90]
    assert gif_frames.frame_count_fields(source, written) == {"source_frames": 5, "frames_in_gif": 2, "merged_duplicate_frames": 3}


def test_unreadable_or_unknown_counts_are_left_out(tmp_path):
    bad = tmp_path / "bad.gif"
    bad.write_bytes(b"GIF89a")
    assert gif_frames.written_frame_count(bad) is None
    assert gif_frames.written_frame_count(tmp_path / "missing.gif") is None
    assert gif_frames.frame_count_fields(8, None) == {"source_frames": 8}
    assert gif_frames.frame_count_fields(None, 3) == {"frames_in_gif": 3}
    assert gif_frames.frame_count_fields(None, None) == {}


def panorama_meta(out):
    by = {e["id"]: e for e in json.loads((out / "catalog.json").read_text())["entries"]}
    return by["level:panorama:W101L"]["meta"]


def test_old_report_count_is_replaced_by_the_real_gif_count(tmp_path, rom, stages):  # noqa: F811
    gif = stages["panoramas"] / "W101L/W101L_enemies_panorama.gif"
    write_gif(gif, [0, 0, 0, 1, 1], [10, 20, 30, 40, 50])
    report = stages["panorama_reports"] / "W101L/asset_enemies.json"
    old = json.loads(report.read_text())
    old["frames_in_gif"] = 5                       # an older report: the rendered count under the old name
    report.write_text(json.dumps(old))
    out = tmp_path / "lib"
    assemble(rom, out, **stages)
    meta = panorama_meta(out)
    assert (meta["frames_in_gif"], meta["source_frames"], meta["merged_duplicate_frames"]) == (2, 5, 3)


def test_new_report_with_source_frames_is_kept(tmp_path, rom, stages):  # noqa: F811
    gif = stages["panoramas"] / "W101L/W101L_enemies_panorama.gif"
    write_gif(gif, [0, 1, 1, 1], [10, 10, 10, 10])
    report = stages["panorama_reports"] / "W101L/asset_enemies.json"
    new = json.loads(report.read_text())
    new.update(source_frames=4, frames_in_gif=2, merged_duplicate_frames=2)
    report.write_text(json.dumps(new))
    out = tmp_path / "lib"
    assemble(rom, out, **stages)
    meta = panorama_meta(out)
    assert (meta["frames_in_gif"], meta["source_frames"], meta["merged_duplicate_frames"]) == (2, 4, 2)


def test_report_without_counts_and_unreadable_gif_add_no_count_fields(tmp_path, rom, stages):  # noqa: F811
    out = tmp_path / "lib"
    assemble(rom, out, **stages)                   # the fixture GIF is only a header and its report has no count
    meta = panorama_meta(out)
    assert not {"frames_in_gif", "source_frames", "merged_duplicate_frames"} & set(meta)
