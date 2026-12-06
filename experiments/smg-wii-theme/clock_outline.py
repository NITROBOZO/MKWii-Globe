"""Outline only the clock's digit, colon and AM/PM textures and materials."""
import re
import struct
import numpy as np
from PIL import Image, ImageFilter
import tpldec

TEXTURE = re.compile(r'^my_Clock_(a[0-9ab]|b[01]|d)\.tpl$')
RADIUS = 2


def texture(data):
    images = tpldec.read(data)
    assert len(images) == 1
    w, h, fmt, image = images[0]
    assert fmt == 0, ('Clock source must be I4', fmt)
    original = np.asarray(image.getchannel('A'), dtype=np.uint16) // 17
    expanded = np.asarray(image.getchannel('A').filter(ImageFilter.MaxFilter(2*RADIUS+1)),
                          dtype=np.uint16) // 17
    # IA4 keeps colour and coverage separate: white ink over an opaque black
    # dilation, transparent outside. The original glyph geometry stays fixed.
    intensity = np.zeros_like(original)
    np.floor_divide(original*15 + expanded//2, expanded,
                    out=intensity, where=expanded != 0)
    packed = ((expanded << 4) | intensity).astype(np.uint8)
    padded = np.zeros(((h+3)//4*4, (w+7)//8*8), np.uint8)
    padded[:h,:w] = packed
    pixels = padded.reshape(padded.shape[0]//4,4,padded.shape[1]//8,8).transpose(0,2,1,3).tobytes()
    table = struct.unpack_from('>I',data,8)[0]
    header = struct.unpack_from('>I',data,table)[0]
    offset = struct.unpack_from('>I',data,header+8)[0]
    result = bytearray(data[:offset])
    struct.pack_into('>I',result,header+4,2)   # GX_TF_IA4
    return bytes(result) + pixels


def layout(data):
    result = bytearray(data)
    at = struct.unpack_from('>H',result,12)[0]
    for _ in range(struct.unpack_from('>H',result,14)[0]):
        tag,size = struct.unpack_from('>4sI',result,at)
        if tag == b'mat1':
            count = struct.unpack_from('>H',result,at+8)[0]
            for i in range(count):
                material = at + struct.unpack_from('>I',result,at+12+4*i)[0]
                name = bytes(result[material:material+20]).split(b'\0')[0]
                if name.startswith((b'Clock',b'Num',b'AM',b'PM')):
                    # The stock clock maps black and white intensities to white.
                    # Preserve alpha/animations; let zero intensity produce black.
                    struct.pack_into('>3h',result,material+0x14,0,0,0)
        at += size
    return bytes(result)


def apply(name, data):
    name = name.rsplit('/',1)[-1]
    if TEXTURE.fullmatch(name):
        return texture(data)
    if name == 'my_Clock_a.brlyt':
        return layout(data)
    return data
