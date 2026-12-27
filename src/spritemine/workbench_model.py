"""Verified workbench libraries and portable, authored scene recipes."""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import threading
from collections import OrderedDict
from pathlib import Path
from tempfile import mkdtemp

from PIL import Image

from .rom import load_rom
from .smb1 import ROM_SHA as SMB1_SHA
from . import tengen
from .scene_export import encode_gif
from .unified.catalog import sha256_file, verify

IMAGE_SUFFIXES = {".png", ".gif", ".apng"}
GAME = "smb3"
SCHEMA = 1


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


class Library:
    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        self.catalog = json.loads((self.directory / "catalog.json").read_text("utf-8"))
        self.entries = {entry["id"]: entry for entry in self.catalog["entries"]}
        self.rom_sha256 = self.catalog["rom_sha256"]
        self.game = {SMB1_SHA: "smb1", tengen.ROM_SHA: "tengen"}.get(self.rom_sha256, GAME)
        archive = {"smb1": "Audio/SMB1-Audio-Archive.html", "tengen": tengen.PLAYER}.get(self.game)
        self.visual_archive = tengen.GALLERY if self.game == "tengen" and any(
            item["path"] == tengen.GALLERY for item in self.catalog["detail_files"]) else None
        self.sound_archive = archive if any(item["path"] == archive for item in self.catalog["detail_files"]) else None
        for record in [*self.catalog["detail_files"],
                       *(record for entry in self.entries.values() for record in entry["files"])]:
            self.path(record["path"])
        result = verify(self.directory)
        if result["problems"]:
            raise ValueError(result["problems"][0])
        self.checked = result["checked"]

    def path(self, relative):
        path = (self.directory / relative).resolve()
        if self.directory not in path.parents:
            raise ValueError("Media path escapes library")
        return path

    def reference(self, asset_id, relative):
        entry = self.entries[asset_id]
        record = next(record for record in entry["files"] if record["path"] == relative)
        return {"game": self.game, "rom_sha256": self.rom_sha256, "asset_id": asset_id,
                "media_path": relative, "sha256": record["sha256"], "label": entry["label"]}

    def resolve(self, reference):
        expected = self.reference(reference["asset_id"], reference["media_path"])
        if reference != expected:
            raise ValueError("Scene asset identity differs from this library")
        path = self.path(reference["media_path"])
        if sha256_file(path) != reference["sha256"]:
            raise ValueError("Scene media hash differs")
        return path


def full_creative_library(library):
    if library.rom_sha256 == tengen.ROM_SHA:
        return tengen.complete(library)
    if library.rom_sha256 == SMB1_SHA:
        return (sum(e["section"] == "sprites" for e in library.entries.values()) == 177
                and sum(e["section"] == "levels" for e in library.entries.values()) == 60
                and sum(e["section"] == "audio" for e in library.entries.values()) == 40)
    report_path = library.directory / "build_report.json"
    if not report_path.is_file():
        return False
    report = json.loads(report_path.read_text("utf-8"))
    panoramas = [entry for entry in library.entries.values()
                 if entry["id"].startswith("level:panorama:")]
    return (report.get("missing") == [] and bool(panoramas)
            and all(entry["meta"].get("playback_mode") == "creative" for entry in panoramas))


class Cancelled(Exception):
    """The user cancelled a long operation."""


