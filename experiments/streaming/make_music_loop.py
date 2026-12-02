"""Preserve nearly the full song, remove terminal fade, create an aligned loop."""
import os
import sys
sys.dont_write_bytecode=True
from pathlib import Path
import numpy as np,wave,json,hashlib
R=Path(__file__).resolve().parents[2];D=R/'experiments/streaming';W=Path(os.environ.get('MKWII_HELPERS', str(Path(__file__).resolve().parents[2] / 'private-inputs/helpers')))
sys.path[:0]=[str(W/'audio_vendor'),str(W/'research-pysar')]
from pysar.core.format.rstm.brstm import Brstm
with wave.open(str(D/'wifi-stereo-32000.wav')) as f:
 sr=f.getframerate();src=np.frombuffer(f.readframes(f.getnframes()),'<i2').reshape(-1,2).astype(np.float64)
# Estimate phrase displacement from waveform correlation around the strongest
# early/late match found in the initial analysis; refine to native sample resolution.
end_ref=round(152.125*sr); start_ref=round(2.5695*sr);half=sr//2
ref=src[end_ref-half:end_ref+half].mean(1);early=src[start_ref-half-512:start_ref+half+512].mean(1)
n=1<<(len(early)+len(ref)-1).bit_length();c=np.fft.irfft(np.fft.rfft(early,n)*np.conj(np.fft.rfft(ref,n)),n)[:1025]
i=int(np.argmax(c));delta=end_ref-(start_ref-512+i)
width=int(.65*sr);candidates=[]
for end in range(int(154*sr),int(156.9*sr),128):
 start=end-delta
 if start<width:continue
 a=src[end-width:end];b=src[start-width:start]
 ra=np.sqrt(np.mean(a*a));rb=np.sqrt(np.mean(b*b))
 corr=np.sum(a*b)/np.sqrt(np.sum(a*a)*np.sum(b*b)+1e-20)
 mismatch=abs(20*np.log10((ra+1)/(rb+1)))
 score=float(corr-.10*mismatch+.025*(end/sr-154))
 candidates.append((score,end,start,float(corr),float(mismatch)))
score,end,start,corr,mismatch=max(candidates)
# ADPCM frame-aligned loop start; shift end identically to retain musical displacement.
shift=start%14;start-=shift;end-=shift
out=src[:end].copy();t=(np.arange(width)+.5)/width;weight=.5-.5*np.cos(np.pi*t)
a=src[end-width:end];b=src[start-width:start]
out[-width:]=a*(1-weight[:,None])+b*weight[:,None]
out=np.clip(np.rint(out),-32768,32767).astype('<i2')
def save(name,pcm):
 with wave.open(str(D/name),'wb') as f:f.setnchannels(2);f.setsampwidth(2);f.setframerate(sr);f.writeframes(pcm.astype('<i2').tobytes())
# Remove the measured quiet lead-in while keeping the repeated phrase intact.
# Align to a DSP frame so both loop positions retain their frame alignment.
lead_in_trim = (round(0.88 * sr) // 14) * 14
assert 0 < lead_in_trim < start < end
out = out[lead_in_trim:]
start -= lead_in_trim
end -= lead_in_trim
save('wifi-full-no-fade-loop.wav',out)
# A short audition covers the end, restart and subsequent phrase.
preview=np.concatenate([out[-4*sr:],out[start:start+7*sr]])
save('loop-join-preview.wav',preview)
stream=Brstm.from_wav(D/'wifi-full-no-fade-loop.wav',loop_start=start,loop_end=end,block_samples=14336)
file=D/'wifi-full-no-fade-loop.brstm';stream.save(file)
b=Brstm.open(file);assert b.loop_start==start and b.n_samples==end and b.is_looped
whole=b.decode(force=True)
assert np.array_equal(np.concatenate(list(Brstm.open(file).iter_decoded_blocks())),whole)
for pos in (start-1,start,start+1,end-1):
 pos=max(pos,0);finish=min(end,pos+30000)
 assert np.array_equal(np.concatenate(list(Brstm.open(file).iter_decoded_blocks(pos,finish))),whole[pos:finish])
save('loop-join-decoded-preview.wav',np.concatenate([whole[-4*sr:],whole[start:start+7*sr]]))
# Measure seam against the incoming phrase's natural adjacent-sample change.
jump=(out[-1].astype(float)-out[start].astype(float));natural=src[lead_in_trim+start-1]-src[lead_in_trim+start]
report={'sample_rate':sr,'channels':2,'original_seconds':len(src)/sr,'first_pass_seconds':end/sr,
 'lead_in_trim_samples':lead_in_trim,'lead_in_trim_seconds':lead_in_trim/sr, 'loop_start_seconds':start/sr,'repeat_seconds':(end-start)/sr,'crossfade_seconds':width/sr,
 'loop_start_sample':start,'loop_end_sample':end,'source_region_correlation':corr,
 'source_region_level_difference_db':mismatch,'seam_jump_pcm':jump.tolist(),'natural_incoming_jump_pcm':natural.tolist(),
 'all_blocks_decode_exact':True,'fresh_seek_checks':4,'stream_sha256':hashlib.sha256(file.read_bytes()).hexdigest(),
 'runtime_loop_verified':False,'audition_pending':True}
(D/'no-fade-loop-validation.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
