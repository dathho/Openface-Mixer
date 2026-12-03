"""The channel settings popup, and the effects in the main window, on the real widgets,
offscreen. Needs PySide6 and is skipped without it."""
import os
import unittest
from unittest import mock

from tests.test_controls import WindowCase

os.environ["QT_QPA_PLATFORM"] = "offscreen"
try:
    from PySide6.QtWidgets import QApplication, QCheckBox
except ImportError:
    QApplication = None


@unittest.skipUnless(QApplication, "needs PySide6")
class UFXSettingsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_device_channel_popups_and_hiz_gain(self):
        from PySide6.QtWidgets import QDoubleSpinBox
        from openface_mixer.channel_settings import ChannelSettings
        from openface_mixer.devices import DEVICES
        from openface_mixer.model import default_state

        for key in ("ufx", "ufxfw", "ufx2", "ufx3", "ufxplus"):
            dev = DEVICES[key]
            st = default_state()
            dev.upgrade_settings(st)
            for kind, channels in (("in", [0, 1]), ("in", [8, 9]),
                                   ("out", [0, 1]), ("out", [8, 9])):
                with self.subTest(device=key, kind=kind, channels=channels):
                    popup = ChannelSettings(dev, st["hw"], kind, channels, "test")
                    self.addCleanup(popup.deleteLater)
                    if key == "ufxplus" and kind == "in" and channels == [8, 9]:
                        gain = popup.findChild(QDoubleSpinBox)
                        hiz = next(box for box in popup.findChildren(QCheckBox)
                                   if box.text() == "Hi-Z (instrument)")
                        hiz.click()
                        self.assertEqual(st["hw"]["in"]["gain"][8:10], [8, 8])
                        self.assertEqual(gain.value(), 8)


class UFXWindowTest(WindowCase):
    device = "ufx"

    def test_device_window_builds(self):
        self.assertIn("in:8", self.w.strips)
        self.assertIn("out:4", self.w.strips)


class UFXFireWireWindowTest(UFXWindowTest):
    device = "ufxfw"


class UFX2WindowTest(UFXWindowTest):
    device = "ufx2"


class UFX3WindowTest(UFXWindowTest):
    device = "ufx3"


class UFXPlusWindowTest(UFXWindowTest):
    device = "ufxplus"


@unittest.skipUnless(QApplication, "needs PySide6")
class Fireface802Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def popup(self, s, kind, channels):
        from openface_mixer.channel_settings import ChannelSettings
        from openface_mixer.devices import DEVICES
        popup = ChannelSettings(DEVICES["ff802"], s, kind, channels, "test")
        self.addCleanup(popup.deleteLater)
        return popup

    def test_inst_switches_48v_off_for_good(self):
        from openface_mixer import fireface802 as ff
        s = ff.default_settings()
        s["in"]["p48"][0] = True                                    # AN 9
        popup = self.popup(s, "in", [8])
        changes = []
        popup.changed.connect(lambda: changes.append(1))
        boxes = {b.text(): b for b in popup.findChildren(QCheckBox)}
        p48, inst = boxes["48V phantom power"], boxes["Inst (Hi-Z)"]
        self.assertTrue(p48.isChecked() and p48.isEnabled())
        inst.click()
        self.assertEqual((s["in"]["inst"][0], s["in"]["p48"][0]), (True, False))
        self.assertFalse(p48.isChecked() or p48.isEnabled())       # no 48V while Inst is on
        self.assertTrue(changes)
        inst.click()
        self.assertEqual((s["in"]["inst"][0], s["in"]["p48"][0]), (False, False))
        self.assertTrue(p48.isEnabled() and not p48.isChecked())    # 48V did not come back
        p48.click()
        self.assertTrue(s["in"]["p48"][0])

    def test_48v_is_locked_while_either_side_of_a_pair_has_inst(self):
        from openface_mixer import fireface802 as ff
        s = ff.default_settings()
        s["in"]["inst"][1] = True                                   # AN 10 only
        popup = self.popup(s, "in", [8, 9])                         # AN 9/10 linked
        boxes = {b.text(): b for b in popup.findChildren(QCheckBox)}
        p48, inst = boxes["48V phantom power"], boxes["Inst (Hi-Z)"]
        self.assertTrue(inst.isChecked() and not p48.isEnabled())
        p48.click()                                                 # can't be stored for later
        self.assertEqual(s["in"]["p48"][:2], [False, False])
        inst.click()
        self.assertEqual(s["in"]["inst"][:2], [False, False])
        self.assertTrue(p48.isEnabled())

    def test_fx_send_of_a_linked_pair_is_the_left_channels(self):
        from openface_mixer import fireface802 as ff
        from openface_mixer.fx_panels import LevelKnob
        s = ff.default_settings()
        s["fx"]["send"]["in"][3] = -20.0                            # AN 4's own, kept
        knob = self.popup(s, "in", [2, 3]).findChild(LevelKnob)
        knob.set_value(-6.0, emit=True)
        self.assertEqual(s["fx"]["send"]["in"][2:4], [-6.0, -20.0])
        s["fx"]["ret"][1] = -20.0
        knob = self.popup(s, "out", [0, 1]).findChild(LevelKnob)   # an output pair shares one
        knob.set_value(-6.0, emit=True)
        self.assertEqual(s["fx"]["ret"][0:2], [-6.0, -6.0])