class _Job:
    """Windows Job Object holding a build and every descendant it ever spawns.

    taskkill /T only kills the processes that exist when it takes its snapshot, so a
    worker can still start a new Mesen during the kill. Terminating the job is atomic
    and also covers processes created while it runs."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.k32 = kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
        self.handle = kernel32.CreateJobObjectW(None, None)
        if not self.handle:
            raise OSError("CreateJobObject failed")

        class Basic(ctypes.Structure):
            _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", wintypes.DWORD),
                        ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("e", wintypes.DWORD),
                        ("f", ctypes.c_size_t), ("g", wintypes.DWORD), ("h", wintypes.DWORD)]

        class IO(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in "abcdef"]

        class Extended(ctypes.Structure):
            _fields_ = [("Basic", Basic), ("IO", IO), ("p", ctypes.c_size_t), ("j", ctypes.c_size_t),
                        ("pm", ctypes.c_size_t), ("pk", ctypes.c_size_t)]

        info = Extended()
        info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel32.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
            raise OSError("SetInformationJobObject failed")

    def add(self, process):
        """Put a process created with CREATE_SUSPENDED into the job, then let it run.

        It must be assigned before it executes anything, otherwise a child it starts
        first (the venv launcher starts the real interpreter at once) escapes the job."""
        import ctypes
        from ctypes import wintypes
        handle = wintypes.HANDLE(int(process._handle))
        try:
            if not self.k32.AssignProcessToJobObject(self.handle, handle):
                raise OSError("AssignProcessToJobObject failed")
        finally:
            ctypes.WinDLL("ntdll").NtResumeProcess(handle)

    def kill(self):
        self.k32.TerminateJobObject(self.handle, 1)

    def close(self):
        if self.handle:
            self.k32.CloseHandle(self.handle)
            self.handle = None


def kill_tree(process, job=None):
    if job is not None:
        job.kill()
    elif process.poll() is None:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            import signal
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    process.wait()


def remove_tree(path, attempts=20, delay=0.5):
    """Remove a folder, retrying while Windows still holds files of just-killed processes."""
    import time
    for _ in range(attempts):
        shutil.rmtree(path, ignore_errors=True)
        if not Path(path).exists():
            return True
        time.sleep(delay)
    return False


def run_build(command, log, progress=None, cancel=None, cwd=None):
    """Run a build command, streaming each output line to the log and progress callback.

    Returns the exit code. Raises Cancelled after killing the whole process tree
    when the cancel event is set."""
    cancel = cancel or threading.Event()
    job = None
    if os.name == "nt":
        try:
            job = _Job()
        except OSError:
            job = None  # fall back to taskkill /T
        options = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | (0x00000004 if job else 0)}
    else:
        options = {"start_new_session": True}
    with Path(log).open("w", encoding="utf-8") as stream:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, encoding="utf-8", errors="replace", cwd=cwd, **options)

        def pump():
            try:
                for line in process.stdout:
                    stream.write(line)
                    stream.flush()
                    if progress:
                        progress(line.rstrip("\r\n"))
            except ValueError:
                pass  # log closed after a cancel

        if job is not None:
            try:
                job.add(process)
            except OSError:
                job.close()
                job = None
        reader = threading.Thread(target=pump, daemon=True)
        reader.start()
        try:
            while process.poll() is None:
                if cancel.wait(0.1):
                    kill_tree(process, job)
                    reader.join(5)
                    raise Cancelled("Cancelled")
        except BaseException:
            kill_tree(process, job)
            raise
        finally:
            if job is not None:
                job.close()  # KILL_ON_JOB_CLOSE removes any straggler
        reader.join(5)
        return process.returncode


def open_rom(rom_path, cache, existing=None, progress=None, cancel=None):
    """Build privately and publish only a complete, verified library."""
    digest = load_rom(rom_path).metadata.rom_sha256
    if existing and existing.rom_sha256 == digest and full_creative_library(existing):
        return Library(existing.directory)
    cache.mkdir(parents=True, exist_ok=True)
    version = "v2" if digest in (SMB1_SHA, tengen.ROM_SHA) else "v1"
    destination = cache / f"{digest}-creative-{version}"
    if destination.is_dir():
        library = Library(destination)
        if library.rom_sha256 != digest or not full_creative_library(library):
            raise ValueError("Cached ROM identity or Creative coverage differs")
        return library
    if digest == tengen.ROM_SHA:
        gme = tengen.audio_runtime()
    elif digest == SMB1_SHA:
        from .smb1 import runtime, audio_runtime
        gme = audio_runtime()
        legacy = cache / f"{digest}-creative-v1"
        if legacy.is_dir():
            options = ["--reuse-visuals", str(legacy.resolve())]
        else:
            palette, mesen = runtime()
            options = ["--palette", str(palette), "--mesen", str(mesen)]
    staging = Path(mkdtemp(prefix="build-", dir=cache))
    output = staging / "library"
    log = staging / "build.log"
    command = [sys.executable, "-u", "-m", "spritemine.cli", "library", "build",
               "--rom", str(Path(rom_path).resolve()), "--out", str(output),
               "--work", str(staging / "work"), "--panorama-mode", "creative"]
    if digest == tengen.ROM_SHA:
        command = [sys.executable, "-u", "-m", "spritemine.tengen", str(Path(rom_path).resolve()),
                   "--out", str(output.resolve()), "--gme", str(gme)]
    elif digest == SMB1_SHA:
        command = [sys.executable, "-u", "-m", "spritemine.cli", "smb1",
                   str(Path(rom_path).resolve()), "--out", str(output),
                   *options, "--gme", str(gme)]
    try:
        code = run_build(command, log, progress, cancel, cwd=Path(__file__).resolve().parents[2])
    except BaseException:
        remove_tree(staging)
        raise
    if code:
        raise ValueError(f"ROM build failed. See {log}")
    library = Library(output)
    if not full_creative_library(library) or library.rom_sha256 != digest:
        raise ValueError(f"Incomplete ROM build. See {log}")
    output.rename(destination)
    remove_tree(staging)  # a published build no longer needs its multi-GB work folder
    return Library(destination)


class Media:
    """Image or animation with random-access frames.

    PIL can only decode a GIF forwards, so a backwards seek re-decodes from frame 0.
    Decoded RGBA frames are kept in a byte-budgeted LRU cache, and a miss decodes
    forwards (caching every frame passed) so scrubbing and loop wrap are fast after
    the first pass. Returned frames are shared: do not modify them."""

    def __init__(self, path, budget=512 * 1024 * 1024):
        self.image = Image.open(path)
        self.ends = []
        elapsed = 0
        for index in range(getattr(self.image, "n_frames", 1)):
            self.image.seek(index)
            elapsed += max(1, round(self.image.info.get("duration", 100)))
            self.ends.append(elapsed)
        self.duration = elapsed
        self.size = self.image.size
        self.budget = budget
        self.cache = OrderedDict()
        self.cached_bytes = 0
        self.position = -1
        self.decode(0)

    def decode(self, index):
        if index <= self.position:
            self.position = -1
        for step in range(self.position + 1, index + 1):
            self.image.seek(step)
            self.position = step
            if step == index or step not in self.cache:
                self.store(step, self.image.convert("RGBA"))
        return self.cache[index]

    def store(self, index, frame):
        size = frame.width * frame.height * 4
        if index in self.cache:
            return
        while self.cache and self.cached_bytes + size > self.budget:
            _, old = self.cache.popitem(last=False)
            self.cached_bytes -= old.width * old.height * 4
        self.cache[index] = frame
        self.cached_bytes += size

    def frame(self, time_ms):
        from bisect import bisect_right
        index = min(bisect_right(self.ends, time_ms % self.duration), len(self.ends) - 1)
        if index in self.cache:
            self.cache.move_to_end(index)
            return self.cache[index]
        return self.decode(index)

    def close(self):
        self.cache.clear()
        self.image.close()


def copy_file(source, target, overwrite=False):
    source, target = Path(source), Path(target)
    if target.exists() and not overwrite:
        raise FileExistsError(target)
    partial = target.with_name(f".{target.name}.partial")
    try:
        shutil.copyfile(source, partial)
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)


def new_scene():
    return {"schema": SCHEMA, "size": [320, 240], "duration_ms": 2000,
            "background": None, "layers": [], "movement_label": "authored"}


class Scene:
    def __init__(self, library, recipe):
        if recipe["schema"] != SCHEMA or recipe["movement_label"] != "authored":
            raise ValueError("Unsupported scene format")
        self.recipe = recipe
        self.duration = recipe["duration_ms"]
        self.size = tuple(recipe["size"])
        if (not isinstance(self.duration, int) or not 10 <= self.duration <= 120000
                or self.duration % 10 or len(self.size) != 2
                or any(not isinstance(n, int) or not 1 <= n <= 8192 for n in self.size)):
            raise ValueError("Use a 10 ms multiple up to 120 seconds and dimensions 1–8192")
        self.media = {}
        self.tick_ms = math.gcd(self.duration, 40)
        self.ticks = self.duration // self.tick_ms
        refs = []
        if recipe["background"]:
            refs.append(recipe["background"])
        for layer in recipe["layers"]:
            period = layer["period_ms"]
            if not isinstance(period, int) or period <= 0 or self.duration % period:
                raise ValueError("Each actor period must divide the scene duration")
            if not 1 <= layer["scale"] <= 8:
                raise ValueError("Scale must be 1–8")
            refs.append(layer["asset"])
        try:
            for ref in refs:
                key = ref["media_path"]
                path = library.resolve(ref)
                if key not in self.media:
                    self.media[key] = Media(path)
        except Exception:
            self.close()
            raise

    def _frame(self, ref, time_ms, period):
        media = self.media[ref["media_path"]]
        return media.frame((time_ms % period) * media.duration // period)

    def at(self, time_ms):
        time_ms %= self.duration
        canvas = Image.new("RGBA", self.size, (25, 26, 30, 255))
        background = self.recipe["background"]
        if background:
            canvas.alpha_composite(self._frame(background, time_ms, self.duration), (0, 0))
        for layer in self.recipe["layers"]:
            if not layer["visible"]:
                continue
            period = layer["period_ms"]
            fraction = (time_ms % period) / period
            patrol = 1 - abs(2 * fraction - 1)
            position = tuple(round(layer[start] + (layer[end] - layer[start]) * patrol)
                             for start, end in (("x", "to_x"), ("y", "to_y")))
            frame = self._frame(layer["asset"], time_ms + layer["phase_ms"], period)
            scale = layer["scale"]
            if scale != 1:
                frame = frame.resize((frame.width * scale, frame.height * scale), Image.Resampling.NEAREST)
            canvas.alpha_composite(frame, position)
        return canvas.convert("RGB")

    def render(self, tick):
        return self.at(tick * self.tick_ms)

    def close(self):
        for media in self.media.values():
            media.close()


def export_scene(library, recipe, destination, format_name, overwrite=False):
    """Render and verify an export. An existing file is replaced only when overwrite is set,
    and only after the new export has been completely written and verified."""
    scene = Scene(library, recipe)
    final = Path(destination)
    final_manifest = final.with_name(final.name + ".json")
    if not overwrite and (final.exists() or final_manifest.exists()):
        scene.close()
        raise FileExistsError(final)
    destination = final.with_name(f".{final.name}.partial")
    manifest = final_manifest.with_name(f".{final_manifest.name}.partial")
    try:
        if scene.at(0).tobytes() != scene.at(scene.duration).tobytes():
            raise ValueError("Scene does not close")
        if format_name == "GIF":
            encode_gif(scene, destination)
        elif format_name == "APNG":
            scene.render(0).save(destination, format="PNG", save_all=True,
                                 append_images=[scene.render(i) for i in range(1, scene.ticks)],
                                 duration=scene.tick_ms, loop=0, disposal=0, blend=0)
        elif format_name == "PNG":
            scene.render(0).save(destination, format="PNG")
        else:
            raise ValueError("Unknown export format")
        with Image.open(destination) as image:
            if format_name == "PNG":
                if image.convert("RGB").tobytes() != scene.render(0).tobytes():
                    raise ValueError("Export first frame differs")
            else:
                tick = 0
                for index in range(getattr(image, "n_frames", 1)):
                    image.seek(index)
                    duration = round(image.info.get("duration", 0))
                    if duration <= 0 or duration % scene.tick_ms:
                        raise ValueError("Export frame duration differs")
                    pixels = image.convert("RGB").tobytes()
                    for _ in range(duration // scene.tick_ms):
                        if tick >= scene.ticks or pixels != scene.render(tick).tobytes():
                            raise ValueError(f"Export pixels differ at tick {tick}")
                        tick += 1
                if tick != scene.ticks or image.info.get("loop") != 0:
                    raise ValueError("Export duration or repeat differs")
        write_json(manifest,
                   {"scene": recipe, "format": format_name, "sha256": sha256_file(destination)})
        os.replace(destination, final)
        os.replace(manifest, final_manifest)
    except Exception:
        destination.unlink(missing_ok=True)
        manifest.unlink(missing_ok=True)
        raise
    finally:
        scene.close()
