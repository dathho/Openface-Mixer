import re
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from openface_mixer import engine
from openface_mixer.devices import DEVICES

LAYOUT = (Path(__file__).resolve().parent.parent / "engine" / "shm_layout.h").read_text()


class SharedMemoryTest(unittest.TestCase):
    """The GUI's side of engine/shm_layout.h, on a file standing in for the segment."""

    def segment(self, version=engine.SHM_VERSION):
        f = tempfile.NamedTemporaryFile()
        self.addCleanup(f.close)
        f.write(struct.pack("<2I", engine.SHM_MAGIC, version).ljust(engine.SHM_SIZE, b"\0"))
        f.flush()
        e = engine.Engine(DEVICES["digiface"])
        e.path = f.name
        self.addCleanup(lambda: e.m and e.m.close())
        return e

    def test_version_matches_the_engine(self):
        version = int(re.search(r"#define OFM_SHM_VERSION (\d+)", LAYOUT).group(1))
        self.assertEqual(engine.SHM_VERSION, version)
        # the header's words in order: the GUI's heartbeat is the first after dev_status2
        fields = re.findall(r"^\tuint32_t (\w+)", LAYOUT, re.M)
        self.assertEqual(fields.index("gui_heartbeat"), engine.HDR_GUI_HEARTBEAT)
        self.assertEqual(fields.index("dev_status2"), engine.HDR_DEV_STATUS2)
        self.assertEqual(fields.index("exit_when_idle"), engine.HDR_EXIT_WHEN_IDLE)
        # the offsets tests/test_engine_loop.c takes from the struct itself
        self.assertEqual((engine.OFF_GAIN, engine.OFF_OUT_GAIN, engine.OFF_PEAK_SRC,
                          engine.OFF_PEAK_OUT, engine.OFF_DEV_CONFIG, engine.OFF_DEV_CMD,
                          engine.OFF_RMS_SRC, engine.OFF_RMS_OUT, engine.OFF_OVER_SRC,
                          engine.OFF_OVER_OUT, engine.OFF_PW, engine.OFF_CAPTURE_GAIN,
                          engine.OFF_DESKTOP_LINKS, engine.SHM_SIZE),
                         (64, 70752, 71128, 71880, 72256, 72260, 88644, 89396, 89772, 90524,
                          90900, 90916, 91668, 91700))
        # the meter extras, in this order after the command slots
        self.assertEqual(re.findall(r"^\tfloat (\w+)\[", LAYOUT, re.M)[-4:],
                         ["rms_src", "rms_out", "over_src", "over_out"])

    def test_reading_the_meters_moves_the_heartbeat(self):
        e = self.segment()
        peak = engine.OFF_PEAK_SRC + 4 * 3
        self.assertTrue(e.attach())
        struct.pack_into("<f", e.m, peak, 0.5)
        struct.pack_into("<f", e.m, engine.OFF_RMS_SRC + 4 * 3, 0.25)
        struct.pack_into("<f", e.m, engine.OFF_RMS_OUT + 4 * 35, 0.125)
        struct.pack_into("<f", e.m, engine.OFF_OVER_OUT + 4 * 35, 3.0)
        src, out, rms_src, rms_out, over_src, over_out = e.read_peaks()
        self.assertEqual((src[3], rms_src[3], rms_out[35], over_out[35]), (0.5, 0.25, 0.125, 3))
        self.assertEqual((len(src), len(out), len(rms_src), len(rms_out), len(over_src),
                          len(over_out)), (188, 94, 188, 94, 188, 94))
        self.assertEqual(e.header()[engine.HDR_GUI_HEARTBEAT], 1)
        src, _out, rms_src, rms_out, _over_src, over_out = e.read_peaks()
        self.assertEqual((src[3], rms_src[3], rms_out[35], over_out[35]), (0, 0, 0, 0))  # reset
        self.assertEqual(e.header()[engine.HDR_GUI_HEARTBEAT], 2)
        struct.pack_into("<I", e.m, 4 * engine.HDR_GUI_HEARTBEAT, 0xFFFFFFFF)
        e.read_peaks()
        self.assertEqual(e.header()[engine.HDR_GUI_HEARTBEAT], 0)      # wraps, never overflows
        # nothing else in the header is the GUI's to write
        self.assertEqual(e.header()[:engine.HDR_GUI_HEARTBEAT],
                         (engine.SHM_MAGIC, engine.SHM_VERSION) + (0,) * 11)

    def test_pipewire_block(self):
        """The engine's PipeWire status, and the GUI's word that has it read sinks.conf."""
        e = self.segment()
        self.assertTrue(e.attach())
        struct.pack_into("<3I", e.m, engine.OFF_PW + 4, 1, 3, 2)
        struct.pack_into("<8I", e.m, engine.OFF_DESKTOP_LINKS, 1, 2, 4, 8, 16, 32, 64, 128)
        with mock.patch.object(e, "pid_alive", return_value=True):
            s = e.status()
        self.assertEqual((s["pipewire"], s["pw_nodes"], s["pw_linked"]), (True, 3, 2))
        self.assertEqual(s["desktop_play_links"], (1, 2))
        self.assertEqual(s["desktop_capture_links"], (4, 8, 16, 32, 64, 128))
        e.reload_sinks()
        e.reload_sinks()
        self.assertEqual(struct.unpack_from("<4I", e.m, engine.OFF_PW), (2, 1, 3, 2))
        e.read_peaks()                  # zeroes the meters up to the block, not the block
        self.assertEqual(struct.unpack_from("<4I", e.m, engine.OFF_PW), (2, 1, 3, 2))
        struct.pack_into("<I", e.m, engine.OFF_PW, 0xFFFFFFFF)
        e.reload_sinks()
        self.assertEqual(struct.unpack_from("<I", e.m, engine.OFF_PW), (0,))

    def test_capture_gain_is_written_to_its_independent_slot(self):
        e = self.segment()
        with mock.patch.object(e, "pid_alive", return_value=True):
            e.write_capture_gain(5, 0.25)
        self.assertEqual(struct.unpack_from("<f", e.m, engine.OFF_CAPTURE_GAIN + 5 * 4)[0], 0.25)

    def test_exit_request_can_be_cancelled_by_reattaching(self):
        e = self.segment()
        self.assertTrue(e.attach())
        with mock.patch.object(e, "pid_alive", return_value=True):
            e.exit_when_idle(True)
            self.assertEqual(e.header()[engine.HDR_EXIT_WHEN_IDLE], 1)
            e.exit_when_idle(False)
            self.assertEqual(e.header()[engine.HDR_EXIT_WHEN_IDLE], 0)

    def test_exit_cancels_engine_still_starting(self):
        e = self.segment()
        e._started = True
        e._process = mock.Mock()
        e._process.poll.return_value = None
        with mock.patch.object(e, "has_service", return_value=False):
            self.assertIsNone(e.exit_when_idle(True))
        e._process.terminate.assert_called_once_with()

    def test_an_engine_from_another_version(self):
        """During an update one side is older for a moment: the window shows the engine as
        stopped and asks for a restart, and what it writes stays inside the segment."""
        for version in (engine.SHM_VERSION - 1, engine.SHM_VERSION + 1):
            e = self.segment(version)
            self.assertTrue(e.outdated())
            self.assertIsNone(e.status())
            self.assertFalse(e.pid_alive())
            e.read_peaks()
            self.assertEqual(e.header()[engine.HDR_GUI_HEARTBEAT], 1)
            self.assertEqual(Path(e.path).stat().st_size, engine.SHM_SIZE)
        self.assertFalse(self.segment().outdated())

    def test_stop_ends_an_engine_of_another_version_too(self):
        """Without systemd the window stops the engine by the process id in the segment. An
        older engine has to go as well: the new one does not start beside it."""
        for version in (engine.SHM_VERSION - 1, engine.SHM_VERSION):
            e = self.segment(version)
            self.assertTrue(e.attach())
            struct.pack_into("<I", e.m, 4 * engine.HDR_PID, 4321)
            with mock.patch.object(e, "has_service", return_value=False), \
                    mock.patch.object(engine.os, "kill") as kill:
                with mock.patch.object(engine.Path, "read_text", return_value="openface-mixer-\n"):
                    self.assertEqual(e.pid_alive(), version == engine.SHM_VERSION)
                    e.stop()
                kill.assert_called_once_with(4321, 15)
                # the number belongs to another program by now, or to nobody: left alone
                with mock.patch.object(engine.Path, "read_text", return_value="bash\n"):
                    e.stop()
                with mock.patch.object(engine.Path, "read_text", side_effect=FileNotFoundError):
                    e.stop()
                    self.assertFalse(e.pid_alive())
                struct.pack_into("<I", e.m, 4 * engine.HDR_PID, 0)      # a clean shutdown
                e.stop()
                kill.assert_called_once_with(4321, 15)

    def test_stop_ends_an_older_engine_with_a_smaller_segment(self):
        """Version 7 had no meter extras: its segment is too small to map, but its header
        still names the engine to stop."""
        f = tempfile.NamedTemporaryFile()
        self.addCleanup(f.close)
        f.write(struct.pack("<7I", engine.SHM_MAGIC, 7, 0, 0, 0, 0, 4321).ljust(27396, b"\0"))
        f.flush()
        e = engine.Engine(DEVICES["digiface"])
        e.path = f.name
        with mock.patch.object(e, "has_service", return_value=False), \
                mock.patch.object(engine.os, "kill") as kill, \
                mock.patch.object(engine.Path, "read_text", return_value="openface-mixer-\n"):
            self.assertTrue(e.outdated())
            self.assertFalse(e.attach())
            self.assertIsNone(e.status())
            e.stop()
        kill.assert_called_once_with(4321, 15)
        self.assertEqual(Path(f.name).stat().st_size, 27396)    # the GUI wrote nothing to it

    def test_stop_also_ends_a_standalone_engine_when_a_service_exists(self):
        e = self.segment(engine.SHM_VERSION - 1)
        self.assertTrue(e.attach())
        struct.pack_into("<I", e.m, 4 * engine.HDR_PID, 4321)
        with mock.patch.object(e, "has_service", return_value=True), \
                mock.patch.object(engine.subprocess, "run",
                                  return_value=mock.Mock(returncode=0)) as run, \
                mock.patch.object(engine.os, "kill") as kill, \
                mock.patch.object(engine.Path, "read_text", return_value="openface-mixer-\n"):
            e.stop()
        run.assert_called_once()
        kill.assert_called_once_with(4321, 15)

    def test_stop_reports_service_and_signal_failures(self):
        e = self.segment()
        with mock.patch.object(e, "has_service", return_value=True), \
                mock.patch.object(engine.subprocess, "run",
                                  return_value=mock.Mock(returncode=1, stderr="access denied")):
            self.assertEqual(e.stop(), "access denied")
        with mock.patch.object(e, "has_service", return_value=False), \
                mock.patch.object(e, "pid", return_value=4321), \
                mock.patch.object(engine.os, "kill", side_effect=PermissionError("denied")):
            self.assertIn("denied", e.stop())


