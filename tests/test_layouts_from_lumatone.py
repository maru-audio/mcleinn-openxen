"""Lumatone presets -> openxen layouts (host/layouts/from_lumatone.py): empty keys of a preset
filled from its isomorphic pattern, colours kept, Windows line ends on every machine; with the
freexen presets at hand, 24ET-isomorphic sounds on all 280 keys exactly as its pattern."""
from __future__ import annotations

import pathlib
import re
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "host" / "layouts"))
import from_lumatone  # noqa: E402
import isomorphic  # noqa: E402


def sounding(text: str) -> dict[tuple[int, int], int]:
    edo = int(re.search(r"^Edo=(\d+)", text, re.M).group(1))
    off = int(re.search(r"^PitchOffset=(-?\d+)", text, re.M).group(1))
    keys, chans, board = {}, {}, None
    for line in text.splitlines():
        if m := re.match(r"\[Board(\d+)\]", line):
            board = int(m.group(1))
        elif (m := re.match(r"(Key|Chan)_(\d+)=(\d+)", line)) and board is not None:
            (keys if m.group(1) == "Key" else chans)[board, int(m.group(2))] = int(m.group(3))
    return {k: (chans[k] - 1) * edo + keys[k] + off for k in keys if chans.get(k)}


def preset_from(pattern: dict, edo: int, empty: set[tuple[int, int]]) -> str:
    """A preset text whose keys follow `pattern`, on channel 1 where possible, with `empty` keys off."""
    pitch = isomorphic.pitches(edo, **pattern)
    off = 2 * edo
    lines = []
    for b in range(5):
        lines.append(f"[Board{b}]")
        for k in sorted(key for bb, key in pitch if bb == b):
            if (b, k) in empty:
                key, ch = 0, 0
            else:
                ch = 1
                while pitch[b, k] - off - (ch - 1) * edo > 127:
                    ch += 1
                key = pitch[b, k] - off - (ch - 1) * edo
            lines += [f"Key_{k}={key}", f"Chan_{k}={ch}", f"Col_{k}=ff{k:06x}"]
    return "\n".join(lines) + "\n"


def test_empty_keys_get_the_note_of_the_pattern_and_keep_their_colour(tmp_path, monkeypatch):
    pattern = dict(right=4, upper_right=1, origin_pitch=55)
    empty = {(4, 12), (4, 17), (0, 3)}
    src = tmp_path / "24ET-isomorphic.default.ltn"
    src.write_text(preset_from(pattern, 24, empty))
    monkeypatch.setitem(from_lumatone.FILL, "24ET-isomorphic", pattern)
    out = from_lumatone.convert(src, tmp_path)
    text = out.read_text()
    assert sounding(text) == isomorphic.pitches(24, **pattern), "every key sounds its pattern note"
    assert "Col_12=ff00000c" in text, "colours stay as in the preset"
    assert out.read_bytes().count(b"\r\n") == out.read_bytes().count(b"\n"), "Windows line ends everywhere"


def test_a_preset_without_gaps_is_copied_unchanged(tmp_path):
    src = tmp_path / "31ET-bosanquet.default.ltn"
    body = "[Board0]\nKey_0=5\nChan_0=1\nCol_0=ffffffff\n"
    src.write_text(body)
    out = from_lumatone.convert(src, tmp_path)
    assert out.read_text() == "Edo=31\nPitchOffset=62\n\n" + body


@pytest.mark.skipif(not (from_lumatone.PRESETS / "24ET-isomorphic.default.ltn").exists(), reason="the freexen presets are not here")
def test_the_real_24ET_preset_sounds_on_all_280_keys(tmp_path):
    out = from_lumatone.convert(from_lumatone.PRESETS / "24ET-isomorphic.default.ltn", tmp_path)
    assert sounding(out.read_text()) == isomorphic.pitches(24, **from_lumatone.FILL["24ET-isomorphic"])


def test_a_note_below_channel_1_moves_the_channels_up_and_the_offset_down(tmp_path, monkeypatch):
    # channel 0 is "no note" to xentool: a gap whose note lies below key 0 of channel 1 (the
    # 31ET-bosanquet preset's two corner keys) is filled by moving every channel up one and the
    # offset down one EDO, so every other key keeps its pitch
    pattern = dict(right=5, upper_right=2, origin_pitch=62)
    pitch = isomorphic.pitches(31, **pattern)
    low = sorted(pitch, key=pitch.get)[:2]
    assert all(pitch[c] < 62 for c in low)
    src = tmp_path / "31ET-bosanquet.default.ltn"
    src.write_text(preset_from(pattern, 31, set(low)))
    monkeypatch.setitem(from_lumatone.FILL, "31ET-bosanquet", pattern)
    text = from_lumatone.convert(src, tmp_path).read_text()
    assert "PitchOffset=31" in text and not re.search(r"^Chan_\d+=0$", text, re.M)
    assert sounding(text) == pitch, "all 280 keys, each at its pitch"


@pytest.mark.skipif(not (from_lumatone.PRESETS / "31ET-bosanquet.default.ltn").exists(), reason="the freexen presets are not here")
def test_the_real_31ET_preset_sounds_on_all_280_keys(tmp_path):
    out = from_lumatone.convert(from_lumatone.PRESETS / "31ET-bosanquet.default.ltn", tmp_path)
    assert sounding(out.read_text()) == isomorphic.pitches(31, **from_lumatone.FILL["31ET-bosanquet"])
