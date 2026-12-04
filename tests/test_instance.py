"""One window per device: which devices are connected, commands for desktop shortcuts over a
window's socket, and background mode kept across an update restart, a new UI scale and a device
switch. Sockets live in a temporary
folder; nothing is exec'd and no real window is reached."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from openface_mixer import commands, devices, hardware
from openface_mixer.devices import DEVICES
from tests.test_controls import QApplication, WindowCase

REPO = Path(__file__).resolve().parent.parent


# /proc/asound/cards with a Digiface, a UCX II in Class Compliant mode and an onboard card
CARDS = """\
 0 [PCH            ]: HDA-Intel - HDA Intel PCH
                      HDA Intel PCH at 0xf7f10000 irq 32
 1 [USB            ]: USB-Audio - Digiface USB
                      RME Digiface USB (23592011) at usb-0000:00:14.0-2, high speed
 2 [UCXII          ]: USB-Audio - Fireface UCX II (24171230)
                      RME Fireface UCX II (24171230) at usb-0000:00:14.0-3, high speed
"""


class ConnectedTest(unittest.TestCase):
    """Which devices are connected, read from a stand-in /proc/asound and sysfs."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "firewire").mkdir()
        (self.root / "cards").write_text(CARDS)
        for patch in (mock.patch.object(hardware, "ASOUND_CARDS", self.root / "cards"),
                      mock.patch.object(devices, "FIREWIRE_DEVICES", self.root / "firewire")):
            patch.start()
            self.addCleanup(patch.stop)

    def firewire_unit(self, name, spec, version):
        unit = self.root / "firewire" / name
        unit.mkdir()
        (unit / "specifier_id").write_text(spec + "\n")
        (unit / "version").write_text(version + "\n")

    def test_connected(self):
        self.assertEqual(devices.connected(), {"digiface", "ucx2"})
        self.firewire_unit("fw0.0", "0x00609e", "0x010483")      # the computer's controller
        self.firewire_unit("fw1.0", "0x000a35", "0x000001")      # a Fireface 800
        self.assertEqual(devices.connected(), {"digiface", "ucx2", "ff800"})
        (self.root / "cards").write_text("--- no soundcards ---\n")
        self.assertEqual(devices.connected(), {"ff800"})

    def test_nothing_readable(self):
        (self.root / "cards").unlink()
        (self.root / "firewire").rmdir()
        self.assertEqual(devices.connected(), set())


class CommandsTest(unittest.TestCase):
    def test_from_args(self):
        self.assertEqual(commands.from_args(["--device", "ff802", "--dim"]), ["dim"])
        self.assertEqual(commands.from_args(["--mute-main", "--recall", "3", "--show"]),
                         ["mute-main", "recall 3", "show"])
        self.assertEqual(commands.from_args(["--background", "--device", "aio"]), [])
        for bad in (["--recall"], ["--recall", "9"], ["--recall", "0"], ["--recall", "x"]):
            with self.assertRaises(ValueError):
                commands.from_args(bad)

    def test_parse(self):
        self.assertEqual(commands.parse(b"show"), ("show", None))
        self.assertEqual(commands.parse(b" dim \r"), ("dim", None))
        self.assertEqual(commands.parse(b"mute-main"), ("mute-main", None))
        self.assertEqual(commands.parse(b"recall 8"), ("recall", 7))
        for junk in (b"", b"recall", b"recall 9", b"recall 1 2", b"quit", b"dim dim",
                     b"\xff\xfe", b"SHOW", b"recall \xd9\xa3", b" " * 70 + b"dim"):
            self.assertIsNone(commands.parse(junk), junk)

    @unittest.skipUnless(QApplication, "needs PySide6")
    def test_no_mixer_running(self):
        """A command with nothing running says so and exits instead of opening a window."""
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, HOME=tmp, XDG_CONFIG_HOME=f"{tmp}/config", TMPDIR=tmp,
                       XDG_CACHE_HOME=f"{tmp}/cache", QT_QPA_PLATFORM="offscreen")
            for args, message in ((["--dim"], "the RME Fireface 400 mixer is not running"),
                                  (["--recall", "9"], "--recall: a preset number from 1 to 8")):
                p = subprocess.run([sys.executable, "-m", "openface_mixer", "--device", "ff400"]
                                   + args, cwd=REPO, env=env, capture_output=True, text=True,
                                   timeout=60)
                self.assertEqual(p.returncode, 1, p.stderr)
                self.assertIn(f"openface-mixer: {message}", p.stderr)


