"""Menu-wide text restyle for BRLYT layouts.

* fnl1: every RevoIpl system font name -> the theme font file (MARIO Font v3, stored as DB_48).
  The bitmap fonts (wbf1.brfna, WiiBitmapFont*) used for typed/keyboard text are left alone.
* txt1: vertex colours -> white, or black when the text sits on a white button/box
  (a sibling picture pane, or one of its parent's siblings, uses a bright opaque texture).
* mat1: the 'white colour' TEV register of each text material -> 255.
"""
import struct
import numpy as np
import tpldec

TARGET = b'RevoIpl_RodinNTLGPro_DB_48_IA4.brfnt'
REPLACE = (b'RevoIpl_RodinNTLGPro_DB_32_I4.brfnt', b'RevoIpl_UtrilloProGrecoStd_M_32_I4.brfnt',
           b'RevoIpl_RodinNTLGProM_32_I4.brfnt')
PANES = (b'pan1', b'pic1', b'txt1', b'wnd1', b'bnd1')


# White pill buttons (chosen by hand from every text pane's neighbouring button textures):
# their labels are black, every other text is white.
PILL_TEXTURES = frozenset((
    'my_ComBtn_c0.tpl', 'my_ComBtn_c1.tpl', 'my_ComBtn_c2.tpl',            # Back / Start / dialog / calendar buttons
    'SetBtn_a0.tpl', 'SetBtn_a1.tpl', 'SetBtn_a2.tpl',                     # settings / SD channel-change choices
    'my_ParentalBtn_a0.tpl', 'my_ParentalBtn_a1.tpl', 'my_ParentalBtn_a2.tpl',
    'my_ParentalBtn_gry_a0.tpl', 'my_ParentalBtn_gry_a1.tpl', 'my_ParentalBtn_gry_a2.tpl',
    'it_Button_a.tpl',                                                     # Copy / Move / Delete
    'fs_ComBtn_c.tpl', 'fs_toolButton_a.tpl',                              # keyboard OK / Cancel / keys
    # Save Data 'Wii / SD card' tabs: white 'on' tab (always under the Wii label; faded in with the
    # SD label's second copy when SD is chosen). Channels uses it_CnlSelectOn.tpl and recolours its
    # labels itself (RLMC 70/255), so it stays out.
    'it_SelectOn.tpl', 'it_SelectOnCube_a.tpl'))


# Layouts whose text sits on a white window or paper (dialogs, Parental Controls, memos, letters): keep the
# stock text colours there, only the font changes. Matched by layout file name prefix.
PAPER_LAYOUTS = ('my_DialogWindow_', 'my_ParentalWindow_', 'my_Dialog_a', 'mn_DialogWindow_', 'my_Memo_a',
                 'my_LetterL', 'LetterS_',
                 'th_HomeBtn_')       # HOME Menu dialog: stock colours, and stock font (the HOME Menu library only loads its own fonts)

DARK_TEXT = bytes((96, 96, 96))       # label colour on white pill buttons (grey, like the stock labels)


def bright_textures(entries):
    '''Names of archive textures that are mostly opaque and light (white buttons, boxes).'''
    out = set()
    for k, d in entries.items():
        if not k.endswith('.tpl'):
            continue
        try:
            w, h, f, im = tpldec.read(d)[0]
        except Exception:
            continue
        a = np.asarray(im.convert('RGBA')).astype(float)
        alpha = a[..., 3] / 255
        if alpha.mean() < 0.3:
            continue
        lum = (a[..., :3].mean(-1) * alpha).sum() / max(alpha.sum(), 1)
        if lum > 120:                     # white pills (my_ComBtn_c*) average ~124-168 with their shading
            out.add(k.split('/')[-1])
    return out


def _sections(d):
    o = struct.unpack_from('>H', d, 12)[0]; out = []
    for _ in range(struct.unpack_from('>H', d, 14)[0]):
        tag, size = struct.unpack_from('>4sI', d, o); out.append((tag, o, size)); o += size
    return out