class WindowTest(WindowCase):
    """What the strips do reaches the 802: the words the window hands the engine."""
    device = "ff802"

    def setUp(self):
        from openface_mixer import engine
        patch = mock.patch.object(engine.Engine, "write_device", autospec=True)
        self.write_device = patch.start()
        self.addCleanup(patch.stop)
        self.f = self.w.st["hw"]["fx"]

    def words(self):
        self.settle()
        return self.write_device.call_args[0][1][1]

    def test_mute_and_solo_cut_the_fx_send(self):
        an3 = self.w.strips["in:2"]
        self.f["send"]["in"][2] = self.f["send"]["in"][3] = -12.0
        an3.mute.click()
        self.assertIn(0x0201FD76, self.words())             # AN 3 FX send off
        self.assertIn(0x0301FF88, self.words())             # AN 4 still -12.0 dB
        an3.mute.click()
        self.assertIn(0x0201FF88, self.words())
        an3.solo.click()
        self.assertIn(0x0201FF88, self.words())
        self.assertIn(0x0301FD76, self.words())             # left out by AN 3's solo
        an3.solo.click()
        self.assertIn(0x0301FF88, self.words())
        self.assertEqual(self.f["send"]["in"][2:4], [-12.0, -12.0])

    def test_a_linked_pair_shows_and_sends_its_left_channel(self):
        self.assertEqual(self.w.strips["in:4"].stereo.text(), "ST")
        self.f["in"][5].update(eq=True, eq_g2=6.0)          # AN 6 only
        self.w.refresh_settings_buttons()
        self.assertTrue(self.w.strips["in:5"].eq_btn.property("on"))
        self.w.strips["in:4"].stereo.click()                # link AN 5/6
        words = self.words()
        self.assertNotIn("in:5", self.w.strips)
        self.assertFalse(self.w.strips["in:4"].eq_btn.property("on"))
        self.assertIn(0x05400000, words)                    # AN 6 EQ off in the unit, as AN 5
        self.assertIn(0x05450000, words)                    # ... band 2 gain 0 dB
        self.assertEqual((self.f["in"][5]["eq"], self.f["in"][5]["eq_g2"]), (True, 6.0))
        self.w.strips["in:4"].stereo.click()                # unlink: AN 6 has its own again
        words = self.words()
        self.assertIn(0x05400001, words)
        self.assertIn(0x0545003C, words)
        self.assertTrue(self.w.strips["in:5"].eq_btn.property("on"))

    def test_no_reply_is_connected(self):
        from openface_mixer import engine
        status = {"processing": True, "rate": 0, "sink_linked": True, "hw": "no-reply",
                  "hw_nodes": 0, "hw_levels": False, "dev_status": 0, "dev_status2": 0}
        with mock.patch.object(engine.Engine, "status", lambda self: status):
            self.w.poll_engine()
            self.assertIn("Connected, no reply from the DSP", self.w.settings.hw_label.text())
            self.assertIn("no reply", self.w.status.toolTip())
            self.assertNotIn("not connected", self.w.settings.rate.text())
            status["hw"] = "no-device"
            self.w.poll_engine()
            self.assertIn("not connected", self.w.settings.rate.text())
        self.w.poll_engine()


class UFXPopupMixin:
    def test_preamp_controls_on_all_mic_inputs(self):
        from openface_mixer.channel_settings import ChannelSettings
        from openface_mixer.fx_panels import ValueKnob
        from PySide6.QtWidgets import QCheckBox

        for channel in range(8, 12):
            with self.subTest(channel=channel):
                popup = ChannelSettings(self.w.dev, self.w.st["hw"], "in", [channel], "test",
                                        self.w, input_mix=self.w.st, stereo_available=True)
                boxes = {b.text(): b for b in popup.findChildren(QCheckBox)}
                knobs = {k.label: k for k in popup.findChildren(ValueKnob)}
                knobs["Gain"].set_value(10.0 + channel, emit=True)
                boxes["48V phantom power"].setChecked(True)
                boxes["Hi-Z (instrument)"].setChecked(True)
                _, commands = self.w.dev.device_words(self.w.st)
                self.assertIn(channel << 24 | 0x070000 | (10 + channel) * 10, commands)
                self.assertIn(channel << 24 | 0x080001, commands)
                self.assertIn(channel << 24 | 0x090001, commands)
                popup.close()
                popup.deleteLater()

    def test_input_popout_and_live_routing(self):
        from openface_mixer import config, model
        from openface_mixer.channel_settings import ChannelSettings
        from openface_mixer.fx_panels import LevelKnob, ValueKnob
        from PySide6.QtWidgets import QCheckBox
        import struct

        st = self.w.st
        st["sends"]["in"][8][0] = [0.0, 0.0]
        st["sends"]["in"][9][0] = [0.0, 0.0]
        with mock.patch.object(self.w.engine, "write_matrix") as write_matrix:
            self.assertEqual(self.w.strips["in:9"].stereo.text(), "⚙")
            self.assertEqual(self.w.strips["play:0"].stereo.text(), "⚙")
            self.w.strips["in:9"].stereo.click()
            popup = self.w.findChild(ChannelSettings)
            self.assertIsNotNone(popup)
            boxes = {b.text(): b for b in popup.findChildren(QCheckBox)}
            knobs = {k.label: k for k in popup.findChildren(ValueKnob)}
            self.assertIn("Gain", knobs)
            self.assertIn("FX Send", knobs)
            self.assertNotIn("Width", knobs)
            knobs["Gain"].set_value(25.5, emit=True)
            knobs["FX Send"].set_value(-12.0, emit=True)
            boxes["48V phantom power"].click()
            boxes["Hi-Z (instrument)"].click()
            self.assertEqual(st["hw"]["in"]["gain"][1], 25.5)
            self.assertTrue(st["hw"]["in"]["p48"][1])
            self.assertTrue(st["hw"]["in"]["hiz"][1])
            self.assertEqual(st["hw"]["fx"]["send"]["in"][9], -12.0)
            boxes["Stereo"].click()
            self.settle()
            self.assertTrue(st["stereo"]["in"][4])
            self.assertNotIn("in:9", self.w.strips)
            self.assertEqual(self.w.strips["in:8"].stereo.text(), "⚙")
            self.assertTrue(self.w.strips["in:8"].stereo.isChecked())
            self.w.strips["in:8"].stereo.click()
            popup = self.w.findChild(ChannelSettings)
            knobs = {k.label: k for k in popup.findChildren(ValueKnob)}
            self.assertIsInstance(knobs["FX Send"], LevelKnob)
            knobs["Width"].set_value(0.0, emit=True)
            gains = write_matrix.call_args[0][0]
            self.assertEqual((gains[8], gains[9], gains[model.N_SRC + 8],
                              gains[model.N_SRC + 9]), (0.5, 0.5, 0.5, 0.5))
            data = config.matrix_file_bytes(st, self.w.dev)
            self.assertEqual(struct.unpack_from("<f", data, 4 + 9 * 4)[0], 0.5)
            boxes = {b.text(): b for b in popup.findChildren(QCheckBox)}
            boxes["Stereo"].click()
            self.settle()
            self.assertFalse(st["stereo"]["in"][4])
            self.assertIn("in:9", self.w.strips)
            self.w.strips["in:8"].stereo.click()
            popup = self.w.findChild(ChannelSettings)
            self.assertNotIn("Width", {k.label for k in popup.findChildren(ValueKnob)})
            popup.close()
            self.settle()
            self.w.strips["in:0"].stereo.click()
            popup = self.w.findChild(ChannelSettings)
            self.assertNotIn("Gain", {k.label for k in popup.findChildren(ValueKnob)})
            self.assertIn("FX Send", {k.label for k in popup.findChildren(ValueKnob)})
            popup.close()
            self.settle()


