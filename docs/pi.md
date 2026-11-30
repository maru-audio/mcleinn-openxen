# openxen on a Raspberry Pi

The keyboard can be played from a Raspberry Pi 5 with Patchbox OS instead of the Windows PC: xentool reads
the five modules, SuperCollider plays the piano, and the tutor (MCP server) teaches at the keyboard. The Pi
can also run xentool's other keyboards (Exquis, Wooting) at the same time; each keyboard has its own
xentool, its own SuperCollider and its own ports.

## What runs

All are **user** services (`systemctl --user ...`) of the Patchbox user.

| service | what | ports |
|---|---|---|
| `xentool-openxen` | xentool serving the openxen modules (in tmux) | API 127.0.0.1:**9096** |
| `xentool-openxen-supercollider` | the piano (xentool's `midi_piano_xentool.scd`) | sound server 57150, tuning 57151 |
| `xentool-openxen-studio` | the piano studio (sound settings, web page) | 127.0.0.1:9101 |
| `openxen-tutor` | the tutor, MCP for a client on the network (bearer token) | 0.0.0.0:**9097** |
| `openxen-tanpura` / `-mridangam` / `-tabla` | the tutor's drone and drums (`host/synth/*.scd`) | servers 57144 / 57140 / 57142, commands +1 |
| `xenharm` | note names (from xentool's installer) | 3199 |

xentool's own stacks, from its installer: Exquis (`xentool`, API 9094, tanpura synth on SuperCollider's
default ports 57110/57120, tanpura studio 9100) and Wooting (`xentool-wooting`, API 9098). The Exquis
xentool exits when no Exquis is plugged in; that is normal.

Everything plays through JACK to the Pi's outputs, mixed with MODEP if a pedalboard is loaded.

## Setting up a new Pi

1. **Patchbox OS** on the Pi 5 (with JACK, as Patchbox sets it up), SSH on.
2. **xentool**: clone it to `/opt/xentool` and run its installer as its `docs/README-patchbox.md` describes
   (`scripts/install-linux-exquis.sh` and/or `install-linux-wooting.sh`, with the studio). It builds
   xentool into `~/.cargo/bin/xentool` and sets up xenharm and the studio's Python.
3. **openxen**: `git clone https://github.com/mcleinn/openxen ~/openxen`
4. **Copy from the Windows PC** what is made from private reference material (gitignored, never published):
   ```bash
   # on Windows, in the openxen folder (Git Bash); <pi> = user@address of the Pi
   ssh <pi> 'mkdir -p ~/openxen/build ~/openxen/reference/music/mridangam ~/openxen/reference/music/tabla'
   scp -r build/tutor-library build/tutor-wiki <pi>:openxen/build/
   scp -r reference/music/mridangam/kit <pi>:openxen/reference/music/mridangam/
   scp -r reference/music/tabla/kit <pi>:openxen/reference/music/tabla/
   ```
   - `build/tutor-library/` (~34 MB): the tutor's pieces, rhythms and harmony statistics, made by
     `python -m tutor.library_build` and `tutor.rhythm_build` from `reference/music`.
   - `build/tutor-wiki/` (~1.5 MB): the local Xenharmonic Wiki copy (`python -m tutor.wiki_build`).
   - the mridangam and tabla kits (recorded strokes).
   Copy the library and the wiki again whenever they are rebuilt on Windows; the tutor reads them at start
   (`systemctl --user restart openxen-tutor`). Your measured hand and own fingerings
   (`host/tutor/state/player.json`) are kept per machine and are not copied.
   The layouts need no copying: step 6 makes them on the Pi (`host/layouts/make_all.py`: the Lumatone
   presets of the public freexen repository converted, plus the generated ones - the same bytes as on Windows).
5. **Keyboard settings** (optional): the pinned boards (which module sits where) belong to each keyboard.
   Copy `openxen.boards` from `%LOCALAPPDATA%\xentool\config\settings.json` into the Pi's
   `~/.local/share/xentool/config/settings.json`, with `xentool-openxen` stopped (xentool writes that file
   itself). Without it the modules are numbered as they connect; `xentool boards` can pin them later.
   The touch and the studio's start settings need no copying: step 6 installs the instrument defaults from
   `host/defaults` where the Pi has none (`host/tools/install_defaults.py`). What is there already is kept,
   and named if it differs. What the defaults are and why: [dynamics.md](dynamics.md).
6. **Set up the openxen stack**:
   ```bash
   cd ~/openxen && bash host/tools/pi_setup.sh
   ```
   It writes the udev rule for the modules (asks for sudo; log out and in once if it added you to `plugdev`),
   the tutor's Python, a token for the tutor, the layouts, the services above, and starts them. Safe to run again: it only
   changes what differs. `--check` shows what it would change and writes nothing; `--edo 53` starts in
   another tuning (31 by default, as on Windows).
7. **Check**:
   ```bash
   cd ~/openxen && XENTOOL_SC_SERVER_PORT=57150 XENTOOL_SC_TUNING_PORT=57151 \
     python3 host/tools/play_status.py --programs piano,mridangam,tabla,tanpura --xentool http://127.0.0.1:9096 --no-chime
   ```
   Everything `OK` (exit code 0); without modules plugged in `xentool  OK  0 keyboard modules` is right. Then
   reboot once and check again: the services must come up by themselves.
8. **The MCP client** (an agent on another machine) connects to `http://<pi address>:9097/mcp` with
   `Authorization: Bearer <token>`; the token is in the Pi's `~/.config/openxen/tutor.env`.

## Updating

After changes are pushed: `git pull` in `~/openxen` (then `systemctl --user restart openxen-tutor`) and in
`/opt/xentool`; if xentool changed, `cargo build --release` there, copy the binary to `~/.cargo/bin/xentool`
(keep the old one) and restart the xentool services. Run `bash host/tools/pi_setup.sh --check` to see whether
the services and layouts still match the repository's (`pi_setup.sh` without `--check` brings them in line);
the kits are not pulled - copy them again when they change.

## When something is silent

- The piano needs xentool's MIDI: `journalctl --user -b -u xentool-openxen-supercollider | grep "MIDI from"`
  must name `xentool-openxen`.
- Each of the tutor's instruments counts as started once its command port is open; one that hangs at boot is
  restarted by systemd after 60 s (`journalctl --user -u openxen-mridangam`).
- `systemctl --user --failed` lists services that gave up.
- **Everything silent although every program runs**: count the JACK ports (`jack_lsp | wc -l`, about 146 with
  everything running). Patchbox's jackd bridges every ALSA MIDI port into JACK (`-X seq`), and a program that
  opens MIDI for all devices (`MIDIClient.init` + `MIDIIn.connectAll` in SuperCollider) adds dozens of them: on
  2026-11-29 the mridangam patch added 60 (202 in all) and the whole output went silent, though every program
  still produced sound. Keep MIDI off in programs that do not need it, or connect only the one source needed
  (as `midi_piano_xentool.scd` does). To find the culprit, stop programs one at a time and play a tone.
