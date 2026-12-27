"""Motorun gercek soketlerle testleri. Calistirmak icin: python -m unittest

Aradaki denetim cihazini FakeDiscord taklit eder: gelen baytlara tipki bir DPI
gibi bakar, "discord" adini tek parca gorurse baglantiyi RST ile keser.
"""

import json
import os
import socket
import ssl
import struct
import tempfile
import threading
import time
import unittest
from unittest import mock

from discordpass import hostsfile, launcher, probe, relay, session, tlsutil
from discordpass.config import STRATEGY_ORDER, Config
from discordpass.proxy import ProxyServer
from discordpass.sniproxy import SniProxy

HOST = "updates.discord.com"


def client_hello(host=HOST):
    ctx = ssl.create_default_context()
    out = ssl.MemoryBIO()
    obj = ctx.wrap_bio(ssl.MemoryBIO(), out, server_hostname=host)
    try:
        obj.do_handshake()
    except ssl.SSLWantReadError:
        pass
    return out.read()


def handshake_bytes(stream):
    """Record'lara bolunmus akistan el sikisma mesajini geri birlestirir."""
    out = b""
    while stream:
        length = struct.unpack(">H", stream[3:5])[0]
        out, stream = out + stream[5:5 + length], stream[5 + length:]
    return out


class FakeResolver:
    def resolve(self, name):
        return ["127.0.0.1"]

    resolve_shuffled = resolve


class FakeDiscord:
    """DPI + Discord sunucusu. after(conn): el sikismasindan sonrasi."""

    def __init__(self, blocks=lambda stream: HOST.encode() in stream, after=None):
        self.blocks = blocks
        self.after = after or (lambda conn: None)
        self.accepted = 0
        self.received = []
        self.srv = socket.create_server(("127.0.0.1", 0))
        self.port = self.srv.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            self.accepted += 1
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn):
        stream = b""
        while True:
            stream += conn.recv(65536)
            if self.blocks(stream):
                conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER,
                                struct.pack("ii", 1, 0))
                conn.close()            # RST
                return
            body = handshake_bytes(stream)
            if len(body) >= 4 and len(body) >= 4 + int.from_bytes(body[1:4], "big"):
                break
        self.received.append(body)
        conn.sendall(b"\x16\x03\x03\x00\x02ok")
        self.after(conn)
        conn.close()

    def close(self):
        self.srv.close()


class EngineCase(unittest.TestCase):
    def setUp(self):
        self.cfg = Config(listen_port=0, frag_delay_ms=1)
        self.lines = []

    def discord(self, **kw):
        server = FakeDiscord(**kw)
        self.addCleanup(server.close)
        return server

    def socks(self, upstream_port, host=HOST):
        proxy = ProxyServer(self.cfg, log=self.lines.append, resolver=FakeResolver())
        proxy.bind()
        proxy.start()
        self.addCleanup(proxy.stop)
        self.proxy = proxy
        s = socket.create_connection(proxy.address, 10)
        self.addCleanup(s.close)
        s.sendall(b"\x05\x01\x00")
        self.assertEqual(s.recv(2), b"\x05\x00")
        s.sendall(b"\x05\x01\x00\x03" + bytes([len(host)]) + host.encode()
                  + struct.pack("!H", upstream_port))
        self.assertEqual(s.recv(10)[1], 0)
        return s


