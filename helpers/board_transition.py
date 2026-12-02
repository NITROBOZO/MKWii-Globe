"""Anchor channel mask wallpaper vertically during message-board motion."""
import struct

def fix_board_transition(animation):
 assert animation[:4]==b'RLAN'
 hsize,nsections=struct.unpack_from('>HH',animation,12);p=hsize;sections=[];changed=0
 for _ in range(nsections):
  size=struct.unpack_from('>I',animation,p+4)[0];sec=animation[p:p+size];p+=size
  if sec[:4]!=b'pai1':sections.append(sec);continue
  count,table=struct.unpack_from('>HI',sec,14)
  offsets=list(struct.unpack_from('>'+str(count)+'I',sec,table))
  entries=[sec[a:b] for a,b in zip(offsets,offsets[1:]+[len(sec)])]
  source=next(e for e in entries if e[:20].split(b'\0')[0]==b'N_Ch')
  assert source[20]==1
  tag=struct.unpack_from('>I',source,24)[0];assert source[tag:tag+4]==b'RLPA' and source[tag+4]==1
  node=tag+struct.unpack_from('>I',source,tag+8)[0]
  assert source[node:node+3]==bytes([0,1,2])
  keys=struct.unpack_from('>H',source,node+4)[0];keyoff=struct.unpack_from('>I',source,node+8)[0]
  vertical=bytearray(source[node:node+keyoff+keys*12]);vertical[0]=1
  for i in range(keys):
   q=keyoff+i*12;frame,y,slope=struct.unpack_from('>fff',vertical,q)
   struct.pack_into('>fff',vertical,q,frame,-(y+30)/456,-slope/456)
  for i,e in enumerate(entries):
   name=e[:20].split(b'\0')[0]
   if name not in {f'Picture_{j:02}'.encode() for j in range(5)}:continue
   assert e[20:22]==bytes([1,1]);t=struct.unpack_from('>I',e,24)[0]
   assert e[t:t+5]==b'RLTS\x01'
   s=t+struct.unpack_from('>I',e,t+8)[0];assert e[s:s+3]==bytes([1,0,2])
   n=struct.unpack_from('>H',e,s+4)[0];k=struct.unpack_from('>I',e,s+8)[0]
   horizontal=e[s:s+k+n*12]
   newtag=b'RLTS'+bytes([2,0,0,0])+struct.pack('>II',16,16+len(horizontal))+horizontal+vertical
   entries[i]=e[:24]+struct.pack('>I',28)+newtag;changed+=1
  hdr=bytearray(sec[:table]);position=table+4*len(entries);tab=bytearray()
  for e in entries:tab+=struct.pack('>I',position);position+=len(e)
  result=hdr+tab+b''.join(entries);struct.pack_into('>I',result,4,len(result));sections.append(result)
 assert changed==5
 result=bytearray(animation[:hsize])+b''.join(sections);struct.pack_into('>I',result,8,len(result))
 return bytes(result)

def verify_motion_curves(original,patched):
 def tracks(a,name):
  p=struct.unpack_from('>H',a,12)[0];n,t=struct.unpack_from('>HI',a,p+14)
  for o in struct.unpack_from('>'+str(n)+'I',a,p+t):
   e=p+o
   if a[e:e+20].split(b'\0')[0]!=name.encode():continue
   tag=e+struct.unpack_from('>I',a,e+24)[0];out={}
   for i in range(a[tag+4]):
    s=tag+struct.unpack_from('>I',a,tag+8+i*4)[0];n=struct.unpack_from('>H',a,s+4)[0];k=s+struct.unpack_from('>I',a,s+8)[0]
    out[a[s+1]]=[struct.unpack_from('>fff',a,k+12*j) for j in range(n)]
   return out
 def sample(keys,f):
  if f<=keys[0][0]:return keys[0][1]
  for (a,y,dy),(b,z,dz) in zip(keys,keys[1:]):
   if f<=b:
    t=(f-a)/(b-a);return (2*t**3-3*t*t+1)*y+(t**3-2*t*t+t)*(b-a)*dy+(-2*t**3+3*t*t)*z+(t**3-t*t)*(b-a)*dz
  return keys[-1][1]
 y=tracks(original,'N_Ch')[1];assert tracks(patched,'N_Ch')[1]==y
 maximum=0
 for i in range(5):
  name=f'Picture_{i:02}';before=tracks(original,name);after=tracks(patched,name);assert before[0]==after[0]
  for q in range(2401):
   f=q/20;error=abs(sample(after[1],f)+(sample(y,f)+30)/456);maximum=max(maximum,error)
   assert error<1e-6,(name,f,error)
 return {'modified_materials':5,'curve_samples_per_material':2401,'max_normalized_uv_error':maximum,'horizontal_scroll_unchanged':True,'channel_motion_unchanged':True}

