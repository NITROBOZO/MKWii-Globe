import struct


class BitReader:
    def __init__(self, d, pos):
        self.d, self.pos, self.word, self.left = d, pos, 0, 0

    def bit(self):
        if self.left == 0:
            self.word = struct.unpack(">I", self.d[self.pos:self.pos + 4].ljust(4, b"\0"))[0]
            self.pos += 4; self.left = 32
        self.left -= 1
        return (self.word >> self.left) & 1

    def bits(self, n):
        v = 0
        for _ in range(n):
            v = (v << 1) | self.bit()
        return v


def _read_tree(br, width, left, right):
    work = []
    nxt = 1 << width
    while True:
        if br.bit():
            work.append(nxt | 0x80000000)
            work.append(nxt | 0x40000000)
            nxt += 1
        else:
            node = br.bits(width)
            while work:
                w = work.pop()
                idx = w & 0x3FFFFFFF
                if w & 0x80000000:
                    right[idx] = node
                    node = idx
                else:
                    left[idx] = node
                    break
            if not work:
                return node


def ash_decompress(d, sym_bits=9, dist_bits=11):
    assert d[:4] == b"ASH0"
    size = struct.unpack(">I", d[4:8])[0] & 0x00FFFFFF
    off2 = struct.unpack(">I", d[8:12])[0]
    b1, b2 = BitReader(d, 12), BitReader(d, off2)
    L1, R1 = [0] * (2 << sym_bits), [0] * (2 << sym_bits)
    L2, R2 = [0] * (2 << dist_bits), [0] * (2 << dist_bits)
    root1 = _read_tree(b1, sym_bits, L1, R1)
    root2 = _read_tree(b2, dist_bits, L2, R2)
    out = bytearray()
    lim1, lim2 = 1 << sym_bits, 1 << dist_bits
    while len(out) < size:
        s = root1
        while s >= lim1:
            s = R1[s] if b1.bit() else L1[s]
        if s < 0x100:
            out.append(s)
        else:
            dd = root2
            while dd >= lim2:
                dd = R2[dd] if b2.bit() else L2[dd]
            n = s - 0x100 + 3
            src = len(out) - dd - 1
            for k in range(n):
                out.append(out[src + k])
    return bytes(out[:size])


class BitWriter:
    def __init__(self):
        self.out, self.word, self.n = bytearray(), 0, 0

    def put(self, v, n):
        for i in range(n - 1, -1, -1):
            self.word = (self.word << 1) | ((v >> i) & 1); self.n += 1
            if self.n == 32:
                self.out += struct.pack(">I", self.word); self.word = 0; self.n = 0

    def flush(self):
        if self.n:
            self.out += struct.pack(">I", self.word << (32 - self.n)); self.word = 0; self.n = 0
        return bytes(self.out)


def _huff_codes(freqs, nsyms):
    import heapq
    items = [(f, i, ("leaf", s)) for i, (s, f) in enumerate(sorted(freqs.items())) if f]
    if len(items) == 1:
        items.append((0, len(items), ("leaf", (items[0][2][1] + 1) % nsyms)))
    heapq.heapify(items)
    cnt = len(items)
    while len(items) > 1:
        a, b = heapq.heappop(items), heapq.heappop(items)
        heapq.heappush(items, (a[0] + b[0], cnt, ("node", a[2], b[2]))); cnt += 1
    return items[0][2]


def _write_tree(bw, node, width, codes, prefix=(), depth_guard=0):
    if node[0] == "leaf":
        bw.put(0, 1); bw.put(node[1], width); codes[node[1]] = prefix
    else:
        bw.put(1, 1)
        _write_tree(bw, node[1], width, codes, prefix + (0,))
        _write_tree(bw, node[2], width, codes, prefix + (1,))


def ash_compress(data, sym_bits=9, dist_bits=11):
    # greedy LZ with hash chains; lengths 3..258 (sym 0x100..0x1FF), distances 0..2047
    tokens, i, n = [], 0, len(data)
    head = {}
    maxlen, maxdist = (1 << sym_bits) - 0x100 + 2, 1 << dist_bits
    while i < n:
        best_len = best_d = 0
        if i + 3 <= n:
            key = data[i:i + 3]
            for p in reversed(head.get(key, [])[-48:]):
                if i - p > maxdist:
                    break
                l = 3
                while l < maxlen and i + l < n and data[p + l] == data[i + l]:
                    l += 1
                if l > best_len:
                    best_len, best_d = l, i - p
                    if l == maxlen:
                        break
        if best_len >= 3:
            tokens.append((0x100 + best_len - 3, best_d - 1))
            for k in range(best_len):
                if i + k + 3 <= n:
                    head.setdefault(data[i + k:i + k + 3], []).append(i + k)
            i += best_len
        else:
            tokens.append((data[i], None))
            if i + 3 <= n:
                head.setdefault(data[i:i + 3], []).append(i)
            i += 1
    f1, f2 = {}, {}
    for s, d in tokens:
        f1[s] = f1.get(s, 0) + 1
        if d is not None:
            f2[d] = f2.get(d, 0) + 1
    if not f2:
        f2 = {0: 1}
    t1, t2 = _huff_codes(f1, 1 << sym_bits), _huff_codes(f2, 1 << dist_bits)
    w1, w2 = BitWriter(), BitWriter()
    c1, c2 = {}, {}
    _write_tree(w1, t1, sym_bits, c1)
    _write_tree(w2, t2, dist_bits, c2)
    for s, d in tokens:
        for b in c1[s]:
            w1.put(b, 1)
        if d is not None:
            for b in c2[d]:
                w2.put(b, 1)
    s1, s2 = w1.flush(), w2.flush()
    return b"ASH0" + struct.pack(">II", len(data), 12 + len(s1)) + s1 + s2
