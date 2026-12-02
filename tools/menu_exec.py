"""Decrypt the System Menu's encrypted executable body from its boot content.

The boot .app is a loader followed, at 0x600, by an AES-CBC encrypted body
(length at 0x5AC, SHA-1 of the ciphertext at 0x5B0). The body is linked to
LOAD_ADDRESS. Layout verified on vWii v610; the tool asserts it per input.
"""
import os
import struct, hashlib, json, sys
from pathlib import Path
from Crypto.Cipher import AES

NUS = Path(os.environ.get('MKWII_MENU_INPUTS', str(Path(__file__).resolve().parents[1] / 'inputs/nus')))

# profile id -> (nus title, version, region, console)
PROFILES = {
    'vwii-608-jpn': ('0000000700000002', 608, 'JPN', 'vWii'),
    'vwii-609-usa': ('0000000700000002', 609, 'USA', 'vWii'),
    'vwii-610-eur': ('0000000700000002', 610, 'EUR', 'vWii'),
    'wii-512-jpn': ('0000000100000002', 512, 'JPN', 'Wii'),
    'wii-513-usa': ('0000000100000002', 513, 'USA', 'Wii'),
    'wii-514-eur': ('0000000100000002', 514, 'EUR', 'Wii'),
    'wii-518-kor': ('0000000100000002', 518, 'KOR', 'Wii'),
}


def title_files(profile):
    t, v, _, _ = PROFILES[profile]
    d = NUS / t / f'v{v}'
    info = json.loads((d / 'title.json').read_text())
    boot = next(c for c in info['contents'] if c['index'] == info['boot_index'])
    csm = max((c for c in info['contents'] if c['index'] != info['boot_index']), key=lambda c: c['size'])
    return d / f"{boot['id']:08x}.app", d / f"{csm['id']:08x}.app", info


def loader_cipher():
    material = os.environ.get('MKWII_VWII_LOADER_MATERIAL')
    if not material:
        raise RuntimeError('Set MKWII_VWII_LOADER_MATERIAL to your local 32-byte loader key/IV file')
    data = Path(material).read_bytes()
    if len(data) != 32:
        raise ValueError('Loader material must contain 16-byte key followed by 16-byte IV')
    return AES.new(data[:16], AES.MODE_CBC, data[16:])


def decrypt_body(boot):
    n, = struct.unpack_from('>I', boot, 0x5AC)
    enc = boot[0x600:0x600 + n]
    if hashlib.sha1(enc).digest() != boot[0x5B0:0x5C4]:
        raise ValueError('encrypted body SHA-1 mismatch')
    return loader_cipher().decrypt(enc)


def reencrypt(boot, body):
    """Emulator-only harness builder. Never deploy the result to a console."""
    b = bytearray(boot)
    assert len(body) % 32 == 0 and len(body) <= struct.unpack_from('>I', b, 0xAC)[0] - 0x600
    enc = loader_cipher().encrypt(bytes(body))
    b[0x600:0x600 + len(enc)] = enc
    struct.pack_into('>I', b, 0x5AC, len(enc))
    b[0x5B0:0x5C4] = hashlib.sha1(enc).digest()
    return bytes(b)


if __name__ == '__main__':
    out = Path(r'F:\claude\mkwii-globe\inputs\decrypted'); out.mkdir(exist_ok=True)
    for p in PROFILES:
        boot_path, csm_path, info = title_files(p)
        boot = boot_path.read_bytes()
        body = decrypt_body(boot)
        (out / f'{p}.body.bin').write_bytes(body)
        print(p, boot_path.name, 'body', hex(len(body)), 'sha1', hashlib.sha1(body).hexdigest()[:12],
              'hdr', boot[0xA0:0xB0].hex(), 'csm', csm_path.name)
