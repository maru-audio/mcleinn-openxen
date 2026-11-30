# Dynamics: how stroke strength becomes loudness (2026-11-30)

The default touch and sound of the openxen keyboard with the SuperCollider piano, why they are set
this way, and how it was measured. It is the default on the Pi and on Windows.

## The default

| Where | Setting | Before | Now |
|---|---|---|---|
| touch (xentool `settings.json`, `openxen`) | `velocity_source` | `depth` | `speed` |
| | `velocity_profile` | 0 (linear) | 3 (`log k=12`) |
| | `velocity_speed_max` | 250 | 250 (unchanged) |
| | `aftertouch_mode` | `depth` | `depth` (unchanged: the held-note drone follows it) |
| sound (piano studio `presets/_default.json`) | `pressAmp` (pressure lifts soft notes) | 0.67 | 0 |
| | `pressSwellLo` / `pressSwellHi` (loudness with no / full pressure) | 0.05 / 0.55 | 1 / 1 |

Everything else is unchanged (masterAmp 6, sine drone with droneGain 15.7, velSensitivity 1).

In the repository: `host/defaults/xentool_openxen_touch.json` and `host/defaults/piano_studio_default.json`.
`python host/tools/install_defaults.py` installs them on a machine that has none. It runs as part of
`pi_setup.sh` and also works on Windows. It never overwrites; `--check` shows the differences. When the
instrument default changes, change these two files.

Installed on the machines:
- Pi: `~/.local/share/xentool/config/settings.json`, `/opt/xentool/supercollider/piano_studio/presets/_default.json`
- Windows: `%LOCALAPPDATA%\xentool\config\settings.json`, `C:\Dev-Free\xentool\supercollider\piano_studio\presets\_default.json`

Each has a copy `*.before-2026-11-30` with the old values. The studio also holds the presets
"before full dynamics 2026-11-30" and "full dynamics 2026-11-30" (Pi).

## Why

From the session of 2026-11-29 (1,484 notes, tutor log with pressure imported from the piano journal):

1. **Pressure is key depth, not force.** xentool's `depth` aftertouch maps travel from the press
   threshold to the bottom onto 0..127 (`depth_level` in `src/openxen/keys.rs`). A key that goes
   all the way down reads 127 within 50 ms. That was 87-95% of notes, soft or hard. Pressure
   therefore carries no information about how the player plays.
2. **The sound settings turned that constant into loudness.** The lift (`pressAmp` 0.67) raises a
   note's level to `max(velocity, pressure * (1 - velocity) * pressAmp)`, so every soft note with
   full pressure sounded like a medium one. The swell (0.05-0.55) made the loudness depend almost
   only on pressure.
3. **Strength from depth makes nearly every stroke ppp.** The note starts just past the press
   threshold, while the key is still shallow: 97% of strokes read ≤ 20. From speed with
   `log k=12`, the same player's typical strokes were 27 / 49 / 80 (quartiles).

## Measurement

The keyboard can be played without anyone at it: xentool's `POST /api/replay` plays notes through
the layout, and the piano's output meter (`host/synth/sc_start.scd`) measures the sound inside
SuperCollider. With the piano disconnected from the speakers (`jack_disconnect XentoolPiano:out_N
system:playback_N`), six strokes (8, 20, 40, 64, 90, 127) were played on one key, each followed by full
pressure after 40 ms as the player does. Then the attack peak and the held loudness were read
(`build/tmp/pi_dynamics_test.py`, not in git).

| Setting | Attack, softest → hardest | Held |
|---|---|---|
| before (lift 0.67, swell 0.05-0.55) | 7.7 dB, and ppp louder than mf | 8 dB |
| no lift | 21 dB, rising evenly | 21 dB |
| **no lift, no swell (chosen)** | 21 dB, rising evenly, 5 dB louder overall | 21 dB |
| lift 0.2, swell 0.7-1, drone halved | 19 dB | 18 dB |

The player confirmed the chosen setting by playing.

The same measurement is now the tutor's `preview` tool (`host/tutor/preview.py`). It doesn't
disconnect JACK: it mutes inside SuperCollider, after the meter (`/openxen/mute` in
`sc_start.scd`, which ends by itself), and waits until the last stroke has died away before
unmuting. A recording of the speaker side during a preview peaked at -90 dB. Its figures
matched the ones above within half a dB.

## To go back

Copy the `*.before-2026-11-30` files back with the programs stopped. Or, while they run, use
`studio restore "before full dynamics 2026-11-30"` and `touch set` with source depth and profile
linear.