class SocksTests(EngineCase):
    def test_blocked_name_gets_through_intact(self):
        discord = self.discord()
        hello = client_hello()
        s = self.socks(discord.port)
        s.sendall(hello)
        self.assertEqual(s.recv(7)[5:], b"ok")
        self.assertEqual(discord.received, [handshake_bytes(hello)])

    def test_connected_only_after_the_client_accepts_the_reply(self):
        def after(conn):
            conn.recv(10)
            conn.sendall(b"tamam")
        s = self.socks(self.discord(after=after).port)
        s.sendall(client_hello())
        s.recv(7)
        self.assertEqual(self.proxy.stats.snapshot()["reached"], {})
        s.sendall(b"\x14\x03\x03")
        self.assertEqual(s.recv(5), b"tamam")
        self.assertEqual(self.proxy.stats.snapshot()["reached"], {HOST: 1})

    def test_client_giving_up_does_not_blame_the_strategy(self):
        s = self.socks(self.discord(after=lambda conn: conn.recv(10)).port)
        s.sendall(client_hello())
        s.recv(7)
        s.close()
        deadline = time.time() + 5
        while self.proxy.stats.snapshot()["active"] and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(self.proxy.stats.snapshot()["failed"], 0)
        self.assertEqual(self.proxy.dialer._learned, {})

    def test_hello_arriving_in_pieces(self):
        """1,8 KB'lik post-quantum ClientHello iki recv()'e yayilabilir."""
        discord = self.discord()
        hello = client_hello()
        s = self.socks(discord.port)
        s.sendall(hello[:100])
        time.sleep(0.2)
        s.sendall(hello[100:])
        self.assertEqual(s.recv(7)[5:], b"ok")
        self.assertEqual(discord.received, [handshake_bytes(hello)])

    def test_falls_back_to_another_strategy(self):
        # Yalnizca ilk record'u 1 bayt olan istegi geciren bir cihaz
        discord = self.discord(blocks=lambda d: len(d) >= 5 and d[3:5] != b"\0\x01")
        self.cfg.strategy = "record:sni-mid"
        hello = client_hello()
        s = self.socks(discord.port)
        s.sendall(hello)
        self.assertEqual(s.recv(7)[5:], b"ok")
        self.assertEqual(discord.accepted, 3)
        self.assertEqual(self.proxy.dialer._learned, {HOST: "record:1"})
        self.assertTrue(any("yontem degisti" in line for line in self.lines))

    def test_gives_up_when_nothing_works(self):
        discord = self.discord(blocks=lambda d: True)
        s = self.socks(discord.port)
        s.sendall(client_hello())
        self.assertEqual(s.recv(10), b"")
        self.assertEqual(discord.accepted, relay.MAX_ATTEMPTS)
        self.assertEqual(self.proxy.stats.snapshot()["failed"], 1)

    def test_long_download_is_not_cut(self):
        """Istemci sessizken suren indirme zaman asimina ugramamali."""
        def stream(conn):
            for _ in range(20):
                conn.sendall(b"x" * 1000)
                time.sleep(0.1)
        discord = self.discord(after=stream)
        with mock.patch.multiple(relay, IDLE_LIMIT=0.5, POLL=0.1):
            s = self.socks(discord.port)
            s.sendall(client_hello())
            total = 0
            while chunk := s.recv(65536):
                total += len(chunk)
        self.assertEqual(total, 7 + 20000)

    def test_silent_connection_is_released(self):
        discord = self.discord(after=lambda conn: time.sleep(5))
        with mock.patch.multiple(relay, IDLE_LIMIT=0.3, POLL=0.1):
            s = self.socks(discord.port)
            s.sendall(client_hello())
            s.recv(7)
            started = time.monotonic()
            self.assertEqual(s.recv(10), b"")
        self.assertLess(time.monotonic() - started, 3)

    def test_frozen_handshake_ends_both_directions(self):
        """Windows'ta select, bizim kapattigimiz soket icin uyanmaz."""
        def select(readers, _w, _x, timeout):
            time.sleep(timeout)
            return [], [], []
        ends = [*socket.socketpair(), *socket.socketpair()]
        for s in ends:
            self.addCleanup(s.close)
        result = []
        with mock.patch.multiple(relay, HANDSHAKE_WAIT=0.2, POLL=0.05,
                                 select=mock.Mock(select=select)):
            t = threading.Thread(daemon=True, target=lambda: result.append(
                relay.pump(ends[0], ends[2], self.fail)))
            t.start()
            t.join(3)
        self.assertEqual(result, [False])

    def test_half_close_keeps_the_reply(self):
        def after(conn):
            while conn.recv(100):
                pass
            time.sleep(0.2)
            conn.sendall(b"gec gelen cevap")
        s = self.socks(self.discord(after=after).port)
        s.sendall(client_hello())
        s.recv(7)
        s.sendall(b"istek")
        s.shutdown(socket.SHUT_WR)
        self.assertEqual(s.recv(100), b"gec gelen cevap")

    def test_other_sites_pass_untouched(self):
        srv = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(srv.close)
        s = self.socks(srv.getsockname()[1], host="localhost")
        conn, _ = srv.accept()
        self.addCleanup(conn.close)
        s.sendall(b"merhaba")
        self.assertEqual(conn.recv(100), b"merhaba")
        self.assertEqual(self.proxy.stats.snapshot()["plain"], 1)

    def test_busy_port_moves_to_the_next(self):
        taken = relay.exclusive_socket()
        self.addCleanup(taken.close)
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        self.cfg.listen_port = taken.getsockname()[1]
        proxy = ProxyServer(self.cfg, resolver=FakeResolver())
        with self.assertRaises(relay.PortBusy):
            proxy.bind()
        proxy.bind(tries=5)
        self.addCleanup(proxy.stop)
        self.assertGreater(proxy.address[1], self.cfg.listen_port)


