import pytest
from spritemine import apu_trace as t


def prg_with_engine(code: bytes) -> bytes:
    """Bank 28 holds `code` at $A000 (the entry the tracer calls); banks otherwise empty."""
    prg = bytearray(262144)
    prg[28 * 8192:28 * 8192 + len(code)] = code
    return bytes(prg)


def test_trace_logs_writes_per_frame():
    # LDA $04F5 ; STA $4000 ; INC $0700 ; LDA $0700 ; STA $4002 ; RTS
    code = bytes([0xAD, 0xF5, 4, 0x8D, 0, 0x40, 0xEE, 0, 7, 0xAD, 0, 7, 0x8D, 2, 0x40, 0x60])
    s = t.trace(prg_with_engine(code), 0x4F5, 0x10, 3)
    assert s[0][:2] == ((0x4000, 0x10), (0x4002, 1)) or s[0][-2:] == ((0x4000, 0x10), (0x4002, 1))
    assert [f[-1] for f in s] == [(0x4002, 1), (0x4002, 2), (0x4002, 3)]


def test_trace_rejects_bad_input():
    with pytest.raises(ValueError): t.trace(b'', 0x4F5, 1, 1)
    with pytest.raises(ValueError): t.trace(prg_with_engine(b'\x60'), 0x4F0, 1, 1)
    with pytest.raises(ValueError): t.trace(prg_with_engine(b'\x60'), 0x4F5, 1, 0)


def test_find_loop_exact():
    intro = [((0x4000, 1),)] * 3
    cycle = [((0x4002, 5),), (), ((0x4002, 6),), ((0x4003, 9),)]
    stream = intro + cycle * 4
    loop = t.find_loop(stream)
    assert (loop['start_frame'], loop['period_frames'], loop['cycles_observed']) == (3, 4, 4)


def test_find_loop_none_and_silence():
    assert t.find_loop([((0x4000, i),) for i in range(20)]) is None
    assert t.find_loop([()] * 50) is None
    assert t.find_loop([((0x4000, 1), )] * 4 + [((0x4000, 2),)] * 4 + [((0x4000, 3),)]) is None


def test_two_equal_last_frames_are_not_a_loop():
    stream = [((0x4000, i),) for i in range(50)] + [((0x4000, 99),)] * 2
    assert t.find_loop(stream) is None


def test_loop_must_cover_half():
    stream = [((0x4000, i),) for i in range(30)] + [((0x4002, 1),), ((0x4002, 2),)] * 3
    assert t.find_loop(stream) is None
    assert t.find_loop(stream, min_coverage=0.1)['period_frames'] == 2


def test_find_settle():
    assert t.find_settle([((1, 1),), ((1, 2),)] + [((1, 3),)] * 200) == 2
    assert t.find_settle([((1, 1),), ((1, 2),)] + [((1, 3),)] * 5) is None   # too short to be a settled state
    assert t.find_settle([((1, 1),), ((1, 2),), ((1, 3),)]) is None
    assert t.find_settle([()]) is None


def test_idle_state_is_not_a_loop():
    stream = [((0x4000, i),) for i in range(20)] + [((0x4000, 7),)] * 200
    assert t.find_loop(stream) is None
    assert t.find_settle(stream) == 20


def test_confirm_loops_escalates_and_skips_effects():
    from types import SimpleNamespace as R
    # song: INC counter each frame, STA $4002 (counter & 7 via AND) -> period 8, plus an effect that is skipped
    code = bytes([0xEE, 0, 7, 0xAD, 0, 7, 0x29, 7, 0x8D, 2, 0x40, 0x60])
    prg = prg_with_engine(code)
    out = t.confirm_loops(prg, [R(name='song', category='music', queue=0x4F5, value=1),
                                R(name='coin', category='effect', queue=0x4F2, value=1)], escalation=(10, 200))
    assert set(out) == {'song'} and out['song']['period_frames'] == 8 and out['song']['frames_traced'] == 200
    none = t.confirm_loops(prg_with_engine(b'\x60'), [R(name='x', category='music', queue=0x4F5, value=1)], escalation=(50,))
    assert none['x']['period_frames'] is None
