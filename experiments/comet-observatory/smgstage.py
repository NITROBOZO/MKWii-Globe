"""Super Mario Galaxy stage reading: Yaz0, RARC (with folder paths) and JMap BCSV tables."""
import struct, sys
from pathlib import Path


def yaz0(d):
    if d[:4] != b'Yaz0': return d
    n = struct.unpack_from('>I', d, 4)[0]; out = bytearray(); p = 16
    while len(out) < n:
        code = d[p]; p += 1
        for bit in range(7, -1, -1):
            if len(out) >= n: break
            if code & (1 << bit): out.append(d[p]); p += 1
            else:
                a, b = d[p], d[p + 1]; p += 2; dist = ((a & 15) << 8 | b) + 1; cnt = a >> 4
                if cnt == 0: cnt = d[p] + 18; p += 1
                else: cnt += 2
                for _ in range(cnt): out.append(out[-dist])
    return bytes(out)


def rarc(d):
    """{ 'dir/sub/file': bytes } with original case."""
    d = yaz0(d); assert d[:4] == b'RARC'
    data = struct.unpack_from('>I', d, 0x0C)[0] + 0x20
    info = 0x20
    nnodes, node_off, nfiles, file_off, _, str_off = struct.unpack_from('>IIIIII', d, info)
    node_off += info; file_off += info; str_off += info
    name = lambda o: d[str_off + o:d.index(b'\0', str_off + o)].decode('latin-1')
    nodes = []
    for i in range(nnodes):
        typ, no, _, cnt, first = struct.unpack_from('>4sIHHI', d, node_off + 16 * i)
        nodes.append((name(no), cnt, first))
    out = {}
    def walk(ni, prefix):
        nm, cnt, first = nodes[ni]
        for j in range(cnt):
            fid, _, attr, no, off, size = struct.unpack_from('>HHBxHII', d, file_off + 20 * (first + j))
            fn = name(no)
            if fn in ('.', '..'): continue
            if attr & 0x02:                              # directory
                walk(off, prefix + fn + '/')
            else:
                out[prefix + fn] = d[data + off:data + off + size]
    walk(0, '')
    return out


def jhash(s):
    h = 0
    for c in s.encode():
        h = (h * 31 + c) & 0xFFFFFFFF
    return h


FIELDS = ['name', 'l_id', 'pos_x', 'pos_y', 'pos_z', 'dir_x', 'dir_y', 'dir_z', 'scale_x', 'scale_y', 'scale_z',
          'Obj_arg0', 'Obj_arg1', 'Obj_arg2', 'Obj_arg3', 'Obj_arg4', 'Obj_arg5', 'Obj_arg6', 'Obj_arg7',
          'MoveConditionType', 'RotateSpeed', 'RotateAngle', 'RotateAxis', 'RotateAccelType', 'RotateStopTime', 'RotateType',
          'ShadowType', 'SignMotionType', 'PressType', 'FarClip', 'ParentID', 'ShapeModelNo', 'CommonPath_ID', 'ClippingGroupId',
          'GroupId', 'DemoGroupId', 'MapParts_ID', 'Obj_ID', 'SW_APPEAR', 'SW_DEAD', 'SW_A', 'SW_B', 'SW_SLEEP', 'MessageId',
          'CameraSetId', 'CastId', 'ViewGroupId', 'SW_AWAKE', 'SW_PARAM', 'ParamScale', 'Priority', 'ZoneName',
          'ScenarioNo', 'ScenarioName', 'PowerStarId', 'Comet', 'LuigiModeTimer', 'Layer', 'FileName', 'Ver']


def bcsv(d):
    n, nf, data, size = struct.unpack_from('>IIII', d, 0)
    names = {jhash(f): f for f in FIELDS}
    fields = []
    for i in range(nf):
        h, mask, off, shift, typ = struct.unpack_from('>IIHBB', d, 16 + 12 * i)
        fields.append((names.get(h, f'#{h:08x}'), mask, off, shift, typ))
    strings = data + n * size
    rows = []
    for r in range(n):
        o = data + r * size; row = {}
        for nm, mask, off, shift, typ in fields:
            if typ == 0 or typ == 3: v = (struct.unpack_from('>I', d, o + off)[0] & mask) >> shift; v = v - (1 << 32) if v >= 1 << 31 else v
            elif typ == 2: v = struct.unpack_from('>f', d, o + off)[0]
            elif typ == 4: v = (struct.unpack_from('>H', d, o + off)[0] & mask) >> shift; v = v - 65536 if v >= 32768 else v
            elif typ == 5: v = (d[o + off] & mask) >> shift
            elif typ == 6:
                so = strings + struct.unpack_from('>I', d, o + off)[0]; v = d[so:d.index(b'\0', so)].decode('shift_jis', 'replace')
            elif typ == 1: v = d[o + off:o + off + 32].split(b'\0')[0].decode('shift_jis', 'replace')
            else: v = None
            row[nm] = v
        rows.append(row)
    return rows


if __name__ == '__main__':
    files = rarc(Path(sys.argv[1]).read_bytes())
    for k in sorted(files): print(k, len(files[k]))
