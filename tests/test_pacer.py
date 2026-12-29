"""Buyuk aktarimlar gecikmeyi yukseltince yavaslar, gerisi beklemez."""

import os
import socket
import threading
import time
import unittest
from unittest import mock

from discordpass import pacer, relay, session
from discordpass.config import Config


def measured(probe, *samples):
    p = pacer.Pacer(probe)
    for ms in samples or (20, 21, 20):
        p.idle_sample(ms)
    return p


class PacerTests(unittest.TestCase):
    def waits(self, p, sizes, up=False):
        a, b = socket.socketpair()
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        with mock.patch.object(pacer.threading, "Thread"), \
                mock.patch.object(pacer.time, "sleep") as sleep:
            passed = p.flow(a, up)
            for size in sizes:
                passed(size)
        return [call.args[0] for call in sleep.call_args_list]

    def test_messages_never_wait(self):
        self.assertEqual(self.waits(measured(None), [500] * 100), [])

    def test_nothing_waits_before_the_line_is_known(self):
        self.assertEqual(self.waits(pacer.Pacer(None), [16384] * 50), [])

    def test_large_transfer_is_paced(self):
        p = measured(None)
        waits = self.waits(p, [16384] * 60)
        self.assertGreater(waits[-1], 0.5)      # ~1 MB, baslangic hizi 1 MB/s
        self.assertEqual(p.total, [60 * 16384, 0])

    def test_speed_follows_the_queue(self):
        lane = pacer.Lane(1000, 100)
        pacer.Pacer._adjust(lane, 900, 0)
        self.assertEqual(lane.rate, 1500)       # yer var, hizlan
        pacer.Pacer._adjust(lane, 300, 0)
        self.assertEqual(lane.rate, 1500)       # sinir zaten kullanilmiyor
        pacer.Pacer._adjust(lane, 1400, 2)
        self.assertAlmostEqual(lane.rate, 840)
        for _ in range(20):
            pacer.Pacer._adjust(lane, lane.rate, 9)
        self.assertEqual(lane.rate, 100)        # tamamen durmaz

    def test_usual_jitter_is_not_a_queue(self):
        self.assertEqual(measured(None).limit, 32)
        self.assertEqual(measured(None, *[20, 60] * 10).limit, 65)

    def test_congested_line_slows_the_transfer(self):
        """pump uzerinden: hat dolunca yavaslar, veri eksiksiz gecer."""
        data = os.urandom(500_000)

        def transfer(ms):
            p = measured(lambda: ms)
            client, a = socket.socketpair()
            b, server = socket.socketpair()

            def carry():
                with a, b:
                    relay.pump(a, b, None, p)
            threading.Thread(target=carry, daemon=True).start()

            def send():
                server.sendall(data)
                server.close()
            threading.Thread(target=send, daemon=True).start()
            started, got = time.monotonic(), bytearray()
            while chunk := client.recv(65536):
                got += chunk
            client.close()
            self.assertEqual(bytes(got), data)
            return time.monotonic() - started, p.down.rate
        free, fast = transfer(20)
        full, slow = transfer(200)
        self.assertGreater(full, free * 1.5)
        self.assertGreater(fast, 1_000_000)
        self.assertLess(slow, 500_000)


class SpikeTests(unittest.TestCase):
    def test_spike_is_noted_with_its_likely_cause(self):
        lines = []
        s = session.Session(Config(), session.BROWSER, log=lines.append)
        s.pacer = measured(None)
        self.assertFalse(s._note_spike(55, 9))      # olagan dalgalanma
        self.assertFalse(s._note_spike(None, 9))
        self.assertTrue(s._note_spike(180, 9.13))
        self.assertTrue(s._note_spike(180, 0.01))
        self.assertIn("20 yerine 180 ms", lines[0])
        self.assertIn("9,1 Mbit/s", lines[0])
        self.assertIn("neredeyse hiç", lines[1])


if __name__ == "__main__":
    unittest.main()