class PlaybackPopupMixin:
    def test_playback_settings_and_width(self):
        from openface_mixer import config, model
        from openface_mixer.channel_settings import ChannelSettings
        from openface_mixer.fx_panels import ValueKnob
        from PySide6.QtWidgets import QCheckBox, QLabel
        import struct

        with mock.patch.object(self.w.engine, "write_matrix") as write_matrix:
            self.w.strips["play:0"].stereo.click()
            popup = self.w.findChild(ChannelSettings)
            knobs = {k.label: k for k in popup.findChildren(ValueKnob)}
            if self.w.dev.fx is not None:
                knobs["FX Send"].set_value(-12.0, emit=True)
                self.assertEqual(self.w.st["hw"]["fx"]["send"]["play"][0], -12.0)
            else:
                self.assertIn("Playback FX Send is not supported yet",
                              [label.text() for label in popup.findChildren(QLabel)])
            knobs["Width"].set_value(0.0, emit=True)
            gains = write_matrix.call_args[0][0]
            self.assertEqual((gains[model.N_IN], gains[model.N_IN + 1],
                              gains[model.N_SRC + model.N_IN],
                              gains[model.N_SRC + model.N_IN + 1]), (0.5, 0.5, 0.5, 0.5))
            data = config.matrix_file_bytes(self.w.st, self.w.dev)
            self.assertEqual(struct.unpack_from("<f", data, 4 + (model.N_IN + 1) * 4)[0], 0.5)
            stereo = next(b for b in popup.findChildren(QCheckBox) if b.text() == "Stereo")
            stereo.click()
            self.settle()
            self.assertIn("play:1", self.w.strips)
            self.w.strips["play:1"].stereo.click()
            popup = self.w.findChild(ChannelSettings)
            self.assertNotIn("Width", {k.label for k in popup.findChildren(ValueKnob)})
            next(b for b in popup.findChildren(QCheckBox) if b.text() == "Stereo").click()
            self.settle()
            self.assertNotIn("play:1", self.w.strips)
            self.w.st["play_width"][0] = 1.0


class DestinationMixin:
    def test_destinations_route_and_individual_selection(self):
        import copy
        from PySide6.QtWidgets import QCheckBox, QFrame, QPushButton
        from openface_mixer import config, model

        st = self.w.st
        st["names"]["out:1"] = "Studio monitors"
        self.w.rebuild_all()
        strip, other = self.w.strips["in:0"], self.w.strips["play:0"]
        global_pair = st["selected"]
        self.assertNotEqual(global_pair, 1)
        strip.destination.click()
        popup = self.w.findChild(QFrame, "destinations")
        self.assertIsNotNone(popup)
        checks = popup.findChildren(QCheckBox)
        self.assertEqual(len(checks), len(self.w.out_pairs(all_pairs=True)))
        check = checks[1]
        self.assertFalse(check.isChecked())
        with mock.patch.object(self.w.engine, "write_matrix") as write_matrix:
            check.click()
            gains = write_matrix.call_args[0][0]
            self.assertAlmostEqual(gains[2 * model.N_SRC], model.db2lin(-60) / 2**0.5)
        self.assertEqual(st["sends"]["in"][0][1][0], -60.0)
        self.assertEqual(st["selected"], global_pair)
        button = next(b for b in popup.findChildren(QPushButton)
                      if b.text() == "Studio monitors")
        button.click()
        self.settle()
        self.assertIn("Studio monitors", strip.destination.toolTip())
        self.assertLessEqual(strip.destination.font().pixelSize(), strip.title.font().pixelSize())
        self.assertTrue(strip.destination.font().bold())
        self.assertEqual(st["strip_submix"]["in:0"], 1)
        self.assertEqual(st["selected"], global_pair)
        self.assertNotIn(other.key, st["strip_submix"])
        self.w.on_fader(strip, -12.0)
        self.w.set_pan("in", strip.channels, 0.5)
        self.assertEqual(st["sends"]["in"][0][1], [-12.0, 0.5])
        self.assertEqual(st["sends"]["in"][0][global_pair][0], None)

        strip.destination.click()
        popup = self.w.findChild(QFrame, "destinations")
        check = popup.findChildren(QCheckBox)[1]
        self.assertTrue(check.isChecked())
        check.click()
        self.assertIsNone(st["sends"]["in"][0][1][0])
        self.assertFalse(strip.destination.font().bold())
        check.click()
        self.assertEqual(st["sends"]["in"][0][1][0], -12.0)
        self.assertTrue(strip.destination.font().bold())
        popup.close()
        self.settle()
        self.w.on_fader(strip, model.NEG_INF)
        self.assertFalse(strip.destination.font().bold())
        self.w.on_fader(strip, -12.0)
        self.assertTrue(strip.destination.font().bold())

        restored = model.upgrade_state(copy.deepcopy(st))
        self.assertEqual(restored["strip_submix"]["in:0"], 1)
        self.assertEqual(restored["send_levels"]["in:0"]["1"], -12.0)
        config.save_state(st, self.w.dev)
        restored, problem = config.load_state(self.w.dev)
        self.assertIsNone(problem)
        self.assertEqual(restored["strip_submix"]["in:0"], 1)
        self.assertEqual(restored["send_levels"]["in:0"]["1"], -12.0)
        self.w.select_strip_output(other, 2)
        self.w.on_fader(other, -9.0)
        self.assertEqual([st["sends"]["play"][c][2][0] for c in other.channels], [-9.0, -9.0])
        self.assertEqual(st["sends"]["play"][0][0][0], 0.0)
        self.w.select_out(0, by_pair=True, reset_strips=True)
        self.assertEqual(st["strip_submix"], {})
        self.assertEqual(model.strip_submix(st, strip.key), 0)

    def test_mirrored_outputs_show_the_same_route(self):
        from PySide6.QtWidgets import QCheckBox, QFrame
        from openface_mixer import model

        st = self.w.st
        model.set_mirror(st, 2, 1)
        strip = self.w.strips["in:2"]
        self.w.select_strip_output(strip, 2)
        self.assertFalse(strip.destination.font().bold())
        strip.destination.click()
        popup = self.w.findChild(QFrame, "destinations")
        checks = popup.findChildren(QCheckBox)
        checks[1].click()
        self.assertTrue(checks[2].isChecked())
        self.assertTrue(strip.destination.font().bold())
        checks[2].click()
        self.assertFalse(checks[1].isChecked())
        self.assertFalse(strip.destination.font().bold())
        popup.close()
        self.settle()

    def test_destination_font_follows_matrix_and_remote_changes(self):
        from PySide6.QtGui import QColor, QPalette
        from openface_mixer import model

        strip = self.w.strips["play:0"]
        def color():
            return strip.destination.palette().color(QPalette.ButtonText)

        green = QColor("#56e39f")
        pair = 2
        self.w.select_strip_output(strip, pair)
        self.w.set_send_at("play", strip.channels, pair, None)
        self.assertFalse(strip.destination.font().bold())
        self.assertNotEqual(color(), green)
        self.w.set_send_at("play", strip.channels[1:], pair, -20.0)
        self.assertTrue(strip.destination.font().bold())
        self.assertEqual(color(), green)
        self.w.set_send_at("play", strip.channels, pair, None)
        self.w.remote_message("/mix/pb/0/4/faderlin", [0.5])
        self.assertTrue(strip.destination.font().bold())
        self.assertEqual(color(), green)
        self.w.remote_message("/mix/pb/0/4/faderlin", [0.0])
        self.assertFalse(strip.destination.font().bold())
        self.assertNotEqual(color(), green)
        self.w.select_out(0, by_pair=True, reset_strips=True)
        self.assertEqual(model.strip_submix(self.w.st, strip.key), 0)


