# OpenXen

A DIY Hall-effect microtonal keyboard built from five identical, Lumatone-shaped
56-key modules. Wooting Lekker Tikken switches and Hall-effect sensors measure key
travel; each module streams its measurements over USB to
[xentool](https://maru.audio/firmwares/@mcleinn/xentool), the companion host software.

## The instrument

- **280 keys** across five interlocking hexagonal modules.
- **One AT32F405 per module**, with sensing kept on its own PCB.
- **USB connection to xentool** for interpreting key movement and sending lighting commands.
- **Custom hardware and mechanics:** KiCad boards, firmware, keycaps and an enclosure.

The [project plan](PROJECT_PLAN.md) records the design decisions, build stages and
first-board bring-up results. Use it for the development state and the revision
you intend to build.

## Start here

1. Read the [project plan](PROJECT_PLAN.md) for the architecture and build decisions.
2. Explore the [hardware](hardware/README.md), [layout](layout/README.md) and
   [case](case/README.md) documentation before preparing a build.
3. Follow the [flashing guide](docs/flashing.md) and
   [testing guide](docs/testing.md) for firmware installation and verification.

Component choices and supplier references live in [hardware/parts.json](hardware/parts.json).
The [source and licence notes](docs/provenance.md) identify the upstream bases.

## Playing and host software

[xentool](https://maru.audio/firmwares/@mcleinn/xentool) connects the modules to the host.
The [host overview](host/README.md) describes this repository's protocol tools,
SuperCollider instruments, layouts and tutor.
The [xentool source repository](https://github.com/mcleinn/xentool) contains its
installation instructions and implementation.

- [Raspberry Pi setup](docs/pi.md)
- [Key dynamics](docs/dynamics.md)
- [Tutor and assisted practice](docs/tutor.md)
- [Analog stream protocol](docs/stream-protocol.md) and [LED protocol](docs/led-protocol.md)

## Repository map

| Location | Contents |
| --- | --- |
| [docs/](docs/) | Build, flashing, host, tutor, testing and provenance guides |
| [layout/](layout/) | Machine-readable module specification and generators |
| [hardware/](hardware/) | KiCad module PCB, parts and fabrication tooling |
| [firmware/](firmware/) | libhmk-derived module firmware and build tooling |
| [host/](host/) | Protocol tools, instruments, layouts and tutor MCP server |
| [case/](case/) | Adaptations to the freexen enclosure |
| [tests/](tests/) | Software and build verification |

Third-party clones, datasheets and reference photos live in a local `reference/`
directory excluded from the repository; see [.gitignore](.gitignore).

## Background and licences

OpenXen succeeds [freexen](https://github.com/mcleinn/freexen), which used printed
switches and a Teensy, and the Wooting/Exquis software approach.

Hardware and firmware derived from [HE60](https://github.com/peppapighs/HE60) and
[libhmk](https://github.com/peppapighs/libhmk) are licensed GPL-3.0.
See [provenance](docs/provenance.md) for the pinned upstream commits and
component-specific terms.

## Maru hardware listing

[OpenXen on Maru](https://maru.audio/hardware/@mcleinn/openxen) brings together the
hardware overview and [illustrated project guide](docs/maru-guide.md).
[Maru](https://maru.audio) is a place to share audio software and hardware projects;
its [publishing page](https://maru.audio/publish) explains the available routes.

The optional [repository publishing guide](docs/publishing-on-maru.md) explains
how to update this listing with `npm run maru:publish`, including the CLI release
prerequisite. CI publishing is provided as an inactive template; adding it to
`.github/workflows` enables it unless explicitly disabled.
