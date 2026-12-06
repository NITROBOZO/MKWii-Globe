"""Render each extra model in a dedicated running Dolphin, reading its RGBA8 wallpaper.

Usage: python check_extra_models.py PID BUILD_DIRECTORY OUTPUT_DIRECTORY
This is a renderer test: it replaces the carousel slot in the specified emulator
only, freezes streaming, then restores its memory. It never writes a console.
"""
import ctypes
from contextlib import contextmanager
import hashlib
import json
import mmap
from pathlib import Path
import struct
import subprocess
import sys
import time

import numpy as np
from PIL import Image, ImageDraw

import build_obs as O
import pool_extras

sys.path[:0] = [str(O.ROOT / 'tools'), str(O.ROOT / 'experiments/gpu-menu')]
from runtime_check import Mem
from gpu_check import gstats, decode_rgba8


def main():
    pid, build, output = int(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    report = json.loads((build / 'build.json').read_text())
    m = Mem(pid)  # waits for Dolphin to create the mapping
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        stats = gstats(m)
        if stats and stats['asset'] and stats['renders'] > 120:
            break
        time.sleep(0.25)
    else:
        raise RuntimeError('No rendered wallpaper')
    asset = stats['asset']
    # Read the live asset's pointer: its pool table can differ from a newer
    # on-disk build while using the identical draw module and slot format.
    module = asset + m.u32(asset + 64 + 786432 + 40)
    assert m.u32(module) == 0x42544D44
    assert m.u32(module+4) == report['drawing_module_bytes']
    code = module + m.u32(module + 8)
    symbols = {}
    nm = subprocess.check_output([r'C:\devkitPro\devkitPPC\bin\powerpc-eabi-nm.exe', '-n', str(build / 'draw.elf')], text=True)
    for line in nm.splitlines():
        fields = line.split()
        if len(fields) == 3:
            symbols[fields[2]] = int(fields[0], 16)
    addresses = {name: code + symbols[name] for name in ('pl_state','pl_cur','pl_right','pl_left','pl_io_slot','pl_ok','pl_err','obs_from')}
    tpl_bytes = 64 + 786432
    table = asset + m.u32(asset + tpl_bytes + 56)
    slot_size = m.u32(table + 4)
    slots = [asset + m.u32(table + 8 + 4*i) for i in range(3)]
    slot = slots[0]
    writer = mmap.mmap(-1, 96 << 20, tagname=f'dolphin-emu.{pid}', access=mmap.ACCESS_WRITE)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_bool, ctypes.c_ulong]
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.OpenProcess(0x0800, False, pid)
    if not handle: raise ctypes.WinError(ctypes.get_last_error())
    nt = ctypes.WinDLL('ntdll')
    nt.NtSuspendProcess.argtypes = nt.NtResumeProcess.argtypes = [ctypes.c_void_p]
    @contextmanager
    def paused():
        if nt.NtSuspendProcess(handle) != 0: raise RuntimeError('Cannot pause test emulator')
        try: yield
        finally: nt.NtResumeProcess(handle)
    def put(address, data):
        at = m.off(address); writer[at:at+len(data)] = data
    def word(address, value): put(address, struct.pack('>I', value))
    original = {}
    with paused():
        for slot_ in slots: original[slot_] = m.read(slot_, slot_size)
        for name, address in addresses.items():
            original[address] = m.read(address, 12 if name == 'pl_ok' else 4)
    addr, _, _ = O.BL.gx_addresses(report['profile'])
    maps = json.loads((build.parent / 'maps' / (report['profile'] + '.json')).read_text())
    for name in ('GXSetArray','GXSetChanCtrl','GXInvalidateVtxCache','GXSetTevColorS10','GXSetTevKColor','GXSetTevKColorSel'):
        addr[name] = int(maps[name],16)
    output.mkdir(parents=True, exist_ok=True)
    checks = []
    try:
        catalogue = pool_extras.entries(O.ROOT)
        if len(sys.argv) > 4:
            requested = set(sys.argv[4].split(','))
            catalogue = [entry for entry in catalogue if entry.name in requested]
            assert {entry.name for entry in catalogue} == requested
        for entry in catalogue:
            blob = O.planet_blob(entry, addr)
            assert len(blob) <= slot_size, (entry.name, len(blob), slot_size)
            with paused():
                word(addresses['pl_state'], 2)
                next_slot = (m.u32(addresses['pl_cur']) + 1) % 3
                slot = slots[next_slot]
                word(addresses['pl_io_slot'], 0xffffffff); word(addresses['pl_err'], 0)
                word(addresses['obs_from'], 0xffffffff)
                put(slot, blob.ljust(slot_size, b'\0'))
                put(addresses['pl_ok'], struct.pack('>III',1,1,1))
                word(addresses['pl_cur'], next_slot)
                # All models face the same direction for the contact sheet.
                word(0x80002f00 + 24, int((m.u32(0x800000f8)//4*15)*0.95))
                word(0x80002f00 + 60, 0)
                before = gstats(m)
            target = before['renders'] + 12
            deadline = time.monotonic()+15
            while gstats(m)['renders'] < target and time.monotonic() < deadline:
                time.sleep(0.02)
            with paused():
                after = gstats(m)
                pixels = decode_rgba8(m.read(asset+64,512*384*4),512,384)
            assert after['renders'] >= target and after['errors'] == before['errors'], (entry.name, before, after)
            image = Image.fromarray(pixels)
            image.resize((683,384)).save(output/(entry.name+'.png'))
            result = dict(name=entry.name, bytes=len(blob), renders=after['renders']-before['renders'],
                          gpu_errors=after['errors']-before['errors'], pixels_sha256=hashlib.sha256(pixels.tobytes()).hexdigest())
            checks.append(result); print(json.dumps(result),flush=True)
    finally:
        with paused():
            for address,data in original.items(): put(address,data)
        writer.close(); kernel.CloseHandle(handle)
    (output/'checks.json').write_text(json.dumps(checks,indent=2))
    sheet = Image.new('RGB',(4*342,((len(checks)+3)//4)*216),(10,12,22))
    for i, row in enumerate(checks):
        image=Image.open(output/(row['name']+'.png')).resize((342,192))
        x,y=(i%4)*342,(i//4)*216;sheet.paste(image,(x,y))
        ImageDraw.Draw(sheet).text((x+8,y+194),row['name'],fill='white')
    sheet.save(output/'contact-sheet.png')


if __name__ == '__main__': main()