class UFXDestinationsTest(DestinationMixin, WindowCase):
    device = "ufx"


class UFXFireWireDestinationsTest(DestinationMixin, WindowCase):
    device = "ufxfw"


class UFX2DestinationsTest(DestinationMixin, WindowCase):
    device = "ufx2"


class UFX3DestinationsTest(DestinationMixin, WindowCase):
    device = "ufx3"


class UFXPlusDestinationsTest(DestinationMixin, WindowCase):
    device = "ufxplus"


class MuteSoloColorTest(WindowCase):
    device = "ufx"

    def test_strip_group_and_global_buttons_show_active_colors(self):
        from openface_mixer import theme

        strip, playback, output = (self.w.row_in.strips[0], self.w.row_play.strips[0],
                                   self.w.row_out.strips[0])
        self.w.sidebar.set_open(True, animate=False)
        self.settle()

        def has_color(button, color):
            image = button.grab().toImage()
            return any(image.pixelColor(x, y) == color
                       for x in range(image.width()) for y in range(image.height()))

        mute, solo = self.w.settings.mutes_toggle, self.w.settings.solos_toggle
        strip.mute.click()
        strip.solo.click()
        playback.mute.click()
        playback.solo.click()
        output.mute.click()
        self.settle()
        buttons = ((strip.mute, theme.MUTE), (playback.mute, theme.MUTE), (output.mute, theme.MUTE),
                   (strip.solo, theme.SOLO), (playback.solo, theme.SOLO),
                   (mute, theme.MUTE), (solo, theme.SOLO))
        for button, color in buttons:
            self.assertTrue(button.isChecked())
            self.assertTrue(has_color(button, color), button.accessibleName() or button.text())
        mute.click()
        solo.click()
        self.settle()
        for button, color in buttons:
            self.assertFalse(button.isChecked())
            self.assertFalse(has_color(button, color))

        self.w.choose_mute_group(strip, 1)
        self.w.choose_solo_group(strip, 1)
        group_mute = self.w.group_btns["mute", 1]
        group_solo = self.w.group_btns["solo", 1]
        group_mute.click()
        group_solo.click()
        self.settle()
        self.assertTrue(has_color(group_mute, theme.MUTE))
        self.assertTrue(has_color(group_solo, theme.SOLO))
        self.assertIn(theme.MUTE.name(), strip.mute.styleSheet())
        self.assertTrue(has_color(mute, theme.MUTE))
        self.assertTrue(has_color(solo, theme.SOLO))
        group_mute.click()
        group_solo.click()
        self.w.choose_mute_group(strip, 0)
        self.w.choose_solo_group(strip, 0)
        self.w.sidebar.set_open(False, animate=False)