class TransparentTests(EngineCase):
    def connect(self, discord, hello):
        srv = SniProxy(self.cfg, FakeResolver(), port=0, log=self.lines.append)
        srv.bind()
        srv.start()
        self.addCleanup(srv.stop)
        srv.port = discord.port     # gercekte iki taraf da 443
        s = socket.create_connection(srv.address, 10)
        self.addCleanup(s.close)
        s.sendall(hello)
        return s

    def test_updater_traffic_gets_through(self):
        discord = self.discord()
        hello = client_hello()
        s = self.connect(discord, hello)
        self.assertEqual(s.recv(7)[5:], b"ok")
        self.assertEqual(discord.received, [handshake_bytes(hello)])

    def test_foreign_names_are_refused(self):
        discord = self.discord()
        s = self.connect(discord, client_hello("example.com"))
        self.assertEqual(s.recv(10), b"")
        self.assertEqual(discord.accepted, 0)


class StrategyTests(unittest.TestCase):
    def test_every_strategy_keeps_the_message_and_hides_the_name(self):
        hello = client_hello()
        for name in STRATEGY_ORDER:
            with self.subTest(name):
                chunks = tlsutil.build_chunks(hello, name)
                self.assertEqual(handshake_bytes(b"".join(chunks)),
                                 handshake_bytes(hello))
                if ":sni-mid" in name or "shred" in name:
                    self.assertFalse(any(HOST.encode() in c for c in chunks))


