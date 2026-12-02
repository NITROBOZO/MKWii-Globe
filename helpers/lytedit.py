import struct


class Layout:
    """Minimal BRLYT editor: keeps sections as byte blobs and rebuilds the file."""

    def __init__(self, d):
        self.head = bytearray(d[:struct.unpack(">H", d[12:14])[0]])
        n = struct.unpack(">H", d[14:16])[0]
        p, self.secs = len(self.head), []
        for _ in range(n):
            size = struct.unpack(">I", d[p + 4:p + 8])[0]
            self.secs.append(bytearray(d[p:p + size]))
            p += size

    def build(self):
        body = b"".join(bytes(s) for s in self.secs)
        h = bytearray(self.head)
        struct.pack_into(">IHH", h, 8, len(h) + len(body), len(h), len(self.secs))
        return bytes(h) + body

    def sec(self, magic):
        return next(s for s in self.secs if s[:4] == magic)

    def pane_index(self, name):
        for i, s in enumerate(self.secs):
            if s[:4] in (b"pan1", b"pic1", b"txt1", b"wnd1", b"bnd1") and s[12:28].split(b"\0")[0].decode() == name:
                return i
        raise KeyError(name)

    def pane(self, name):
        return self.secs[self.pane_index(name)]

    def set_visible(self, name, vis):
        s = self.pane(name)
        s[8] = (s[8] | 1) if vis else (s[8] & ~1)

    def set_alpha(self, name, a):
        self.pane(name)[10] = a

    def set_transform(self, name, x=None, y=None, w=None, h=None):
        s = self.pane(name)
        if x is not None: struct.pack_into(">f", s, 0x24, x)
        if y is not None: struct.pack_into(">f", s, 0x28, y)
        if w is not None: struct.pack_into(">f", s, 0x44, w)
        if h is not None: struct.pack_into(">f", s, 0x48, h)

    # textures
    def textures(self):
        s = self.sec(b"txl1")
        n = struct.unpack(">H", s[8:10])[0]
        out = []
        for i in range(n):
            o = struct.unpack(">I", s[12 + 8 * i:16 + 8 * i])[0]
            out.append(s[12 + o:s.index(b"\0", 12 + o)].decode())
        return out

    def add_texture(self, name):
        names = self.textures() + [name]
        tab = bytearray(); strs = bytearray()
        for nm in names:
            tab += struct.pack(">II", 8 * len(names) + len(strs), 0)
            strs += nm.encode() + b"\0"
        body = struct.pack(">HH", len(names), 0) + tab + strs
        body += b"\0" * (-(8 + len(body)) % 4)
        i = self.secs.index(self.sec(b"txl1"))
        self.secs[i] = bytearray(b"txl1" + struct.pack(">I", 8 + len(body)) + body)
        return len(names) - 1

    # materials
    def materials(self):
        s = self.sec(b"mat1")
        n = struct.unpack(">H", s[8:10])[0]
        offs = [struct.unpack(">I", s[12 + 4 * i:16 + 4 * i])[0] for i in range(n)]
        ends = offs[1:] + [len(s)]
        return [(s[o:o + 20].split(b"\0")[0].decode(), bytes(s[o:e])) for o, e in zip(offs, ends)]

    def _write_materials(self, mats):
        n = len(mats)
        tab, body = bytearray(), bytearray()
        base = 12 + 4 * n
        for _, blob in mats:
            tab += struct.pack(">I", base + len(body)); body += blob
        sec = bytearray(b"mat1" + b"\0\0\0\0" + struct.pack(">HH", n, 0)) + tab + body
        sec += b"\0" * (-len(sec) % 4)
        struct.pack_into(">I", sec, 4, len(sec))
        i = self.secs.index(self.sec(b"mat1"))
        self.secs[i] = sec

    def material_index(self, name):
        return [m[0] for m in self.materials()].index(name)

    def add_material(self, clone_from, new_name, tex_index, black=(0, 0, 0, 0), white=(255, 255, 255, 255)):
        mats = self.materials()
        blob = bytearray(dict(mats)[clone_from])
        blob[0:20] = new_name.encode().ljust(20, b"\0")
        struct.pack_into(">4h", blob, 0x14, *black)
        struct.pack_into(">4h", blob, 0x1C, *white)
        assert struct.unpack(">I", blob[0x3C:0x40])[0] & 0xF >= 1, "source material has no texture map"
        struct.pack_into(">H", blob, 0x40, tex_index)
        mats.append((new_name, bytes(blob)))
        self._write_materials(mats)
        return len(mats) - 1

    def material_flags(self, name):
        blob = dict(self.materials())[name]
        return struct.unpack(">I", blob[0x3C:0x40])[0]

    def add_child_pic(self, parent, clone_pane, name, x, y, w, h, mat_index):
        """Give a pane (that currently has no children) one picture child."""
        i = self.pane_index(parent)
        assert self.secs[i + 1][:4] != b"pas1", "parent already has children"
        marker = self.secs[i + 1]
        self.secs.insert(i + 1, bytearray(b"pae1" + struct.pack(">I", 8)))
        self.secs.insert(i + 1, bytearray(b"pas1" + struct.pack(">I", 8)))
        tmp_before = self.secs[i + 2]
        self.insert_pic(None, clone_pane, name, x, y, w, h, mat_index, at=i + 2)

    # panes
    def insert_pic(self, before_pane, clone_pane, name, x, y, w, h, mat_index):
        src = bytearray(self.pane(clone_pane))
        assert src[:4] == b"pic1"
        src[12:28] = name.encode().ljust(16, b"\0")
        src[8] |= 1
        src[10] = 255
        struct.pack_into(">3f", src, 0x24, x, y, 0.0)
        struct.pack_into(">3f", src, 0x30, 0.0, 0.0, 0.0)
        struct.pack_into(">2f", src, 0x3C, 1.0, 1.0)
        struct.pack_into(">2f", src, 0x44, w, h)
        struct.pack_into(">4I", src, 0x4C, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF)
        struct.pack_into(">H", src, 0x5C, mat_index)
        nuv = src[0x5E]
        for k in range(nuv):
            struct.pack_into(">8f", src, 0x60 + 32 * k, 0, 0, 1, 0, 0, 1, 1, 1)
        self.secs.insert(self.pane_index(before_pane), src)