@unittest.skipUnless(QApplication, "needs PySide6")
class CompactStripScaleTest(unittest.TestCase):
    def test_controls_fit_at_supported_scales(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QFont, QFontMetrics
        from openface_mixer import config, theme
        from openface_mixer.widgets import Strip

        app = QApplication.instance() or QApplication([])
        old_scale = theme.SCALE
        self.addCleanup(theme.set_scale, old_scale)
        for scale in config.UI_SCALES:
            with self.subTest(scale=scale):
                theme.set_scale(scale)
                for kind in ("in", "play", "out"):
                    strip = Strip(f"{kind}:0", "AN 1/2", [0, 1], kind,
                                  show_pan=kind != "out", show_stereo=kind != "out",
                                  show_solo=kind != "out", show_cue=kind == "out",
                                  show_settings=True, show_fx=True)
                    strip.add_fx_level()
                    if kind != "out":
                        strip.set_destination("Studio monitors", True)
                        strip.destination.show()
                    strip.resize(strip.width(), theme.px(400))
                    strip.show()
                    app.processEvents()
                    self.assertLessEqual(strip.width(), round((theme.px(62) + theme.px(36)) * 0.82))
                    widgets = [strip.fader, strip.meter, strip.fx_fader, strip.fx_enable,
                               strip.mute, strip.eq_btn, strip.dyn_btn]
                    widgets += [strip.solo, strip.stereo, strip.destination] if kind != "out" \
                        else [strip.cue]
                    for widget in widgets:
                        self.assertTrue(strip.rect().contains(widget.mapTo(
                            strip, widget.rect().bottomRight())), (kind, scale, widget))
                        self.assertTrue(strip.rect().contains(widget.mapTo(strip, QPoint())),
                                        (kind, scale, widget))
                    self.assertLess(strip.fader.mapTo(strip, strip.fader.rect().topRight()).x(),
                                    strip.meter.mapTo(strip, QPoint()).x())
                    self.assertLess(strip.meter.mapTo(strip, strip.meter.rect().topRight()).x(),
                                    strip.fx_fader.mapTo(strip, QPoint()).x())
                    if kind != "out":
                        self.assertTrue(strip.destination.font().bold())
                        self.assertLessEqual(strip.destination.font().pixelSize(),
                                             strip.title.font().pixelSize())
                        self.assertLessEqual(strip.destination.fontMetrics().horizontalAdvance(
                            strip.destination.text()), strip.width_px - theme.px(16))
                        strip.set_destination("Studio monitors", False)
                        self.assertFalse(strip.destination.font().bold())
                    width = strip.fx_fader.width() - theme.px(7) - theme.px(6)
                    self.assertGreaterEqual(width, QFontMetrics(
                        theme.font(theme.SANS, 7, QFont.Medium)).horizontalAdvance("60"))
                    strip.close()
                    strip.deleteLater()

    def test_strip_without_fx_fader_keeps_its_width(self):
        from openface_mixer.theme import px
        from openface_mixer.widgets import Strip

        app = QApplication.instance() or QApplication([])
        strip = Strip("in:0", "AN 1", [0], "in")
        strip.show()
        app.processEvents()
        self.assertEqual(strip.width(), px(62))
        strip.close()
        strip.deleteLater()


class UFXEffectsMixin:
    def test_device_section_precedes_global_controls(self):
        settings = self.w.settings
        layout = settings.layout()
        self.assertIs(layout.itemAt(0).widget(), settings.device.parentWidget())
        self.assertIs(layout.itemAt(1).widget(), settings.mutes_toggle.parentWidget())

    def test_compact_strips_fit_controls_and_edit_fx_level(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        from openface_mixer.theme import px
        from openface_mixer.widgets import LevelEdit

        output = next(s for s in self.w.row_out.strips if not s.isHidden())
        for strip in (self.w.strips["in:0"], self.w.strips["play:0"], output):
            key = strip.key
            self.assertGreaterEqual(strip.width(), round((px(62) + px(36)) * 0.79))
            self.assertLessEqual(strip.width(), round((px(62) + px(36)) * 0.81))
            for widget in (strip.title, strip.fader, strip.meter, strip.fx_fader,
                           strip.fx_enable, strip.mute):
                top_left = widget.mapTo(strip, QPoint())
                bottom_right = widget.mapTo(strip, widget.rect().bottomRight())
                self.assertTrue(strip.rect().contains(top_left), (key, widget))
                self.assertTrue(strip.rect().contains(bottom_right), (key, widget))
            self.assertLess(strip.meter.mapTo(strip, strip.meter.rect().topRight()).x(),
                            strip.fx_fader.mapTo(strip, QPoint()).x())
            if strip.kind != "out":
                for widget in (strip.solo, strip.stereo, strip.destination):
                    self.assertTrue(strip.rect().contains(
                        widget.mapTo(strip, widget.rect().bottomRight())))
            else:
                self.assertTrue(strip.rect().contains(
                    strip.cue.mapTo(strip, strip.cue.rect().bottomRight())))
            if not strip.eq_btn.isHidden():
                for widget in (strip.eq_btn, strip.dyn_btn):
                    self.assertTrue(strip.rect().contains(
                        widget.mapTo(strip, widget.rect().bottomRight())))

        strip = self.w.strips["in:0"]
        values, channels = self.w.strip_fx_values(strip)
        saved = [values[c] for c in channels]
        last = self.w.st["fx_last"].copy()

        def restore():
            for c, value in zip(channels, saved):
                values[c] = value
            self.w.st["fx_last"] = last
            self.w.push_matrix()

        self.addCleanup(restore)
        strip.fx_enable.click()
        QTest.keyClick(strip.fx_fader, Qt.Key_Return)
        editor = strip.findChild(LevelEdit)
        self.assertIsNotNone(editor)
        self.assertGreaterEqual(editor.width(), editor.fontMetrics().horizontalAdvance("-60.0"))
        editor.selectAll()
        QTest.keyClicks(editor, "-18.5")
        QTest.keyClick(editor, Qt.Key_Return)
        self.assertAlmostEqual(self.w.strip_fx_values(strip)[0][0], -18.5)
        strip.fx_enable.click()

    def test_floating_windows_do_not_overlap_on_short_mixer(self):
        geometry = self.w.geometry()
        self.addCleanup(self.w.setGeometry, geometry)
        self.addCleanup(self.w.fx_btn.setChecked, False)
        self.w.resize(900, 520)
        self.settle()
        self.w.fx_btn.click()
        self.settle()
        reverb = self.w.fx_panels[("unit", "reverb")]
        delay = self.w.fx_panels[("unit", "echo")]
        self.assertFalse(reverb.frameGeometry().intersects(delay.frameGeometry()))
        screen = self.w.row_play.screen().availableGeometry()
        wanted_y = max(screen.top(), min(self.w.row_play.mapToGlobal(
            self.w.row_play.rect().topRight()).y(), screen.bottom() - delay.height()))
        self.assertLessEqual(abs(delay.pos().y() - wanted_y), 4)

    def test_global_effect_toggles_and_separate_windows(self):
        from PySide6.QtWidgets import QPushButton

        st = self.w.st
        units = st["hw"]["fx"] if self.w.dev.fx else st["hw"]["fx_unit"]
        units["reverb"]["on"] = False
        units["echo"]["on"] = False
        if not self.w.dev.fx:
            units["controlled"] = {"reverb": False, "echo": False}
        self.w.push_matrix()
        reverb, delay = self.w.settings.reverb_toggle, self.w.settings.delay_toggle
        self.assertFalse(reverb.isChecked() or delay.isChecked())
        if not self.w.dev.fx:
            self.assertIn("?", reverb.text())
        reverb.click()
        self.assertTrue(units["reverb"]["on"])
        self.assertFalse(units["echo"]["on"])
        self.assertTrue(reverb.isChecked())
        self.assertFalse(delay.isChecked())
        if not self.w.dev.fx:
            self.assertEqual(units["controlled"], {"reverb": True, "echo": False})
            commands = self.w.dev.device_words(st)[1]
            self.assertIn(0x30000001, commands)
            self.assertNotIn(0x30140000, commands)

        self.w.settings.global_fx_btn.click()
        self.settle()
        rv = self.w.fx_panels[("unit", "reverb")]
        ec = self.w.fx_panels[("unit", "echo")]
        self.assertTrue(rv.isWindow() and ec.isWindow())
        self.assertTrue(rv.isVisible() and ec.isVisible())
        self.assertEqual(rv.windowTitle(), "Reverb")
        self.assertEqual(ec.windowTitle(), "Delay")
        for panel, row in ((rv, self.w.row_in), (ec, self.w.row_play)):
            screen = row.screen().availableGeometry()
            wanted_y = max(screen.top(), min(row.mapToGlobal(row.rect().topRight()).y(),
                                              screen.bottom() - panel.height()))
            self.assertLessEqual(abs(panel.pos().y() - wanted_y), 4)
        self.assertEqual(rv.rv_grid.getItemPosition(6)[:2], (1, 0))
        self.assertEqual(ec.ec_grid.getItemPosition(2)[:2], (1, 0))
        self.assertNotIn(("echo", "delay"), rv.knobs)
        self.assertNotIn(("reverb", "volume"), ec.knobs)
        delay.click()
        self.assertTrue(ec.ec_on.isChecked())
        self.assertTrue(reverb.isChecked())
        ec.ec_on.click()
        self.assertFalse(delay.isChecked())
        ec.ec_on.click()
        self.assertTrue(delay.isChecked())
        rv.rv_on.click()
        self.assertFalse(reverb.isChecked())
        self.assertTrue(delay.isChecked())
        if not self.w.dev.fx:
            rv.rv_on.click()
            next(b for b in rv.rv_box.findChildren(QPushButton) if b.text() == "Set off").click()
            self.assertFalse(rv.rv_on.isChecked())
            self.assertFalse(reverb.isChecked())
        rv.close()
        self.assertTrue(ec.isVisible())
        self.assertFalse(self.w.fx_btn.isChecked())
        self.w.settings.global_fx_btn.click()
        self.assertIs(self.w.fx_panels[("unit", "echo")], ec)
        self.assertTrue(self.w.fx_panels[("unit", "reverb")].isVisible())
        self.w.fx_btn.click()
        self.settle()
        units["echo"]["on"] = False
        if not self.w.dev.fx:
            units["controlled"]["echo"] = False
        self.w.push_matrix()

    def test_strip_effect_levels_and_presets(self):
        st = self.w.st
        inp, play, out = (self.w.strips[k] for k in ("in:0", "play:0", "out:0"))
        for strip in (inp, play, out):
            self.assertLess(strip.fx_fader.height(), strip.fader.height())
            self.assertGreater(strip.fx_fader.mapTo(strip, strip.fx_fader.rect().topLeft()).x(),
                               strip.fader.mapTo(strip, strip.fader.rect().topLeft()).x())
        for strip in (inp, out):
            values, chans = self.w.strip_fx_values(strip)
            self.assertIsNone(values[chans[0]])
            strip.fx_enable.click()
            self.assertEqual(values[chans[0]], -60.0)
            strip.fx_fader.move_to(-12.0)
            self.assertAlmostEqual(values[chans[0]], -12.0, places=1)
            strip.fx_enable.click()
            strip.fx_enable.click()
            self.assertAlmostEqual(values[chans[0]], -12.0, places=1)
        if self.w.dev.fx:
            play.fx_enable.click()
            self.assertEqual(st["hw"]["fx"]["send"]["play"][0], -60.0)
        else:
            self.assertFalse(play.fx_enable.isEnabled())
            self.assertIn("not supported", play.fx_enable.toolTip())

        self.w.settings.global_fx_btn.click()
        panel = self.w.fx_panels[("unit", "reverb")]
        panel.rv_on.click()
        units = st["hw"]["fx"] if self.w.dev.fx else st["hw"]["fx_unit"]
        self.assertTrue(units["reverb"]["on"])
        self.assertTrue(self.w.settings.reverb_toggle.isChecked())
        if not self.w.dev.fx:
            self.assertTrue(units["controlled"]["reverb"])
            self.assertFalse(units["controlled"]["echo"])
            commands = self.w.dev.device_words(st)[1]
            self.assertIn(0x30000001, commands)
            self.assertNotIn(0x30140000, commands)
        with mock.patch("openface_mixer.app.QInputDialog.getText", return_value=("Hall", True)):
            self.w.store_fx_preset(0)
        self.assertEqual(st["fx_presets"][0]["name"], "Hall")
        from openface_mixer import config
        loaded, problem = config.load_state(self.w.dev)
        self.assertIsNone(problem)
        self.assertEqual(loaded["fx_presets"][0]["name"], "Hall")
        self.w.set_strip_fx(inp, -30.0)
        panel.rv_on.click()
        if not self.w.dev.fx:
            with mock.patch("openface_mixer.app.ask", return_value=False) as confirm:
                self.w.recall_fx_preset(0)
            confirm.assert_called_once()
            self.assertEqual(self.w.strip_fx_values(inp)[0][0], -30.0)
        with mock.patch("openface_mixer.app.ask", return_value=True):
            self.w.recall_fx_preset(0)
        self.assertNotIn(("unit", "reverb"), self.w.fx_panels)
        self.assertNotIn(("unit", "echo"), self.w.fx_panels)
        self.assertAlmostEqual(self.w.strip_fx_values(inp)[0][0], -12.0, places=1)
        units = st["hw"]["fx"] if self.w.dev.fx else st["hw"]["fx_unit"]
        self.assertTrue(units["reverb"]["on"])
        self.assertEqual(len(st["fx_presets"]), 10)
        self.assertTrue(self.w.settings.reverb_toggle.isChecked())
        st["fx_presets"][0]["data"] = {}
        with mock.patch("openface_mixer.app.QMessageBox.warning") as warning:
            self.w.recall_fx_preset(0)
        warning.assert_called_once()

    def test_global_mutes_and_solos_clear_and_restore(self):
        from openface_mixer import model

        st = self.w.st
        st["mute"]["in"][0] = True
        st["mute"]["play"][1] = True
        st["out"][0]["mute"] = True
        st["mute_groups"][0]["on"] = True
        st["solo"]["in"][0] = True
        st["solo"]["play"][0:2] = [True, True]
        model.set_stereo(st, "in", 2, True)
        st["unlinked"]["in:2"]["mute"] = [False, True]
        self.w.push_matrix()
        mutes, solos = self.w.settings.mutes_toggle, self.w.settings.solos_toggle
        self.assertTrue(mutes.isChecked() and solos.isChecked())
        mutes.click()
        solos.click()
        self.assertFalse(mutes.isChecked() or solos.isChecked())
        self.assertFalse(any(st["mute"]["in"]) or any(st["mute"]["play"]))
        self.assertFalse(any(o["mute"] for o in st["out"]))
        self.assertFalse(any(g["on"] for g in st["mute_groups"]))
        self.assertEqual(st["unlinked"]["in:2"]["mute"], [False, False])
        self.assertFalse(model.any_solo(st))
        mutes.click()
        solos.click()
        self.assertTrue(st["mute"]["in"][0])
        self.assertTrue(st["mute"]["play"][1])
        self.assertTrue(st["out"][0]["mute"])
        self.assertTrue(st["mute_groups"][0]["on"])
        self.assertEqual(st["unlinked"]["in:2"]["mute"], [False, True])
        self.assertTrue(st["solo"]["in"][0])
        self.assertTrue(st["solo"]["play"][1])
        self.assertFalse(st["mute"]["in"][1])
        self.assertFalse(st["solo"]["play"][2])
        self.assertTrue(mutes.isChecked() and solos.isChecked())

        mutes.click()
        solos.click()
        self.w._global_mutes = self.w._global_solos = None
        self.w.push_matrix()
        self.assertFalse(mutes.isEnabled() or solos.isEnabled())

    def test_global_toggle_tracks_strip_changes_and_recall(self):
        from openface_mixer import model

        mute, solo = self.w.settings.mutes_toggle, self.w.settings.solos_toggle
        strip = self.w.strips["in:0"]
        strip.mute.click()
        strip.solo.click()
        self.assertTrue(mute.isChecked() and solo.isChecked())
        mute.click()
        solo.click()
        self.assertFalse(strip.mute.isChecked() or strip.solo.isChecked())
        mute.click()
        solo.click()
        self.assertTrue(strip.mute.isChecked() and strip.solo.isChecked())
        mute.click()
        solo.click()
        self.w.replace_mix(model.extract_mix(model.default_state()), "Test")
        self.assertFalse(mute.isEnabled() or solo.isEnabled())

    def test_solo_restore_does_not_silence_from_a_hidden_strip(self):
        from openface_mixer import model

        strip = self.w.strips["in:0"]
        strip.solo.click()
        solo = self.w.settings.solos_toggle
        solo.click()
        model.set_strip_hidden(self.w.st, strip.key, True)
        self.w.channels_shown()
        solo.click()
        self.assertFalse(model.any_solo(self.w.st))
        self.assertFalse(solo.isEnabled())
        model.set_strip_hidden(self.w.st, strip.key, False)
        self.w.channels_shown()

    def test_restore_keeps_newly_linked_channels_in_sync(self):
        st = self.w.st
        if st["stereo"]["in"][1]:
            self.w.toggle_stereo("in", 2, False)
            self.settle()
        self.w.set_mute("in", [3], True)
        self.w.set_solo("in", [3], True)
        mute, solo = self.w.settings.mutes_toggle, self.w.settings.solos_toggle
        mute.click()
        solo.click()
        self.w.toggle_stereo("in", 2, True)
        self.settle()
        mute.click()
        solo.click()
        self.assertEqual(st["mute"]["in"][2:4], [True, True])
        self.assertEqual(st["solo"]["in"][2:4], [True, True])
        mute.click()
        solo.click()
        self.w._global_mutes = self.w._global_solos = None
        self.w.toggle_stereo("in", 2, False)
        self.settle()


class UFXEffectsTest(UFXEffectsMixin, WindowCase):
    device = "ufx"


class UFXFireWireEffectsTest(UFXEffectsMixin, WindowCase):
    device = "ufxfw"


class UFX2EffectsTest(UFXEffectsMixin, WindowCase):
    device = "ufx2"


class UFX3EffectsTest(UFXEffectsMixin, WindowCase):
    device = "ufx3"


class UFXPlusEffectsTest(UFXEffectsMixin, WindowCase):
    device = "ufxplus"


class UFXUSBPopupTest(PlaybackPopupMixin, UFXPopupMixin, WindowCase):
    device = "ufx"


class UFXFireWirePopupTest(PlaybackPopupMixin, UFXPopupMixin, WindowCase):
    device = "ufxfw"


class NewUFXPopupMixin:
    def setUp(self):
        self.w.st["hw"] = self.w.dev.proto.default_settings()

    def test_controls_and_routing(self):
        import struct

        from PySide6.QtWidgets import QCheckBox, QLabel, QPushButton
        from openface_mixer import config, model
        from openface_mixer.channel_settings import ChannelSettings
        from openface_mixer.fx_panels import ValueKnob

        st, proto = self.w.st, self.w.dev.proto
        self.assertEqual(st["hw"]["input_fx_send"], [None] * proto.N_IN)
        st["sends"]["in"][8][0] = [0.0, 0.0]
        st["sends"]["in"][9][0] = [0.0, 0.0]
        with mock.patch.object(self.w.engine, "write_matrix") as write_matrix:
            self.assertEqual(self.w.strips["in:9"].stereo.text(), "⚙")
            self.assertEqual(self.w.strips["play:0"].stereo.text(), "⚙")
            self.w.strips["in:9"].stereo.click()
            popup = self.w.findChild(ChannelSettings)
            knobs = {k.label: k for k in popup.findChildren(ValueKnob)}
            boxes = {b.text(): b for b in popup.findChildren(QCheckBox)}
            self.assertIn("hardware value unknown", " ".join(
                label.text() for label in popup.findChildren(QLabel)))
            self.assertNotIn("Width", knobs)
            knobs["Gain"].set_value(25.5, emit=True)
            knobs["FX Send"].set_value(-12.0, emit=True)
            boxes["48V phantom power"].click()
            boxes["Hi-Z (instrument)"].click()
            self.assertEqual(st["hw"]["in"]["gain"][9], 25.5)
            self.assertTrue(st["hw"]["in"]["p48"][1])
            self.assertTrue(st["hw"]["in"]["hiz"][1])
            self.assertEqual(st["hw"]["input_fx_send"][8:10], [None, -12.0])
            self.assertIn(proto.reg(9, 1, -120), self.w.dev.device_words(st)[1])
            boxes["Stereo"].click()
            self.settle()
            self.assertEqual(self.w.strips["in:8"].stereo.text(), "⚙")
            self.assertTrue(self.w.strips["in:8"].stereo.isChecked())
            self.w.strips["in:8"].stereo.click()
            popup = self.w.findChild(ChannelSettings)
            knobs = {k.label: k for k in popup.findChildren(ValueKnob)}
            self.assertIn("hardware value unknown", " ".join(
                label.text() for label in popup.findChildren(QLabel)))
            knobs["FX Send"].set_value(-6.0, emit=True)
            self.assertEqual(st["hw"]["input_fx_send"][8:10], [-6.0, -6.0])
            knobs["Width"].set_value(0.0, emit=True)
            gains = write_matrix.call_args[0][0]
            self.assertEqual((gains[8], gains[9], gains[model.N_SRC + 8],
                              gains[model.N_SRC + 9]), (0.5, 0.5, 0.5, 0.5))
            self.assertEqual(struct.unpack_from("<f", config.matrix_file_bytes(st, self.w.dev),
                                                4 + 9 * 4)[0], 0.5)
            next(b for b in popup.findChildren(QPushButton) if b.text() == "Set FX Send off").click()
            self.assertEqual(st["hw"]["input_fx_send"][8:10], [-65.0, -65.0])
            popup.close()
            self.settle()
            self.w.strips["in:0"].stereo.click()
            popup = self.w.findChild(ChannelSettings)
            knobs = {k.label: k for k in popup.findChildren(ValueKnob)}
            knobs["Gain"].set_value(7.5, emit=True)
            self.assertEqual(st["hw"]["in"]["gain"][0], 7.5)
            self.assertNotIn("48V phantom power",
                             {b.text() for b in popup.findChildren(QCheckBox)})
            popup.close()
            self.settle()
            saved = proto.upgrade_settings(st["hw"])
            self.assertEqual(saved["input_fx_send"][8:10], [-65.0, -65.0])
            self.assertIsNone(saved["input_fx_send"][2])

    def test_all_mic_input_controls_reach_registers(self):
        from PySide6.QtWidgets import QCheckBox
        from openface_mixer.channel_settings import ChannelSettings
        from openface_mixer.fx_panels import ValueKnob

        st, proto = self.w.st, self.w.dev.proto
        for channel in range(8, 12):
            with self.subTest(channel=channel):
                popup = ChannelSettings(self.w.dev, st["hw"], "in", [channel], "test",
                                        self.w, input_mix=st, stereo_available=True)
                boxes = {b.text(): b for b in popup.findChildren(QCheckBox)}
                knobs = {k.label: k for k in popup.findChildren(ValueKnob)}
                knobs["Gain"].set_value(10.0 + channel, emit=True)
                boxes["48V phantom power"].setChecked(True)
                boxes["Hi-Z (instrument)"].setChecked(True)
                _, commands = self.w.dev.device_words(st)
                self.assertIn(proto.reg(channel, proto.IN_GAIN, (10 + channel) * 10), commands)
                self.assertIn(proto.reg(channel, proto.IN_48V, 1), commands)
                self.assertIn(proto.reg(channel, proto.IN_HIZ, 1), commands)
                popup.close()
                popup.deleteLater()
        self.settle()

    def test_output_fx_return_preserves_unknown_channels(self):
        from PySide6.QtWidgets import QLabel, QPushButton
        from openface_mixer.channel_settings import ChannelSettings
        from openface_mixer.fx_panels import ValueKnob

        st, proto = self.w.st, self.w.dev.proto
        self.assertEqual(st["hw"]["output_fx_return"], [None] * proto.N_OUT)
        self.w.strips["out:0"].settings_btn.click()
        popup = self.w.findChild(ChannelSettings)
        self.assertIn("hardware value unknown", " ".join(
            label.text() for label in popup.findChildren(QLabel)))
        knobs = {k.label: k for k in popup.findChildren(ValueKnob)}
        knobs["FX Return"].set_value(-12.0, emit=True)
        self.assertEqual(st["hw"]["output_fx_return"][:3], [-12.0, -12.0, None])
        words = self.w.dev.device_words(st)[1]
        self.assertIn(proto.reg(proto.OUT_CH, 3, -120), words)
        self.assertIn(proto.reg(proto.OUT_CH + 1, 3, -120), words)
        self.assertNotIn(proto.reg(proto.OUT_CH + 2, 3, -650), words)
        next(b for b in popup.findChildren(QPushButton) if b.text() == "Set FX Return off").click()
        self.assertEqual(proto.upgrade_settings(st["hw"])["output_fx_return"][:2],
                         [-65.0, -65.0])
        popup.close()
        self.settle()


class UFX2PopupTest(PlaybackPopupMixin, NewUFXPopupMixin, WindowCase):
    device = "ufx2"


class UFX3PopupTest(PlaybackPopupMixin, NewUFXPopupMixin, WindowCase):
    device = "ufx3"


class UFXPlusPopupTest(PlaybackPopupMixin, NewUFXPopupMixin, WindowCase):
    device = "ufxplus"

    def test_instrument_gain_range_and_mic_gap(self):
        from PySide6.QtWidgets import QCheckBox
        from openface_mixer.channel_settings import ChannelSettings
        from openface_mixer.fx_panels import ValueKnob

        st = self.w.st
        popup = ChannelSettings(self.w.dev, st["hw"], "in", [8], "test",
                                self.w, input_mix=st)
        knob = next(k for k in popup.findChildren(ValueKnob) if k.label == "Gain")
        hiz = next(b for b in popup.findChildren(QCheckBox) if b.text() == "Hi-Z (instrument)")
        knob.set_value(4, emit=True)
        self.assertEqual(st["hw"]["in"]["gain"][8], 8)
        knob.set_value(70, emit=True)
        hiz.setChecked(True)
        self.assertEqual(st["hw"]["in"]["gain"][8], 50)
        self.assertEqual(knob.value, 50)
        knob.set_value(0, emit=True)
        self.assertEqual(st["hw"]["in"]["gain"][8], 8)
        hiz.setChecked(False)
        knob.set_value(0, emit=True)
        self.assertEqual(st["hw"]["in"]["gain"][8], 0)
        popup.close()
        popup.deleteLater()
        self.settle()


if __name__ == "__main__":
    unittest.main()
