"""Blender (background) script: weld + collapse-decimate a baked npz, keeping face-corner colours.
usage: blender -b --factory-startup --python decimate_blender.py -- in.npz out.npz target_triangles"""
import sys
import numpy as np
import bpy

argv = sys.argv[sys.argv.index('--') + 1:]
src, dst, target = argv[0], argv[1], int(argv[2])
d = np.load(src); P = d['P'].astype(np.float64); C = d['C'].astype(np.float64)
flat = P.reshape(-1, 3)
key = np.round(flat * 2).astype(np.int64)                     # weld at 0.5 game units
uniq, inv = np.unique(key, axis=0, return_inverse=True)
inv = inv.reshape(-1)
verts = np.zeros((len(uniq), 3)); cnt = np.zeros(len(uniq))
np.add.at(verts, inv, flat); np.add.at(cnt, inv, 1); verts /= cnt[:, None]
faces = inv.reshape(-1, 3)
ok = (faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])
faces = faces[ok]; C = C[ok]
# drop exact duplicate faces
srt = np.sort(faces, 1); _, first = np.unique(srt, axis=0, return_index=True); first.sort()
faces = faces[first]; C = C[first]
print('welded', len(verts), 'verts', len(faces), 'faces')

me = bpy.data.meshes.new('obs'); me.from_pydata(verts.tolist(), [], faces.tolist()); me.update()
col = me.color_attributes.new('Col', 'FLOAT_COLOR', 'CORNER')
rgba = np.concatenate([C.reshape(-1, 3), np.ones((len(faces) * 3, 1))], 1)
col.data.foreach_set('color', rgba.astype(np.float32).ravel())
ob = bpy.data.objects.new('obs', me); bpy.context.scene.collection.objects.link(ob)
mod = ob.modifiers.new('dec', 'DECIMATE'); mod.decimate_type = 'COLLAPSE'
mod.ratio = min(1.0, target / len(faces)); mod.use_collapse_triangulate = True
dg = bpy.context.evaluated_depsgraph_get(); ev = ob.evaluated_get(dg); m2 = ev.to_mesh()
m2.calc_loop_triangles()
nt = len(m2.loop_triangles)
tri_loops = np.zeros(nt * 3, np.int64); m2.loop_triangles.foreach_get('loops', tri_loops)
tri_verts = np.zeros(nt * 3, np.int64); m2.loop_triangles.foreach_get('vertices', tri_verts)
co = np.zeros(len(m2.vertices) * 3); m2.vertices.foreach_get('co', co); co = co.reshape(-1, 3)
c2 = m2.color_attributes['Col']; lc = np.zeros(len(c2.data) * 4, np.float32); c2.data.foreach_get('color', lc); lc = lc.reshape(-1, 4)
np.savez_compressed(dst, P=co[tri_verts].reshape(nt, 3, 3).astype(np.float32), C=lc[tri_loops, :3].reshape(nt, 3, 3), V=co.astype(np.float32),
                    F=tri_verts.reshape(nt, 3))
print('decimated', nt, 'triangles', len(co), 'vertices ->', dst)
