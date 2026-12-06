# Building MKWii Globe Stereo Stream r3

The build uses Python, NumPy, Pillow, PyCryptodome, PySAR, devkitPPC and optional Dolphin. Set `MKWII_PPC_PREFIX` to the full `powerpc-eabi-` prefix if it is outside PATH.

Supply your local menu contents and their checked `title.json` manifests under `inputs/nus/<title ID>/v<version>/` or set `MKWII_MENU_INPUTS` to an equivalent tree. A vWii build also needs `MKWII_VWII_LOADER_MATERIAL` pointing to a private 32-byte key/IV file from your local build setup.

The builder consumes the existing profile-specific GPU outputs in `experiments/gpu-menu/build/<profile>/`, plus `IplSound-external-PROTOTYPE.brsar` and `wifi-full-no-fade-loop.brstm` in `experiments/streaming/`. Set `MKWII_BUILD_INPUTS` to a separate private workspace containing that layout. These inputs include original menu resources and music, so keep them outside the public source checkout. The GPU and audio source scripts are included. They depend on the original theme template, globe render assets, CMPR encoder, and a prepared audio track. Set `MKWII_HELPERS` to your private helper workspace for these inputs and the PySAR checkout.

```powershell
python -B experiments/regional-stream-r3/build_regional.py wii-514-eur
python -B experiments/regional-stream-r3/test_regional.py --loop wii-514-eur
```

Dolphin checks use an isolated user directory copied from `MKWII_DOLPHIN_SEED`; set `MKWII_DOLPHIN_EXE` to the executable. The release packaging script additionally needs the local static recovery outputs and recorded v610 reference results. The source checkout alone does not recreate the seven downloadable ZIPs. Emulator-only boot files belong only in the emulator.

## Globe model (lighting fit) and the green-dot fix

The GPU globe samples a mipmapped Earth map (trilinear, LOD bias -1) through a mesh, and applies a
per-texel gain and offset. To rebuild the per-texel model after fitting:

    python experiments/lookup/sanitize_model.py

It refits the model against what the GPU actually samples (`mipsim.py`: mesh-interpolated UV plus
GX-style trilinear mip selection), uses one shared gain where a texel's channel gains disagree by
more than 0.3, and limits any texel that would overshoot Blender's own range by more than 40 levels.
This removes the green dot at the poles and the specks along the rim. Mesh rows outside the globe
copy the nearest covered row (`build_gpu.py` and `intmodel.py`).

## MKW Look r4

r4 draws Mario Kart Wii's globe scene with GX calls from a small script in the theme asset
(`src/player_look.c`, which still fits in 4096 bytes). The scene model is `experiments/mkw-globe/`:

- `scene.py` is the reference renderer;
- `look.py` simulates the GPU passes;
- `stitch.py` turns the game's Earth tiles into equirectangular maps.

Extract your own copies of `globe.arc` and `Earth.szs` into `experiments/mkw-globe/` (`x-globe/`, `x-earth/`, and the PNG textures in `png-globe/` and `png-earth/`), then:

    python experiments/mkw-globe/stitch.py 1024
    python -B experiments/mkw-look/build_look.py vwii-610-eur
    python -B experiments/mkw-look/build_stream.py vwii-610-eur
    python -B experiments/mkw-look/test_stream.py vwii-610-eur

`build_stream.py` reuses the r3 stream reader from `experiments/regional-stream-r3/`.

`test_stream.py` does three things in Dolphin:

- reads the wallpaper back from emulated RAM and compares it with `look.simulate`;
- simulates a same-address board reload (the return from Wii Settings);
- checks that the player re-initialises after that reload.

The board heap stays at r3's 0x340000, so launched channels such as Retro Rewind keep their memory.

## Live Buttons r5

r5 adds two draw modules to the r4 player, both loaded from the theme assets:

- `buttons.c` draws the menu-button models into 96x96 textures every frame (alternating half the models per frame);
- `setup.c` draws the Wii Settings Luma and the Data Management cards. It only writes the cards while the
  selector screen is live (states 1 to 0xB); the menu frees that archive while it tears the screen down.

The models are Super Mario Galaxy and Super Mario Galaxy 2 files. Extract your own copies under `inputs/`:

