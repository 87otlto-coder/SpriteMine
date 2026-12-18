import hashlib
import struct

import pytest

from spritemine.unified import toolchain


def test_mesen_profile_requires_complete_verified_hash(tmp_path, monkeypatch):
    values = [0xff666666, 0xff002a88, 0xff1412a7] + [0xff000000+i for i in range(61)]
    profile = bytes(c for v in values for c in (v >> 16 & 255, v >> 8 & 255, v & 255))
    monkeypatch.setattr(toolchain, 'PROFILE_SHA256', hashlib.sha256(profile).hexdigest())
    file = tmp_path / 'Mesen.exe'
    file.write_bytes(toolchain.PALETTE_SIGNATURE + bytes(256) + struct.pack('<64I', *values))
    assert toolchain.rgb_profile_from_mesen(file) == profile
    file.write_bytes(toolchain.PALETTE_SIGNATURE + bytes(256))
    with pytest.raises(ValueError, match='lacks the validated'):
        toolchain.rgb_profile_from_mesen(file)
