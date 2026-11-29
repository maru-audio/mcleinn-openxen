# host

The program that plays the modules is xentool (`C:\Dev-Free\xentool`, backend `src/openxen/`).
This folder holds what belongs to openxen itself:

- `oxs.py`, `oxl.py`: reference decoder and encoder for the analog stream and the LED
  commands (`docs/stream-protocol.md`, `docs/led-protocol.md`); the firmware tests use them.
- `tools/`: bring-up tools (stream monitor, LED tests, bootloader); the playing session on
  Windows (`play.bat` in the repository root, `play_tab.bat`, `sc_run.ps1`, `play_status.ps1`);
  `play_status.py` (the same check for Linux); `pi_setup.sh` and `pi_synths.sh`, which set up
  the Raspberry Pi (`docs/pi.md`).
- `synth/`: openxen's own SuperCollider instruments (tanpura, mridangam, tabla) and
  `sc_start.scd`, which starts any patch with output device, chime and output meter.
- `layouts/`: converter from Lumatone `.ltn` presets to xentool `.otn` layouts.
- `tutor/`: the tutor MCP server, a language model as piano teacher (`docs/tutor.md`).
