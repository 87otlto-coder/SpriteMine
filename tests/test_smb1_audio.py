"""Synthetic input only. Full private-ROM check is documented in docs/SMB1.md."""
from collections import Counter
from array import array
import pytest

from spritemine.smb1.audio import adapter, boundaries, requests, render, RATE
from spritemine.smb1 import audio


def test_audio_request_groups():
    items = list(requests())
    assert Counter(r[3] for r in items) == dict(Music=7, Events=7, Effects=19, Hurry=7)
    assert len(set(r[:3] for r in items)) == len(items)
    assert all(not fast or queue == 0xfb for queue, _, fast, _, _ in items)
    assert all(mask != 128 for queue, mask, *_ in items if queue in (0xfb, 0xfc))
    with pytest.raises(ValueError):
        adapter(bytes(40976), 0xfb, 1)


def test_marker_copy_and_inconsistent_periods():
    class Probe:
        marks = [1000, 6000, 11000]

        def render(self, data, seconds, mute_mask):
            assert mute_mask == 15
            assert data != clean
            pcm = array('h', [0]) * (2*RATE)
            for i in self.marks:
                pcm[2*i] = 2500
            return pcm

    source = bytearray(33000)
    source[128+0x76f5:128+0x76f8] = bytes.fromhex('b9 0c f9')
    clean = bytes(source)
    probe = Probe()
    assert boundaries(probe, clean, True) == (904, 5904, probe.marks)
    assert source == clean
    probe.marks[-1] += 200
    with pytest.raises(ValueError, match='Inconsistent'):
        boundaries(probe, clean, True)


def test_reject_silent_and_clipped_effects(monkeypatch):
    monkeypatch.setattr(audio, 'adapter', lambda *args: b'')
    class Fake:
        peak = 0

        def render(self, *args):
            return array('h', [self.peak, self.peak]) + array('h', [0]) * RATE

    fake = Fake()
    for peak in (0, 32767):
        fake.peak = peak
        with pytest.raises(ValueError):
            render(fake, b'', 0xfe, 1, False, 'Effects', 'Test')


def test_audio_catalog_uses_playable_files_and_separate_hurry_ids(tmp_path):
    import base64
    import io
    import wave
    from spritemine.smb1 import ROM_SHA
    from spritemine.unified.catalog import Builder
    from spritemine.smb1.library import finish
    from spritemine.workbench_model import Library

    stream = io.BytesIO()
    with wave.open(stream, "wb") as wav:
        wav.setparams((1, 2, RATE, 0, "NONE", "NONE"))
        wav.writeframes(bytes(1024))
    data = stream.getvalue()
    rows = [dict(name=name, group=group, queue=f"{q:02X}", mask=f"{mask:02X}",
                 fast=fast, samples=512, loop=12 if group=="Music" else 0,
                 marks=[], peaks=[], digest=audio.sha(data), wav=base64.b64encode(data).decode())
            for q, mask, fast, group, name in requests()]
    db = dict(rows=rows, rom=ROM_SHA, rate=RATE, driver="F2D0", gme="test")
    builder = Builder(tmp_path / "library", rom_sha256=ROM_SHA)
    audio.add_audio(builder, db)
    finish(builder)
    lib = Library(builder.out)
    assert len(lib.entries) == 40 and lib.checked == 41
    assert lib.entries["audio:smb1:FB-01"]["meta"]["loop_start_sample"] == 12
    assert lib.entries["audio:smb1:FB-01-fast"]["meta"]["low_time"]
    assert lib.entries["audio:smb1:FC-10"]["meta"]["note"]
    for key, entry in lib.entries.items():
        ref = lib.reference(key, entry["files"][0]["path"])
        assert lib.resolve(ref).read_bytes() == data
    assert (builder.out / "Audio/SMB1-Audio-Archive.html").is_file()


@pytest.mark.parametrize("legacy", [False, True])
def test_open_rom_selects_audio_build_and_preserves_old_cache(tmp_path, monkeypatch, legacy):
    from types import SimpleNamespace
    from spritemine import workbench_model as wb, smb1
    from spritemine.smb1 import ROM_SHA

    old = tmp_path / (ROM_SHA + "-creative-v1")
    if legacy:
        old.mkdir()
        (old / "sentinel").write_text("original")
    fake = SimpleNamespace(metadata=SimpleNamespace(rom_sha256=ROM_SHA))
    monkeypatch.setattr(wb, "load_rom", lambda path: fake)
    monkeypatch.setattr(smb1, "audio_runtime", lambda: tmp_path / "gme.dll")
    monkeypatch.setattr(smb1, "runtime", lambda: ("palette", "mesen"))
    calls = []

    def fail(command, *args, **kwargs):
        calls.append(command)
        return 1

    monkeypatch.setattr(wb, "run_build", fail)
    with pytest.raises(ValueError, match="ROM build failed"):
        wb.open_rom(tmp_path / "test.nes", tmp_path)
    command, = calls
    assert command[command.index("--gme")+1] == str(tmp_path / "gme.dll")
    assert ("--reuse-visuals" in command) == legacy
    assert ("--mesen" in command) != legacy
    assert not (tmp_path / (ROM_SHA + "-creative-v2")).exists()
    if legacy:
        assert (old / "sentinel").read_text() == "original"


def test_explicit_audio_runtime_must_exist(monkeypatch, tmp_path):
    from spritemine.smb1 import audio_runtime
    path = tmp_path / "gme.dll"
    monkeypatch.setenv("SPRITEMINE_SMB1_GME", str(path))
    with pytest.raises(ValueError, match="SPRITEMINE_SMB1_GME"):
        audio_runtime()
    path.touch()
    assert audio_runtime() == path.resolve()
