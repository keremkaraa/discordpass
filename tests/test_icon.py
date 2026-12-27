"""simge.ico, arayuzdeki cizimle ayni mi?"""

import os
import struct
import unittest

try:
    from discordpass.widgets import app_icon
except ImportError:                     # tkinter kurulu olmayan Python
    app_icon = None

ICO = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "simge.ico")


@unittest.skipIf(app_icon is None, "tkinter yok")
class IconTests(unittest.TestCase):
    def test_file_matches_the_drawing(self):
        with open(ICO, "rb") as fh:
            data = fh.read()
        _, kind, count = struct.unpack_from("<HHH", data)
        self.assertEqual(kind, 1)
        sizes = set()
        for i in range(count):
            w, _, _, _, _, bits, length, at = struct.unpack_from("<BBBBHHII", data, 6 + 16 * i)
            sizes.add(w or 256)
            self.assertEqual(bits, 32)
            self.assertLessEqual(at + length, len(data))
            if not w:
                self.assertTrue(data[at:].startswith(b"\x89PNG"))
                continue
            drawn = b"".join(bytes(row) for row in reversed(app_icon(w)))
            stored = bytearray(data[at + 40:at + 40 + 4 * w * w])
            stored[0::4], stored[2::4] = stored[2::4], stored[0::4]
            self.assertLessEqual(max(abs(a - b) for a, b in zip(drawn, stored)), 1,
                                 "%d piksel: araclar/simge_yap.py'yi yeniden calistir" % w)
        self.assertLessEqual({16, 32, 48, 256}, sizes)


if __name__ == "__main__":
    unittest.main()
