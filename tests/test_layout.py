"""Status lights, folding rows, effects panels in the row and the shortcut list, on the real
window offscreen. Needs PySide6 and is skipped without it."""
import os
import re
import unittest
from unittest import mock

from tests.test_controls import WindowCase

os.environ["QT_QPA_PLATFORM"] = "offscreen"
try:
    from PySide6.QtCore import QAbstractAnimation, QEvent, QPoint, QRect, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QComboBox, QWidget
except ImportError:
    QApplication = None

STATUS = {"processing": True, "rate": 48000, "sink_linked": True, "hw": "active",
          "hw_nodes": 12, "hw_levels": True, "dev_status": 0, "dev_status2": 0}


def dot(html):
    """The colour of the light a status text starts with."""
    found = re.match(r"<span style='color:(#[0-9a-f]{6})'>●</span>", html)
    return found and found.group(1)


class SettingsWindowTest(WindowCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch("openface_mixer.settings_panel.Sidebar.SLIDE_MS", 0)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w.sidebar._slide.setDuration(0)

    def test_first_open_maps_settings_at_full_width(self):
        from openface_mixer.settings_panel import Sidebar
        from openface_mixer.theme import Section
        panel = QWidget()
        panel.keys_box = Section("KEYBOARD SHORTCUTS", folded=True)
        panel.keys_box.setParent(panel)
        panel.keys_list = QWidget(panel)
        sidebar = Sidebar(panel, self.w)
        sidebar._slide.setDuration(160)
        widths = []
        with mock.patch.object(sidebar, "show", side_effect=lambda: widths.append(sidebar.width())):
            sidebar.show_next_to_parent()
        self.assertEqual(widths, [sidebar.full_width])
        sidebar.deleteLater()

    def test_subsequent_open_still_slides(self):
        w = self.w
        w.settings_btn.setChecked(False)
        w.sidebar._slide.setDuration(160)
        w.settings_btn.setChecked(True)
        self.assertEqual(w.sidebar._slide.state(), QAbstractAnimation.Running)
        QTest.qWait(200)
        self.assertEqual(w.sidebar.geometry(), w.sidebar.dock_rect())

    def test_scale_change_reopens_and_snaps_settings(self):
        from openface_mixer import app, theme
        window_class = app.MainWindow
        windows, results = [], []
        app.save_window(1280, 720, True)

        def finish():
            w = windows[1]
            screen, frame = w.screen().availableGeometry(), w.frameGeometry()
            x = frame.right() + 1
            if x + w.sidebar.width() > screen.right() + 1:
                x = frame.left() - w.sidebar.width()
            x = max(screen.left(), min(x, screen.right() + 1 - w.sidebar.width()))
            results.append((w.isVisible(), w.sidebar.isVisible(), w.sidebar.pos().x(), x,
                            w.ui_scale))
            QApplication.exit(0)

        def make(dev, background):
            if windows:
                results.append(windows[0].isVisible())
            w = window_class(dev, background)
            windows.append(w)
            QTimer.singleShot(0 if len(windows) == 1 else 50,
                              lambda: w.set_ui_scale(1.25) if len(windows) == 1 else finish())
            return w

        try:
            with mock.patch.object(app, "MainWindow", make), \
                    mock.patch.object(app, "tell_running", return_value=False), \
                    mock.patch.object(app, "listen", return_value=mock.Mock()):
                app.run(self.app, self.w.dev, False, True)
            self.assertEqual(len(results), 2)
            self.assertTrue(results[0])
            visible, settings_visible, actual_x, expected_x, scale = results[1]
            self.assertTrue(visible and settings_visible)
            self.assertEqual(actual_x, expected_x)
            self.assertEqual(scale, 1.25)
        finally:
            if windows:
                windows[-1].close()
                windows[-1].deleteLater()
            app.save_ui_scale(1.0)
            theme.apply_theme(self.app, 1.0)
            self.settle()

    def test_settings_snap_after_main_window_is_shown_and_positioned(self):
        w = self.w
        w.settings_btn.setChecked(True)
        original_main = w.pos()
        self.addCleanup(w.move, original_main)
        w.hide()
        w.show()
        w.move(w.pos() + QPoint(100, 0))
        self.settle()
        screen = w.screen().availableGeometry()
        frame = w.frameGeometry()
        x = frame.right() + 1
        if x + w.sidebar.width() > screen.right() + 1:
            x = frame.left() - w.sidebar.width()
        x = max(screen.left(), min(x, screen.right() + 1 - w.sidebar.width()))
        self.assertEqual(w.sidebar.pos().x(), x)

    def test_settings_snap_after_delayed_initial_window_placement(self):
        w = self.w
        original_main = w.pos()
        self.addCleanup(w.move, original_main)
        w.settings_btn.setChecked(True)
        w.hide()
        w.show()
        self.settle()
        w.move(w.pos() + QPoint(100, 25))
        self.settle()
        self.assertEqual(w.sidebar.geometry(), w.sidebar.dock_rect())

    def test_settings_snap_after_window_frame_is_decorated(self):
        w = self.w
        w.settings_btn.setChecked(True)
        self.settle()
        w._initial_settings_rect = w.sidebar.geometry()
        frame = w.frameGeometry()
        frame.setTop(frame.top() - 37)
        with mock.patch.object(w, "frameGeometry", return_value=frame):
            QApplication.sendEvent(w, QEvent(QEvent.WindowActivate))
            self.assertEqual(w.sidebar.geometry(), w.sidebar.dock_rect())

    def test_scale_change_keeps_old_window_visible_until_replacement(self):
        from openface_mixer import app
        w = self.w
        w.settings_btn.setChecked(True)
        self.settle()
        try:
            with mock.patch.object(app, "save_ui_scale"), \
                    mock.patch.object(QApplication, "exit"), \
                    mock.patch.object(w, "save", wraps=w.save) as save:
                w.set_ui_scale(1.25)
                self.assertTrue(w.isVisible())
                self.assertTrue(w.sidebar.isVisible())
                w.close()
                self.assertFalse(w.isVisible())
                save.assert_called_once()
        finally:
            w.switch_to = None
            w._scale_reopen = False
            w._scale_prepared = False
            w.show()
            w.pace_timers()
            self.settle()

    def test_double_click_on_the_header_fills_the_display_height_and_back(self):
        from openface_mixer.settings_panel import SidebarHead
        w = self.w
        w.settings_btn.setChecked(True)
        self.settle()
        bar, screen = w.sidebar.findChild(SidebarHead), w.sidebar.screen().availableGeometry()
        before = w.sidebar.geometry()
        QTest.mouseDClick(bar, Qt.LeftButton)
        self.settle()
        self.assertEqual(w.sidebar.frameGeometry().height(), screen.height())
        self.assertEqual(w.sidebar.width(), before.width())
        self.assertEqual(w.size(), self.w.size())
        QTest.mouseDClick(bar, Qt.LeftButton)
        self.settle()
        self.assertEqual(w.sidebar.size(), before.size())

    def test_settings_dock_frameless_and_undock_on_double_click(self):
        from openface_mixer.settings_panel import SidebarHead
        w = self.w
        w.settings_btn.setChecked(True)
        self.settle()
        self.assertTrue(w.sidebar.is_docked())
        self.assertTrue(w.sidebar.windowFlags() & Qt.FramelessWindowHint)
        self.assertEqual(w.sidebar.geometry().top(), w.frameGeometry().top())
        QTest.mouseDClick(w.sidebar.findChild(SidebarHead), Qt.LeftButton)
        self.settle()
        self.assertFalse(w.sidebar.is_docked())
        self.assertFalse(w.sidebar.windowFlags() & Qt.FramelessWindowHint)
        where = w.sidebar.pos()
        w.move(w.pos() + QPoint(30, 10))
        self.settle()
        self.assertEqual(w.sidebar.pos(), where)

    def test_undocking_accounts_for_frame_before_it_is_reported(self):
        w = self.w
        w.settings_btn.setChecked(True)
        self.settle()
        screen = mock.Mock()
        screen.availableGeometry.return_value = QRect(0, 0, 1600, 900)
        parent_frame = QRect(0, 0, w.width(), w.height() + 37)
        with mock.patch.object(w, "frameGeometry", return_value=parent_frame), \
                mock.patch.object(w.sidebar, "screen", return_value=screen), \
                mock.patch.object(w.sidebar, "frameGeometry", side_effect=lambda: QRect(
                    0, 0, w.sidebar.width(), w.sidebar.height())), \
                mock.patch.object(w.sidebar, "resize", wraps=w.sidebar.resize) as resize:
            w.sidebar.undock()
            resize.assert_any_call(w.sidebar.full_width, 863)
        w.sidebar.show_next_to_parent(animate=False)
        self.settle()

    def test_settings_follow_mixer_moves_with_their_current_offset(self):
        w = self.w
        w.settings_btn.setChecked(True)
        self.settle()
        original_main = w.pos()
        self.addCleanup(w.move, original_main)
        w.sidebar.move(w.pos() + QPoint(100, 100))
        self.settle()
        offset = w.sidebar.pos() - w.pos()
        for delta in (QPoint(45, 30), QPoint(-20, -20)):
            w.move(w.pos() + delta)
            self.settle()
            self.assertEqual(w.sidebar.pos() - w.pos(), offset)

    def test_reopening_settings_restores_default_position_after_moves(self):
        w = self.w
        w.settings_btn.setChecked(True)
        self.settle()
        original_main = w.pos()
        self.addCleanup(w.move, original_main)
        w.settings_btn.setChecked(False)
        w.move(w.pos() + QPoint(40, 25))
        self.settle()
        w.settings_btn.setChecked(True)
        self.settle()
        default_position = w.sidebar.pos()
        w.sidebar.move(default_position + QPoint(-35, 20))
        self.settle()
        w.settings_btn.setChecked(False)
        self.settle()
        w.settings_btn.setChecked(True)
        self.settle()
        self.assertEqual(w.sidebar.pos(), default_position)

    def test_settings_do_not_change_mixer_geometry(self):
        w = self.w
        w.settings_btn.setChecked(False)
        self.settle()
        window_size = w.size()
        mixer_size = w.tabs.size()
        w.settings_btn.setChecked(True)
        self.settle()
        self.assertTrue(w.sidebar.isWindow())
        self.assertTrue(w.sidebar.isVisible())
        self.assertEqual(w.size(), window_size)
        self.assertEqual(w.tabs.size(), mixer_size)
        w.sidebar.close()
        self.settle()
        self.assertFalse(w.settings_btn.isChecked())
        self.assertFalse(w.sidebar.isVisible())
        self.assertEqual(w.size(), window_size)
        self.assertEqual(w.tabs.size(), mixer_size)
        w.settings_btn.setChecked(True)
        self.settle()

    def test_settings_follow_main_window_visibility(self):
        w = self.w
        w.settings_btn.setChecked(True)
        self.settle()
        w.hide()
        self.settle()
        self.assertFalse(w.sidebar.isVisible())
        self.assertTrue(w.sidebar.is_open())
        w.show()
        self.settle()
        self.assertTrue(w.sidebar.isVisible())

    def test_shortcut_closes_settings_from_its_window(self):
        w = self.w
        w.settings_btn.setChecked(True)
        self.settle()
        w.sidebar.activateWindow()
        w.sidebar.setFocus()
        self.settle()
        QTest.keyClick(w.sidebar, Qt.Key_Comma, Qt.ControlModifier)
        self.settle()
        self.assertFalse(w.settings_btn.isChecked())
        self.assertFalse(w.sidebar.isVisible())
        w.settings_btn.setChecked(True)
        self.settle()

    def test_saved_settings_visibility_is_restored(self):
        from openface_mixer import app

        for opened in (False, True):
            with self.subTest(opened=opened), mock.patch.object(
                    app, "load_window", return_value=((1280, 720), opened)):
                w = app.MainWindow(self.w.dev)
                try:
                    w.show()
                    self.settle()
                    self.assertEqual(w.settings_btn.isChecked(), opened)
                    self.assertEqual(w.sidebar.isVisible(), opened)
                    with mock.patch.object(app, "save_window") as save_window:
                        w.close()
                    save_window.assert_called_once_with(w.width(), w.height(), opened)
                finally:
                    w.deleteLater()
                    self.settle()


class SectionFoldTest(WindowCase):
    def sections(self):
        from openface_mixer.theme import Section
        return {s.title_text(): s for s in self.w.settings.findChildren(Section)}

    def test_sections_fold_to_their_heading_except_device(self):
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        sections = self.sections()
        self.assertFalse(sections["DEVICE"]._foldable)
        box = sections["DISPLAY"]
        children = [c for c in box.children() if getattr(c, "isVisibleTo", None)
                    and c.isVisibleTo(box)]
        self.assertTrue(children)
        with mock.patch("openface_mixer.config.save_ui") as save:
            for target in (box, sections["DEVICE"]):
                click = QMouseEvent(QMouseEvent.MouseButtonPress, QPointF(20, 10),
                                    Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
                target.mousePressEvent(click)
        self.assertTrue(box.collapsed)
        self.assertFalse(any(c.isVisibleTo(box) for c in children))
        self.assertFalse(sections["DEVICE"].collapsed)
        save.assert_called_once_with(section_folds={"DISPLAY": True})
        box.set_collapsed(False)
        self.assertTrue(all(c.isVisibleTo(box) for c in children))


class LightsTest(WindowCase):
    """Every light is a dot: cyan when on, red for a fault, grey when off or not known."""
    device = "raydat"

    def poll(self, **status):
        from openface_mixer import engine
        with mock.patch.object(engine.Engine, "status",       # nothing given: no engine
                               lambda _self: {**STATUS, **status} if status else None):
            self.w.poll_engine()
        return self.w.settings

    def test_hardware_states(self):
        from openface_mixer import engine, theme
        cyan, red, grey = theme.CYAN.name(), theme.RED.name(), theme.MUTED
        want = dict.fromkeys(engine.HW_STATES, red)
        want.update(active=cyan, starting=grey)
        for state, color in want.items():
            panel = self.poll(hw=state)
            self.assertEqual(dot(panel.hw_label.text()), color, state)
            self.assertEqual(dot(self.w.status.text()), color, state)   # the top-bar pill
        self.assertIn("Check driver", self.poll(hw="wrong-driver").hw_label.text())
        self.assertIn("Connecting", self.poll(hw="starting").hw_label.text())

    def test_engine_status(self):
        from openface_mixer import theme
        cyan, red = theme.CYAN.name(), theme.RED.name()
        panel = self.poll(hw="active")
        self.assertEqual(dot(panel.eng_label.text()), cyan)
        panel = self.poll(processing=False, sink_linked=False)
        self.assertEqual(dot(panel.eng_label.text()), red)
        panel = self.poll()                                         # no engine
        self.assertEqual(dot(panel.eng_label.text()), red)
        self.assertEqual(dot(self.w.status.text()), red)
        self.assertIn("Engine stopped", self.w.status.text())

    def test_desktop_audio_hardware_link_status_and_tooltip(self):
        from openface_mixer import theme
        st = self.w.st
        st["desktop_endpoints"] = [{
            "id": "studio", "name": "Studio A", "layout": "quad",
            "pairs": [4, 6], "enabled": True,
            "inputs": [{"ch": 4, "stereo": False}, {"ch": 4, "stereo": True}],
        }]
        status = {"pipewire": True, "desktop_play_links": (1, 0),
                  "desktop_capture_links": (1 << 8, 0, 0, 0, 0, 0)}
        panel = self.poll(**status)
        label = panel.desktop_audio_label
        self.assertEqual(dot(label.text()), theme.RED.name())
        self.assertIn("2 of 4 linked", label.text())
        tip = label.toolTip()
        self.assertIn("Input: Studio A: A1 1 — Linked", tip)
        self.assertIn("Input: Studio A: A1 1/2 — Not linked", tip)
        self.assertIn("Output: Studio A: A1 1/2 — Linked", tip)
        self.assertIn("Output: Studio A: A1 3/4 — Not linked", tip)
        status["desktop_play_links"] = (3, 0)
        status["desktop_capture_links"] = (3 << 8, 0, 0, 0, 0, 0)
        self.assertEqual(dot(self.poll(**status).desktop_audio_label.text()), theme.CYAN.name())
        st["desktop_endpoints"][0]["inputs"] = [
            {"ch": 4, "stereo": False, "id": 0}, {"ch": 4, "stereo": False}]
        status["desktop_capture_links"] = (1, 0, 0, 0, 0, 0)
        tip = self.poll(**status).desktop_audio_label.toolTip()
        self.assertIn("Input: Studio A: A1 1 (device AES L) — Linked", tip)
        self.assertIn("Input: Studio A: A1 1 — Not linked", tip)
        self.assertEqual(dot(self.poll(**{**status, "pipewire": False})
                             .desktop_audio_label.text()), theme.RED.name())
        self.assertIn("Unknown", self.poll().desktop_audio_label.toolTip())
        st["desktop_endpoints"] = []
        self.assertEqual(dot(self.poll(**status).desktop_audio_label.text()), theme.MUTED)

    def test_no_ring_and_no_amber_anywhere(self):
        from PySide6.QtWidgets import QLabel
        from openface_mixer import engine, theme
        from openface_mixer.settings_panel import Led, SyncLight
        seen = []
        polls = [{"hw": state, "processing": ok, "sink_linked": ok}
                 for state in engine.HW_STATES for ok in (True, False)]
        for status in (*polls, {}):                                 # {}: no engine
            self.poll(**status)
            seen += [lbl.text() for lbl in self.w.findChildren(QLabel)]
        for status in ("connected", "absent", "no-access", "busy"):
            self.w.control.set_arc_status(status)
            seen.append(self.w.control.arc_label.text())
        for status, error in (("off", None), ("listening on UDP 7001", None), ("x", "host"),
                              ("error: port in use", None)):
            self.w.remote_panel.set_status(status, error)
            seen.append(self.w.remote_panel.status.text())
        led = Led()
        self.addCleanup(led.deleteLater)
        for state in ("Sync", "Lock", "No Lock", None):
            led.set_state(state)
            seen.append(led.text())
            self.assertEqual(dot(led.text()), theme.CYAN.name() if state in ("Sync", "Lock")
                             else theme.MUTED, state)
        for light in self.w.findChildren(SyncLight):
            light.set_current(None)
            self.assertEqual(dot(light.text()), theme.MUTED)
            seen.append(light.text())
        text = "\n".join(seen)
        self.assertIn("●", text)
        self.assertNotIn("○", text)
        self.assertNotIn(theme.WARN.name(), text)

    def test_digiface_profile_lights(self):
        from openface_mixer import config, theme
        from openface_mixer.devices import DEVICES
        from openface_mixer.hardware import Hardware
        from openface_mixer.model import default_state
        from openface_mixer.settings_panel import SettingsPanel
        dev = DEVICES["digiface"]
        with mock.patch("openface_mixer.updater.install_source", return_value=None):
            panel = SettingsPanel(Hardware(dev.alsa_card), dev,
                                  config.ready_state(default_state(), dev))
        self.addCleanup(panel.deleteLater)
        panel.update_profile(None, None, False)
        self.assertEqual(dot(panel.profile.text()), theme.MUTED)
        panel.update_profile("card", "pro-audio", False)
        self.assertEqual(dot(panel.recording.text()), theme.MUTED)
        self.assertIn("monitoring still works", panel.recording.text())
        panel.update_profile("card", "pro-audio", True)
        self.assertEqual(dot(panel.recording.text()), theme.CYAN.name())


class FoldTest(WindowCase):
    """A click on a row's title folds the row to names and meters; the other rows grow."""

    def setUp(self):
        self.rows = (self.w.row_in, self.w.row_play, self.w.row_out)
        self.addCleanup(self.unfold)

    def unfold(self):
        for r in self.rows:
            r.set_folded(False)
        for s in self.w.strips.values():
            s.solo.setChecked(False)
            s.mute.setChecked(False)
            s.meter.reset_peak()
        self.settle()

    def click(self, widget):
        QTest.mouseClick(widget, Qt.LeftButton)
        self.settle()

    def test_the_title_folds_and_unfolds(self):
        play, out = self.w.row_play, self.w.row_out
        strip = play.strips[0]
        other = next(s for s in out.strips if not s.isHidden())
        before = other.fader.height()
        shown = [w for w in strip.findChildren(QWidget) if w.isVisible()]
        self.click(play.fold_btn)
        self.assertTrue(play.folded)
        self.assertEqual(self.w.st["folded"], ["play"])
        for s in play.strips:
            self.assertTrue(s.title.isVisible() and s.meter.isVisible())
            self.assertFalse(s.fader.isVisible() or s.mute.isVisible() or s.pan.isVisible()
                             or s.value.isVisible())
            self.assertGreater(s.meter.width(), s.meter.height())      # on its side
            self.assertEqual(s.height(), strip.height())
        self.assertLess(play.height(), 80)
        self.assertGreater(other.fader.height(), before + 40)          # the faders got longer
        self.assertFalse(out.folded or self.w.row_in.folded)
        self.click(play.fold_btn)
        self.assertFalse(play.folded)
        self.assertEqual(self.w.st["folded"], [])
        self.assertEqual(other.fader.height(), before)
        self.assertEqual([w for w in strip.findChildren(QWidget) if w.isVisible()], shown)
        self.assertFalse(other.solo.isVisible() or other.pan.isVisible())  # as before the fold

    def test_space_and_enter_on_the_title(self):
        btn = self.w.row_in.fold_btn
        self.assertEqual(btn.focusPolicy(), Qt.TabFocus)
        btn.setFocus()
        QTest.keyClick(btn, Qt.Key_Space)
        self.settle()
        self.assertTrue(self.w.row_in.folded)
        QTest.keyClick(btn, Qt.Key_Return)
        self.settle()
        self.assertFalse(self.w.row_in.folded)
        self.assertEqual(btn.accessibleName(), "Hardware Inputs")

    def test_a_folded_row_still_shows_solo_mute_and_clip(self):
        from openface_mixer import theme
        row = self.w.row_in
        vocal, guitar, third = row.strips[:3]
        vocal.solo.click()
        guitar.mute.click()
        self.click(row.fold_btn)
        self.assertIn(theme.SOLO.name(), vocal.styleSheet())
        self.assertIn(f"color:{theme.MUTED}", guitar.styleSheet())
        self.assertNotIn(theme.SOLO.name(), guitar.styleSheet())
        self.assertIn("SOLO", row.head.text())
        self.assertIn(vocal.name, row.head.text())
        self.assertNotIn("CLIP", row.head.text())
        self.assertTrue(self.w.st["solo"]["in"][0] and self.w.st["mute"]["in"][1])
        third.meter.push([1.0] * len(third.channels), 0.03)             # meters keep moving
        self.assertEqual(third.meter.levels[0], 1.0)
        self.assertTrue(third.meter.clip[0])
        self.assertIn(theme.RED.name(), third.styleSheet())
        self.assertIn("CLIP", row.head.text())
        self.assertIn(third.name, row.head.text())
        self.click(third.meter)                                         # resets peak and clip
        self.assertNotIn("CLIP", row.head.text())
        self.assertNotIn(f"border:1px solid {theme.RED.name()}", third.styleSheet())
        self.w.st["solo"]["in"][0] = False                              # as a remote would
        with mock.patch.object(guitar, "setStyleSheet") as restyled:
            self.w.sync_strips()
        restyled.assert_not_called()                                    # nothing of its changed
        self.assertNotIn("SOLO", row.head.text())
        self.assertNotIn(theme.SOLO.name(), vocal.styleSheet())
        self.click(row.fold_btn)
        self.assertNotIn(f"color:{theme.MUTED}", guitar.styleSheet())
        self.assertNotIn("folded", row.head.text())

    def test_long_names_in_the_header_do_not_widen_the_window(self):
        row = self.w.row_in
        keys = [s.key for s in row.strips[:4]]
        self.w.st["names"].update({key: f"The longest name a channel ever had {key}"
                                   for key in keys})
        self.addCleanup(self.w.rebuild_all)
        self.addCleanup(lambda: [self.w.st["names"].pop(key) for key in keys])
        self.w.rebuild_all()
        for s in row.strips[:4]:
            s.solo.click()
            s.meter.push([1.0] * len(s.channels), 0.03)
        self.settle()
        size, least = self.w.size(), self.w.minimumSizeHint().width()
        self.click(row.fold_btn)
        self.assertIn("+1", row.head.text())                # three are named, one counted
        self.assertIn("CLIP", row.head.text())
        self.assertEqual(self.w.size(), size)
        self.assertLessEqual(self.w.minimumSizeHint().width(), least)
        self.assertLessEqual(row.head.geometry().right(), row.width())

    def test_names_in_a_folded_row(self):
        out, play = self.w.row_out, self.w.row_play
        self.click(out.fold_btn)
        self.click(play.fold_btn)
        first = out.strips[0]
        self.click(first.title)
        self.assertEqual(self.w.st["selected"], first.pair)             # an output: its submix
        self.assertTrue(out.folded)
        self.assertNotIn("unfold", out.head.text())
        self.assertNotIn("unfold", first.title.toolTip())
        self.assertIn("click a name to unfold", play.head.text())
        self.assertIn("Click to unfold the row", play.strips[1].title.toolTip())
        self.click(play.strips[1].title)                                # a source: unfolds
        self.assertFalse(play.folded)
        self.assertNotIn("unfold", play.strips[1].title.toolTip())
        self.click(play.strips[1].title)
        self.assertFalse(play.folded)

    def test_every_row_folded_and_strips_rebuilt(self):
        for r in self.rows:
            self.click(r.fold_btn)
        self.assertEqual(self.w.st["folded"], ["in", "play", "out"])
        self.assertLess(self.w.row_out.geometry().bottom(), 300)        # stacked at the top
        self.w.hide_strip(self.w.row_in.strips[0])                      # rebuilds the rows
        self.w.toast.hide()
        self.settle()
        for r in self.rows:
            self.assertTrue(r.strips and all(s.folded and not s.fader.isVisible()
                                             for s in r.strips))
        self.w.unhide_all()
        self.w.st["hidden"] = list(self.w.dev.channel_groups())         # no strips at all
        self.w.channels_shown()
        self.settle()
        self.assertEqual(self.w.row_in.strips, [])
        self.assertNotIn("click a name", self.w.row_in.head.text())     # there is none to click
        self.w.st["hidden"] = []
        self.w.channels_shown()
        self.click(self.w.row_in.fold_btn)
        self.assertTrue(self.w.row_in.strips[0].fader.isVisible())

    def test_folding_ends_typing_a_level(self):
        from openface_mixer.widgets import LevelEdit
        row = self.w.row_play
        strip = row.strips[0]
        level = strip.fader.db()
        strip.type_level()
        strip.findChild(LevelEdit).setText("-3")
        self.click(row.fold_btn)            # the title takes no focus, so the editor kept it
        self.assertTrue(row.folded)
        self.assertIsNone(strip.findChild(LevelEdit))
        self.assertEqual(strip.fader.db(), level)

    def test_folded_rows_are_remembered_with_the_device(self):
        from openface_mixer import app, config
        self.click(self.w.row_play.fold_btn)
        self.w.save()
        self.assertEqual(config.load_state(self.w.dev)[0]["folded"], ["play"])
        again = app.MainWindow(self.w.dev)
        self.addCleanup(lambda: (again.close(), again.deleteLater(), self.settle()))
        self.settle()                           # its start-up timers run while it is alive
        self.assertEqual([r.folded for r in (again.row_in, again.row_play, again.row_out)],
                         [False, True, False])
        self.assertTrue(all(s.folded for s in again.row_play.strips))
        self.assertTrue(again.row_play.fold_btn.isChecked())


class PanelTest(WindowCase):
    """EQ and Dynamics float; Reverb / Echo remains at the end of the outputs row."""
    device = "ff802"

    def setUp(self):
        self.addCleanup(self.tidy)
        self.w.activateWindow()             # offscreen, rebuilding the strips takes that away
        self.settle()

    def tidy(self):
        for panel in list(self.w.fx_panels.values()):
            panel.close()
        self.w.store_btn.setChecked(False)
        for r in (self.w.row_in, self.w.row_play, self.w.row_out):
            r.set_folded(False)
        self.w.tabs.setCurrentIndex(0)
        self.settle()

    def open(self, strip, which):
        (strip.eq_btn if which == "eq" else strip.dyn_btn).click()
        self.settle()
        return self.w.fx_panels[(which, strip.key)]

    def order(self, row):
        lay = row.scroll.widget().layout()
        return [lay.itemAt(i).widget() for i in range(lay.count()) if lay.itemAt(i).widget()]

    def test_channel_panels_are_independent_windows(self):
        row = self.w.row_in
        first, strip, after = row.strips[:3]
        before = after.x()
        dyn = self.open(strip, "dyn")
        eq = self.open(strip, "eq")
        self.assertEqual(self.order(row)[:3], [first, strip, after])
        for panel in (eq, dyn):
            self.assertTrue(panel.isWindow())
            self.assertTrue(panel.isVisible())
            self.assertIn(strip.name, panel.windowTitle())
            self.assertIsNotNone(panel.presets_btn.menu())
        self.assertEqual(after.x(), before)
        self.assertFalse(row.scroll.verticalScrollBar().isVisible())
        self.assertIn("#f5f8fa", strip.eq_btn.styleSheet())         # the white edge: it is open
        self.assertNotIn("#f5f8fa", first.eq_btn.styleSheet())
        strip.eq_btn.click()                                        # the button closes it again
        strip.dyn_btn.click()
        self.settle()
        self.assertEqual(self.w.fx_panels, {})
        self.assertEqual(row.docks, {})
        self.assertEqual(after.x(), before)
        self.assertNotIn("#f5f8fa", strip.eq_btn.styleSheet())

    def test_two_strips_have_panels_at_once(self):
        vocal, out = self.w.row_in.strips[0], self.w.row_out.strips[2]
        panels = [self.open(vocal, "eq"), self.open(out, "dyn"), self.open(out, "eq")]
        self.assertTrue(all(p.isVisible() for p in panels))
        self.assertNotIn(panels[2], self.order(self.w.row_out))
        panels[0].close()
        self.settle()
        self.assertEqual(set(self.w.fx_panels), {("dyn", out.key), ("eq", out.key)})
        panels[1].switches["dyn"].click()                           # the panel edits its strip
        self.assertTrue(self.w.st["hw"]["fx"]["out"][out.channels[0]]["dyn"])
        self.assertTrue(out.dyn_btn.property("on"))
        panels[1].switches["dyn"].click()

    def test_esc_and_ctrl_w_close_a_panel(self):
        strip, other = self.w.row_in.strips[0], self.w.row_in.strips[4]
        eq = self.open(strip, "eq")
        self.open(other, "dyn")
        eq.activateWindow()
        self.settle()
        eq.switches["lc"].setFocus()                                # the keyboard is in the EQ
        QTest.keyClick(eq.switches["lc"], Qt.Key_Escape)
        self.settle()
        self.assertEqual(set(self.w.fx_panels), {("dyn", other.key)})
        self.assertIs(self.w.focusWidget(), strip.eq_btn)           # back on the button
        eq = self.open(strip, "eq")
        self.assertIs(QApplication.focusWidget(), eq)               # a new panel has the keyboard
        QTest.keyClick(eq, Qt.Key_W, Qt.ControlModifier)
        self.settle()
        self.assertEqual(set(self.w.fx_panels), {("dyn", other.key)})
        eq = self.open(strip, "eq")
        self.w.row_play.strips[0].fader.setFocus()                  # outside: the one opened last
        self.w.store_btn.setChecked(True)
        QTest.keyClick(self.w, Qt.Key_Escape)                       # first un-arms Store
        self.settle()
        self.assertFalse(self.w.store_btn.isChecked())
        self.assertEqual(len(self.w.fx_panels), 2)
        QTest.keyClick(self.w, Qt.Key_Escape)
        self.settle()
        self.assertEqual(set(self.w.fx_panels), {("dyn", other.key)})
        QTest.keyClick(self.w, Qt.Key_W, Qt.ControlModifier)
        self.settle()
        self.assertEqual(self.w.fx_panels, {})
        QTest.keyClick(self.w, Qt.Key_Escape)                       # nothing left to close
        QTest.keyClick(self.w, Qt.Key_W, Qt.ControlModifier)
        self.assertTrue(self.w.isVisible())

    def test_reverb_and_echo_are_at_the_end_of_the_outputs_row(self):
        out = self.w.row_out
        self.w.tabs.setCurrentIndex(1)
        out.set_folded(True)
        self.w.fx_btn.click()
        self.settle()
        unit = self.w.fx_panels[("unit", "")]
        self.assertEqual({t for t in QApplication.topLevelWidgets() if t.isVisible()},
                         {self.w, self.w.sidebar})
        self.assertEqual(self.w.tabs.currentIndex(), 0)             # the mixer is shown
        self.assertFalse(out.folded)                                # and the row unfolded
        self.assertIs(self.order(out)[-1], unit)
        self.assertFalse(unit.isWindow())
        self.assertTrue(unit.isVisible())
        self.assertGreater(out.scroll.horizontalScrollBar().value(), 0)     # scrolled into view
        dyn = self.open(out.strips[-1], "dyn")                      # the strip's own come first
        eq = self.open(out.strips[-1], "eq")
        self.assertIs(self.order(out)[-1], unit)
        self.assertTrue(eq.isWindow() and dyn.isWindow())
        self.w.rebuild_all()
        self.assertIs(self.order(out)[-1], unit)
        self.assertTrue(eq.isVisible() and dyn.isVisible())
        unit.rv_on.click()
        self.assertTrue(self.w.st["hw"]["fx"]["reverb"]["on"])
        unit.rv_on.click()
        self.w.tabs.setCurrentIndex(1)                              # open behind the Matrix:
        self.w.fx_btn.click()                                       # the button shows it
        self.settle()
        self.assertEqual(self.w.tabs.currentIndex(), 0)
        self.assertTrue(unit.isVisible() and self.w.fx_btn.isChecked())
        self.w.fx_btn.click()
        self.settle()
        self.assertNotIn(("unit", ""), self.w.fx_panels)
        self.w.fx_btn.click()
        self.settle()
        self.w.fx_panels[("unit", "")].close()
        self.settle()
        self.assertFalse(self.w.fx_btn.isChecked())

    def test_a_panel_is_scrolled_to_sideways_only_and_from_its_left_end(self):
        row, out = self.w.row_in, self.w.row_out
        self.addCleanup(lambda: (self.w.resize(1280, 720), self.settle()))
        self.w.resize(800, 640)             # the smallest window: the strips are cut off below
        self.settle()
        self.open(row.strips[0], "eq")
        self.assertEqual(row.scroll.verticalScrollBar().value(), 0)     # not above as well
        self.w.fx_btn.click()
        self.settle()
        unit = self.w.fx_panels[("unit", "")]
        self.assertGreater(unit.width(), out.scroll.viewport().width())
        self.assertEqual(unit.mapTo(out.scroll.viewport(), QPoint()).x(), 4)
        self.assertEqual(out.scroll.verticalScrollBar().value(), 0)
        last = row.strips[-1]
        before = row.scroll.horizontalScrollBar().value()
        dyn = self.open(last, "dyn")                                    # the strip comes first
        self.assertEqual(row.scroll.horizontalScrollBar().value(), before)
        self.assertTrue(dyn.isWindow() and dyn.isVisible())

    def test_folding_a_row_leaves_floating_panels_open(self):
        row, out = self.w.row_in, self.w.row_out
        strip = row.strips[0]
        self.open(strip, "eq")
        self.open(out.strips[0], "dyn")
        self.w.fx_btn.click()
        self.settle()
        row.fold_btn.click()
        self.settle()
        self.assertEqual(set(self.w.fx_panels), {("eq", strip.key),
                                                 ("dyn", out.strips[0].key), ("unit", "")})
        self.assertFalse(strip.eq_btn.isVisible())
        with mock.patch("openface_mixer.app.QMenu") as menu:        # no EQ in the strip's menu
            self.w.strip_menu(strip, QPoint())
        added = [c.args[0] for c in menu.return_value.addAction.call_args_list]
        self.assertIn("Rename…", added)
        self.assertNotIn("EQ…", added)
        out.fold_btn.click()
        self.settle()
        self.assertEqual(set(self.w.fx_panels), {("eq", strip.key), ("dyn", out.strips[0].key)})
        self.assertFalse(self.w.fx_btn.isChecked())
        row.fold_btn.click()                                        # unfolding opens nothing
        out.fold_btn.click()
        self.settle()
        self.assertEqual(set(self.w.fx_panels), {("eq", strip.key), ("dyn", out.strips[0].key)})
        self.assertEqual((row.docks, out.docks), ({}, {}))

    def test_panels_stay_when_the_strips_are_rebuilt(self):
        row = self.w.row_in
        keep, gone, pair = row.strips[0], row.strips[2], row.strips[4]
        dyn = self.open(keep, "dyn")
        eq = self.open(keep, "eq")
        self.open(gone, "eq")
        self.open(pair, "eq")
        self.w.hide_strip(gone)
        self.w.toast.hide()
        self.w.toggle_stereo("in", pair.channels[0], len(pair.channels) == 1)
        self.settle()
        self.addCleanup(self.w.toggle_stereo, "in", pair.channels[0], len(pair.channels) == 2)
        self.addCleanup(self.w.unhide_all)
        self.assertEqual(set(self.w.fx_panels), {("dyn", keep.key), ("eq", keep.key)})
        strip = self.w.strips[keep.key]
        self.assertIsNot(strip, keep)
        self.assertNotIn(eq, self.order(row))
        self.assertNotIn(dyn, self.order(row))
        eq.close()
        self.settle()
        self.assertTrue(dyn.isVisible())
        self.assertIn("#f5f8fa", strip.dyn_btn.styleSheet())
        self.w.st["names"][keep.key] = "Kick"
        self.w.st["custom_names"] = True
        self.addCleanup(self.w.st["names"].pop, keep.key)
        self.w.rebuild_all()
        self.assertIn("Kick", dyn.windowTitle())
        self.w.set_color(self.w.strips[keep.key], "#56e39f")
        self.addCleanup(lambda: self.w.set_color(self.w.strips[keep.key], None))
        self.assertTrue(dyn.isVisible())
        dyn.switches["al"].click()                                  # still edits its channel
        self.assertTrue(self.w.st["hw"]["fx"]["in"][keep.channels[0]]["al"])
        dyn.switches["al"].click()

    def test_a_rebuild_leaves_the_row_scrolled_where_it_was(self):
        row = self.w.row_in
        strip = row.strips[20]
        row.scroll.horizontalScrollBar().setValue(600)
        eq = self.open(strip, "eq")
        bar = row.scroll.horizontalScrollBar()
        at = bar.value()
        self.assertGreater(at, 500)
        self.w.st["names"][strip.key] = "Snare"                     # as Rename does
        self.addCleanup(self.w.rebuild_all)
        self.addCleanup(self.w.st["names"].pop, strip.key)
        self.w.rebuild_all()
        self.assertEqual(bar.value(), at)                           # at once: nothing jumps
        self.settle()
        self.assertEqual(bar.value(), at)
        self.assertIn("Snare", eq.windowTitle())
        self.assertTrue(eq.isVisible())

    def test_floating_panels_are_independent_of_row_height(self):
        strip = self.w.row_in.strips[0]
        eq, dyn = self.open(strip, "eq"), self.open(strip, "dyn")
        self.w.fx_btn.click()
        self.settle()
        unit = self.w.fx_panels[("unit", "")]
        sizes = (eq.size(), dyn.size())
        self.assertTrue(eq.isWindow() and dyn.isWindow())
        self.assertFalse(unit.isWindow())
        self.addCleanup(lambda: (self.w.resize(1280, 720), self.settle()))
        self.w.resize(1280, 1080)
        self.settle()
        self.assertEqual((eq.size(), dyn.size()), sizes)
        self.assertTrue(eq.isVisible() and dyn.isVisible())
        for panel in (eq, dyn):
            self.assertLessEqual(panel.width(), panel.screen().availableGeometry().width())
            self.assertLessEqual(panel.height(), panel.screen().availableGeometry().height())
            panel.resize(240, 150)
            self.settle()
            controls = ([panel.presets_btn, panel.reset_btn] + list(panel.knobs.values()) +
                        list(panel.switches.values()) + panel.findChildren(QComboBox))
            for control in controls:
                panel.scroll.ensureWidgetVisible(control)
                self.settle()
                self.assertTrue(panel.scroll.viewport().rect().contains(
                    control.mapTo(panel.scroll.viewport(), control.rect().center())))


class RoomEqTest(WindowCase):
    """The UCX II's Room EQ is too tall for a row: it stays a window of its own."""
    device = "ucx2"

    def test_room_eq_and_channel_eq_are_separate_windows(self):
        out = self.w.row_out.strips[0]
        self.w.open_fx_panel(out, "room")
        self.w.open_fx_panel(out, "eq")
        self.settle()
        room, eq = self.w.fx_panels[("room", out.key)], self.w.fx_panels[("eq", out.key)]
        self.addCleanup(lambda: [p.close() for p in list(self.w.fx_panels.values())])
        self.assertTrue(room.isWindow() and room.isVisible())
        self.assertGreaterEqual(room.height(), room.layout().sizeHint().height())
        self.assertGreater(room.height(), 350)                      # three rows of knobs
        self.assertIn(out.name, room.windowTitle())
        self.assertTrue(eq.isWindow())
        self.assertEqual(list(self.w.row_out.docks), [])
        self.w.open_fx_panel(out, "room")                           # again: the same window
        self.assertIs(self.w.fx_panels[("room", out.key)], room)
        self.w.row_out.set_folded(True)                             # folding leaves the window
        self.settle()
        self.addCleanup(self.w.row_out.set_folded, False)
        self.assertEqual(set(self.w.fx_panels), {("room", out.key), ("eq", out.key)})
        QTest.keyClick(room, Qt.Key_Escape)
        self.settle()
        self.assertEqual(set(self.w.fx_panels), {("eq", out.key)})


class NoEffectsTest(WindowCase):
    """A device without TotalMix FX has no panels and nothing that opens one."""

    def test_nothing_to_open(self):
        self.assertTrue(self.w.fx_btn.isHidden())
        self.assertTrue(all(s.eq_btn.isHidden() and s.dyn_btn.isHidden()
                            for s in self.w.strips.values()))
        self.w.store_btn.setChecked(True)
        QTest.keyClick(self.w, Qt.Key_Escape)
        self.assertFalse(self.w.store_btn.isChecked())
        QTest.keyClick(self.w, Qt.Key_Escape)
        QTest.keyClick(self.w, Qt.Key_W, Qt.ControlModifier)
        QTest.keyClick(self.w, Qt.Key_E, Qt.ControlModifier)
        self.settle()
        self.assertEqual(self.w.fx_panels, {})
        self.assertTrue(self.w.isVisible())
        self.assertEqual([r.docks for r in (self.w.row_in, self.w.row_play, self.w.row_out)],
                         [{}, {}, {}])


class ShortcutListTest(WindowCase):
    """The keyboard shortcuts are listed at the bottom of the settings, and in the README."""
    device = "ff802"

    def listed(self):
        from openface_mixer.settings_panel import SHORTCUTS
        return [(where, keys, what) for where, rows in SHORTCUTS for keys, what in rows]

    def test_the_list_is_folded_until_asked_for(self):
        panel = self.w.settings
        self.w.settings_btn.setChecked(True)
        self.w.sidebar.set_open(True, animate=False)
        self.settle()
        box = panel.keys_box
        self.assertIs(panel.layout().itemAt(panel.layout().count() - 2).widget(), box)  # last
        self.assertEqual(box.title_text(), "KEYBOARD SHORTCUTS")
        self.assertFalse(hasattr(panel, "keys_btn"))
        self.assertTrue(box.collapsed)
        self.assertTrue(panel.keys_list.isHidden())
        closed = box.height()
        with mock.patch("openface_mixer.config.save_ui"):
            box.set_collapsed(False)
            box.fold_changed.emit(False)
        self.settle()
        self.assertTrue(panel.keys_list.isVisible())
        self.assertGreater(box.height(), closed + 200)
        for _where, keys, what in self.listed():
            self.assertIn(keys, panel.keys_list.text())
            self.assertIn(what.replace("'", "&#x27;"), panel.keys_list.text())
        box.set_collapsed(True)
        self.settle()
        self.assertTrue(panel.keys_list.isHidden())
        self.assertEqual(box.height(), closed)

    def test_every_window_shortcut_is_listed(self):
        from PySide6.QtGui import QShortcut
        keys = ", ".join(k for _where, k, _what in self.listed())
        shortcuts = [sc.key().toString() for sc in self.w.findChildren(QShortcut)]
        self.assertGreaterEqual(len(shortcuts), 7)
        for key in shortcuts:
            self.assertIn(key, keys)
        for key in ("Page Up / Down", "Ctrl+Q", "Ctrl+W", "Space, Enter", "Delete", "End"):
            self.assertIn(key, keys)

    def test_the_fader_and_pan_keys_do_what_the_list_says(self):
        from openface_mixer.model import NEG_INF
        strip = self.w.row_play.strips[3]
        fader, pan = strip.fader, strip.pan
        self.addCleanup(self.w.move_fader, strip, fader.db())
        self.w.move_fader(strip, -20.0)
        for key, mods, want in ((Qt.Key_Up, Qt.NoModifier, -19.0),
                                (Qt.Key_Down, Qt.ControlModifier, -19.5),
                                (Qt.Key_PageUp, Qt.NoModifier, -13.5),
                                (Qt.Key_PageDown, Qt.NoModifier, -19.5),
                                (Qt.Key_Home, Qt.NoModifier, 0.0),
                                (Qt.Key_End, Qt.NoModifier, NEG_INF)):
            QTest.keyClick(fader, key, mods)
            self.assertAlmostEqual(fader.db(), want, places=3, msg=str(key))
        QTest.keyClick(pan, Qt.Key_Right)
        self.assertGreater(pan.value, 0.0)
        QTest.keyClick(pan, Qt.Key_Left)
        QTest.keyClick(pan, Qt.Key_Left)
        self.assertLess(pan.value, 0.0)
        QTest.keyClick(pan, Qt.Key_Home)
        self.assertEqual(pan.value, 0.0)

    def test_no_effects_keys_without_effects(self):
        from openface_mixer.devices import DEVICES
        from openface_mixer.hardware import Hardware
        from openface_mixer.model import default_state
        from openface_mixer.settings_panel import SettingsPanel
        dev = DEVICES["digiface"]
        with mock.patch("openface_mixer.updater.install_source", return_value=None):
            panel = SettingsPanel(Hardware(dev.alsa_card), dev, default_state())
        self.addCleanup(panel.deleteLater)
        text = panel.keys_list.text()
        self.assertIn("Ctrl+Q", text)
        self.assertIn("Page Up / Down", text)
        for word in ("Effects", "Ctrl+E", "Ctrl+W", "knob (", "Ten steps"):
            self.assertNotIn(word, text)
        self.assertIn("Ctrl+W", self.w.settings.keys_list.text())      # the 802 has them

    def test_the_readme_has_the_same_list(self):
        from pathlib import Path
        readme = (Path(__file__).resolve().parent.parent / "README.md").read_text()
        section = readme.split("### Keyboard shortcuts")[1].split("\n### ")[0]
        rows = [tuple(cell.strip() for cell in line.strip("|").split("|"))
                for line in section.splitlines() if line.startswith("|")]
        self.assertEqual(rows[2:], self.listed())


if __name__ == "__main__":
    unittest.main()
