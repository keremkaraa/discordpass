"""Discord'un aktarimi hatti doldurmasin: oyunun gecikmesi yukselmesin.

Ev hatlarinda modem, hatta sigmayan paketleri siraya dizer. Discord bir video
indirirken bu sira yuzlerce milisaniyeye cikar ve ayni hattaki oyunun paketleri
de o sirada bekler; oyunda bu, arada bir gelen ping sicramasi olarak gorunur.

Discord'un indirdikleri bu programin icinden gectigi icin hizini biz
belirleyebiliriz. Buyuk aktarim surerken gecikmeyi sik sik olcer, yukselmeye
baslayinca yavaslar, normale donunce hizlaniriz; bosta kalan hiz kullanilir ama
sira olusmaz. Mesajlar ve kucuk istekler hic bekletilmez.

Ses, goruntulu konusma ve ekran paylasimi UDP ile dogrudan gider; onlar bu
programdan gecmez ve burada yavaslatilmaz.
"""

from __future__ import annotations

import socket
import threading
import time
from collections import deque

FREE = 65536            # bir baglantinin beklemeden gecirebilecegi miktar...
FREE_RATE = 32768       # ...ve bunun saniyede yenilenmesi
SLACK = 0.03            # uyku tam zamaninda bitmezse kapatilabilecek acik
STEP = 0.2              # aktarim surerken olcum araligi (saniye)
TARGET = 12             # sirada izin verilen en az bekleme (ms)
WINDOW = 49152, 1 << 20 # sunucunun onay beklemeden yollayabilecegi miktar


class Lane:
    """Bir yonun (inis ya da cikis) butun baglantilarca paylasilan hizi."""

    def __init__(self, rate, floor):
        self.rate, self.floor = rate, floor     # bayt/saniye
        self.free_at = 0.0                      # siradaki parcanin zamani
        self.moved = 0                          # son olcumden beri gecen bayt
        self.calm = False                       # hattin siniri bir kez bulundu mu


class Pacer:
    def __init__(self, probe):
        self._probe = probe                     # gecikme (ms) ya da None
        self._lock = threading.Lock()
        self._quiet = deque(maxlen=60)          # hat bosken olculenler
        self._busy_until = 0.0
        self._running = False
        self.down, self.up = Lane(1_000_000, 150_000), Lane(250_000, 30_000)
        self.total = [0, 0]                     # inen, cikan bayt

    @property
    def busy(self):
        return time.monotonic() < self._busy_until

    @property
    def base(self):
        """Hat bosken gecikme (ms); henuz olculmediyse None."""
        return min(self._quiet, default=None)

    @property
    def limit(self):
        """Bunun ustu "sira olusuyor" sayilir. Wi-Fi gibi zaten oynak bir
        hatta olagan dalgalanma yavaslama nedeni olmamali."""
        usual = sorted(self._quiet)[len(self._quiet) * 9 // 10]
        return max(self.base + TARGET, usual + 5)

    def idle_sample(self, ms):
        if ms is not None and not self.busy:
            self._quiet.append(ms)

    def flow(self, sock, up):
        """Bir baglantinin bir yonu icin, her parcada cagrilacak islev."""
        lane = self.up if up else self.down
        credit, last, window = FREE, time.monotonic(), 0

        def passed(size):
            nonlocal credit, last, window
            self.total[up] += size
            now = time.monotonic()
            credit = min(FREE, credit + (now - last) * FREE_RATE) - size
            last = now
            if credit >= 0 or self.base is None:
                return
            credit = 0
            if not up:
                # Okumayi yavaslatmak, ancak cekirdegin bizim adimiza
                # biriktirecegi miktar sinirliysa sunucuyu da yavaslatir.
                # Windows bunu gevsek uygular (48 KB isteyince ~300 KB), yine
                # de yeter. Baglanmadan once konan sinir ise sonra buyumez.
                want = int(min(WINDOW[1], max(WINDOW[0], lane.rate * self.base / 500)))
                if not window or want > window * 1.3:
                    window = want
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, window)
            time.sleep(self._reserve(lane, size))
        return passed

    def _reserve(self, lane, size):
        now = time.monotonic()
        with self._lock:
            lane.moved += size
            lane.free_at = max(lane.free_at, now - SLACK) + size / lane.rate
            self._busy_until = max(now, lane.free_at) + 2 * STEP
            if not self._running:
                self._running = True
                threading.Thread(target=self._steer, daemon=True).start()
            return max(0.0, lane.free_at - now)

    def _steer(self):
        """Buyuk aktarim surdugu surece hizi gecikmeye gore ayarlar."""
        before = time.monotonic()
        while True:
            time.sleep(STEP)
            ms = self._probe()
            if ms is None or ms > self.limit:       # tek bir sicrama yaniltmasin
                again = self._probe()
                ms = again if ms is None else min(ms, again or ms)
            now = time.monotonic()
            with self._lock:
                if now > self._busy_until:
                    self._running = False
                    return
                room = self.limit - self.base
                queue = 5 * room if ms is None else ms - self.base
                for lane in (self.down, self.up):
                    self._adjust(lane, lane.moved / (now - before),
                                 queue / room)
                    lane.moved = 0
            before = now

    @staticmethod
    def _adjust(lane, speed, fill):
        """fill: siradaki bekleme / izin verilen bekleme."""
        if fill > 1:
            if speed > lane.floor / 2:
                lane.rate = max(lane.floor, min(lane.rate, speed)
                                * max(0.5, 1.2 - 0.3 * fill))
                lane.calm = True
        elif speed > 0.6 * lane.rate:       # sinirda: yer kaldikca hizlan
            lane.rate *= 1 + (0.1 if lane.calm else 0.5) * (1 - fill)
