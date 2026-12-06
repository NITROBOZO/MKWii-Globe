"""Verify the complete catalogue and exact extra-model blobs inside a built CSM."""
import hashlib
import json
from pathlib import Path
import re
import struct
import sys

import build_obs as O
import pool_extras


def check(build):
    build = Path(build)
    report = json.loads((build / 'build.json').read_text())
    data = (build / report['csm']).read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    assert sha == report['csm_sha256']
    blobs = {}
    for match in re.finditer(b'PLNT\0\0\0\1', data):
        at = match.start(); size = struct.unpack_from('>I', data, at+8)[0]
        if not (64 <= size <= 309888 and at+size <= len(data)): continue
        name = data[at+40:at+64].split(b'\0')[0].decode('ascii')
        assert name not in blobs, name
        blobs[name] = data[at:at+size]
    catalogue = O.pool_arcs()
    expected = [entry.stem[4:][:23] for entry in catalogue]
    assert len(blobs) == len(expected) and set(blobs) == set(expected), (len(blobs), len(expected))
    addr, _, _ = O.BL.gx_addresses(report['profile'])
    maps = json.loads((build.parent/'maps'/(report['profile']+'.json')).read_text())
    for name in ('GXSetArray','GXSetChanCtrl','GXInvalidateVtxCache','GXSetTevColorS10','GXSetTevKColor','GXSetTevKColorSel'):
        addr[name] = int(maps[name],16)
    for entry in pool_extras.entries(O.ROOT):
        assert blobs[entry.name] == O.planet_blob(entry, addr), entry.name
    result = dict(profile=report['profile'], csm_sha256=sha, count=len(expected), names=expected,
                  additions=len(pool_extras.entries(O.ROOT)), max_blob_bytes=max(map(len, blobs.values())),
                  extra_blobs_match=True)
    (build/'pool-contents.json').write_text(json.dumps(result,indent=2))
    return result


if __name__ == '__main__':
    result=check(sys.argv[1])
    print(json.dumps({k:v for k,v in result.items() if k!='names'}))
