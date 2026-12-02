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
