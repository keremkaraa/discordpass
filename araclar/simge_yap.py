"""Programin simgesini dosyaya yazar: simge.ico ve docs/simge.png.

Cizim discordpass/widgets.py icindedir; orayi degistirince yeniden calistir:
    python araclar/simge_yap.py
"""

import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from discordpass.widgets import app_icon, app_icon_png      # noqa: E402

SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 256)


def _bitmap(size):
    """Kucuk boylar: 32 bit BMP (satirlar alttan uste, BGRA) ve bos maske."""
    pixels = bytearray()
    for row in reversed(app_icon(size)):
        row[0::4], row[2::4] = row[2::4], row[0::4]
        pixels += row
    mask = bytes((size + 31) // 32 * 4 * size)
    return struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0,
                       len(pixels) + len(mask), 0, 0, 0, 0) + pixels + mask


def ico():
    images = [app_icon_png(n) if n == 256 else _bitmap(n) for n in SIZES]
    head, offset = struct.pack("<HHH", 0, 1, len(SIZES)), 6 + 16 * len(SIZES)
    for size, data in zip(SIZES, images):
        head += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32,
                            len(data), offset)
        offset += len(data)
    return head + b"".join(images)


if __name__ == "__main__":
    for name, data in (("simge.ico", ico()), (os.path.join("docs", "simge.png"),
                                              app_icon_png(256))):
        with open(os.path.join(ROOT, name), "wb") as fh:
            fh.write(data)
        print(name, len(data), "bayt")
