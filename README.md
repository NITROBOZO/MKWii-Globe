# MKWii Globe

A live rotating globe and stereo menu music for Wii and Wii U vWii System Menu 4.3 in 16:9.

[Download the latest release](https://github.com/NITROBOZO/MKWii-Globe/releases/latest) and choose the ZIP for your exact console, region, and System Menu version.

There are two versions. Install one at a time:

- **MKW Look r4** ([release](https://github.com/NITROBOZO/MKWii-Globe/releases/tag/r4)): recreates Mario Kart Wii's own globe scene live on the GPU, with the animated galaxy, the relief-lit Earth and the blue halo.
- **Stereo Stream r3.1** ([release](https://github.com/NITROBOZO/MKWii-Globe/releases/tag/r3.1)): the rendered globe against a starfield.

Both versions play the same stereo menu music.

| Console | Japan | USA | Europe | Korea |
| --- | --- | --- | --- | --- |
| Wii | v512 | v513 | v514 | v518 |
| vWii | v608 | v609 | v610 | |

## Preview

| | MKW Look r4 | Stereo Stream r3.1 |
| --- | --- | --- |
| Wii Menu | ![r4: the relief-lit Earth with its blue halo in front of Mario Kart Wii's galaxy](media/mkw-look-menu.png) | ![r3.1: Wii channels around Earth against a starfield](media/menu-preview.png) |
| In motion | ![Looping r4 capture: the globe turns while the galaxy nebula scrolls](media/mkw-look-globe.gif) | ![Looping r3.1 preview of the rotating globe](media/rotating-globe.gif) |
| Scene | Mario Kart Wii's own globe materials, drawn live on the GPU | Globe drawn live on the GPU with lighting fitted to a Blender render |
| Background | Animated galaxy with nebula, stars and cyan glow | Static starfield |
| Earth | Relief lighting, rim shading, ocean shine and atmosphere halo | Blender lighting and shading |

r4 screenshot and capture: vWii Europe v610 on real hardware.

## Install

1. Copy the matched CSM and append its supplied section to your SD card's Priiloader config as described in the ZIP.
2. Open the Homebrew Channel, launch CSM Installer, and install the matching animated theme. Decline the optional 43DB patch.
3. Go straight to Priiloader. Enable the matching hack in System Menu Hacks (disable any other MKWii Globe hack), save, then boot the System Menu.

When switching from an incompatible animated theme, install the matched static recovery CSM while the old player is still enabled. The ZIP guide has the switch and removal steps.

The audio update removes 0.88 seconds of quiet lead-in. Existing r3 users can reinstall the updated CSM with their matching r3 hack enabled. All seven updated profiles passed Dolphin startup, stereo playback and memory checks. The updated audio completed two loops on vWii Europe v610 in Dolphin. Previous r3 playback was confirmed on vWii Europe hardware. Hardware confirmation of the earlier start is pending.

## Source and build

The native players are in `src/`. The regional r3 reader, builder, and Dolphin checks are in `experiments/regional-stream-r3/`. The r4 player is `src/player_look.c`; its scene model is in `experiments/mkw-globe/` and its builder and checks are in `experiments/mkw-look/`. See [BUILD.md](BUILD.md) for private build inputs and commands.
