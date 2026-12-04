from pathlib import Path
import sys,struct,json,math
import numpy as np
from PIL import Image
R=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(R/'experiments/mkw-globe'))
import gstar,smgluma
import extra_models
from luma import sample
class Data:
    def __init__(self):self.body=bytearray(512);self.offsets={}
    def add(self,name,data):
        self.body+=bytes(-len(self.body)%32)
        self.offsets[name]=len(self.body);self.body+=data
        return self.offsets[name]
def quant(value,scale):
    return int(np.clip(round(value*scale),-32768,32767))
def display(m,si,cluster=None,material=None):
    shape=m.shapes[si]
    P,N=m.arrays['pos'],m.arrays['nrm']
    centre=(P.min(0)+P.max(0))/2;extent=(P.max(0)-P.min(0)).max()
    triangles=shape['tris']
    if cluster:
        # Keep one representative per spatial cell within each material.
        cells={}
        for tri in triangles:
            for v in tri:
                key=tuple(np.round((P[v['pos']]-centre)/extent*cluster).astype(int))
                cells.setdefault(key,v)
        reduced=[];seen=set()
        for tri in triangles:
            keys=[tuple(np.round((P[v['pos']]-centre)/extent*cluster).astype(int)) for v in tri]
            if len(set(keys))<3:continue
            key=tuple(sorted(keys))
            if key in seen:continue
            seen.add(key);reduced.append([cells[k] for k in keys])
        triangles=reduced
    vertices=[];indices=[];unique={}
    for tri in triangles:
        for v in tri:
            pos=(P[v['pos']]-centre)/extent*1.72
            normal=N[v['nrm']];normal=normal/max(np.linalg.norm(normal),1e-12)
            color=m.arrays['clr0'][v['clr0']] if 'clr0' in v else np.asarray(material['matcolor'][0])/255
            uv=m.arrays['tex0'][v['tex0']] if 'tex0' in v else np.zeros(2)
            packed=struct.pack('>6h4B2h',*(quant(x,16384) for x in pos),*(quant(x,16384) for x in normal),
                            *(int(np.clip(round(x*255),0,255)) for x in color),*(quant(x,4096) for x in uv))
            if packed not in unique:
                unique[packed]=len(vertices)
                vertices.append(packed)
            indices.append(unique[packed])
    assert len(vertices)<65536
    # Direct quantized vertices avoid changing the menu's indexed array bases.
    raw=bytes([0x90|7])+struct.pack('>H',len(indices))
    raw+=b''.join(vertices[index] for index in indices)
    return raw+bytes(-len(raw)%32),len(triangles),b''

