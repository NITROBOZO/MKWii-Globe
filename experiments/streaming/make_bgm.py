"""Super Mario Galaxy stream (AudioRes/Stream/<name>.ast) -> looping menu BRSTM.

--no-intro: drop everything before the game's loop start; the stream is just the looped section, looping from its
first sample to its end (the game's own seamless loop). Otherwise the intro plays once and the game's loop repeats
(the loop start is moved to a DSP-ADPCM frame by trimming the first samples).
usage: python -B make_bgm.py SMG_title_strm --no-intro -> <out>.brstm (+ .wav, loop-join preview, validation json)"""
import sys, struct, subprocess, json, hashlib, wave
sys.dont_write_bytecode = True
from pathlib import Path
import numpy as np
R = Path(__file__).resolve().parents[2]; D = R / 'experiments/streaming'; W = Path(str(Path(__file__).resolve().parents[2] / 'helpers'))
sys.path[:0] = [str(W / 'audio_vendor'), str(W / 'research-pysar')]
from pysar.core.format.rstm.brstm import Brstm

name = sys.argv[1]; no_intro = '--no-intro' in sys.argv
OUT = {'SMG_title_strm': 'title-theme-loop', 'SMG_galaxy14_strm': 'gusty-garden-loop'}.get(name, name + '-loop')
AST = next((R / 'inputs/smg-music').rglob(name + '.ast'))
magic, _, fmt, bits, ch, _, sr, total, ls, le = struct.unpack('>4sIHHHHIIII', AST.read_bytes()[:32])
assert magic == b'STRM' and fmt == 1 and bits == 16 and ch == 2 and sr == 32000, (magic, fmt, bits, ch, sr)
pcm = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(AST), '-f', 's16le', '-acodec', 'pcm_s16le', '-'],
                     capture_output=True, check=True).stdout
src = np.frombuffer(pcm, '<i2').reshape(-1, 2)
assert total <= len(src) < total + 10080, (len(src), total); src = src[:total]   # the last block is padded
assert le == total and 0 < ls < le
if no_intro:
    out = src[ls:le]; start, end = 0, le - ls
else:
    trim = ls % 14; out = src[trim:le]; start, end = ls - trim, le - trim
assert start % 14 == 0


def save(fn, x):
    with wave.open(str(D / fn), 'wb') as f:
        f.setnchannels(2); f.setsampwidth(2); f.setframerate(sr); f.writeframes(np.ascontiguousarray(x, '<i2').tobytes())


save(OUT + '.wav', out)
file = D / (OUT + '.brstm')
Brstm.from_wav(D / (OUT + '.wav'), loop_start=start, loop_end=end, block_samples=14336).save(file)
b = Brstm.open(file); assert b.loop_start == start and b.n_samples == end and b.is_looped
whole = b.decode(force=True)
assert np.array_equal(np.concatenate(list(Brstm.open(file).iter_decoded_blocks())), whole)
for pos in (max(start - 1, 0), start, start + 1, end - 1):
    fin = min(end, pos + 30000)
    assert np.array_equal(np.concatenate(list(Brstm.open(file).iter_decoded_blocks(pos, fin))), whole[pos:fin])
save(OUT + '-join-preview.wav', np.concatenate([whole[-4 * sr:], whole[start:start + 7 * sr]]))
seam = np.abs(out[-1].astype(float) - out[start].astype(float))           # last sample -> loop start
natural = np.abs(np.diff(out.astype(float), axis=0)).mean(0)               # typical adjacent-sample change
report = dict(source=AST.name, no_intro=no_intro, sample_rate=sr, loop_start_sample=start, loop_end_sample=end,
              seconds=end / sr, loop_seconds=(end - start) / sr, seam_jump=seam.tolist(), typical_step=natural.tolist(),
              brstm_bytes=file.stat().st_size, sha256=hashlib.sha256(file.read_bytes()).hexdigest())
(D / (OUT + '-validation.json')).write_text(json.dumps(report, indent=2)); print(json.dumps(report, indent=2))
