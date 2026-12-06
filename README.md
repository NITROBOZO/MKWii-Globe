# MKWii Globe

A live rotating globe and stereo menu music for Wii and Wii U vWii System Menu 4.3 in 16:9.

[Download the latest release](https://github.com/NITROBOZO/MKWii-Globe/releases/latest) and choose the ZIP for your exact console, region, and System Menu version.

**SMG Wii Theme v1.2** ([release](https://github.com/NITROBOZO/MKWii-Globe/releases/tag/smg-v1.2)): the Comet Observatory sky, 99 live 3D models from Super Mario Galaxy 1 and 2, a random model ready at startup, and the Super Mario Galaxy Title Theme as menu music. Includes expanded Lumas and character heads, corrected channel backgrounds during transitions, and black outlines around the clock, date and introductory Wii Menu title. Sources: `experiments/smg-wii-theme/`, `experiments/comet-observatory/` and `experiments/slot-editor/`.

MKWii Globe has three versions. Install one at a time:

- **Live Buttons r5.2** ([release](https://github.com/NITROBOZO/MKWii-Globe/releases/tag/r5.2)): MKW Look r4 plus live 3D Super Mario Galaxy models on the menu buttons, a giant spinning Luma behind Wii Settings, and live Luma and Power Star cards in Data Management.
- **MKW Look r4** ([release](https://github.com/NITROBOZO/MKWii-Globe/releases/tag/r4)): recreates Mario Kart Wii's own globe scene live on the GPU, with the animated galaxy, the relief-lit Earth and the blue halo.
- **Stereo Stream r3.1** ([release](https://github.com/NITROBOZO/MKWii-Globe/releases/tag/r3.1)): the rendered globe against a starfield.

All three versions play the same stereo menu music.

| Console | Japan | USA | Europe | Korea |
| --- | --- | --- | --- | --- |
| Wii | v512 | v513 | v514 | v518 |
| vWii | v608 | v609 | v610 | |

## SMG Wii Theme v1.2

A Super Mario Galaxy theme for the same seven System Menus (16:9), released separately from MKWii Globe:

- **Comet Observatory sky** with a live 3D planet on every channel page. 99 models from Super Mario Galaxy 1 and 2 are stored in the theme file and streamed in one at a time; the first model is randomized and preloaded before the first live frame, and a different model slides in on each page change.
- **Message board**: each day you scroll to brings a new planet the same way.
- **Channel ring**: the 12 channels sit in a ring around the planet, scaled down with their original rounded frames.
- **Music**: the Super Mario Galaxy Title Theme, looping.
- Everything from Live Buttons r5.2: live 3D models on the menu buttons, the Wii Settings Luma, the Data Management cards and the restyled text.

It uses the same Priiloader patch as Live Buttons r5.2 under the name "SMG Wii Theme v1 vNNN": enable only one MKWii Globe or SMG Wii Theme entry. The ZIP guide has the install, switch and removal steps.

## Preview

### SMG Wii Theme v1.2

| Introductory title and date | Clock and date |
| --- | --- |
| ![Current SMG theme with black outlines around the Wii Menu title and date](media/smg-theme-menu.png) | ![White clock digits with black outlines against the Galaxy sky](media/smg-theme-clock.png) |

![The 25 added Lumas, character heads, Boo Mario and Luigi, and miniature Starship Mario](media/smg-theme-models.png)

Dolphin previews of the updated theme: the title/date image shows the new outlines, and the clock image is a fresh capture of the randomized-start release. The carousel contains 99 models: the original 74 planets plus 25 additions, including seven standard Luma colours, six character heads, Boo Mario and Luigi, special Lumas and miniature Starship Mario. Hungry and Comet Lumas hold their original stick-tip props and use corrected mouth visibility. Comet star centres are transparent in place of the original game's screen-capture refraction effect.

**v1.2 changes:** a random first model is preloaded during startup rather than arriving later; channel-corner backgrounds follow the actual pane positions during page and calendar transitions on Wii and vWii; the clock, date and introductory Wii Menu text have black outlines. The earlier disc-icon, clipping, memory and calendar-direction fixes are retained.

**Upgrading from SMG v1/v1.1:** install the CSM for your exact console, region and menu version. Keep the existing matching SMG Priiloader hack enabled; its bytes and name remain unchanged. Theme filenames retain `v1` for compatibility. All seven regional packages are checked in Dolphin with MMU enabled, including startup, streaming, rendering, text-state restoration and memory. Page/calendar transition cleanup was also confirmed by the user on Wii EUR in Dolphin. Final hardware testing is pending.

### Live Buttons r5.2

| | |
| --- | --- |
| ![r5 Wii Menu: the Grand Star and a Luma spin live on the bottom buttons](media/live-buttons-menu.png) | ![r5 message board: comet medal, ? Block and a blue Luma on the buttons](media/live-buttons-board.png) |
| Wii Menu: Grand Star (Wii button) and Luma (message board) | Message board: comet medal, ? Block (Wii only) and blue Luma |
| ![r5 Wii Settings: a giant spinning Luma behind blue and pink Luma cards](media/live-buttons-settings.png) | ![r5 Data Management: green and red Power Star cards over the giant Luma](media/live-buttons-data-management.png) |
| Wii Settings: giant spinning Luma behind live Luma cards | Data Management: live Power Star cards |

The models come from Super Mario Galaxy (the comet medal from Super Mario Galaxy 2) and are drawn live on the GPU every frame. The menu text uses the MARIO font in Europe and USA; Japan and Korea keep the system font. Screenshots: Wii Europe v514 in Dolphin.

## Install

1. Copy the matched CSM and append its supplied section to your SD card's Priiloader config as described in the ZIP.
2. Open the Homebrew Channel, launch CSM Installer, and install the matching animated theme. Decline the optional 43DB patch.
3. Go straight to Priiloader. Enable the matching hack in System Menu Hacks (disable any other MKWii Globe hack), save, then boot the System Menu.

When switching from an incompatible animated theme, install the matched static recovery CSM while the old player is still enabled. The ZIP guide has the switch and removal steps.

The audio update removes 0.88 seconds of quiet lead-in. Existing r3 users can reinstall the updated CSM with their matching r3 hack enabled. All seven updated profiles passed Dolphin startup, stereo playback and memory checks. The updated audio completed two loops on vWii Europe v610 in Dolphin. Previous r3 playback was confirmed on vWii Europe hardware. Hardware confirmation of the earlier start is pending.

## Source and build

The native players are in `src/`. The r5 builder, draw modules and checks are in `experiments/live-buttons/`. The regional r3 reader, builder, and Dolphin checks are in `experiments/regional-stream-r3/`. The r4 player is `src/player_look.c`; its scene model is in `experiments/mkw-globe/` and its builder and checks are in `experiments/mkw-look/`. The SMG Wii Theme builder is `experiments/smg-wii-theme/` (the r5 toolchain plus `channel_layout.py`), its planet pool and planet code are in `experiments/comet-observatory/`, the channel ring comes from `experiments/slot-editor/`, and the music loop from `experiments/streaming/make_bgm.py`. See [BUILD.md](BUILD.md) for private build inputs and commands.

## Known issue in r3.1 and r4

Scrolling with the arrows in the full-screen channel view onto a channel with a very large banner (for example the Retro Rewind forwarder, whose banner sound is 2.19 MB, or the Super Mii Channel) can show "The system files are corrupted". The theme leaves too little memory for the banner. r5.1 and later fix this by rebalancing the menu's boot heaps; see [BUILD.md](BUILD.md#memory-rebalance-r51).
