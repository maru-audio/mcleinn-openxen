"""Recorded playing (host/tutor/recording.py and the pressure log of calllog.py): stretches of
playing found in the tutor's log, a window read back with strokes, raw strokes, pressure paths
and the settings changed meanwhile, and a window played back on the (fake) instrument."""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
from tutor.calllog import CallLog  # noqa: E402
from tutor.recording import Recording, RecordingError  # noqa: E402
from tutor.sample import sample_setup  # noqa: E402
from tutor.session import Tutor  # noqa: E402
from tutor.xt import FakeXentool  # noqa: E402

BASE = datetime(2026, 11, 29, 22, 36, 0)


@pytest.fixture()
def fake():
    return FakeXentool(sample_setup(31, (0,)))


@pytest.fixture()
def tutor(fake):
    t = Tutor(fake)
    yield t
    t.pump.stop()


def keys_of(fake, n):
    return [(k["board"], k["key"], k["pitch"]) for k in fake.setup()["keys"][:n]]


def write_log(path: Path, records: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")


def at(s: float) -> str:
    return (BASE + timedelta(seconds=s)).isoformat(timespec="milliseconds")


def session(fake) -> list[dict]:
    """Three notes: one with its raw stroke and pressure, two with only a strength; a studio change."""
    (b1, k1, p1), (b2, k2, p2), (b3, k3, p3) = keys_of(fake, 3)
    recs = [
        {"t": at(0.0), "kind": "key", "event": "on", "board": b1, "key": k1, "pitch": p1, "velocity": 40, "speed": 22.5, "depth": 0.91},
        {"t": at(0.6), "kind": "key", "event": "off", "board": b1, "key": k1, "pitch": p1, "velocity": 0},
        {"t": at(1.0), "kind": "key", "event": "on", "board": b2, "key": k2, "pitch": p2, "velocity": 100},
        {"t": at(1.4), "kind": "key", "event": "off", "board": b2, "key": k2, "pitch": p2, "velocity": 0},
        {"t": at(1.5), "kind": "call", "id": 1, "tool": "studio", "args": {"action": "set", "values": {"pressAmp": 0.35}}},
        {"t": at(1.6), "kind": "call", "id": 2, "tool": "studio", "args": {"action": "show"}},
        {"t": at(2.0), "kind": "key", "event": "on", "board": b3, "key": k3, "pitch": p3, "velocity": 9},
        {"t": at(2.3), "kind": "key", "event": "off", "board": b3, "key": k3, "pitch": p3, "velocity": 0},
        # pressure fetched at +5 s: xentool's clock read 10 s then; the samples are 0.05..0.4 s after the first stroke
        {"t": at(5.0), "kind": "pressure", "now_us": 10_000_000,
         "samples": [[5_000_000 + int(s * 1e6), b1, k1, v] for s, v in ((0.05, 30), (0.2, 90), (0.4, 127))]},
        # a stretch a day earlier
        {"t": (BASE - timedelta(days=1)).isoformat(timespec="milliseconds"), "kind": "key", "event": "on", "board": b1, "key": k1, "pitch": p1, "velocity": 50},
    ]
    return recs


def test_stretches_are_listed(tutor, fake, tmp_path):
    write_log(tmp_path / "2026-11-29.jsonl", session(fake))
    got = Recording(tutor, tmp_path).recording("list")["stretches"]
    assert len(got) == 2
    assert got[-1]["from"] == "2026-11-29 22:36:00" and got[-1]["notes"] == 3
    assert got[-1]["pressure"] == "recorded" and got[-1]["raw_strokes"] == "recorded"
    assert got[0]["pressure"] == "not recorded"


def test_a_window_with_strokes_pressure_and_changes(tutor, fake, tmp_path):
    write_log(tmp_path / "2026-11-29.jsonl", session(fake))
    got = Recording(tutor, tmp_path).recording("get", start="2026-11-29 22:36", end="2026-11-29 22:37")
    first, second, third = got["notes"]
    assert first["stroke"] == [40, "pp"] and first["raw_stroke"] == {"speed": 22.5, "depth": 0.91} and first["held_s"] == 0.6
    assert first["pressure"]["max"] == 127 and [v for _, v in first["pressure"]["path"]] == [30, 90, 127]
    assert all(0 <= t <= 0.6 for t, _ in first["pressure"]["path"]), "seconds after the stroke"
    assert "raw_stroke" not in second and "pressure" not in second and third["stroke"] == [9, "ppp"]
    assert second["s_from_start"] == 1.0
    assert got["settings_changed"] == [{"at": "22:36:01", "tool": "studio", "action": "set", "values": {"pressAmp": 0.35}}], "show is no change"
    rec = Recording(tutor, tmp_path)
    with pytest.raises(RecordingError, match="give start"):
        rec.recording("get")
    with pytest.raises(RecordingError, match="end must come after start"):
        rec.recording("get", start="2026-11-29 22:37", end="2026-11-29 22:36")
    assert rec.recording("get", start="2026-11-29 10:00", minutes=5)["notes"] == []


def test_long_windows_come_in_pages(tutor, fake, tmp_path):
    b, k, p = keys_of(fake, 1)[0]
    recs = []
    for i in range(45):
        recs += [{"t": at(i), "kind": "key", "event": "on", "board": b, "key": k, "pitch": p, "velocity": 60},
                 {"t": at(i + 0.5), "kind": "key", "event": "off", "board": b, "key": k, "pitch": p, "velocity": 0}]
    write_log(tmp_path / "x.jsonl", recs)
    rec = Recording(tutor, tmp_path)
    first = rec.recording("get", start="2026-11-29 22:36", minutes=2)
    assert len(first["notes"]) == 40 and first["notes_in_window"] == 45 and "offset 40" in first["more"]
    rest = rec.recording("get", start="2026-11-29 22:36", minutes=2, offset=40)
    assert len(rest["notes"]) == 5 and "more" not in rest


def test_replay_plays_the_strokes_as_presses(tutor, fake, tmp_path):
    write_log(tmp_path / "2026-11-29.jsonl", session(fake))
    rec = Recording(tutor, tmp_path)
    time.sleep(0.3)                     # the tutor's event pump is listening
    got = rec.recording("replay", start="2026-11-29 22:36:00", end="2026-11-29 22:36:03", speed=4)
    assert got["replaying"].startswith("3 notes") and got["pressure_values"] == 3
    assert "1 from raw strokes" in got["strength"]
    rec._replay[0].join(timeout=5)
    ons = [n for b in fake.replayed for n in b.get("on", [])]
    assert ons[0]["speed"] == 22.5 and ons[0]["depth"] == 0.91 and "velocity" not in ons[0], "a raw stroke: the touch settings decide"
    assert [n.get("velocity") for n in ons[1:]] == [100, 9], "without one: the recorded strength"
    assert len([p for b in fake.replayed for p in b.get("pressure", [])]) == 3
    assert fake.held() == [], "every note released"
    time.sleep(0.3)
    heard = tutor.played(seconds=10)
    assert heard["note_count"] == 3, "played sees the replay as playing"


def test_replay_limits_and_stop(tutor, fake, tmp_path):
    b, k, p = keys_of(fake, 1)[0]
    write_log(tmp_path / "x.jsonl", [{"t": at(0), "kind": "key", "event": "on", "board": b, "key": k, "pitch": p, "velocity": 60},
                                     {"t": at(30), "kind": "key", "event": "off", "board": b, "key": k, "pitch": p, "velocity": 0}])
    rec = Recording(tutor, tmp_path)
    with pytest.raises(RecordingError, match="at most 10 minutes"):
        rec.recording("replay", start="2026-11-29 22:36", minutes=11)
    with pytest.raises(RecordingError, match="speed must be"):
        rec.recording("replay", start="2026-11-29 22:36", minutes=1, speed=10)
    with pytest.raises(RecordingError, match="no notes"):
        rec.recording("replay", start="2026-11-29 10:00", minutes=1)
    rec.recording("replay", start="2026-11-29 22:36", minutes=1)
    time.sleep(0.2)
    assert fake.held() == [(b, k)]
    assert rec.recording("stop") == {"replay": "stopped"}
    assert fake.held() == [], "a stopped replay lets go of its notes"
    assert rec.recording("stop") == {"replay": "none was running"}


def test_the_call_log_records_pressure_once(fake, tmp_path):
    log = CallLog(tmp_path / "log.jsonl")
    log.follow_pressure(fake, every_s=0.05)
    fake.press_down(0, 3, 50)
    fake.press_down(0, 3, 90)
    time.sleep(0.3)
    fake.press_down(0, 3, 120)
    time.sleep(0.3)
    log.close()
    recs = [json.loads(l) for l in (tmp_path / "log.jsonl").read_text().splitlines()]
    values = [s[3] for r in recs if r["kind"] == "pressure" for s in r["samples"]]
    assert values == [50, 90, 120], "each value once, in order"
