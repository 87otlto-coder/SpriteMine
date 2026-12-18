"""Synthetic animations only; no ROM, private captures or game art."""
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from spritemine.animation_audit import (
    audit_library, audit_panorama, audit_sprite, inspect_animation, main,
    suggest_scene_period,
)


def tile(x, color=(255, 0, 0, 255)):
    img = Image.new("RGBA", (32, 16))
    ImageDraw.Draw(img).rectangle((x, 3, x + 3, 6), fill=color)
    return img


def save(path, frames, durations, loop=0):
    frames[0].save(path, save_all=True, append_images=frames[1:],
                   duration=durations, loop=loop)


def sequence(*poses):
    return {"steps": [{"pose": n, "frames": 6} for n in poses]}


class TestAnimationAudit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_ordinary_boundary_not_required_identical(self):
        path = self.root / "ordinary.png"
        save(path, [tile(0), tile(2), tile(4), tile(2)], [100] * 4)
        res = inspect_animation(path)
        self.assertEqual(res["display_frames"], 4)
        self.assertEqual(res["duration_ms"], 400)
        self.assertEqual(res["seam_anchor_jump"], res["max_internal_anchor_jump"])
        self.assertNotIn("seam_anchor_outlier", res["flags"])
        self.assertNotIn("seam_pixel_outlier", res["flags"])

    def test_abrupt_boundary_flagged_without_inventing_cycle(self):
        path = self.root / "jump.png"
        save(path, [tile(x) for x in [0, 2, 4, 6]], [100] * 4)
        res = inspect_animation(path)
        self.assertEqual(res["seam_anchor_jump"], 6)
        self.assertIn("seam_anchor_outlier", res["flags"])
        self.assertIsNone(res["exact_display_period_frames"])

    def test_exact_display_repetition_and_finite_loop(self):
        path = self.root / "repeat.png"
        save(path, [tile(0), tile(4)] * 2, [50, 100] * 2, loop=2)
        res = inspect_animation(path)
        self.assertEqual(res["exact_display_period_frames"], 2)
        self.assertIn("not_infinite_loop", res["flags"])

    def test_default_apng_poster_is_not_a_playback_frame(self):
        path = self.root / "poster.png"
        tile(20).save(path, save_all=True, default_image=True,
                      append_images=[tile(0), tile(4)], duration=[80, 120], loop=0)
        res = inspect_animation(path)
        self.assertTrue(res["default_poster_excluded"])
        self.assertEqual(res["display_frames"], 2)
        self.assertEqual(res["duration_ms"], 200)

    def test_old_catalogue_does_not_count_unexported_sequence(self):
        save(self.root / "a.gif", [tile(0), tile(4)], [100, 100])
        save(self.root / "a.png", [tile(0), tile(4)], [100, 100])
        row = {"poses": [{}, {}, {}], "animations": [sequence(0, 1), sequence(1, 2)],
               "animation_files": {"gif": "a.gif", "apng": "a.png"}}
        out = audit_sprite(self.root, row)
        self.assertEqual(out["listed_pose_count"], 3)
        self.assertEqual(out["export_backed_pose_count"], 2)
        self.assertEqual(out["listed_poses_without_verified_export"], [2])
        self.assertEqual(out["sequences"][1]["exports"]["gif"]["flags"], ["not_exported"])

    def test_numbered_exports_and_timing_mismatch(self):
        save(self.root / "a.gif", [tile(0), tile(4)], [100, 100])
        save(self.root / "b.png", [tile(4), tile(8)], [100, 100])
        row = {"poses": [{}, {}, {}], "animations": [sequence(0, 1), sequence(1, 2)],
               "animation_files": {"gif": "a.gif", "apng_2": "b.png"}}
        out = audit_sprite(self.root, row)
        self.assertEqual(out["export_backed_pose_count"], 3)
        self.assertEqual(out["gif_backed_pose_count"], 2)
        self.assertEqual(out["apng_backed_pose_count"], 2)
        save(self.root / "b.png", [tile(4), tile(8)], [20, 100])
        out = audit_sprite(self.root, row)
        self.assertEqual(out["export_backed_pose_count"], 2)
        self.assertIn("duration_mismatch", out["sequences"][1]["exports"]["apng"]["flags"])

    def test_shifted_frame_holds_detected_even_with_equal_total(self):
        save(self.root / "a.png", [tile(0), tile(4)], [150, 50])
        row = {"poses": [{}, {}], "animations": [{
            "steps": [{"pose": 0, "frames": 3}, {"pose": 1, "frames": 9}]}],
            "animation_files": {"apng": "a.png"}}
        out = audit_sprite(self.root, row)
        result = out["sequences"][0]["exports"]["apng"]
        self.assertEqual(result["duration_error_ms"], 0)
        self.assertIn("frame_timing_mismatch", result["flags"])
        self.assertEqual(out["export_backed_pose_count"], 0)

    def test_invalid_pose_and_escaping_file(self):
        row = {"poses": [{}], "animations": [sequence(3)],
               "animation_files": {"gif": "../outside.gif"}}
        out = audit_sprite(self.root, row)
        self.assertTrue(out["sequences"][0]["errors"])
        self.assertIn("unreadable_export", out["sequences"][0]["exports"]["gif"]["flags"])
        self.assertEqual(out["export_backed_pose_count"], 0)

    def test_panorama_flags_and_candidate_duration(self):
        entry = {"id": "level:panorama:synthetic", "meta": {"level": "synthetic"}, "files": []}
        loops = {"synthetic": {"loop_frames": 2400, "entries": {
            "0": {"mode": "cycle", "length": 160},
            "1": {"mode": "cycle", "length": 180},
            "2": {"mode": "cut", "length": 640},
            "3": {"mode": "cycle", "length": 150, "pad_to": 180}}}}
        out = audit_panorama(self.root, entry, loops)
        self.assertEqual(out["period_suggestion"]["suggested_scene_frames"], 1440)
        self.assertEqual(out["period_suggestion"]["aligned_at_suggested_duration"], 3)
        by = {o["entry"]: o for o in out["objects_for_review"]}
        self.assertIn("unmeasured_cut", by["2"]["flags"])
        self.assertIn("authored_hold", by["3"]["flags"])
        self.assertIn("declared_period_does_not_divide_scene", by["1"]["flags"])
        self.assertEqual(suggest_scene_period({"0": 160, "1": 170}, 2400)["suggested_scene_frames"], 2400)

    def test_cli_private_report_read_only_and_timing_only(self):
        library = self.root / "library"
        detail = library / "sprites"
        detail.mkdir(parents=True)
        save(detail / "a.gif", [tile(0), tile(4)], [100, 100])
        (detail / "catalogue.json").write_text(json.dumps([{
            "name": "Square", "poses": [{}, {}], "animations": [sequence(0, 1)],
            "animation_files": {"gif": "a.gif"}}]), "utf-8")
        (library / "catalog.json").write_text(json.dumps({"entries": []}), "utf-8")
        before = (detail / "a.gif").read_bytes()
        out = self.root / "qa.json"
        self.assertEqual(main([str(library), "--out", str(out), "--section", "sprites", "--skip-pixels"]), 0)
        report = json.loads(out.read_text("utf-8"))
        self.assertEqual(report["summary"]["export_backed_poses"], 2)
        self.assertFalse(report["sprites"][0]["sequences"][0]["exports"]["gif"]["pixels_checked"])
        self.assertEqual((detail / "a.gif").read_bytes(), before)
        with self.assertRaises(SystemExit):
            main([str(library), "--out", str(library / "test.json")])
        with self.assertRaises(SystemExit):
            main([str(library), "--out", str(out)])


if __name__ == "__main__":
    unittest.main()
