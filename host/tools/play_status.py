#!/usr/bin/env python3
"""What of the playing session runs, for Linux (and any other system): the counterpart of
play_status.ps1, with what works without Windows' tools. Standard library only.

    python3 host/tools/play_status.py            the status once, then a chime from each program
    python3 host/tools/play_status.py --watch    wait until everything is up (at most --wait s),
                                                 chime, then show the status every 5 seconds
    python3 host/tools/play_status.py --no-chime the status only
    --programs piano                             only these SuperCollider programs belong here
    exit code 0 when everything is up, 1 otherwise

A SuperCollider program counts as up when its sound server answers /status and its command port
is taken (on Linux the owner of a port is only visible to root, so not who took it). The chime
(/openxen/chime) needs the program started through host/synth/sc_start.scd:
    sclang host/synth/sc_start.scd host/synth/tabla.scd tabla
Without it the drums answer with a stroke instead, the piano and tanpura stay silent.
Not here (Windows only so far): the output device in use and the MIDI check of the piano.

Next to xentool's own Linux services (scripts/install-linux-*.sh): their SuperCollider service
runs one patch on SuperCollider's default ports (the Exquis tanpura, which plays its own boot
chime, or the piano), and the studio of that patch (tanpura studio 9100, piano studio 9101).
This script only looks and starts nothing; the row "piano" is whatever answers on the piano's
ports, so the patches actually running are listed below it (read from /proc). The piano's ports
follow XENTOOL_SC_SERVER_PORT / XENTOOL_SC_TUNING_PORT when the piano runs on its own server.
Ports are looked up in /proc/net/udp, never opened: a probe must not take a port from a program
that is just starting.
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import struct
import sys
import time
import urllib.request

PROGRAMS = {          # name: (sound server port, command port, chime Hz, stroke instead of a chime)
    "piano": (int(os.environ.get("XENTOOL_SC_SERVER_PORT") or 57110), int(os.environ.get("XENTOOL_SC_TUNING_PORT") or 57120), 523.25, None),
    "mridangam": (57140, 57141, 659.26, ("/mridangam/stroke", "Tha")),
    "tabla": (57142, 57143, 783.99, ("/tabla/stroke", "Na")),
    "tanpura": (57144, 57145, 1046.5, None),
}
SERVICES = {"studio": 9101, "xenharm": 3199, "tutor": 9097}
OPTIONAL = {"tanpura studio": 9100}   # shown only when running (xentool's Exquis install)
XENTOOL = "http://127.0.0.1:9098/api/boards"
xentool_boards = XENTOOL              # --xentool changes it
TUTOR_HOSTS = ("127.0.0.1",)          # the tutor may listen on another address (Tailscale): see tcp_up


def osc(address: str, *args) -> bytes:
    def pad(b: bytes) -> bytes:
        return b + b"\0" * (4 - len(b) % 4)
    tags, data = ",", b""
    for a in args:
        if isinstance(a, float):
            tags, data = tags + "f", data + struct.pack(">f", a)
        elif isinstance(a, int):
            tags, data = tags + "i", data + struct.pack(">i", a)
        else:
            tags, data = tags + "s", data + pad(str(a).encode())
    return pad(address.encode()) + pad(tags.encode()) + data


def send(port: int, address: str, *args) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.sendto(osc(address, *args), ("127.0.0.1", port))


def server_up(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(0.7)
        try:
            s.sendto(osc("/status"), ("127.0.0.1", port))
            return s.recv(1024).startswith(b"/status.reply")
        except OSError:
            return False


def udp_taken(port: int) -> bool:
    """Some program has this UDP port: from /proc/net/udp where there is one (Linux), else
    by trying to open it (other systems)."""
    tables = [t for t in ("/proc/net/udp", "/proc/net/udp6") if os.path.exists(t)]
    if tables:
        for t in tables:
            with open(t) as f:
                next(f, None)
                for line in f:
                    local = line.split()[1]                  # address:port in hex
                    if int(local.rsplit(":", 1)[1], 16) == port:
                        return True
        return False
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.bind(("0.0.0.0", port))
            return False
        except OSError:
            return True


def tcp_up(port: int) -> bool:
    """Something listens on this TCP port, on this machine or on any of its addresses."""
    for host in TUTOR_HOSTS + tuple(local_addresses()):
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return True
        except OSError:
            continue
    return False


def local_addresses() -> list[str]:
    try:
        return sorted({a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)})
    except OSError:
        return []


def program_up(name: str) -> bool:
    srv, cmd, _, _ = PROGRAMS[name]
    return server_up(srv) and udp_taken(cmd)


def status() -> list[tuple[str, bool, str]]:
    rows = []
    for name, (srv, cmd, _, _) in PROGRAMS.items():
        s, c = server_up(srv), udp_taken(cmd)
        rows.append((name, s and c, "OK" if s and c else
                     f"NOT READY (no command port {cmd})" if s else f"NOT RUNNING (no sound server on {srv})"))
    try:
        with urllib.request.urlopen(xentool_boards, timeout=2) as r:
            modules = len(json.load(r).get("modules") or [])
        rows.append(("xentool", True, f"OK   {modules} keyboard modules"))
    except (OSError, ValueError):
        rows.append(("xentool", False, "NOT RUNNING"))
    for name, port in SERVICES.items():
        up = tcp_up(port)
        rows.append((name, up, "OK" if up else "NOT RUNNING"))
    for name, port in OPTIONAL.items():
        if tcp_up(port):
            rows.append((name, True, "OK"))
    return rows


def running_patches() -> list[str]:
    """The SuperCollider patches running (Linux: from /proc; elsewhere nothing)."""
    out = []
    if not os.path.isdir("/proc"):
        return out
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                args = [a.decode(errors="replace") for a in f.read().split(b"\0") if a]
        except OSError:
            continue
        if args and os.path.basename(args[0]).startswith("sclang"):
            scd = [os.path.basename(a) for a in args[1:] if a.endswith(".scd")]
            out.append(" via ".join(reversed(scd)) if scd else "sclang without a patch")
    return sorted(out)


def show(rows) -> None:
    color = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None
    print(time.strftime("openxen session  %H:%M:%S"))
    for name, up, text in rows:
        line = f"  {name:<10} {text}"
        print((f"\033[32m{line}\033[0m" if up else f"\033[31m{line}\033[0m") if color else line)
    patches = running_patches()
    if patches:
        print("  SuperCollider patches: " + ", ".join(patches))


def chimes() -> None:
    heard = []
    for name, (_, cmd, hz, stroke) in PROGRAMS.items():
        if not program_up(name):
            continue
        send(cmd, "/openxen/chime", hz)
        if stroke:                       # started without sc_start.scd: the chime is not known there
            send(cmd, stroke[0], stroke[1], 0.6)
        heard.append(name)
        time.sleep(0.9)
    print("Chimes: " + (", ".join(heard) if heard else "none")
          + "  (piano and tanpura only chime when started through host/synth/sc_start.scd)")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--watch", action="store_true", help="wait until everything is up, chime, then refresh every 5 s")
    p.add_argument("--wait", type=float, default=120, help="seconds to wait for everything with --watch")
    p.add_argument("--no-chime", action="store_true")
    p.add_argument("--xentool", default=XENTOOL.rsplit("/api/", 1)[0],
                   help="the openxen xentool's API (default %(default)s; the Pi: http://127.0.0.1:9096)")
    p.add_argument("--programs", help="the SuperCollider programs of this machine, comma-separated "
                                      f"(default all: {','.join(PROGRAMS)}); e.g. piano on a Pi without the drums")
    a = p.parse_args(argv)
    global xentool_boards
    xentool_boards = a.xentool.rstrip("/") + "/api/boards"
    if a.programs:
        wanted = [n.strip() for n in a.programs.split(",") if n.strip()]
        unknown = [n for n in wanted if n not in PROGRAMS]
        if unknown:
            p.error(f"unknown program {', '.join(unknown)}: one of {', '.join(PROGRAMS)}")
        for n in list(PROGRAMS):
            if n not in wanted:
                del PROGRAMS[n]
    if not a.watch:
        rows = status()
        show(rows)
        if not a.no_chime:
            chimes()
        return 0 if all(up for _, up, _ in rows) else 1      # usable in scripts: 1 = something is not running
    deadline = time.monotonic() + a.wait
    while True:
        rows = status()
        print("\033[2J\033[H", end="")
        show(rows)
        print("\nStarting ... (chimes once everything is up)")
        if all(up for _, up, _ in rows) or time.monotonic() > deadline:
            break
        time.sleep(3)
    if not a.no_chime:
        chimes()
    stamp = time.strftime("%H:%M:%S")
    try:
        while True:
            time.sleep(5)
            rows = status()
            print("\033[2J\033[H", end="")
            show(rows)
            print(f"\nChimed at {stamp}.  Ctrl+C ends.")
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
