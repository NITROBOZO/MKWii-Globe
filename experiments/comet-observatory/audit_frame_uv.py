"""Check live channel-frame background registration against the menu viewport."""
import struct


def audit(memory, scene):
    root = memory.u32(memory.u32(scene + 0x68) + 0x14)
    matrix = lambda p: struct.unpack('>12f', memory.read(p + 0x84, 48))
    r = matrix(root)
    width, height = 608 * r[0], 456 * r[5]
    assert width > 0 and height > 0
    stack, checked, error = [root], 0, 0.0
    while stack:
        pane = stack.pop()
        name = memory.read(pane + 0xB4, 16).split(b'\0')[0]
        w, h = struct.unpack('>2f', memory.read(pane + 0x4C, 8))
        if name.startswith(b'Picture_0') and len(name) == 13 and w > 0 and h > 0:
            count = memory.read(pane + 0xE5, 1)[0]
            assert count >= 2, name
            coords = memory.u32(pane + 0xE8)
            uv = struct.unpack('>8f', memory.read(coords + 32, 32))
            m = matrix(pane)
            # Compare the sampled background bounds with the actual frame bounds
            # in menu units, including frames outside the visible page.
            sampled_x = (uv[0] + uv[2] - 1) * width / 2 + r[3]
            sampled_y = (1 - uv[1] - uv[5]) * height / 2 + r[7]
            sampled_w = (uv[2] - uv[0]) * width
            sampled_h = (uv[5] - uv[1]) * height
            error = max(error, abs(sampled_x - m[3]), abs(sampled_y - m[7]),
                        abs(sampled_w - w * m[0]), abs(sampled_h - h * m[5]))
            checked += 1
        node = memory.u32(pane + 0x14)
        for _ in range(100):
            if not node or node == pane + 0x14:
                break
            stack.append(node - 4)
            node = memory.u32(node)
        else:
            raise AssertionError('Invalid pane list')
    return dict(pass_=checked > 0 and error < .01, checked_frames=checked,
                max_error_menu_units=error)