class FakeWindow:
    """What run() uses of a MainWindow."""

    def __init__(self, dev, background):
        self.dev, self.background = dev, background
        self.shown, self.switch_to, self.reopen_geometry = False, None, None
        self._scale_reopen = False
        self.st = {"desktop_endpoints": []}
        self._start_timer = mock.Mock()
        self._start_timer.isActive.return_value = False
        self.engine_error = None
        self.start_engine = mock.Mock()
        self.engine = mock.Mock()
        self.engine.stop.return_value = None
        self.engine.exit_when_idle.return_value = None
        self.arc, self.remote, self.tray = mock.Mock(), mock.Mock(), mock.Mock()

    def show(self):
        self.shown = True

    def setGeometry(self, geometry):
        pass

    def deleteLater(self):
        pass


@unittest.skipUnless(QApplication, "needs PySide6")
class RunTest(unittest.TestCase):
    def run_windows(self, background, show, switches, running=(), selected=(), restarting=(),
                    captured=()):
        """Run app.run() with each app.exec() ending in the next of switches (a device key the
        window asked for, or None to quit). running: devices that have a window elsewhere.
        Returns (exit code, [(device, background, shown)] of the windows made)."""
        from openface_mixer import app
        windows = []
        script = iter(switches)

        def make(dev, bg):
            windows.append(FakeWindow(dev, bg))
            windows[-1].st["desktop_endpoints"] = ([{
                "id": "test", "name": "Test", "layout": "stereo", "pairs": [0],
                "enabled": True, "inputs": [],
            }] if dev.key in selected else [])
            if dev.key in captured:
                windows[-1].st["desktop_endpoints"].append({
                    "id": "capture", "name": "Capture", "layout": "stereo", "pairs": [2],
                    "enabled": False, "inputs": [{"ch": 0, "stereo": False}],
                })
            windows[-1]._start_timer.isActive.return_value = dev.key in restarting
            return windows[-1]

        def exec_():
            windows[-1].switch_to = next(script)
            return 0

        fake_app = mock.Mock(exec=exec_)
        with mock.patch.object(app, "MainWindow", make), \
                mock.patch.object(app, "tell_running",
                                  lambda dev, line="show": dev.key in running), \
                mock.patch.object(app, "listen", lambda a, dev: mock.Mock()), \
                mock.patch.object(app, "apply_theme"), \
                mock.patch.object(app, "save_device_choice"):
            code = app.run(fake_app, DEVICES["digiface"], background, show)
        for w in windows:
            from openface_mixer import sinks
            assigned = (bool(sinks.active_playback_pairs(w.st["desktop_endpoints"])) or
                        bool(sinks.active_capture_ports(w.st["desktop_endpoints"])))
            if w.switch_to == w.dev.key or assigned:
                w.engine.exit_when_idle.assert_not_called()
            else:
                w.engine.exit_when_idle.assert_called_once_with(True)
            if w.switch_to != w.dev.key and assigned and w._start_timer.isActive():
                w._start_timer.stop.assert_called_once_with()
                w.start_engine.assert_called_once_with()
            else:
                w.start_engine.assert_not_called()
        return code, [(w.dev.key, w.background, w.shown) for w in windows]

    def test_a_background_instance_stays_one(self):
        # started at login, opened, a new UI scale (the same device reopens), then another device
        code, made = self.run_windows(True, False, ["digiface", "ff802", None])
        self.assertEqual(code, 0)
        self.assertEqual(made, [("digiface", True, False), ("digiface", True, True),
                                ("ff802", True, True)])

    def test_a_normal_window_stays_normal(self):
        _code, made = self.run_windows(False, True, ["digiface", None])
        self.assertEqual(made, [("digiface", False, True), ("digiface", False, True)])

    def test_scale_replacement_is_shown_before_old_window_closes(self):
        from openface_mixer import app
        windows, events = [], []

        def make(dev, background):
            w = FakeWindow(dev, background)
            index = len(windows)
            events.append(("build", index))
            w.show = lambda: events.append(("show", index))
            w.close = lambda: events.append(("close", index))
            w.deleteLater = lambda: events.append(("delete", index))
            windows.append(w)
            return w

        def exec_():
            if len(windows) == 1:
                windows[0]._scale_reopen = True
                windows[0].switch_to = windows[0].dev.key
            return 0

        with mock.patch.object(app, "MainWindow", make), \
                mock.patch.object(app, "tell_running", return_value=False), \
                mock.patch.object(app, "listen", return_value=mock.Mock()), \
                mock.patch.object(app, "apply_theme"), \
                mock.patch.object(app, "save_device_choice"):
            app.run(mock.Mock(exec=exec_), DEVICES["digiface"], False, True)
        self.assertEqual(events, [("build", 0), ("show", 0), ("build", 1), ("show", 1),
                                  ("close", 0), ("delete", 0)])

    def test_started_with_show(self):
        _code, made = self.run_windows(True, True, [None])
        self.assertEqual(made, [("digiface", True, True)])

    def test_a_device_with_a_window_already_is_shown_instead(self):
        code, made = self.run_windows(False, True, ["ff802"], running=("ff802",))
        self.assertEqual((code, made), (0, [("digiface", False, True)]))
        code, made = self.run_windows(False, True, [], running=("digiface",))
        self.assertEqual((code, made), (0, []))

    def test_assigned_ports_keep_the_engine_on_quit_and_device_switch(self):
        code, made = self.run_windows(False, True, ["ff802", None],
                                      selected=("digiface", "ff802"), restarting=("ff802",))
        self.assertEqual((code, made), (0, [("digiface", False, True), ("ff802", False, True)]))

    def test_capture_alone_keeps_engine_on_quit(self):
        self.run_windows(False, True, [None], captured=("digiface",), restarting=("digiface",))


