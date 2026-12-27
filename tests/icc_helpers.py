"""Small ICC profiles for tests (no profile files in the repo)."""

import struct


def _s15(v):
    return struct.pack(">i", int(round(v * 65536)))


def _xyz(x, y, z):
    return b"XYZ " + b"\0" * 4 + _s15(x) + _s15(y) + _s15(z)


def _curve(gamma_u8f8):
    return b"curv" + b"\0" * 4 + struct.pack(">IH", 1, gamma_u8f8) + b"\0\0"


def _desc(text):
    ascii_ = text.encode("ascii") + b"\0"
    return (b"desc" + b"\0" * 4 + struct.pack(">I", len(ascii_)) + ascii_ + struct.pack(">II", 0, 0)
            + struct.pack(">HB", 0, 0) + b"\0" * 67)


def _text(text):
    return b"text" + b"\0" * 4 + text.encode("ascii") + b"\0"


def _pad(data):
    return data + b"\0" * (-len(data) % 4)


def matrix_profile(description, red, green, blue, white=(0.9642, 1.0, 0.8249), gamma_u8f8=0x0233):
    """A minimal ICC v2 RGB display profile (matrix + gamma curves): ``red``/``green``/``blue``
    the D50-adapted XYZ of the primaries."""
    curve = _curve(gamma_u8f8)
    tags = [(b"desc", _desc(description)), (b"cprt", _text("No copyright, test data")),
            (b"wtpt", _xyz(*white)), (b"rXYZ", _xyz(*red)), (b"gXYZ", _xyz(*green)), (b"bXYZ", _xyz(*blue)),
            (b"rTRC", curve), (b"gTRC", curve), (b"bTRC", curve)]
    offset = 128 + 4 + 12 * len(tags)
    table, data = b"", b""
    for sig, body in tags:
        table += sig + struct.pack(">II", offset + len(data), len(body))
        data += _pad(body)
    size = offset + len(data)
    header = (struct.pack(">I", size) + b"lcms" + struct.pack(">I", 0x02100000) + b"mntr" + b"RGB " + b"XYZ "
              + b"\0" * 12 + b"acsp" + b"\0" * 24 + struct.pack(">I", 0) + _s15(0.9642) + _s15(1.0) + _s15(0.8249)
              + b"\0" * 48)
    assert len(header) == 128
    return header + struct.pack(">I", len(tags)) + table + data


def adobe_rgb_icc():
    """Adobe RGB (1998) primaries, D50-adapted, gamma 2.2 (563/256)."""
    return matrix_profile("Test Adobe RGB (1998)", (0.6097, 0.3111, 0.0195), (0.2053, 0.6257, 0.0609),
                          (0.1492, 0.0632, 0.7446))
