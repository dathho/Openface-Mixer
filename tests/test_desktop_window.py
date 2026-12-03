"""The Clock section's PipeWire rate and buffer, on the real window offscreen.

The engine and system are stubbed; pw-metadata is stubbed so no command is run.
"""
import subprocess
import unittest
from unittest import mock

from tests.test_controls import WindowCase

HINT = "PipeWire's rate and buffer apply to every program and device."


def done(code=0, stderr=""):
    return subprocess.CompletedProcess([], code, "", stderr)


class PipeWireClockTest(WindowCase):
    SETTINGS = {"clock.force-rate": 0, "clock.force-quantum": 0, "clock.min-quantum": 32,
                "clock.max-quantum": 2048}

    def setUp(self):
        from openface_mixer import hardware, settings_panel
        self.hardware, self.sp, self.p = hardware, settings_panel, self.w.settings
        self.notices = []
        self.p.notice.connect(self.notices.append)
        self.addCleanup(self.p.notice.disconnect, self.notices.append)
        self.reading = mock.patch.object(self.p, "read_pw_clock")
        self.reads = self.reading.start()
        self.addCleanup(self.reading.stop)

    def items(self, combo):
        return [combo.itemText(i) for i in range(combo.count())]

    def choose(self, combo, data, answer=None):
        with mock.patch.object(self.hardware.subprocess, "run",
                               return_value=answer or done()) as run:
            i = combo.findData(data)
            combo.setCurrentIndex(i)
            combo.activated.emit(i)
        return [c.args[0] for c in run.call_args_list]

    def test_the_rows(self):
        p = self.p
        grid = p.clock_grid
        keys = [grid.itemAtPosition(r, 0).widget().text() for r in range(grid.rowCount())
                if grid.itemAtPosition(r, 0)]
        self.assertEqual(keys[-3:], ["PipeWire rate", "Buffer", HINT])
        self.assertIn("every program and every device, until PipeWire restarts",
                      p.pw_rate.toolTip())
        p._show_pw_clock(None)
        self.assertFalse(p.pw_rate.isEnabled() or p.pw_quantum.isEnabled())
        p._show_pw_clock(dict(self.SETTINGS))
        self.assertTrue(p.pw_rate.isEnabled() and p.pw_quantum.isEnabled())
        self.assertEqual(self.items(p.pw_rate), ["Auto", "44.1 kHz", "48 kHz", "88.2 kHz",
                                                 "96 kHz", "176.4 kHz", "192 kHz"])
        self.assertEqual(self.items(p.pw_quantum),
                         ["Auto", "32", "64", "128", "256", "512", "1024", "2048"])
        self.assertEqual((p.pw_rate.currentText(), p.pw_quantum.currentText()), ("Auto", "Auto"))
        p._show_pw_clock({**self.SETTINGS, "clock.min-quantum": 64,
                          "clock.max-quantum": 1024, "clock.force-quantum": 48})
        self.assertEqual(self.items(p.pw_quantum),
                         ["Auto", "48", "64", "128", "256", "512", "1024"])
        self.assertEqual(p.pw_quantum.currentText(), "48")

    def test_setting_and_auto(self):
        p = self.p
        p._show_pw_clock(dict(self.SETTINGS))
        self.assertEqual(self.choose(p.pw_rate, 0), [])
        self.reads.assert_not_called()
        self.assertEqual(self.choose(p.pw_rate, 96000),
                         [["pw-metadata", "-n", "settings", "0", "clock.force-rate", "96000"]])
        self.assertEqual(self.choose(p.pw_quantum, 128),
                         [["pw-metadata", "-n", "settings", "0", "clock.force-quantum", "128"]])
        self.assertEqual(self.reads.call_count, 2)
        p._show_pw_clock({**self.SETTINGS, "clock.force-rate": 96000})
        self.assertEqual(p.pw_rate.currentText(), "96 kHz")
        self.assertEqual(self.choose(p.pw_rate, 0),
                         [["pw-metadata", "-n", "settings", "0", "clock.force-rate", "0"]])
        self.assertEqual(self.notices, [])

    def test_a_failure_is_shown(self):
        p = self.p
        p._show_pw_clock(dict(self.SETTINGS))
        self.choose(p.pw_rate, 48000, done(255, "can't connect: Host is down"))
        self.assertEqual(self.notices, ["Not changed: PipeWire is not running"])

    def test_read(self):
        self.reading.stop()
        with mock.patch.object(self.sp, "pw_clock",
                               return_value={**self.SETTINGS, "clock.force-quantum": 512}):
            self.p.read_pw_clock()
        self.assertEqual(self.p.pw_quantum.currentText(), "512")


