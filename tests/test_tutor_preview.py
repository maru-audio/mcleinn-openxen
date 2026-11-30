"""Silent preview (host/tutor/preview.py): a ladder of strokes per setting measured with the output
muted, the settings and the sound put back, refusals while the player plays, a stop when they
strike a key, and the test strokes kept out of the recording."""
from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
from tutor import preview as pv  # noqa: E402
from tutor.preview import Preview, PreviewError  # noqa: E402
from tutor.recording import Recording  # noqa: E402
from tutor.sample import sample_setup  # noqa: E402
from tutor.session import Tutor  # noqa: E402
from tutor.studio import Studio  # noqa: E402
from tutor.xt import FakeXentool  # noqa: E402


class FakeStudio(Studio):
    def __init__(self, **state):
        super().__init__()
        self.state = {"pressAmp": 0.67, "velSensitivity": 1.0, "masterAmp": 6.0, **state}

    def _call(self, method, path, json=None):
        if path == "/api/state":
            return {"state": dict(self.state), "defaults": {}}
        if path == "/api/batch":
            self.state.update(json["params"])
            return {}
        raise AssertionError(path)


class FakeSynth:
    """The piano and its meter: each sounding note's level follows its strength, lifted to
    0.5 * pressAmp by pressure (as the real patch does with full pressure)."""

    def __init__(self, fake: FakeXentool, studio: FakeStudio, can_mute=True):
        self.fake, self.studio, self.can_mute = fake, studio, can_mute
        self.notes: list[list] = []         # [start, end or None, level]
        self.mutes: list[float] = []
        real = fake.replay

        def replay(batch):
            now = time.monotonic()
            for n in batch.get("on", []):
                lift = 0.5 * self.studio.state["pressAmp"]
                self.notes.append([now, None, max(n["velocity"] / 127, lift)])
            for _ in batch.get("off", []):
                for n in self.notes:
                    if n[1] is None:
                        n[1] = now
            real(batch)
        fake.replay = replay

    def levels(self, seconds):
        now = time.monotonic()
        rows = []
        for i in range(int(seconds / 0.01)):
            t = now - seconds + i * 0.01
            lv = max((n[2] for n in self.notes if n[0] <= t <= (n[1] or now)), default=0.0)
            rows.append((now - t, lv, lv * 0.7, 1000.0))
        return rows

    def mute(self, seconds):
        self.mutes.append(seconds)
        return self.can_mute


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(pv, "HOLD_S", 0.2)
    monkeypatch.setattr(pv, "GAP_S", 0.08)
    monkeypatch.setattr(pv, "SETTLE_S", 0.02)
    monkeypatch.setattr(pv, "ATTACK_S", 0.1)
    monkeypatch.setattr(pv, "QUIET_S", 0.3)


@pytest.fixture()
def rig():
    fake = FakeXentool(sample_setup(31, (0,)))
    tutor = Tutor(fake)
    studio = FakeStudio()
    synth = FakeSynth(fake, studio)
    time.sleep(0.3)
    yield fake, tutor, studio, synth, Preview(tutor, studio, synth)
    tutor.pump.stop()


def test_the_settings_are_compared_silently_and_put_back(rig):
    fake, tutor, studio, synth, p = rig
    got = p.preview([{"pressAmp": 0}, {"name": "half lift", "values": {"pressAmp": 0.3}}])
    now, none, half = got["results"]
    assert now["setting"] == "now" and none["setting"] == "pressAmp 0" and half["setting"] == "half lift"
    assert none["soft_to_hard_db"] > half["soft_to_hard_db"] > now["soft_to_hard_db"], "the lift flattens the strokes"
    assert none["in_order"] and len(none["attack_db"]) == len(pv.STROKES) and none["held_db"][-1] > none["held_db"][0]
    assert got["widest_in_order"] == "pressAmp 0"
    synth.notes.clear()
    assert p.preview([{"pressAmp": 0.9}])["widest_in_order"] == "the current setting"
    assert studio.state["pressAmp"] == 0.67, "the settings are back"
    assert synth.mutes[0] > 0 and synth.mutes[-1] == 0, "muted for the preview, sound back after"
    assert fake.held() == [] and tutor.unheard() == 0, "the test strokes are not the player's playing"


def test_bad_settings_and_a_piano_that_cannot_mute(rig):
    fake, tutor, studio, synth, p = rig
    with pytest.raises(PreviewError, match="give settings"):
        p.preview([])
    with pytest.raises(PreviewError, match="setting 1: .*no such setting"):
        p.preview([{"loudness": 3}])
    with pytest.raises(PreviewError, match="at most 4"):
        p.preview([{"pressAmp": 0}] * 5)
    with pytest.raises(PreviewError, match='"full"'):
        p.preview([{"pressAmp": 0}], pressure="some")
    synth.can_mute = False
    with pytest.raises(PreviewError, match="cannot be muted"):
        p.preview([{"pressAmp": 0}])
    assert fake.replayed == [], "nothing played unmuted"


def test_it_waits_for_a_pause_and_stops_when_the_player_strikes(rig):
    fake, tutor, studio, synth, p = rig
    k = tutor.keyboard.centre()
    other = next(x for x in tutor.keyboard.keys.values() if x.id != k.id)
    fake.press(other.board, other.key, 70)
    time.sleep(0.1)
    with pytest.raises(PreviewError, match="the player is playing"):
        p.preview([{"pressAmp": 0}])
    fake.release(other.board, other.key)
    time.sleep(0.5)

    def strike():
        time.sleep(0.6)
        fake.press(other.board, other.key, 90)
        fake.release(other.board, other.key)
    threading.Thread(target=strike).start()
    with pytest.raises(PreviewError, match="stopped: the player struck a key"):
        p.preview([{"pressAmp": 0}, {"pressAmp": 0.3}])
    assert studio.state["pressAmp"] == 0.67 and synth.mutes[-1] == 0


def test_the_recording_leaves_the_test_strokes_out(tmp_path):
    b, k = 0, 3
    recs = [{"t": "2026-11-30T10:00:00.000", "kind": "key", "event": "on", "board": b, "key": k, "pitch": 60, "velocity": 50},
            {"t": "2026-11-30T10:00:01.000", "kind": "call", "id": 5, "tool": "preview", "args": {}},
            {"t": "2026-11-30T10:00:02.000", "kind": "key", "event": "on", "board": b, "key": k, "pitch": 60, "velocity": 8},
            {"t": "2026-11-30T10:00:20.000", "kind": "result", "id": 5, "tool": "preview", "ms": 19000, "ok": True, "text": ""},
            {"t": "2026-11-30T10:00:30.000", "kind": "key", "event": "on", "board": b, "key": k, "pitch": 60, "velocity": 90}]
    (tmp_path / "x.jsonl").write_text("\n".join(json.dumps(r) for r in recs) + "\n")
    fake = FakeXentool(sample_setup(31, (0,)))
    tutor = Tutor(fake)
    try:
        got = Recording(tutor, tmp_path).recording("get", start="2026-11-30 10:00", minutes=1)
        assert [n["stroke"][0] for n in got["notes"]] == [50, 90]
    finally:
        tutor.pump.stop()