@unittest.skipUnless(QApplication, "needs PySide6")
class SocketTest(unittest.TestCase):
    """The protocol end to end, over real sockets in a temporary folder."""

    def setUp(self):
        from openface_mixer import app
        self.app = QApplication.instance() or QApplication([])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.object(app, "socket_name", lambda dev: f"{tmp.name}/{dev.key}")
        patch.start()
        self.addCleanup(patch.stop)
        self.got = {}

    def start(self, key):
        """A running window for this device, that notes what it is told."""
        from openface_mixer import app
        server = app.listen(self.app, DEVICES[key])
        self.addCleanup(server.deleteLater)
        self.addCleanup(server.close)
        got = self.got.setdefault(key, [])
        app.serve(server, lambda cmd, slot: got.append((cmd, slot)))

    def wait(self, key, n):
        end = time.monotonic() + 5
        while len(self.got[key]) < n and time.monotonic() < end:
            self.app.processEvents()
        self.app.processEvents()
        return self.got[key]

    def send_raw(self, key, data):
        from PySide6.QtNetwork import QLocalSocket
        from openface_mixer import app
        sock = QLocalSocket()
        sock.connectToServer(app.socket_name(DEVICES[key]))
        self.assertTrue(sock.waitForConnected(1000))
        sock.write(data)
        sock.waitForBytesWritten(1000)
        sock.disconnectFromServer()

    def test_each_command(self):
        from openface_mixer import app
        self.start("digiface")
        self.assertTrue(app.tell_running(DEVICES["digiface"]))      # a plain second start
        for lines in (["dim"], ["mute-main"], ["recall 3"], ["recall 1", "dim"]):
            self.assertTrue(app.tell_running(DEVICES["digiface"], lines))
        self.assertEqual(self.wait("digiface", 6), [
            ("show", None), ("dim", None), ("mute-main", None), ("recall", 2), ("recall", 0),
            ("dim", None)])

    def test_junk_is_dropped(self):
        self.start("digiface")
        self.send_raw("digiface", b"hello\n\xff\x00\nrecall 9\n" + b"x" * 5000 + b"\ndim\n")
        self.send_raw("digiface", b"")                  # connects and says nothing
        self.send_raw("digiface", b"show")              # no end of line: not a command
        self.send_raw("digiface", b"mute-main\n")
        self.assertEqual(sorted(self.wait("digiface", 2)), [("dim", None), ("mute-main", None)])
        end = time.monotonic() + 0.3
        while time.monotonic() < end:
            self.app.processEvents()
        self.assertEqual(len(self.got["digiface"]), 2)

    def test_a_long_line_in_pieces_is_dropped_whole(self):
        from PySide6.QtNetwork import QLocalSocket
        from openface_mixer import app
        self.start("digiface")
        sock = QLocalSocket()
        sock.connectToServer(app.socket_name(DEVICES["digiface"]))
        self.assertTrue(sock.waitForConnected(1000))
        for piece in (b" " * 100, b"dim\nmute-main\n"):   # the end of the long line looks
            sock.write(piece)                                 # like a command on its own
            sock.waitForBytesWritten(1000)
            end = time.monotonic() + 0.2
            while time.monotonic() < end:
                self.app.processEvents()
        sock.disconnectFromServer()
        self.assertEqual(self.wait("digiface", 1), [("mute-main", None)])

    def test_nothing_running(self):
        from openface_mixer import app
        self.assertFalse(app.tell_running(DEVICES["digiface"], ["dim"]))

    def test_two_devices(self):
        from openface_mixer import app
        self.start("digiface")
        self.start("ff802")
        self.assertTrue(app.tell_running(DEVICES["ff802"], ["dim"]))
        self.assertTrue(app.tell_running(DEVICES["digiface"], ["recall 2"]))
        self.assertEqual(self.wait("ff802", 1), [("dim", None)])
        self.assertEqual(self.wait("digiface", 1), [("recall", 1)])
        self.assertFalse(app.tell_running(DEVICES["ucx2"]))