def build(gx,wii=False):
    # wii: regular Wii only, 7th live button = SMG ? Block (CoinBlock) on the message board's
    # 'Create message' button (my_TopBtn_e.tpl), which vWii does not have.
    # All function addresses originate from the verified per-menu SDK map.
    data=Data();h=[0]*32
    h[0]=0x4242544e;h[1]=1
    h[9]=data.add('left_image',bytes(96*96*4))
    h[10]=data.add('right_image',bytes(96*96*4))
    extra_images=[data.add('extra_image'+str(i),bytes(96*96*4)) for i in range(5 if wii else 4)]
    h[11]=data.add('trig',b''.join(struct.pack('>2f',math.sin(i*2*math.pi/256),math.cos(i*2*math.pi/256)) for i in range(256)))
    # GX orthographic projection and texture coordinate matrices.
    projection=[2/96,0,0,-1,0,-2/96,0,1,0,0,-1,-.5,0,0,0,1]
    proj=data.add('projection',struct.pack('>16f',*projection))
    ident=data.add('identity',struct.pack('>12f',1,0,0,0,0,1,0,0,0,0,1,0))
    def pointer(off):return 0xa0000000|off
    def script(calls):
        raw=b''
        for name,*args in calls:
            assert name in gx and len(args)<=8
            raw+=struct.pack('>2I',len(args),gx[name])+struct.pack('>'+str(len(args))+'I',*(x&0xffffffff for x in args))
        return raw
    common=[('GXLoadTexMtxImm',pointer(ident),60,1),('GXLoadPosMtxImm',pointer(ident),27),
       ('GXSetScissor',0,0,96,96),('GXSetProjection',pointer(proj),1),('GXSetCurrentMtx',27),
       ('GXClearVtxDesc',),('GXSetVtxDesc',9,1),('GXSetVtxDesc',11,1),('GXSetVtxDesc',13,1),('GXSetVtxDesc',14,1),('GXSetVtxDesc',15,1),
       ('GXSetVtxAttrFmt',7,9,0,3,4),('GXSetVtxAttrFmt',7,11,1,5,0),
       ('GXSetVtxAttrFmt',7,13,1,3,13),('GXSetVtxAttrFmt',7,14,1,3,13),('GXSetVtxAttrFmt',7,15,1,3,13),
       ('GXSetNumIndStages',0),('GXSetZMode',0,7,0),('GXSetBlendMode',0,1,0,0),
       ('GXSetAlphaCompare',7,0,0,7,0),('GXSetCullMode',0),('GXSetColorUpdate',1),('GXSetAlphaUpdate',1),
       ('GXSetNumChans',1),('GXSetChanCtrl',4,0,0,1,0,0,2)]
    model_descriptors=[]
    descriptor_tables=[];max_unique=0;max_triangles=0
    init=[];draws=[];counts={}
    luma=smgluma.load()
    medal=extra_models.load('smg2','TicoCoin')
    # TicoCoin stores matching front/back geometry in the same shapes.
    # Split by side without changing vertices, normals, textures or materials,
    # so the painter renderer can place the far decoration behind the coin.
    medal_m,medal_mats,_=medal
    medal_shapes=[]
    medal_materials={}
    for si,mi in gstar.j3d.hierarchy(medal_m):
        if 'Empty' in medal_mats[mi]['name']:continue
        buckets=[[],[]]
        for tri in medal_m.shapes[si]['tris']:
            z=sum(medal_m.arrays['pos'][v['pos']][2] for v in tri)
            buckets[int(z>=0)].append(tri)
        for side,triangles in enumerate(buckets):
            if not triangles:continue
            shape=dict(medal_m.shapes[si]);shape['tris']=triangles
            index=len(medal_m.shapes);medal_m.shapes.append(shape)
            medal_shapes.append(index);medal_materials[index]=mi
    blue=extra_models.load('smg','BlueChip')
    orange=extra_models.load('smg','YellowChip')
    for model,direction in ((blue,1),(orange,-1)):
        m=model[0]
        rot=np.array([[0,-direction,0],[direction,0,0],[0,0,1]])
        m.arrays['pos']=m.arrays['pos']@rot.T
        m.arrays['nrm']=m.arrays['nrm']@rot.T
    models=(('star',gstar.load(),(1,2)),('luma',luma,(0,1)),
            ('cyan',extra_models.cyan(luma),(0,1)),
            ('medal',medal,tuple(medal_shapes)),
            ('blue',blue,(0,)),('orange',orange,(0,)))
    if wii:
        # SMG coin ? Block: opaque body with bevels/rivets + raised ? marks, no joints.
        # Rejected: Spring Mushroom (alpha-tested eye decals), Bullet Bill (arms posed by animation),
        # ItemBlock (plain 44-triangle cube, looks flat).
        # Rest pose is the squashed 'hit' shape (joint scale 1.24/0.72/1.24); wait.bck makes it a cube.
        block=extra_models.load('smg','CoinBlock',pose='wait.bck')
        bm=block[0];h0=dict(gstar.j3d.hierarchy(bm));P=bm.arrays['pos']
        # Body: the rivets are the end caps of rods running straight through the block. In game the
        # depth buffer hides the rods; here (painter's order) they streak over the faces, so drop
        # them (long thin slivers). Recolour the caps (small, texture centre = grey ball): the
        # material computes (tex*vtx+C0)*4, which tints them mint; choose vertex colours giving
        # neutral silver-white for the ball's mid grey (0.65).
        c0=np.array(block[1][h0[0]]['tevcolor'][0][:3])/255
        silver=np.append(np.clip((0.2275-c0)/0.65,0,1),1.0)
        bm.arrays['clr0']=np.vstack([bm.arrays['clr0'],silver]);silver_i=len(bm.arrays['clr0'])-1
        U=bm.arrays['tex0'];kept=[];rods=caps=0
        for t in bm.shapes[0]['tris']:
            p=np.array([P[v['pos']] for v in t]);edges=[np.linalg.norm(p[k]-p[k-1]) for k in range(3)]
            area=np.linalg.norm(np.cross(p[1]-p[0],p[2]-p[0]))/2
            if max(edges)>100 and area<0.03*max(edges)**2:rods+=1;continue
            if area<30 and all(np.hypot(*(U[v['tex0']]-0.5))<0.3 for v in t):
                for v in t:v['clr0']=silver_i
                caps+=1
            kept.append(t)
        assert (rods,caps)==(192,192),(rods,caps)
        # The baked lighting makes the +-x sides darker than +-z: on a spinning button that reads as
        # uneven faces. Give each +-x vertex the colour of the same spot on the +-z side (rotated
        # 90 degrees about the vertical axis; the block is symmetric).
        N=bm.arrays['nrm'];Pb=P[[v['pos'] for t in kept for v in t]];centre=(Pb.min(0)+Pb.max(0))/2
        src=[(P[v['pos']]-centre,N[v['nrm']],v['clr0']) for t in kept for v in t
             if abs(N[v['nrm']][2])>abs(N[v['nrm']][0]) and v['clr0']!=silver_i]
        # Match position and normal (bevels and panels share edge positions).
        sp=np.array([[q[0],q[1],abs(q[2]),30*n[0],30*n[1],30*abs(n[2])] for q,n,_ in src]);sc=[c for _,_,c in src]
        from collections import Counter
        pairs=Counter();pending=[]
        for t in kept:
            for v in t:
                n=N[v['nrm']];q=P[v['pos']]-centre
                if abs(n[0])<=abs(n[2]) or v['clr0']==silver_i:continue
                d=np.linalg.norm(sp-[q[2],q[1],abs(q[0]),30*n[2],30*n[1],30*abs(n[0])],axis=1);k=int(d.argmin())
                if d[k]<=3:pairs[(v['clr0'],sc[k])]+=1;v['clr0']=sc[k]
                else:pending.append(v)
        # Unmatched: the vertical corner bevels and corner pieces, shared by an x and a z side and
        # already the same colour at all four corners: leave them.
        assert sum(pairs.values())>150,(sum(pairs.values()),len(pending))
        # The top panel is baked dimmer than the sides: use the side panels' colour.
        panel=Counter(v['clr0'] for t in kept for v in t if abs(N[v['nrm']][2])>0.9 and v['clr0']!=silver_i).most_common(1)[0][0]
        for t in kept:
            for v in t:
                if N[v['nrm']][1]>0.9:v['clr0']=panel
        bm.shapes[0]=dict(bm.shapes[0],tris=kept)
        # Split the ? marks (shape 1, on the 4 sides) into one part per side: parts sort by depth
        # with their own face, and the small parts fit the Grand Star's spare output space.
        sides={}
        for t in bm.shapes[1]['tris']:
            c=np.mean([P[v['pos']] for v in t],0)
            key=(0,np.sign(c[0])) if abs(c[0])>abs(c[2]) else (2,np.sign(c[2]))
            sides.setdefault(key,[]).append(t)
        shapes=[bm.shapes[0]]+[dict(bm.shapes[1],tris=sides[k]) for k in sorted(sides)]
        bm.shape_material={0:h0[0],**{i:h0[1] for i in range(1,len(shapes))}}
        bm.shapes=shapes
        models+=(('block',block,tuple(range(len(shapes)))),)
    # The cyan Luma (message board) is the yellow Luma (channel menu) with other TEV colours, and the two
    # are never active in the same mask (0x33 vs 0x7c in buttons.c), so never drawn in the same frame:
    # share geometry, textures and the output display list; only the draw script (colours) differs.
    SHARE={'cyan':'luma'};shared_tex={};shared_geo={}
    # Output display lists of the ? Block (message board only) live inside the Grand Star's (channel
    # menu only) where they fit: never drawn in the same frame. buttons.c rewrites each list's header and
    # padding before every use, so the other model's leftovers are never parsed as GPU commands.
    OUTPUT_POOL={'block':'star'};pool={};pooled={}
    # buttons.c desc[30]: 1 tilt, 2 drop far-side triangles (only for relief, never a closed body), 4 shade.
    SOLID={('block','Question_Mat_v'):3,('block',None):1}   # no 4: CoinBlock's lighting is baked into vertex colours (TEV x4/x2)
    for mi,(name,model,shapes) in enumerate(models):
        m,mats,tex=model
        texture_objects=shared_tex.get(SHARE.get(name),{})
        for ti,t in enumerate(m.textures if name not in SHARE else ()):
            # Preserve the source texture payload and wrapping, with a normal linear filter.
            w,hgt,fmt=t['w'],t['h'],t['fmt']
            tw, th, block = {0:(8,8,32),1:(8,4,32),2:(8,4,32),3:(4,4,32),4:(4,4,32),5:(4,4,32),6:(4,4,64),14:(8,8,32)}[fmt]
            size=((w+tw-1)//tw)*((hgt+th-1)//th)*block
            assert fmt in (0,1,2,3,4,5,6,14),(name,t)
            pixels=data.add(f'{name}_tex{ti}',m.d[t['data']:t['data']+size])
            obj=data.add(f'{name}_obj{ti}',bytes(32))
            texture_objects[ti]=obj
            init += [('GXInitTexObj',pointer(obj),pointer(pixels),w,hgt,fmt,*t['wrap'],0),
                     ('GXInitTexObjLOD',pointer(obj),1,1,0,0,0)]
        shared_tex[name]=texture_objects
        draw=[]; mesh_descriptors=[]
        s2m=medal_materials if name=='medal' else getattr(m,'shape_material',None) or dict(gstar.j3d.hierarchy(m))
        for si in shapes:
            draw=list(common)
            mat=mats[s2m[si]]
            dl,ntri,vertices=display(m,si,(16 if si==1 else 32) if name=='star' else None,material=mat)
            counts[f'{name}_{si}']=ntri
            nv=struct.unpack_from('>H',dl,1)[0]
            records=[dl[3+i*20:3+(i+1)*20] for i in range(nv)]
            unique=list(dict.fromkeys(records)); lookup={r:i for i,r in enumerate(unique)}
            if name in SHARE:
                source,source_indices,output,centroid,same=shared_geo[(SHARE[name],si)]
                assert same==b''.join(records),(name,si,'shared geometry differs')
            else:
                source=data.add(f'{name}_source{si}',b''.join(unique))
                source_indices=data.add(f'{name}_indices{si}',struct.pack('>'+str(nv)+'H',*(lookup[r] for r in records)))
                # Leading FIFO no-ops put the first vertex on an aligned address.
                dlsize=(32+nv*20+31)//32*32
                # First fit into the donor's output lists; otherwise an own list.
                regions=pool.get(OUTPUT_POOL.get(name),[])
                fit=next((r for r in regions if r[1]-r[0]>=dlsize),None)
                if fit:
                    output=fit[0];fit[0]+=dlsize;pooled[name]=pooled.get(name,0)+1
                else:
                    output=data.add(f'{name}_mesh{si}',(bytes(29)+bytes([0x97])+struct.pack('>H',nv)+bytes(nv*20)).ljust(dlsize,b'\0'))
                    if name in OUTPUT_POOL.values():pool.setdefault(name,[]).append([output,output+dlsize])
                centres=[]
                for t in range(nv//3):
                    pts=[struct.unpack_from('>3h',records[t*3+k]) for k in range(3)]
                    centres.append(struct.pack('>3f',*(sum(p[c] for p in pts)/3 for c in range(3))))
                centroid=data.add(f'{name}_centres{si}',b''.join(centres))
                shared_geo[(name,si)]=(source,source_indices,output,centroid,b''.join(records))
            max_unique=max(max_unique,len(unique))
            dl_off=output
            scratch=0;max_triangles=max(max_triangles,nv//3)
            gens=mat['texgens']
            assert len(gens)<=3,(name,si,gens)
            modes=[];coeff=[]
            draw += [('GXSetNumTexGens',len(gens))]
            for ti in range(3):
                environment=ti<len(gens) and (name in ('star','blue','orange') or gens[ti][1]<4)
                modes.append(int(environment))
                tm=mat['texmtx'][ti] if environment else dict(scale=(1,1),trans=(0,0))
                sx,sy=tm['scale'];tx,ty=tm['trans']
                coeff += [.5*sx,-.5*sy,.5+tx,.5+ty]
                if ti<len(gens):draw += [('GXSetTexCoordGen2',ti,1,4+ti,60,0,125)]

            for ti,index in enumerate(mat['tex']):
                draw.append(('GXLoadTexObj',pointer(texture_objects[index]),ti))
            # J3D's material colors are signed TEV constants.
            for ri,col in enumerate(mat['tevcolor']):
                off=data.add(f'{name}_tev{si}_{ri}',struct.pack('>4h',*col))
                draw.append(('GXSetTevColorS10',(1,2,3,0)[ri],pointer(off)))
            for ri,col in enumerate(mat['kcolor']):
                off=data.add(f'{name}_konst{si}_{ri}',bytes(col))
                draw.append(('GXSetTevKColor',ri,pointer(off)))
            stages=mat['stages']
            draw.append(('GXSetNumTevStages',len(stages)))
            for stage,st in enumerate(stages):
                coord,texture,channel=st['order'];ci,op,bias,scale,clamp,dest=st['color']
                ai,aop,abias,ascale,aclamp,adest=st['alpha']
                draw += [('GXSetTevDirect',stage),('GXSetTevSwapMode',stage,0,0),
                         ('GXSetTevOrder',stage,coord,texture,channel),
                         ('GXSetTevKColorSel',stage,st['kcsel']),('GXSetTevKAlphaSel',stage,st['kasel']),
                         ('GXSetTevColorIn',stage,*(gstar.j3d.CIN.index(x) for x in ci)),
                         ('GXSetTevColorOp',stage,op,bias,scale,clamp,dest)]
                if stage==len(stages)-1:
                    # Model surfaces are opaque; alpha outside the mesh is cleared separately.
                    draw += [('GXSetTevAlphaIn',stage,7,7,7,6),('GXSetTevKAlphaSel',stage,0),('GXSetTevAlphaOp',stage,0,0,0,1,0)]
                else:
                    draw += [('GXSetTevAlphaIn',stage,*(gstar.j3d.AIN.index(x) for x in ai)),('GXSetTevAlphaOp',stage,aop,abias,ascale,aclamp,adest)]
            draw.append(('GXCallDisplayList',pointer(dl_off),(32+nv*20+31)//32*32))
            mesh_script=script(draw)
            mesh_off=data.add(f'{name}_draw_mesh{si}',mesh_script)
            points=np.array([struct.unpack_from('>3h',r) for r in unique],float)
            centre=(points.min(0)+points.max(0))/2
            mesh_descriptors.append(struct.pack('>9I12f6I3f2I',
                source,nv,output,(32+nv*20+31)//32*32,scratch,*modes,source_indices,*coeff,
                len(unique),centroid,0,mesh_off,len(mesh_script),mat['cull'],*centre,
                SOLID.get((name,mat['name']),SOLID.get((name,None),0)),0))
        mesh_table=data.add(name+'_meshes',b''.join(mesh_descriptors))
        descriptor_tables.append((mesh_table,len(mesh_descriptors)))
        model_descriptors.append(struct.pack('>2I',mesh_table,len(mesh_descriptors)))
        off=data.add(name+'_draw',script(draw));draws.append((off,len(script(draw))))
    init_off=data.add('init',script(init))
    projected=data.add('projected_unique_vertices',bytes(max_unique*20))
    shared_sort=data.add('shared_sort',bytes(max_triangles*8))
    for table,count in descriptor_tables:
        for i in range(count):
            struct.pack_into('>I',data.body,table+i*128+23*4,projected)
            struct.pack_into('>I',data.body,table+i*128+4*4,shared_sort)
    h[22]=data.add('model_descriptors',b''.join(model_descriptors))
    h[2]=len(data.body);h[3]=init_off;h[4]=len(script(init))
    h[5],h[6]=draws[0];h[7],h[8]=draws[1]
    h[28]=data.add('extra_models',b''.join(struct.pack('>3I',image,*draw) for image,draw in zip(extra_images,draws[2:])))
    h[29]=len(models)
    h[31]=data.add('restore_nops',bytes(32))
    h[2]=len(data.body)
    data.body[:128]=struct.pack('>32I',*h)
    return bytes(data.body),counts
