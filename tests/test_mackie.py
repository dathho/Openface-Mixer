import os
import sys
import unittest
from unittest import mock

from openface_mixer import mackie, model

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None


class MackieTest(unittest.TestCase):
    def test_fader_roundtrip_and_invalid_messages(self):
        for db in (-60.0, -20.0, 0.0, 6.0):
            message = mackie.fader_message(2, db)
            channel, decoded = mackie.decode_fader(message)
            self.assertEqual(channel, 2)
            self.assertAlmostEqual(decoded, db, delta=0.1)
        self.assertEqual(mackie.decode_fader(mackie.fader_message(0, None)),
                         (0, model.NEG_INF))
        for msg in ([0xe9, 0, 0], [0xe0, 128, 0], [0xe0, 0], [0x90, 0, 0]):
            self.assertIsNone(mackie.decode_fader(msg))

    def test_focus_cannot_change_while_a_button_is_held(self):
        router = mackie.FocusRouter()
        router.note([0x90, 0x68, 0x7f])
        self.assertFalse(router.set_focus("daw"))
        self.assertEqual(router.focus, "hardware")
        router.note([0x90, 0x68, 0])
        self.assertTrue(router.set_focus("daw"))

    def test_pickup_requires_a_current_target_and_resets_on_focus_change(self):
        router = mackie.FocusRouter()
        self.assertFalse(router.accept_fader(0, 12000))
        router.set_target(0, 8000)
        self.assertFalse(router.accept_fader(0, 12000))
        self.assertTrue(router.accept_fader(0, 7000))
        self.assertTrue(router.accept_fader(0, 1000))
        self.assertTrue(router.set_focus("daw"))
        self.assertFalse(router.accept_fader(0, 8000))

    def test_remote_fader_change_rearms_pickup(self):
        router = mackie.FocusRouter()
        router.set_target(0, 8000)
        self.assertTrue(router.accept_fader(0, 8000))
        router.set_target(0, 12000)
        self.assertFalse(router.accept_fader(0, 8000))


@unittest.skipUnless(QApplication, "needs PySide6")
class MackiePanelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from openface_mixer.mackie_link import MackiePanel
        self.moves = []
        self.values = [(("play:0", 0), -20.0)]
        self.panel = MackiePanel(lambda: self.values, lambda *args: self.moves.append(args))
        self.ports = {name: mock.Mock() for name in
                      ("surface_in", "surface_out", "daw_in", "daw_out")}
        self.panel.ports = self.ports
        self.addCleanup(self.panel.stop)

    def test_hardware_fader_requires_pickup_and_never_reaches_daw(self):
        self.panel.sync_hardware()
        self.panel.surface_message(mackie.fader_message(0, 0.0))
        self.assertEqual(self.moves, [])
        self.panel.surface_message(mackie.fader_message(0, -20.0))
        self.assertEqual(self.moves, [])
        self.panel.surface_message(mackie.fader_message(0, -19.0))
        self.assertAlmostEqual(self.moves[0][1], -19.0, delta=0.1)
        self.ports["daw_out"].send_message.assert_not_called()

    def test_hardware_pickup_stays_latched_during_fader_moves(self):
        def move(channel, db):
            self.moves.append((channel, db))
            self.values[0] = (self.values[0][0], db)

        self.panel.move_hardware = move
        self.panel.sync_hardware()
        for db in (-20.0, -19.0, -18.0):
            self.panel.surface_message(mackie.fader_message(0, db))
        self.assertEqual(len(self.moves), 2)

    def test_daw_focus_waits_for_feedback_and_forwards_buttons(self):
        self.panel.focus.setCurrentIndex(1)
        self.panel.change_focus(1)
        fader = mackie.fader_message(0, -20.0)
        self.panel.surface_message(fader)
        self.ports["daw_out"].send_message.assert_not_called()
        self.panel.daw_message(fader)
        self.panel.surface_message(fader)
        self.ports["daw_out"].send_message.assert_not_called()
        moved = mackie.fader_message(0, -19.0)
        self.panel.surface_message(moved)
        self.ports["daw_out"].send_message.assert_called_with(moved)
        button = [0x90, 0x5e, 0x7f]
        self.panel.surface_message(button)
        self.ports["daw_out"].send_message.assert_called_with(button)

    def test_motor_feedback_waits_for_touch_release(self):
        self.panel.focus.setCurrentIndex(1)
        self.panel.change_focus(1)
        self.panel.surface_message([0x90, 0x68, 0x7f])
        fader = mackie.fader_message(0, -20.0)
        self.panel.daw_message(fader)
        self.ports["surface_out"].send_message.assert_not_called()
        self.panel.surface_message([0x90, 0x68, 0])
        self.ports["surface_out"].send_message.assert_called_with(fader)

    def test_daw_master_fader_also_requires_feedback(self):
        self.panel.focus.setCurrentIndex(1)
        self.panel.change_focus(1)
        fader = mackie.fader_message(8, -20.0)
        self.panel.surface_message(fader)
        self.ports["daw_out"].send_message.assert_not_called()
        self.panel.daw_message(fader)
        self.panel.surface_message(fader)
        self.ports["daw_out"].send_message.assert_not_called()
        moved = mackie.fader_message(8, -19.0)
        self.panel.surface_message(moved)
        self.ports["daw_out"].send_message.assert_called_with(moved)

    def test_focus_switch_during_press_is_refused(self):
        self.panel.surface_message([0x90, 0x68, 0x7f])
        self.panel.focus.setCurrentIndex(1)
        self.panel.change_focus(1)
        self.assertEqual(self.panel.router.focus, "hardware")
        self.assertEqual(self.panel.focus.currentData(), "hardware")

    def test_missing_optional_dependency_is_reported(self):
        from openface_mixer.mackie_link import MackiePanel
        panel = MackiePanel(lambda: [], lambda *args: None)
        with mock.patch.dict(sys.modules, {"rtmidi": None}):
            panel.enabled.setChecked(True)
        self.assertFalse(panel.enabled.isChecked())
        self.assertIn("Install python-rtmidi", panel.status.text())
        self.assertEqual(panel.ports, {})

    def test_submix_change_during_touch_blocks_fader_until_release(self):
        self.panel.sync_hardware()
        self.panel.surface_message([0x90, 0x68, 0x7f])
        self.panel.surface_message(mackie.fader_message(0, -20.0))
        self.panel.surface_message(mackie.fader_message(0, -19.0))
        self.assertEqual(len(self.moves), 1)
        self.values = [(("play:0", 1), -20.0)]
        self.panel.surface_message(mackie.fader_message(0, -19.0))
        self.assertEqual(len(self.moves), 1)
        self.panel.surface_message([0x90, 0x68, 0])
        self.panel.surface_message(mackie.fader_message(0, -20.0))
        self.panel.surface_message(mackie.fader_message(0, -19.0))
        self.assertEqual(len(self.moves), 2)


if __name__ == "__main__":
    unittest.main()
