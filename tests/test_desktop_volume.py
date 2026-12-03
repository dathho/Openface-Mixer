"""Desktop sink controls use asynchronous pactl and never touch the real sound server."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from tests.test_controls import QApplication

if QApplication:
    from PySide6.QtTest import QTest
    from openface_mixer.desktop_volume import DesktopVolume
    from openface_mixer.model import NEG_INF


@unittest.skipUnless(QApplication, "needs PySide6")
class DesktopVolumeTest(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.state = root / "state.json"
        self.state.write_text(json.dumps({
            "name": "ofm_sink_test", "volume": {"front-left": {"value": 65536},
                                                "front-right": {"value": 65536}},
            "mute": False,
        }))
        pactl = root / "pactl"
        pactl.write_text("""#!/usr/bin/python3
import json, os, sys
from pathlib import Path
p = Path(os.environ["OFM_TEST_SINK"])
s = json.loads(p.read_text())
args = sys.argv[1:]
if args[:3] == ["-f", "json", "list"]:
    print(json.dumps([s]))
elif args[0] == "set-sink-volume":
    for channel in s["volume"].values():
        channel["value"] = int(args[2])
    p.write_text(json.dumps(s))
elif args[0] == "set-sink-mute":
    s["mute"] = args[2] == "1"
    p.write_text(json.dumps(s))
else:
    sys.exit(1)
""")
        pactl.chmod(0o755)
        self.env = mock.patch.dict(os.environ, {"PATH": str(root), "OFM_TEST_SINK": str(self.state)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.volume = DesktopVolume()
        self.addCleanup(self.close_volume)
        self.volume.watch(["ofm_sink_test"])
        self.wait_for(lambda: "ofm_sink_test" in self.volume.values)

    def close_volume(self):
        self.volume.timer.stop()
        self.wait_for(lambda: self.volume.current is None)
        self.volume.deleteLater()

    def wait_for(self, condition):
        for _ in range(250):
            if condition():
                return
            QTest.qWait(20)
        self.fail("Timed out waiting for desktop volume")

    def test_async_volume_mute_external_change_and_zero(self):
        name = "ofm_sink_test"
        self.volume.set_volume(name, -6.0)
        self.volume.set_volume(name, -12.0)
        self.volume.set_mute(name, True)
        self.wait_for(lambda: self.volume.current is None and not self.volume.pending)
        state = json.loads(self.state.read_text())
        self.assertEqual([x["value"] for x in state["volume"].values()],
                         [round(65536 * 10 ** (-12 / 60))] * 2)
        self.assertTrue(state["mute"])
        self.assertAlmostEqual(self.volume.values[name][0], -12.0, places=2)
        state["mute"] = False
        self.state.write_text(json.dumps(state))
        self.volume.poll()
        self.wait_for(lambda: self.volume.current is None)
        self.assertFalse(self.volume.values[name][1])
        self.volume.set_volume(name, NEG_INF)
        self.wait_for(lambda: self.volume.current is None and not self.volume.pending)
        self.assertEqual(self.volume.values[name][0], NEG_INF)

    def test_command_error_is_reported_and_failed_poll_disables_device(self):
        errors = []
        self.volume.error.connect(errors.append)
        pactl = self.state.parent / "pactl"
        pactl.write_text("#!/usr/bin/python3\nimport sys\n"
                         "print('test failure', file=sys.stderr)\nsys.exit(1)\n")
        self.volume.set_volume("ofm_sink_test", -6)
        self.wait_for(lambda: self.volume.current is None)
        self.assertTrue(any("test failure" in message for message in errors))
        self.assertNotIn("ofm_sink_test", self.volume.values)
