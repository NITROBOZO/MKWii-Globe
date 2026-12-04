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