class ServiceTest(unittest.TestCase):
    """The app starts engines on demand and configures per-device login startup."""

    def run_recorded(self, call):
        calls = []

        def run(cmd, **_kw):
            calls.append(cmd)
            return mock.Mock(returncode=0, stdout="enabled\n", stderr="")
        with mock.patch.object(engine.subprocess, "run", run):
            call()
        return [c[2:] for c in calls if c[:2] == ["systemctl", "--user"]]

    def test_start_uses_the_service_only_when_the_app_starts(self):
        for key, unit in (("digiface", "openface-mixer-engine.service"),
                          ("ff802", "openface-mixer-engine@ff802.service")):
            e = engine.Engine(DEVICES[key])
            with mock.patch.object(e, "checkout_binary", return_value=None):
                self.assertEqual(self.run_recorded(e.start), [["cat", unit], ["start", unit]])

    def test_login_start_enables_and_disables_without_stopping(self):
        for key in ("digiface", "ff802"):
            e = engine.Engine(DEVICES[key])
            self.assertEqual(self.run_recorded(lambda: e.set_login_start(True)),
                             [["cat", e.dev.service], ["enable", e.dev.service],
                              ["is-enabled", e.dev.service]])
            self.assertEqual(self.run_recorded(lambda: e.set_login_start(False)),
                             [["cat", e.dev.service], ["disable", e.dev.service]])

    def test_login_start_reports_missing_service_and_failures(self):
        e = engine.Engine(DEVICES["digiface"])
        with mock.patch.object(e, "has_service", return_value=False):
            self.assertIn("will not start at login", e.set_login_start(True))
            self.assertIsNone(e.set_login_start(False))
        with mock.patch.object(e, "has_service", return_value=True), \
                mock.patch.object(engine.subprocess, "run",
                                  return_value=mock.Mock(returncode=1, stderr="access denied")):
            self.assertIn("access denied", e.set_login_start(True))
        with mock.patch.object(e, "has_service", side_effect=FileNotFoundError("systemctl")):
            self.assertIn("systemctl", e.set_login_start(True))

    def test_login_start_reports_static_and_runtime_only_services(self):
        e = engine.Engine(DEVICES["ufxfw"])
        for state in ("static", "enabled-runtime"):
            with self.subTest(state=state), \
                    mock.patch.object(e, "has_service", return_value=True), \
                    mock.patch.object(engine.subprocess, "run", side_effect=[
                        mock.Mock(returncode=0, stderr=""),
                        mock.Mock(returncode=0, stdout=state + "\n", stderr=""),
                    ]):
                self.assertIn("will not start at login", e.set_login_start(True))

    def test_checkout_starts_its_built_engine_instead_of_an_installed_service(self):
        e = engine.Engine(DEVICES["ufxfw"])
        with tempfile.TemporaryDirectory() as tmp:
            binary_path = Path(tmp) / "engine"
            binary_path.touch(mode=0o755)
            self._check_checkout_start(e, str(binary_path), tmp)

    def _check_checkout_start(self, e, path, tmp):
        with mock.patch.object(e, "checkout_binary", return_value=path) as binary, \
                mock.patch.object(e, "has_service", return_value=True), \
                mock.patch.object(engine.subprocess, "Popen") as start, \
                mock.patch.object(engine, "CACHE_DIR", Path(tmp)):
            ok, _ = e.start()
        self.assertTrue(ok)
        binary.assert_called_once_with()
        self.assertEqual(start.call_args.args[0],
                         [path, "--device", "ufxfw"])


if __name__ == "__main__":
    unittest.main()