class CommandWindowTest(WindowCase):
    """What each command does in the window: the same as its button."""

    def test_dim_and_main_mute_toggle(self):
        from openface_mixer import control_room
        w = self.w
        cr = control_room.control_room(w.st)
        main = cr["main"]
        dim, muted = cr["dim"], w.st["out"][main]["mute"]
        w.command("dim")
        self.assertEqual(cr["dim"], not dim)
        self.assertEqual(w.control.buttons["dim"].isChecked(), not dim)
        w.command("dim")
        self.assertEqual(cr["dim"], dim)
        w.command("mute-main")
        self.assertEqual(w.st["out"][main]["mute"], not muted)
        strip = next(s for s in w.row_out.strips if s.pair == main)
        self.assertEqual(strip.mute.isChecked(), not muted)
        w.command("mute-main")
        self.assertEqual(w.st["out"][main]["mute"], muted)

    def test_recall_only_a_filled_slot(self):
        from openface_mixer.model import extract_mix
        w = self.w
        w.presets.store(4, "Late night", extract_mix(w.st))
        self.addCleanup(w.presets.clear, 4)
        self.addCleanup(w.presets.clear, 5)
        with mock.patch.object(w, "replace_mix") as replace:
            w.command("recall", 5)
            replace.assert_not_called()
            w.command("recall", 4)
            replace.assert_called_once()

    def test_show(self):
        w = self.w
        w.hide()
        self.settle()
        w.command("show")
        self.settle()
        self.assertTrue(w.isVisible())


class DeviceListTest(WindowCase):
    def test_connected_devices_are_marked_while_the_list_is_open(self):
        from openface_mixer import settings_panel
        box = self.w.settings.device
        names = [d.name for d in DEVICES.values()]
        with mock.patch.object(settings_panel, "connected", lambda: {"digiface", "ff802usb"}):
            box.showPopup()
            self.settle()
            shown = [box.itemText(i) for i in range(box.count())]
            box.hidePopup()
            self.settle()
        self.assertEqual(shown[:3], ["RME Digiface USB (connected)", "RME Fireface 802",
                                     "RME Fireface 802 (USB) (connected)"])
        self.assertEqual([t.replace(" (connected)", "") for t in shown], names)  # same order
        self.assertEqual([box.itemText(i) for i in range(box.count())], names)
        self.assertEqual(box.currentText(), "RME Digiface USB")
        with mock.patch.object(self.w, "switch_device") as switch:
            self.wheel(box, 0, -120)                # scrolling the settings never switches
        switch.assert_not_called()
        self.assertEqual(box.currentData(), "digiface")


class RestartTest(WindowCase):
    def restart_args(self, background):
        from openface_mixer import app
        w = self.w
        self.addCleanup(setattr, w, "background", w.background)
        w.background = background
        with mock.patch.object(app.QProcess, "startDetached", return_value=(True, 1)) as start, \
                mock.patch.object(QApplication.instance(), "quit"):
            w.restart_app()
        self.addCleanup(w.apply_remote_settings)
        (program, args, _cwd), _kw = start.call_args
        return args

    def test_restart_keeps_background_mode(self):
        self.assertEqual(self.restart_args(True),
                         ["-m", "openface_mixer", "--device", "digiface", "--background",
                          "--show"])
        self.assertEqual(self.restart_args(False), ["-m", "openface_mixer", "--device",
                                                    "digiface"])

    def test_switching_from_background_to_a_running_device_keeps_this_one(self):
        from openface_mixer import app
        w = self.w
        self.addCleanup(setattr, w, "background", w.background)
        w.background = True
        with mock.patch.object(app, "tell_running", return_value=True) as told, \
                mock.patch.object(app.QApplication, "quit") as quit_:
            w.settings.device.setCurrentIndex(w.settings.device.findData("ff802"))
            w.switch_device("ff802")
        told.assert_called_once_with(DEVICES["ff802"])
        quit_.assert_not_called()
        self.assertIsNone(w.switch_to)
        self.assertFalse(w.isVisible())             # hidden, still running
        self.assertEqual(w.settings.device.currentData(), "digiface")
        w.show()
        self.settle()


if __name__ == "__main__":
    unittest.main()
