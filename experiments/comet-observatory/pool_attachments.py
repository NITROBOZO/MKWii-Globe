"""Bake separately held J3D props onto named joints of a posed carousel model."""
import copy
import struct
import numpy as np


def append(entry, model, world, materials, parts, meta, unpack, j3d, animations, posed):
    if not entry or not entry.attachments:
        return
    section = model.sec['JNT1']
    names = animations.names(model.d, section + struct.unpack_from('>I', model.d, section+20)[0])
    joints = dict(zip(names, world))
    for number, attachment in enumerate(entry.attachments):
        assert attachment.joint in joints, (entry.name, attachment.joint)
        files = unpack(attachment.archive.read_bytes())
        raw = next(v for k,v in files.items() if k.lower().endswith(('.bdl','.bmd')))
        if attachment.bck:
            raw = posed(raw, next(v for k,v in files.items() if k.lower()==attachment.bck.lower()))
        prop = j3d.J3D(raw)
        prop_materials = copy.deepcopy(j3d.materials(prop))
        if attachment.colour_frame is not None:
            data = next(v for k,v in files.items() if k.lower().endswith('.bpk'))
            o = 0x20
            assert data[o:o+4] == b'PAK1'
            count = struct.unpack_from('>H', data, o+14)[0]
            sizes = struct.unpack_from('>4H', data, o+16)
            table, remap, strings, *offsets = struct.unpack_from('>7I',data,o+24)
            materials_by_name = {m['name']:m for m in prop_materials}
            colour_names = animations.names(data,o+strings)
            values = [struct.unpack_from('>'+str(n)+'h',data,o+at) for n,at in zip(sizes,offsets)]
            for i in range(count):
                tracks = [animations.track(values[c],*struct.unpack_from('>3H',data,o+table+24*i+6*c)) for c in range(4)]
                colour = tuple(int(np.clip(round(track(attachment.colour_frame)),0,255)) for track in tracks)
                materials_by_name[colour_names[i]]['matcolor'][0] = colour
        texture_base, data_base = len(model.textures), len(model.d)
        model.d += prop.d
        for texture in prop.textures:
            texture = dict(texture); texture['data'] += data_base
            model.textures.append(texture)
        material_base = len(materials)
        for material in prop_materials:
            material['name'] = f'held{number}/{material["name"]}'
            material['tex'] = [index+texture_base for index in material['tex']]
            materials.append(material)
        hierarchy = dict(j3d.hierarchy(prop))
        prop_world,_ = j3d.joints(prop)
        matrices = j3d.draw_matrices(prop,prop_world)
        tables = j3d.shape_vertex_matrices(prop)
        for si,shape in enumerate(prop.shapes):
            source_material = prop_materials[hierarchy[si]]
            if (source_material['name'].endswith('/Rosettaind_May_v') and
                    any(prop.textures[index]['name'] == 'IndDummy'
                        for index in [t-texture_base for t in source_material['tex']])):
                # The game replaces IndDummy with a screen capture for the
                # refractive star centre. The carousel has no such capture:
                # leave its centre transparent instead of drawing dummy black.
                continue
            mi = material_base + hierarchy[si]
            target = parts.setdefault(mi,[]); target_meta = meta.setdefault(mi,[])
            for triangle in shape['tris']:
                for vertex in triangle:
                    matrix = joints[attachment.joint] @ matrices[tables[si][vertex['pkt']][vertex.get('pnmtx',0)//3]]
                    position = (matrix @ np.append(prop.arrays['pos'][vertex['pos']],1))[:3]
                    normal = np.linalg.inv(matrix[:3,:3]).T @ prop.arrays['nrm'][vertex['nrm']]
                    normal /= max(np.linalg.norm(normal),1e-9)
                    colour = prop.arrays['clr0'][vertex['clr0']] if 'clr0' in vertex else np.ones(4)
                    uv = prop.arrays['tex0'][vertex['tex0']] if 'tex0' in vertex else np.zeros(2)
                    target.append((position,normal,colour,uv)); target_meta.append((si,0))