- `inputs/smg-disc/grandstar.d`, `inputs/smg-disc/Tico.d`, `inputs/smg-disc/powerstar.d` (unpacked archives);
- `inputs/mkwii-disc/common.d/tico.d`;
- `inputs/buttons-extra/smg/DATA/files/ObjectData/{BlueChip,YellowChip,CoinBlock}.arc` and
  `inputs/buttons-extra/smg2/DATA/files/ObjectData/TicoCoin.arc`.

Set `MARIO_FONT` to `MARIO_Font_v3_Solid.otf`. Per-release addresses are in `experiments/live-buttons/maps/`
(`make_maps.py` recreates them from the vWii 610 image). Build, check and package:

    python -B experiments/live-buttons/build_live.py r4 --profile wii-514-eur
    python -B experiments/live-buttons/check_loader.py r4 --strict-gx --mmu --profile wii-514-eur
    python -B experiments/live-buttons/package_r5.py

The board heap is 0x3C0000 (r4: 0x340000). The Wii Settings scene heap is 1.3 MB on Wii and 1 MB on vWii.

### Memory rebalance (r5.1)

The menu loads a full-screen channel's banner into the MEM2 app heap. While a banner loads, the compressed and decompressed copies exist at the same time, so a large one (Retro Rewind's 2.19 MB banner sound) briefly needs about 4.4 MB in two blocks. The menu does not check the allocation and writes through a null pointer.

The theme's board heap (0x3C0000) also comes from the app heap. The stock board scene instead uses one of three 0x12C000 units in a scene-heap pool. r5.1 adds four Priiloader words that change how the menu sizes its boot heaps (v610 addresses; `build_live.py` maps them for each release):

| v610 address | stock | r5.1 | effect |
| --- | --- | --- | --- |
| 0x81333304 | resource heap 0x1200000 | 0x1000000 | its 2.4 MB stays free after boot (300 KB to 2.4 MB left, by region) |
| 0x8140AEAC | 3 big scene units | 2 | the third one only ever held the board scene |
| 0x8140AEE0 | 4 medium scene units | 2 (vWii) / 3 (Wii) | at most 1 is used at once on vWii, 2 in Wii Settings |
| 0x8133332C | pool parent 0x696000 | 0x40C000 / 0x4BB000 | |

The app heap is created last from what remains, so it grows from 21.5 MB to 26.3 MB (vWii) or 25.6 MB (Wii), more than the stock 21.7 MB even with the theme loaded. `check_loader.py` fails a build if the resource heap keeps less than 256 KB free.

## SMG Wii Theme version 1

A separate theme built on the Live Buttons r5.2 toolchain (`experiments/smg-wii-theme/`, same Priiloader patch,
renamed "SMG Wii Theme v1 vNNN" in the release ZIPs). Private inputs: your own Super Mario Galaxy and Super Mario
Galaxy 2 discs (planet archives and `AudioRes/Stream`), in addition to the r5 inputs.

- Planets (`experiments/comet-observatory/build_obs.py`): 74 SMG1/SMG2 planets are converted to self-contained GPU
  blobs and appended to the CSM after the U8 archive, 64 KB aligned. `obs.c` (linked into the r5 draw module) streams
  one planet at a time into three RAM slots through the System Menu's own ES calls, sharing the music reader's
  content handle under its mutex (absolute seeks, adaptive 2-16 KB chunks, no reads during a page scroll). Each
  planet is fitted to the screen at build time, including its animated extent.
- Channel ring (`channel_layout.py`, mode `editor`): reads `experiments/slot-editor/mkwii-globe-slot-layout-balanced.json`
  (made with `Slot Editor.html`). The menu places a thumbnail at its slot pane but draws it at a fixed size, so
  `obs.c` gives each thumbnail and cursor layout its own view matrix (nw4r `DrawInfo` MultipleViewMtxOnDraw) that
  scales it about its centre, and scales the clip half-size (scene +0xD4/+0xD8) 2.5 units inside the frame. The
  rounded mask (`BaseMask0-4`) and frame (`Picture_00-04`) get one scaled child per slot; `Edge0-4` (neighbour-page
  tint) is emptied.
- Message board: board scene +0x60 is 4 while a day scrolls; the day-arrows child scene (board vtable + 0x10C4)
  has +0xF4 / +0xF8 set for next / previous. A new planet slides in on each day scroll.
- Music: `experiments/streaming/make_bgm.py SMG_title_strm --no-intro` makes the looping Title Theme BRSTM; the
  builder replaces `mkwii_globe.brstm` and updates the music module header (offset, length, first 32 bytes).