class RayDATClockTest(WindowCase):
    device = "raydat"

    def test_the_rows_follow_the_cards_own(self):
        p = self.w.settings
        grid = p.clock_grid
        keys = [grid.itemAtPosition(r, 0).widget().text() for r in range(grid.rowCount())
                if grid.itemAtPosition(r, 0)]
        self.assertEqual(keys, ["Clock mode", "Sample rate", "Prefer", "Internal rate",
                                "PipeWire rate", "Buffer", HINT])
        self.assertIn("Internal rate", p.pw_rate.toolTip())


class DesktopAudioTest(WindowCase):
    def test_output_device_names_and_capture_selection_labels(self):
        from openface_mixer import sinks
        p = self.w.settings
        self.addCleanup(p._desktop_audio_none)
        self.addCleanup(p._desktop_capture_none)
        if not self.w.st["desktop_endpoints"]:
            self.w.st["desktop_endpoints"] = sinks.default_endpoints(self.w.dev)
            p._refresh_desktop_audio_button()
        p.desktop_capture_actions[(0, False)].setChecked(True)
        self.settle()
        self.assertIn("Openface Mixer Playback", p.desktop_audio_btn.text())
        self.assertNotEqual(p.desktop_capture_btn.text(), "None")
        self.assertLess(p.desktop_capture_btn.font().pixelSize(),
                        p.desktop_capture_menu.font().pixelSize())
        for action in p.desktop_capture_menu.actions():
            if action.menu():
                self.assertEqual(action.menu().font().pixelSize(),
                                 p.desktop_capture_menu.font().pixelSize())

    def test_capture_strip_has_the_channel_menu_and_recording_gain_actions(self):
        from PySide6.QtGui import QContextMenuEvent
        from PySide6.QtWidgets import QApplication, QMenu
        from openface_mixer import app

        p = self.w.settings
        self.addCleanup(p._desktop_capture_none)
        p.desktop_capture_actions[(0, False)].trigger()
        strip = self.w.control_capture_strips[0]
        self.assertEqual(strip.name_badge.text(), "M")
        menus = []

        class Menu(QMenu):
            def exec(self, *_args):
                menus.append(self)

        with mock.patch.object(app, "QMenu", Menu):
            point = strip.fader.rect().center()
            event = QContextMenuEvent(QContextMenuEvent.Mouse, point,
                                      strip.fader.mapToGlobal(point))
            QApplication.sendEvent(strip.fader, event)

        menu = menus[0]
        actions = {action.text(): action for action in menu.actions()}
        self.assertIn("Rename…", actions)
        self.assertIsNotNone(actions["Color"].menu())
        self.assertIsNotNone(actions["Icon"].menu())
        self.assertIn("Fader group", actions)
        self.assertIn("Fader to 0 dB", actions)
        self.assertIn("Fader to -∞", actions)
        self.assertNotIn("Hide channel", actions)

        with mock.patch.object(self.w.engine, "write_capture_gain") as write_capture, \
                mock.patch.object(self.w.engine, "write_matrix") as write_matrix:
            actions["Fader to 0 dB"].trigger()
            write_capture.assert_called_once_with(strip.capture_slot, 1.0)
            write_matrix.assert_not_called()
            self.assertEqual(self.w.st["desktop_capture_levels"][str(strip.capture_slot)], 0.0)

        with mock.patch.object(app.QInputDialog, "getText", return_value=("Desk Mic", True)):
            sink_label = self.w.control_capture_strips[0].destination.text()
            actions["Rename…"].trigger()
        self.assertEqual(self.w.st["names"]["in:0"], "Desk Mic")
        renamed = self.w.control_capture_strips[0]
        self.assertEqual(renamed.name, "Desk Mic")
        self.assertEqual(renamed.destination.text(), sink_label)
        self.assertIn(f"Hardware input: {sink_label}", renamed.destination.toolTip())

    def test_capture_strip_names_have_bold_mode_badges(self):
        from PySide6.QtGui import QFont
        from openface_mixer.theme import CYAN

        p = self.w.settings
        self.addCleanup(p._desktop_capture_none)
        p.desktop_capture_actions[(0, False)].trigger()
        p.desktop_capture_actions[(0, True)].trigger()
        badges = {strip.name_badge.text(): strip.name_badge
                  for strip in self.w.control_capture_strips}
        self.assertEqual(set(badges), {"M", "S"})
        for badge in badges.values():
            self.assertGreaterEqual(badge.font().weight(), QFont.Bold)
            self.assertIn(CYAN.name(), badge.styleSheet())

    def test_settings_show_hardware_inputs_before_outputs(self):
        p = self.w.settings
        grid = p.desktop_capture_btn.parentWidget().layout()
        self.assertEqual(grid.itemAtPosition(0, 0).widget().text(), "Hardware inputs")
        self.assertIs(grid.itemAtPosition(0, 1).widget(), p.desktop_capture_btn)
        self.assertEqual(grid.itemAtPosition(1, 0).widget().text(), "Playback channels")
        self.assertIs(grid.itemAtPosition(1, 1).widget(), p.desktop_audio_btn)

    def test_capture_strips_control_independent_recording_gains(self):
        from openface_mixer import config, model as m
        p = self.w.settings
        self.addCleanup(p._desktop_capture_none)
        p.desktop_capture_actions[(0, False)].setChecked(True)
        p.desktop_capture_actions[(0, True)].setChecked(True)
        self.settle()
        self.assertEqual([s.channels for s in self.w.control_capture_strips], [[0], [0, 1]])
        mono, stereo = self.w.control_capture_strips
        self.assertEqual(self.w.control_capture.geometry().right(), self.w.row_in.width() - 1)
        before = m.extract_mix(self.w.st)
        with mock.patch.object(self.w.engine, "write_capture_gain") as write:
            mono.fader.move_to(-6)
            write.assert_called_with(0, m.db2lin(-6))
            stereo.fader.move_to(-12)
            write.assert_called_with(1, m.db2lin(-12))
        self.assertEqual(m.extract_mix(self.w.st), before)
        self.assertAlmostEqual(mono.fader.db(), -6)
        self.assertAlmostEqual(stereo.fader.db(), -12)
        with mock.patch.object(self.w.engine, "reload_sinks") as reload_sinks:
            self.w.save()
            reload_sinks.assert_not_called()
        text = (config.device_dir(self.w.dev) / "capture-levels.conf").read_text()
        self.assertIn("ofm_in_1 0 0.501187", text)
        self.assertIn("ofm_in_1_2 1 0.251188", text)
        with mock.patch.object(self.w.engine, "write_capture_gain") as write:
            mono.fader.move_to(m.NEG_INF)
            write.assert_called_with(0, 0.0)
        self.assertIsNone(self.w.st["desktop_capture_levels"]["0"])
        mono.fader.move_to(-6)
        self.w.row_in.set_folded(True)
        self.assertTrue(mono.folded)
        self.w.row_in.set_folded(False)
        box = p.show_boxes[m.CONTROL_ROOM_VIEW]
        self.addCleanup(box.setChecked, True)
        box.setChecked(False)
        self.assertTrue(self.w.control_capture.isHidden())
        self.assertEqual(self.w.st["desktop_capture_levels"], {"0": -6.0, "1": -12.0})
        box.setChecked(True)
        p.desktop_capture_actions[(0, False)].setChecked(False)
        self.assertEqual([s.channels for s in self.w.control_capture_strips], [[0, 1]])

    def test_capture_selector_keeps_devices_and_gains_when_sources_overlap(self):
        from PySide6.QtWidgets import QFrame, QPushButton
        from openface_mixer import config
        p = self.w.settings
        p.desktop_capture_none_action.trigger()
        levels = dict(self.w.st["desktop_capture_levels"])
        self.addCleanup(self.w.st.__setitem__, "desktop_capture_levels", levels)
        self.addCleanup(p._desktop_capture_none)
        p.desktop_capture_actions[(0, False)].setChecked(True)
        p.desktop_capture_actions[(2, False)].setChecked(True)
        first, second = self.w.control_capture_strips
        first.fader.move_to(-6)
        second.fader.move_to(-12)
        self.assertFalse(first.destination.isHidden())
        first.destination.click()
        popup = next(w for w in self.w.findChildren(QFrame)
                     if w.objectName() == "destinations" and w.isVisible())
        target = self.w.label("in", 2, False)
        button = next(b for b in popup.findChildren(QPushButton) if b.text() == target)
        with mock.patch.object(self.w.engine, "reload_sinks") as reload_sinks:
            button.click()
            reload_sinks.assert_called_once()
        self.settle()
        self.assertEqual(self.w.st["desktop_capture"],
                         [{"ch": 2, "stereo": False, "id": 0}, {"ch": 2, "stereo": False}])
        first, second = self.w.control_capture_strips
        self.assertEqual([s.capture_slot for s in (first, second)], [0, 4])
        self.assertAlmostEqual(first.fader.db(), -6)
        self.assertAlmostEqual(second.fader.db(), -12)
        self.assertIn(target, first.destination.toolTip())
        self.assertTrue(p.desktop_capture_actions[(0, False)].isChecked())
        self.assertTrue(p.desktop_capture_actions[(2, False)].isChecked())
        text = config.sinks_file(self.w.dev).read_text()
        self.assertIn("source ofm_in_1 2 -1", text)
        self.assertIn("source ofm_in_3 2 -1", text)
        saved, problem = config.load_state(self.w.dev)
        self.assertIsNone(problem)
        self.assertEqual(saved["desktop_capture"], self.w.st["desktop_capture"])
        self.assertEqual(saved["desktop_capture_levels"], {"0": -6.0, "4": -12.0})
        with mock.patch.object(self.w.engine, "reload_sinks") as reload_sinks:
            self.w.select_capture_source(0, 2)
            reload_sinks.assert_not_called()
        p.desktop_capture_actions[(0, False)].setChecked(False)
        self.assertEqual(self.w.st["desktop_capture"], [{"ch": 2, "stereo": False}])

    def test_capture_strip_follows_sample_rate_and_input_meter(self):
        from openface_mixer import model as m
        p = self.w.settings
        self.addCleanup(p._desktop_capture_none)
        p.desktop_capture_actions[(0, False)].setChecked(True)
        p.desktop_capture_actions[(12, False)].setChecked(True)
        src, out = [0.0] * m.N_SRC, [0.0] * m.N_OUT
        src[0], src[12] = 0.6, 0.4
        with mock.patch.object(self.w.engine, "read_peaks",
                               return_value=(src, out, src, out, src, out)):
            self.w.update_meters()
        for strip in self.w.control_capture_strips:
            self.assertEqual(strip.meter.levels[0], self.w.strips[strip.key].meter.levels[0])
        self.w.mode = 4
        self.w.rebuild_all()
        self.assertEqual([s.channels for s in self.w.control_capture_strips], [[0]])
        self.w.mode = 1
        self.w.rebuild_all()
        self.assertEqual([s.channels for s in self.w.control_capture_strips], [[0], [12]])

    def test_capture_selector_rejects_unavailable_or_non_pair_sources(self):
        p = self.w.settings
        self.addCleanup(p._desktop_capture_none)
        p.desktop_capture_actions[(0, True)].setChecked(True)
        with mock.patch.object(self.w.engine, "reload_sinks") as reload_sinks:
            with self.assertRaises(ValueError):
                self.w.select_capture_source(1, 3)
            self.w.mode = 4
            try:
                with self.assertRaises(ValueError):
                    self.w.select_capture_source(1, 12)
            finally:
                self.w.mode = 1
            with self.assertRaises(ValueError):
                self.w.select_capture_source(999, 0)
            reload_sinks.assert_not_called()
        self.assertEqual(self.w.st["desktop_capture"], [{"ch": 0, "stereo": True}])

    def test_capture_devices_can_be_selected_and_removed_independently(self):
        from openface_mixer import config
        p = self.w.settings
        p.desktop_capture_none_action.trigger()
        with mock.patch.object(self.w.engine, "reload_sinks") as reload:
            p.desktop_capture_actions[(0, False)].trigger()
            p.desktop_capture_actions[(2, True)].trigger()
            self.assertEqual(self.w.st["desktop_capture"],
                             [{"ch": 0, "stereo": False}, {"ch": 2, "stereo": True}])
            text = config.sinks_file(self.w.dev).read_text()
            self.assertIn("source ofm_in_1 0 -1", text)
            self.assertIn("source ofm_in_3_4 2 3", text)
            self.assertEqual(reload.call_count, 2)
            p.desktop_capture_actions[(0, False)].trigger()
            self.assertNotIn("source ofm_in_1 ", config.sinks_file(self.w.dev).read_text())
            p.desktop_capture_none_action.trigger()
            self.assertEqual(self.w.st["desktop_capture"], [])
            self.assertEqual(p.desktop_capture_btn.text(), "None")
            self.assertNotIn("\nsource ", config.sinks_file(self.w.dev).read_text())

    def test_multiple_outputs_create_virtual_sinks_without_hardware_links(self):
        from PySide6.QtWidgets import QDialog
        from openface_mixer import config, sinks
        p = self.w.settings
        first = self.w.st["desktop_endpoints"][0]
        second = sinks.new_endpoint("Studio B", "5.1", [2, 4, 6])
        endpoints = [first, second]
        with mock.patch("openface_mixer.settings_panel.DesktopEndpointsDialog") as dialog, \
                mock.patch.object(self.w.engine, "reload_sinks") as reload:
            dialog.return_value.exec.return_value = QDialog.Accepted
            dialog.return_value.endpoints = endpoints
            p._desktop_audio_manage()

        self.assertEqual(sinks.active_playback_pairs(self.w.st["desktop_endpoints"]),
                         [0, 2, 4, 6])
        lines = config.sinks_file(self.w.dev).read_text().splitlines()
        devices = [line for line in lines if line.startswith("sink-device ")]
        self.assertEqual(len(devices), 2)
        self.assertTrue(any(line.endswith("Studio B") for line in devices))
        reload.assert_called_once()
        p._desktop_audio_none()
        self.assertEqual(p.desktop_audio_btn.text(), "None")
        self.assertFalse(any(line.startswith("sink-device ")
                             for line in config.sinks_file(self.w.dev).read_text().splitlines()))

    def test_surround_editor_maps_pairs_and_disable_all_keeps_definitions(self):
        from PySide6.QtCore import Qt
        from openface_mixer import sinks
        from openface_mixer.settings_panel import DesktopEndpointEditor, DesktopEndpointsDialog
        if not self.w.st["desktop_endpoints"]:
            self.w.st["desktop_endpoints"] = sinks.default_endpoints(self.w.dev)
        base = self.w.st["desktop_endpoints"][0]
        editor = DesktopEndpointEditor(self.w.dev, [base], base)
        editor.name.setText("Studio A")
        editor.layout_combo.setCurrentIndex(editor.layout_combo.findData("5.1"))
        for combo, ch in zip(editor.pair_combos, (0, 2, 4)):
            combo.setCurrentIndex(combo.findData(ch))
        endpoint = editor.endpoint()
        self.assertEqual(endpoint["name"], "Studio A")
        self.assertEqual(endpoint["layout"], "5.1")
        self.assertEqual(endpoint["pairs"], [0, 2, 4])

        manager = DesktopEndpointsDialog(self.w.dev, [endpoint])
        manager._disable_all()
        self.assertFalse(manager.endpoints[0]["enabled"])
        self.assertEqual(len(manager.endpoints), 1)
        manager.items.item(0).setCheckState(Qt.Checked)
        self.assertTrue(manager.endpoints[0]["enabled"])


if __name__ == "__main__":
    unittest.main()
