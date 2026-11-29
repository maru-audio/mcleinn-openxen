"""The tutor's touch tool (host/tutor/touch.py): the keyboard's play settings read with
their choices explained, switched (checked by xentool), undone, and a clear message on a
keyboard that cannot switch them. xentool is the in-memory FakeXentool, which checks as the
real `/api/play` does."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import anyio
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
from tutor.sample import sample_setup  # noqa: E402
from tutor.touch import CHOICES, Touch, TouchError  # noqa: E402
from tutor.xt import FakeXentool  # noqa: E402


@pytest.fixture()
def fake():
    return FakeXentool(sample_setup(31, (0,)))


def test_show_explains_every_mode_and_curve(fake):
    shown = Touch(fake).touch("show")["touch"]
    assert shown["aftertouch_mode"]["now"] == "off"
    assert set(shown["aftertouch_mode"]["choices"]) == {"off", "speed-mapped", "peak-mapped", "depth"}
    assert all(shown["velocity_profile"]["choices"].values()), "every curve is explained"
    assert shown["velocity_profile"]["choices"]["invlog k=12"] == CHOICES["velocity_profile"]["invlog k=12"]
    assert "speed" in shown["velocity_source"]["choices"] and shown["press_threshold"]["now"] == 0.1


def test_set_checks_switches_and_undoes(fake):
    t = Touch(fake)
    got = t.touch("set", {"aftertouch_mode": "depth", "velocity_profile": "gamma=1.6"})
    assert got["changed"]["aftertouch_mode"] == {"from": "off", "to": "depth"} and "let go" in got["note"]
    assert fake.play_settings["velocity_profile"] == "gamma=1.6"
    with pytest.raises(TouchError, match="nothing changed: aftertouch_mode 'loud' is not one of"):
        t.touch("set", {"aftertouch_mode": "loud"})
    with pytest.raises(TouchError, match="no setting colour"):
        t.touch("set", {"colour": "red"})
    with pytest.raises(TouchError, match="press_threshold 1.5 is not between"):
        t.touch("set", {"press_threshold": 1.5})
    assert fake.play_settings["aftertouch_mode"] == "depth"        # refused changes change nothing
    assert t.touch("undo")["back_to"] == {"aftertouch_mode": "off", "velocity_profile": "linear"}
    assert fake.play_settings["aftertouch_mode"] == "off"
    with pytest.raises(TouchError, match="nothing to undo"):
        t.touch("undo")
    with pytest.raises(TouchError, match="give change"):
        t.touch("set", {})


def test_a_keyboard_that_cannot_switch_says_so(fake):
    fake.play_settings = None
    with pytest.raises(TouchError, match="cannot be read or changed from here"):
        Touch(fake).touch("show")
    with pytest.raises(TouchError, match="cannot be read or changed from here"):
        Touch(fake).touch("set", {"aftertouch_mode": "depth"})


def test_the_tool_over_mcp(fake):
    pytest.importorskip("mcp.server.mcpserver", reason="the mcp package (>= 2) is not installed")
    from mcp.client import Client
    from tutor import server as tutor_server
    from tutor.session import Tutor

    tutor = Tutor(fake)
    try:
        async def go():
            async with Client(tutor_server.build_server(tutor)) as client:
                ok = await client.call_tool("touch", {"action": "set", "change": {"velocity_profile": "log k=12"}})
                bad = await client.call_tool("touch", {"action": "set", "change": {"velocity_profile": "cubic"}})
                return ok, bad
        ok, bad = anyio.run(go)
    finally:
        tutor.pump.stop()
    assert json.loads(ok.content[0].text)["changed"]["velocity_profile"]["to"] == "log k=12"
    assert bad.is_error and "is not one of" in bad.content[0].text
