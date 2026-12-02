# MKWii Globe

A live rotating globe and stereo menu music for Wii and Wii U vWii System Menu 4.3 in 16:9.

[Download the r3 release](https://github.com/NITROBOZO/MKWii-Globe/releases/tag/r3) and choose the ZIP for your exact console, region, and System Menu version.

| Console | Japan | USA | Europe | Korea |
| --- | --- | --- | --- | --- |
| Wii | v512 | v513 | v514 | v518 |
| vWii | v608 | v609 | v610 | |

## Preview

| Wii Menu | Globe in motion |
| --- | --- |
| ![Wii channels around Earth against a starfield](media/menu-preview.png) | ![Looping preview of the rotating globe on the Wii Menu](media/rotating-globe.gif) |

## Install

1. Copy the matched CSM and append its supplied section to your SD card's Priiloader config as described in the ZIP.
2. Open the Homebrew Channel, launch CSM Installer, and install the matching animated theme. Decline the optional 43DB patch.
3. Go straight to Priiloader. Enable the matching hack in System Menu Hacks, save, then boot the System Menu.

When switching from an incompatible animated theme, install the matched static recovery CSM while the old player is still enabled. The ZIP guide has the switch and removal steps.

The audio update removes 0.88 seconds of quiet lead-in. Existing r3 users can reinstall the updated CSM with their matching r3 hack enabled. All seven updated profiles passed Dolphin startup, stereo playback and memory checks. The updated audio completed two loops on vWii Europe v610 in Dolphin. Previous r3 playback was confirmed on vWii Europe hardware. Hardware confirmation of the earlier start is pending.

## Source and build

The native players are in `src/`. The regional r3 reader, builder, and Dolphin checks are in `experiments/regional-stream-r3/`. See [BUILD.md](BUILD.md) for private build inputs and commands.