def fix_board_pan(layout,animation):
 """Keep the wallpaper fixed while dates/messages use their normal slide."""
 l=bytearray(layout);p=struct.unpack_from('>H',l,12)[0];panes=0
 for _ in range(struct.unpack_from('>H',l,14)[0]):
  size=struct.unpack_from('>I',l,p+4)[0]
  if l[p:p+4]==b'pic1' and l[p+12:p+28].split(b'\0')[0] in (b'TopBack_a',b'TopBack_b',b'TopBack_c'):
   x=struct.unpack_from('>f',l,p+0x24)[0]/608
   struct.pack_into('>8f',l,p+0x60,x,0,x+1,0,x,1,x+1,1);panes+=1
  p+=size
 assert panes==3
 hsize,nsections=struct.unpack_from('>HH',animation,12);p=hsize;sections=[];changed=0
 for _ in range(nsections):
  size=struct.unpack_from('>I',animation,p+4)[0];sec=animation[p:p+size];p+=size
  if sec[:4]!=b'pai1':sections.append(sec);continue
  count,table=struct.unpack_from('>HI',sec,14);offsets=list(struct.unpack_from('>'+str(count)+'I',sec,table))
  entries=[sec[a:b] for a,b in zip(offsets,offsets[1:]+[len(sec)])]
  source=next(e for e in entries if e[:20].split(b'\0')[0]==b'N_TopBack')
  assert source[20]==1
  t=struct.unpack_from('>I',source,24)[0];assert source[t:t+5]==b'RLPA\x01'
  s=t+struct.unpack_from('>I',source,t+8)[0];assert source[s:s+3]==bytes([0,0,2])
  n=struct.unpack_from('>H',source,s+4)[0];k=struct.unpack_from('>I',source,s+8)[0]
  node=bytearray(source[s:s+k+n*12])
  for j in range(n):
   q=k+12*j;f,x,slope=struct.unpack_from('>fff',node,q)
   struct.pack_into('>fff',node,q,f,x/608,slope/608)
   assert abs(struct.unpack_from('>f',node,q+4)[0]-x/608)<1e-6
  for name in ['TopBack_a','TopBack_b','TopBack_c']:
   tag=b'RLTS'+bytes([1,0,0,0])+struct.pack('>I',12)+node
   entries.append(name.encode().ljust(20,b'\0')+bytes([1,1,0,0])+struct.pack('>I',28)+tag);changed+=1
  hdr=bytearray(sec[:table]);struct.pack_into('>H',hdr,14,len(entries));position=table+4*len(entries);tab=bytearray()
  for e in entries:tab+=struct.pack('>I',position);position+=len(e)
  result=hdr+tab+b''.join(entries);struct.pack_into('>I',result,4,len(result));sections.append(result)
 assert changed==3
 result=bytearray(animation[:hsize])+b''.join(sections);struct.pack_into('>I',result,8,len(result))
 return bytes(l),bytes(result),{'background_panels_anchored':3,'keys_per_panel':n,'date_and_message_motion_unchanged':True}
