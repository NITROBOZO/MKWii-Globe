"""Local Galaxy model inputs for the extra menu buttons."""
from pathlib import Path
import struct,sys,copy
import numpy as np
R=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(R/'experiments/mkw-globe/tools'))
import j3d

def unpack(d):
    if d[:4]==b'Yaz0':
        n=struct.unpack_from('>I',d,4)[0];out=bytearray();p=16
        while len(out)<n:
            code=d[p];p+=1
            for bit in range(7,-1,-1):
                if len(out)>=n:break
                if code&(1<<bit):out.append(d[p]);p+=1
                else:
                    a,b=d[p:p+2];p+=2;dist=((a&15)<<8|b)+1;count=a>>4
                    if count==0:count=d[p]+18;p+=1
                    else:count+=2
                    for _ in range(count):out.append(out[-dist])
        d=bytes(out)
    assert d[:4]==b'RARC'
    data=32+struct.unpack_from('>I',d,12)[0]
    count,entryoff=struct.unpack_from('>II',d,40);entryoff+=32
    strings=32+struct.unpack_from('>I',d,52)[0]
    out={}
    for i in range(count):
        e=entryoff+i*20;flags,name,off,n=struct.unpack_from('>HHII',d,e+4)
        name=d[strings+name:].split(b'\0')[0].decode()
        if not flags&0x200:out[name]=d[data+off:data+off+n]
    return out

def posed(raw,bck):
    """Write frame 0 of a BCK (ANK1) animation into the model's JNT1 rest pose."""
    raw=bytearray(raw);b=bck;p=0x20;assert b[p:p+4]==b'ANK1'
    _,ascale,_,nj,sc,rc,tc=struct.unpack_from('>BBHHHHH',b,p+8);jo,so,ro,to=struct.unpack_from('>4I',b,p+0x14)
    S=struct.unpack_from(f'>{sc}f',b,p+so);Rt=struct.unpack_from(f'>{rc}h',b,p+ro);T=struct.unpack_from(f'>{tc}f',b,p+to)
    o=raw.find(b'JNT1');n=struct.unpack_from('>H',raw,o+8)[0];ent,remap=struct.unpack_from('>II',raw,o+12)
    assert nj==n,(nj,n)
    for j in range(n):
        q=o+ent+0x40*struct.unpack_from('>H',raw,o+remap+2*j)[0]
        comp=[struct.unpack_from('>3H',b,p+jo+j*54+k*6) for k in range(9)]
        first=lambda k,tab:tab[comp[k][1]] if comp[k][0]==1 else tab[comp[k][1]+1]
        for axis in range(3):
            struct.pack_into('>f',raw,q+4+4*axis,first(axis*3,S))
            r=first(axis*3+1,Rt)*(1<<ascale);r=(r+32768)%65536-32768
            struct.pack_into('>h',raw,q+16+2*axis,r)
            struct.pack_into('>f',raw,q+24+4*axis,first(axis*3+2,T))
    return bytes(raw)

def load(game,archive,pose=None):
    path=R/'inputs/buttons-extra'/game/'DATA/files/ObjectData'/(archive+'.arc')
    entries=unpack(path.read_bytes())
    raw=next(v for k,v in entries.items() if k.lower().endswith(('.bdl','.bmd')))
    if pose:raw=posed(raw,entries[pose])   # e.g. arms folded in the rest pose
    m=j3d.J3D(raw)
    world,_=j3d.joints(m);matrices=j3d.draw_matrices(m,world);tables=j3d.shape_vertex_matrices(m)
    P=[];N=[]
    for si,shape in enumerate(m.shapes):
        shape['tris']=[[dict(v) for v in tri] for tri in shape['tris']]
        for tri in shape['tris']:
            for v in tri:
                matrix=matrices[tables[si][v['pkt']][v.get('pnmtx',0)//3]]
                position=matrix@np.append(m.arrays['pos'][v['pos']],1)
                normal=np.linalg.inv(matrix[:3,:3]).T@m.arrays['nrm'][v['nrm']]
                v['pos']=v['nrm']=len(P);P.append(position[:3]);N.append(normal/max(np.linalg.norm(normal),1e-12))
    m.arrays['pos']=np.asarray(P);m.arrays['nrm']=np.asarray(N)
    return m,j3d.materials(m),{}

def cyan(model):
    m,mats,tex=copy.deepcopy(model)
    # Blue/cyan is frame 1 of Tico's original ColorChange.brk.
    # This animation changes C0, while C2 remains 821 in all three channels.
    for mat in mats:
        if mat['name'].startswith('Body'):
            mat['tevcolor'][0]=(-120,-16,12,-101)
    return m,mats,tex
