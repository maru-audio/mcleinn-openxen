"""The tutor's trace tool (host/tutor/trace.py): notes with stroke and pressure over time next
to the piano's output level, loudness and brightness; the meter's reply protocol (several
parts, as host/synth/sc_start.scd sends it); clear notes when a part is missing."""
from __future__ import annotations

import socket
import struct
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
from tutor.sample import sample_setup  # noqa: E402
from tutor.session import Tutor  # noqa: E402
from tutor.trace import OutputMeter, Trace, _path  # noqa: E402
from tutor.xt import FakeXentool  # noqa: E402


class FakeMeter:
    def __init__(self, rows):
        self.rows = rows

    def levels(self, seconds):
        return [r for r in self.rows if r[0] <= seconds]


@pytest.fixture()
def fake():
    return FakeXentool(sample_setup(31, (0,)))


@pytest.fixture()
def tutor(fake):
    t = Tutor(fake)
    yield t
    t.pump.stop()


def _address(tutor, name):
    k = tutor.keyboard.keys[tutor.keys(note=name)["keys"][0]["key"]]
    return k.board, k.key


def test_a_note_with_its_stroke_pressure_and_the_sound(tutor, fake):
    c = _address(tutor, "C2")
    time.sleep(0.3)
    fake.press(*c, velocity=52)
    for v in (10, 40, 90, 127, 100, 60):
        time.sleep(0.05)
        fake.press_down(*c, v)
    time.sleep(0.05)
    fake.release(*c)
    time.sleep(0.2)
    # the synth: quiet, then a note at -12 dB that fades; brightness while it sounds
    rows = [(age, 10 ** (-12 / 20) if age < 0.6 else 1e-6, 10 ** (-15 / 20) if age < 0.6 else 1e-6, 900.0) for age in
            [i * 0.05 for i in range(40)]]
    got = Trace(tutor, FakeMeter(rows)).trace(2)
    (note,) = got["notes"]
    assert note["note"] == "C2" and note["stroke"] == [52, "p"] and 0.3 <= note["held_s"] <= 0.6
    assert note["pressure"]["max"] == 127
    assert [v for _, v in note["pressure"]["path"]] == [10, 40, 90, 127, 100, 60]
    assert all(0 <= t <= 0.6 for t, _ in note["pressure"]["path"]), "seconds after the stroke"
    s = got["sound"]
    assert s["peak_db"] == -12.0
    loud = [p for p in s["values"] if p[2] > -20]
    assert loud and all(p[3] == 900 for p in loud) and all(p[0] < 0.7 for p in loud)
    assert all(p[3] is None for p in s["values"] if p[2] <= -70), "no brightness in silence"


def test_missing_parts_are_named(tutor, fake):
    c = _address(tutor, "C2")
    time.sleep(0.3)
    fake.press(*c, velocity=90)
    time.sleep(0.1)
    fake.release(*c)
    time.sleep(0.2)
    got = Trace(tutor, OutputMeter("127.0.0.1", _free_port(), timeout=0.3)).trace(3)
    assert "pressure" not in got["notes"][0] and "no pressure in this time" in got["pressure"]
    assert "output meter does not answer" in got["sound"]


def test_a_long_pressure_path_keeps_first_highest_and_last():
    pts = [(i * 0.01, v) for i, v in enumerate([5] * 30 + [127] + [20] * 30 + [3])]
    p = _path(pts)
    assert p[0] == [0.0, 5] and p[-1][1] == 3 and [0.3, 127] in p and len(p) <= 11


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _osc(address, *args):
    def pad(b):
        return b + b"\0" * (4 - len(b) % 4)
    return pad(address.encode()) + pad(("," + "f" * len(args)).encode()) + b"".join(struct.pack(">f", a) for a in args)


def test_the_tanpura_drone_sounds_without_any_module():
    """The tanpura patch needs no keys: with no module connected the drone still starts there,
    from the tuning alone (Sa without octave in octave 3); without a tanpura it needs keys."""
    from tutor.osc import Sender
    from tutor.session import TutorError
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.bind(("127.0.0.1", 0))
    rx.settimeout(2)
    empty = FakeXentool(sample_setup(31, ()))
    t = Tutor(empty, tanpura=Sender("127.0.0.1", rx.getsockname()[1]))
    try:
        got = t.drone("start", root="C")
        data = rx.recv(1024)
    finally:
        t.pump.stop()
        rx.close()
    assert got["drone"] == "sounding" and [s.split()[0] for s in got["strings"]] == ["G2", "C3", "C3", "C2"]
    assert data.startswith(b"/tanpura/start")
    hz = struct.unpack(">4f", data[-16:])
    assert [round(h, 1) for h in hz] == [97.8, 130.8, 130.8, 65.4]     # 31-EDO's fifth: G2 a little below 98
    plain = Tutor(FakeXentool(sample_setup(31, ())))
    try:
        with pytest.raises(TutorError, match="no keyboard module is connected"):
            plain.drone("start", root="C")
    finally:
        plain.pump.stop()


def test_the_meter_protocol_in_several_parts():
    """As sc_start.scd answers: /openxen/levels.reply <now> <chunk> <chunks> then rows of four."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    srv.bind(("127.0.0.1", 0))
    port = srv.getsockname()[1]

    def answer():
        data, addr = srv.recvfrom(1024)
        assert data.startswith(b"/openxen/levels")
        srv.sendto(_osc("/openxen/levels.reply", 100.0, 0, 2, 2.0, 0.5, 0.4, 800.0), addr)
        srv.sendto(_osc("/openxen/levels.reply", 100.0, 1, 2, 1.0, 0.25, 0.2, 600.0, 0.5, 0.1, 0.1, 500.0), addr)

    th = threading.Thread(target=answer)
    th.start()
    rows = OutputMeter("127.0.0.1", port, timeout=1).levels(3)
    th.join()
    srv.close()
    assert [tuple(round(x, 2) for x in r) for r in rows] == [(2.0, 0.5, 0.4, 800.0), (1.0, 0.25, 0.2, 600.0), (0.5, 0.1, 0.1, 500.0)]
