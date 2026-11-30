"""Install the openxen instrument defaults where a machine has none (docs/dynamics.md).

Two files in host/defaults/:
  piano_studio_default.json   the piano studio's start settings, installed as xentool's
                              supercollider/piano_studio/presets/_default.json
  xentool_openxen_touch.json  the keyboard touch (how a stroke becomes strength, aftertouch),
                              merged into the `openxen` section of xentool's settings.json

Nothing a machine already has is overwritten: a missing studio default is written, missing
touch settings are added; a setting that differs from the instrument default is named and
kept (a player's own choice). The pinned boards and LEDs of settings.json are never touched.

    python host/tools/install_defaults.py            install what is missing
    python host/tools/install_defaults.py --check    only say what would change

Paths: Linux /opt/xentool and ~/.local/share/xentool/config/settings.json; Windows
C:\\Dev-Free\\xentool and %LOCALAPPDATA%\\xentool\\config\\settings.json; or --studio-default /
--xentool-settings. Called by pi_setup.sh.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import sys

DEFAULTS = pathlib.Path(__file__).resolve().parents[1] / "defaults"


def default_paths() -> tuple[pathlib.Path, pathlib.Path]:
    if sys.platform == "win32":
        repo = pathlib.Path(r"C:\Dev-Free\xentool")
        settings = pathlib.Path(os.environ.get("LOCALAPPDATA", "")) / "xentool" / "config" / "settings.json"
    else:
        repo = pathlib.Path("/opt/xentool")
        settings = pathlib.Path.home() / ".local" / "share" / "xentool" / "config" / "settings.json"
    return repo / "supercollider" / "piano_studio" / "presets" / "_default.json", settings


def studio(target: pathlib.Path, check: bool) -> list[str]:
    ours = json.loads((DEFAULTS / "piano_studio_default.json").read_text(encoding="utf-8"))
    if not target.is_file():
        if not check:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(ours, indent=2) + "\n", encoding="utf-8")
        return [f"  {'missing' if check else 'wrote'}:   {target}"]
    try:
        theirs = json.loads(target.read_text(encoding="utf-8")).get("params") or {}
    except (OSError, ValueError):
        return [f"  unreadable, kept: {target}"]
    differ = {k: (theirs.get(k), v) for k, v in ours["params"].items() if theirs.get(k) != v}
    if not differ:
        return [f"  same:    {target}"]
    return [f"  kept:    {target} (differs from the instrument default: "
            + ", ".join(f"{k} {a} here, {b} default" for k, (a, b) in sorted(differ.items())) + ")"]


def touch(target: pathlib.Path, check: bool) -> list[str]:
    ours = json.loads((DEFAULTS / "xentool_openxen_touch.json").read_text(encoding="utf-8"))["openxen"]
    try:
        settings = json.loads(target.read_text(encoding="utf-8")) if target.is_file() else {}
    except (OSError, ValueError):
        return [f"  unreadable, kept: {target}"]
    section = settings.setdefault("openxen", {})
    missing = {k: v for k, v in ours.items() if k not in section}
    differ = {k: (section[k], v) for k, v in ours.items() if k in section and section[k] != v}
    out = []
    if missing:
        if not check:
            if target.is_file():
                shutil.copy(target, target.with_name(target.name + ".before-defaults"))
            section.update(missing)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
        out.append(f"  {'missing' if check else 'added'}:   {target}: " + ", ".join(f"{k}={v}" for k, v in missing.items()))
    if differ:
        out.append(f"  kept:    {target}: " + ", ".join(f"{k} {a} here, {b} default" for k, (a, b) in sorted(differ.items())))
    return out or [f"  same:    {target}"]


def main(argv: list[str] | None = None) -> int:
    studio_path, settings_path = default_paths()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="only say what would change")
    ap.add_argument("--studio-default", type=pathlib.Path, default=studio_path)
    ap.add_argument("--xentool-settings", type=pathlib.Path, default=settings_path)
    a = ap.parse_args(argv)
    for line in studio(a.studio_default, a.check) + touch(a.xentool_settings, a.check):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
