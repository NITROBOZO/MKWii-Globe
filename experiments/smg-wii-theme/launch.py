import sys,json,subprocess
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
import check_loader as check
variant=sys.argv[1]
report=json.loads((Path(__file__).parent/(variant+check.TAG)/'build.json').read_text())
user=check.prepare(check.PROFILE,report,False)
# Interactive runs: 2x native internal resolution (Dolphin's '720p' preset)
import configparser
gfx=Path(user)/'Config'/'GFX.ini';cfg=configparser.ConfigParser();cfg.optionxform=str
if gfx.exists():cfg.read(gfx,encoding='utf-8')
if not cfg.has_section('Settings'):cfg.add_section('Settings')
cfg.set('Settings','InternalResolution','2')
with open(gfx,'w',encoding='utf-8') as f:cfg.write(f)
proc=subprocess.Popen([str(check.DS.DOLPHIN),'-b','-u',str(user),'-n','0000000100000002'],creationflags=subprocess.CREATE_NO_WINDOW)
state={'variant':variant,'profile':check.PROFILE,'pid':proc.pid,'user':str(user)}
Path(__file__).with_name('active-test.json').write_text(json.dumps(state,indent=2))
print(json.dumps(state))