class HostsTests(unittest.TestCase):
    # cp1254 ile yazilmis bir yorum: gecerli UTF-8 degil
    ORIGINAL = b"# yaz\xfdc\xfd ayar\xfd\r\n192.168.1.5 yazici\r\n"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "hosts")
        self.write(self.ORIGINAL)
        patcher = mock.patch.object(hostsfile, "is_admin", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, data):
        with open(self.path, "wb") as fh:
            fh.write(data)

    def read(self):
        with open(self.path, "rb") as fh:
            return fh.read()

    def install(self, **kw):
        hostsfile.install(path=self.path, log=lambda *a: None, **kw)

    def remove(self):
        hostsfile.remove(path=self.path, log=lambda *a: None)

    def test_round_trip_is_byte_exact(self):
        self.install()
        self.install(address="127.13.37.1")      # ikinci kurulum blogu tekrarlamaz
        found = hostsfile.entries(self.path)
        self.assertEqual(len(found), len(hostsfile.PINNED_HOSTS))
        self.assertEqual(found[0], ("127.13.37.1", "updates.discord.com"))
        self.remove()
        self.assertEqual(self.read(), self.ORIGINAL)

    def test_lost_end_marker_does_not_eat_user_lines(self):
        self.install()
        self.write(self.read().replace(hostsfile.END.encode(), b"")
                   + b"10.0.0.1 sunucum\r\n")
        self.remove()
        self.assertIn(b"10.0.0.1 sunucum", self.read())
        self.assertNotIn(b"discord.com", self.read())

    def test_unreadable_file_is_not_overwritten(self):
        with mock.patch("builtins.open", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.install()
        self.assertEqual(self.read(), self.ORIGINAL)

    def test_pins_cover_the_updater_and_are_in_scope(self):
        self.assertIn("stable.dl2.discordapp.net", hostsfile.PINNED_HOSTS)
        cfg = Config()
        for name in hostsfile.PINNED_HOSTS + probe.TEST_HOSTS:
            self.assertTrue(cfg.matches(name), name)
        self.assertFalse(cfg.matches("notdiscord.com"))


class LauncherTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = folder.name
        env = {"LOCALAPPDATA": self.root, "APPDATA": self.root, "PROGRAMDATA": ""}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def add(self, *parts, text=""):
        path = os.path.join(self.root, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def test_newest_version_is_numeric(self):
        self.add("Discord", "Discord.exe")
        self.add("Discord", "app-1.0.9273", "Discord.exe")
        newest = self.add("Discord", "app-1.0.10001", "Discord.exe")
        self.add("Discord", "app-1.0.10002", "yarim-kalmis.tmp")
        self.assertEqual(launcher.find_discord(), [("Discord", newest)])
        self.assertEqual(launcher.version_of(newest), "1.0.10001")

    def test_old_update_switch_is_undone(self):
        path = self.add("discord", "settings.json",
                        text='{"SKIP_HOST_UPDATE": true, "x": 1}')
        launcher.restore_host_update(lambda *a: None)
        with open(path) as fh:
            self.assertIn("SKIP_HOST_UPDATE", fh.read())    # yedek yok: bizim degil
        self.add("discord", "settings.json.discordpass-yedek", text='{"x": 1}')
        launcher.restore_host_update(lambda *a: None)
        with open(path) as fh:
            self.assertEqual(fh.read().split(), ["{", '"x":', "1", "}"])


    def read(self, path):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    def test_update_redirect_round_trip(self):
        mine = "http://127.0.0.1:5000/discordpass/"
        path = self.add("discordptb", "settings.json", text='{"x": "ş", "y": {"z": 1}}')
        launcher.redirect_updates("DiscordPTB", mine)
        self.assertEqual(self.read(path)["NEW_UPDATE_ENDPOINT"], mine)
        launcher.redirect_updates("DiscordPTB", None)       # kopru kurulamadi
        self.assertEqual(sorted(self.read(path)),
                         ["DESKTOP_TTI_UPDATE_CHECK_DEADLINE_MS", "x", "y"])
        launcher.restore_updates()
        self.assertEqual(self.read(path), {"x": "ş", "y": {"z": 1}})

    def test_users_own_update_settings_survive(self):
        own = {"NEW_UPDATE_ENDPOINT": "https://ornek.example/",
               "DESKTOP_TTI_UPDATE_CHECK_DEADLINE_MS": 5}
        path = self.add("discord", "settings.json", text=json.dumps(own))
        launcher.redirect_updates("Discord", "http://127.0.0.1:5000/discordpass/")
        launcher.restore_updates()
        self.assertEqual(self.read(path), own)
        broken = self.add("discord", "settings.json", text='{"yarim": ')
        launcher.redirect_updates("Discord", "http://127.0.0.1:5000/discordpass/")
        with open(broken) as fh:
            self.assertEqual(fh.read(), '{"yarim": ')

    def test_updater_log_hides_the_user_name(self):
        self.add("discord", "logs", "Discord_updater_rCURRENT.log", text=(
            '[t] INFO [db]: Opening\n'
            '[t] ERROR [updater_client]: Failed at "C:\\\\Users\\\\Ayse Y\\\\AppData"\n'))
        lines = launcher.updater_log()
        self.assertEqual(len(lines), 1)
        self.assertNotIn("Ayse", lines[0])
        self.assertIn("AppData", lines[0])


class SessionTests(EngineCase):
    """Windows'a ozgu iki uc (bekci ve surec acma) taklit; gerisi gercek."""

    def start(self, **patches):
        self.guard = mock.Mock()
        self.launch = mock.Mock(return_value=(mock.Mock(poll=lambda: None), "x"))
        for target, name, value in (
                (session, "HostsGuard", lambda: self.guard),
                (session, "DohResolver", lambda *a, **kw: FakeResolver()),
                (launcher, "find_discord", lambda: [("Discord", "x")]),
                (launcher, "launch", self.launch),
                (SniProxy, "bind_any", classmethod(
                    lambda cls, cfg, res, port, **kw: self._any_port(cls, cfg, res, kw)))):
            p = mock.patch.object(target, name, patches.get(name, value))
            p.start()
            self.addCleanup(p.stop)
        s = session.Session(self.cfg, session.DESKTOP, log=self.lines.append)
        self.addCleanup(s.stop)
        s.start()
        return s

    @staticmethod
    def _any_port(cls, cfg, resolver, kw):
        srv = cls(cfg, resolver, port=0, **kw)
        srv.bind()
        return srv

    def test_desktop_uses_hosts_and_proxy_together(self):
        s = self.start()
        self.guard.start.assert_called_once_with("127.0.0.1")
        self.assertEqual(self.launch.call_args.args[0], s.port)
        s.stop()
        self.guard.stop.assert_called_once_with()

    def test_updates_go_through_the_bridge_when_it_works(self):
        with mock.patch.object(session.UpdateBridge, "check"):
            s = self.start()
        self.assertRegex(self.launch.call_args.kwargs["updates"],
                         r"^http://127\.0\.0\.1:\d+/discordpass/$")
        s.stop()
        with mock.patch.object(session.UpdateBridge, "check", side_effect=OSError("yok")):
            self.start()
        self.assertIsNone(self.launch.call_args.kwargs["updates"])

    def test_refused_consent_leaves_nothing_behind(self):
        from discordpass.guard import GuardError
        guard = mock.Mock()
        guard.start.side_effect = GuardError("onay yok")
        with self.assertRaisesRegex(session.SessionError, "onay yok"):
            self.start(HostsGuard=lambda: guard)
        guard.stop.assert_called_once_with()
        self.launch.assert_not_called()

    def test_missing_discord_is_reported_before_consent(self):
        with self.assertRaisesRegex(session.SessionError, "bulunamadı"):
            self.start(find_discord=lambda: [])
        self.guard.start.assert_not_called()

    def test_latency_is_measured_while_connected(self):
        answers = iter((41.5, None))
        with mock.patch.object(session, "PING_EVERY", 0.2), \
                mock.patch.object(session, "ping", lambda ip: next(answers, 40.0)):
            s = self.start()
            deadline = time.time() + 5
            while len(s.pings) < 3 and time.time() < deadline:
                time.sleep(0.02)
            s.stop()
        self.assertEqual(list(s.pings)[:3], [41.5, None, 40.0])


class PingTests(unittest.TestCase):
    def test_open_and_closed_port(self):
        srv = socket.create_server(("127.0.0.1", 0))
        port = srv.getsockname()[1]
        self.assertLess(session.ping("127.0.0.1", port), 1000)
        srv.close()
        self.assertIsNone(session.ping("127.0.0.1", port, timeout=0.5))

    def test_summary(self):
        try:
            from discordpass.gui import _ping_stats
        except ImportError:
            self.skipTest("tkinter yok")
        self.assertEqual(_ping_stats([]), ("–", "–", "–"))
        self.assertEqual(_ping_stats([None, None]), ("–", "–", "%100"))
        self.assertEqual(_ping_stats([40, 44, None, 90]), ("44 ms", "4 ms", "%25"))


if __name__ == "__main__":
    unittest.main()