def restyle(lyt, bright=frozenset(), hidden=frozenset(), fonts=True, paper=False):
    """fonts=False keeps every font name (JPN/KOR: the MARIO font has Latin glyphs only).
    paper=True keeps the stock text colours (text on a white window or paper)."""
    d = bytearray(lyt); stats = {'fonts': 0, 'texts': 0, 'materials': 0, 'dark': 0}
    secs = _sections(d)
    textures = []; mat_tex = []
    for tag, o, size in secs:
        if tag == b'txl1':
            n = struct.unpack_from('>H', d, o + 8)[0]; b = o + 12
            textures = [bytes(d[b + struct.unpack_from('>I', d, b + 8 * i)[0]:]).split(b'\0')[0].decode('latin-1') for i in range(n)]
        elif tag == b'mat1':
            n = struct.unpack_from('>H', d, o + 8)[0]
            for i in range(n):
                mo = o + struct.unpack_from('>I', d, o + 12 + 4 * i)[0]
                flags = struct.unpack_from('>I', d, mo + 0x3C)[0]
                names = [textures[struct.unpack_from('>H', d, mo + 0x40 + 4 * j)[0]] for j in range(flags & 15)
                         if struct.unpack_from('>H', d, mo + 0x40 + 4 * j)[0] < len(textures)]
                mat_tex.append(names)
    # pane tree: groups[i] = list of (tag, offset); each pane remembers its group and parent group
    root = []; stack = [root]; last = None; info = {}
    for tag, o, size in secs:
        if tag in PANES:
            stack[-1].append((tag, o)); last = (tag, o)
            info[o] = (stack[-1], stack[-2] if len(stack) > 1 else None)
        elif tag == b'pas1':
            children = []; info.setdefault(('children', last[1] if last else None), children); stack.append(children)
        elif tag == b'pae1':
            if len(stack) > 1:
                stack.pop()

    def on_bright(group):
        for tag, o in group or ():
            if tag == b'pic1':
                mi = struct.unpack_from('>H', d, o + 0x5C)[0]
                if mi < len(mat_tex) and any(t in bright for t in mat_tex[mi]):
                    return True
        return False

    text_mats = set()
    for tag, o, size in secs:
        if tag == b'txt1':
            text_mats.add(struct.unpack_from('>H', d, o + 0x50)[0])
            group, parent = info.get(o, (None, None))
            name = bytes(d[o + 12:o + 28]).split(b'\0')[0]
            if name.startswith(b'T_Select') and any(t == b'pic1' for t, _ in group or ()):
                dark = on_bright(group)       # tab label: only its own tab picture(s), not the other tab's
            else:
                dark = on_bright(group) or on_bright(parent)
            for c in (() if paper else (0x5C, 0x60)):
                d[o + c:o + c + 3] = DARK_TEXT if dark else b'\xff\xff\xff'
            if bytes(d[o + 12:o + 28]).split(b'\0')[0] in hidden:
                d[o + 0x5F] = 0; d[o + 0x63] = 0             # vertex alpha 0: text removed
                stats['hidden'] = stats.get('hidden', 0) + 1
            stats['texts'] += 1; stats['dark'] += dark
    for tag, o, size in secs:
        if tag == b'mat1':
            n = struct.unpack_from('>H', d, o + 8)[0]
            for i in (() if paper else sorted(text_mats)):
                if i < n:
                    mo = o + struct.unpack_from('>I', d, o + 12 + 4 * i)[0]
                    struct.pack_into('>4h', d, mo + 0x1C, 255, 255, 255, struct.unpack_from('>h', d, mo + 0x22)[0])
                    stats['materials'] += 1
    # fnl1 rewrite (may change size)
    for tag, o, size in secs:
        if tag != b'fnl1' or not fonts:
            continue
        n = struct.unpack_from('>H', d, o + 8)[0]; b = o + 12
        names = [bytes(d[b + struct.unpack_from('>I', d, b + 8 * i)[0]:]).split(b'\0')[0] for i in range(n)]
        new = [TARGET if x in REPLACE else x for x in names]
        stats['fonts'] += sum(x in REPLACE for x in names)
        if new == names:
            break
        table = bytearray(); strings = bytearray(); base = 8 * n
        for x in new:
            table += struct.pack('>II', base + len(strings), 0); strings += x + b'\0'
        body = struct.pack('>HH', n, 0) + table + strings
        sec = b'fnl1' + struct.pack('>I', 0) + body
        sec += bytes(-len(sec) % 4)
        sec = sec[:4] + struct.pack('>I', len(sec)) + sec[8:]
        d = d[:o] + sec + d[o + size:]
        struct.pack_into('>I', d, 8, len(d))
        break
    return bytes(d), stats
