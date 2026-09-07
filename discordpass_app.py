"""discordpass - grafik arayuz giris noktasi.

PyInstaller bu dosyayi paketler:
    python -m PyInstaller --noconsole --onefile --name discordpass discordpass_app.py
"""

import sys

from discordpass.gui import main

if __name__ == "__main__":
    sys.exit(main())