```
OBS_LAYOUT=editor python -B experiments/smg-wii-theme/build_live.py r4 --profile <profile> --observatory
OBS_LAYOUT=editor python -B experiments/smg-wii-theme/check_loader.py r4 --strict-gx --mmu --profile <profile>
python -B experiments/smg-wii-theme/package_smg1.py
```

## SMG v1.1: regular Wii fixes

The four regular Wii profiles define ChannelSelect page +0xC8, clip half-size +0xD0/+0xD4 and a scroll-state bias of one. Calendar day-arrow flags are +0xFC (next) and +0x100 (previous). vWii retains its original offsets and binary output.

`OBS_THUMBS_IN_DRAW` updates thumbnail/cursor matrices, disc scene layouts, empty-slot frames and corner-background UVs from `board_draw`, after the menu calculates the current frame and before drawing its channels. This also covers rebuilt channel scenes on return from the calendar. Disc scene layouts at +0x84/+0x9C are scaled with the tile, with a 2-unit horizontal adjustment. The Priiloader patch remains byte-identical to SMG v1.

All seven CSMs were rebuilt and checked with `check_loader.py r4 --profile <profile> --mmu`. Matching build/test hashes, Priiloader sections, ZIP contents and SHA256 manifests were verified. The vWii 608/609/610 CSMs reproduce v1 exactly. Automated tests do not establish hardware or interactive transition coverage for every region.

## Expanded carousel preview (99 models)

The local preview adds 25 entries to the 74-planet pool: seven fixed Luma colour states, six file-select character heads, Boo Mario/Luigi, special Luma models, and Starship Mario. `pool_extras.py` lists each archive, idle pose and colour frame explicitly. Character heads select the disc's open-eye texture patterns. New characters hold an idle pose while the carousel rotates them; they fit the existing screen box and stream-slot budget.

Extract the private inputs with `extract_pool_extras.py --smg1 <disc1> --smg2 <disc2> --dolphin-tool <DolphinTool.exe>`. The full Starship Mario model needs 1,901,376 bytes; the chosen `MiniPlayerRocket` model needs 247,616 bytes, within the existing 309,888-byte slots. `MiniHomeCenterGalaxy` is an unrelated wooden planet, not Starship Mario.

`check_pool_contents.py <build-dir>` checks every model name and byte-compares the added blobs in the CSM with the current conversion output. `check_extra_models.py <test-pid> <build-dir> <output-dir>` is a dedicated Dolphin renderer test that swaps only inactive stream slots and saves the real rendered wallpaper for inspection. Use a disposable test instance.

Hungry, Comet and Shop Lumas use the original Big2 visibility preset so alternate
mouth meshes do not overlap. Hungry and Comet props are attached to the original
StarPieceL/StarPieceR joints. Comet star centres remain transparent; the original
game screen-capture refraction is not available in the carousel.

Channel-frame background coordinates are projected from the current pane global
transform into the fixed menu background. They no longer accumulate a cached
rest pose and a second page offset. Both Wii and vWii update thumbnail views,
occupied frames and background coordinates during board_draw, after layout calc.

Batch validation accepts MKWII_DOLPHIN_BASE for a private local NAND template,
MKWII_DOLPHIN_CPU_CORE (5 selects the cached interpreter), and MKWII_TEST_TIMEOUT
in seconds. The selected CPU core is recorded in dolphin-mmu.json. The frame UV
audit checks occupied and neighbouring-page frames against the menu viewport.

Clock digits, colon and AM/PM sprites use an IA4 texture with a two-texel black
outline and white centres. Clock materials map low intensity to black while
preserving their alpha and existing animations. Other text/fonts are unchanged.

The date and the transient Wii Menu title keep their native fonts and live text.
Their TextBox draws receive eight black offset passes, followed by the normal
foreground. Temporary per-pane draw hooks, colours and matrices are restored
at the end of the board draw (date) or the frame-end hook (intro title), before
scene teardown. No extra font atlas is allocated.

Random startup: obs.c chooses from the complete pool on each menu instance and
preloads that model synchronously using the existing bounded ES chunks and
reader mutex before the first live frame. Neighbour models retain the normal
background streaming and warm-up. Failures use the existing bounded backoff.
The runtime report records the selected index/name and requires ready_frame=1.
