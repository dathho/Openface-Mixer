"""The Control room section of the settings, on the real window offscreen: several Phones,
where Talkback goes, the Dim and Recall amounts, and the ARC's two Phones keys."""
import copy
import unittest
from unittest import mock

from openface_mixer import control_room, model as m
from tests.test_controls import QApplication, WindowCase

if QApplication:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QMenu, QScrollArea


def menu_running(run):
    class Menu(QMenu):
        def exec(self, *_args):
            run(self)
    return Menu


class ControlRoomTest(WindowCase):
    def setUp(self):
        self.st = self.w.st
        self.panel = self.w.control
        self.cr = control_room.control_room(self.st)
        self.cr.update(control_room.default_control_room(16), talkback_src=7)
        self.st["out"][0]["gain"] = 0.0
        self.st["groups"].clear()
        self.w.rebuild_all()
        self.w.push_matrix()

    def menu(self, key):
        """The filled menu of a row that takes several pairs, as {name: action}."""
        choice = self.panel.choices[key]
        choice.menu.aboutToShow.emit()
        return {a.text(): a for a in choice.menu.actions()}

    def talkback_pairs(self):
        g, _out = control_room.apply(self.st, m.compute_matrix(self.st),
                                     m.compute_out_gains(self.st))
        return [p for p in range(m.N_PAIRS) if g[2 * p * m.N_SRC + 7]]

    def test_talkback_goes_to_the_phones_chosen(self):
        self.panel.buttons["talkback"].click()
        self.assertEqual(self.talkback_pairs(), [16])
        self.menu("phones")["AD1 3/4"].trigger()
        self.menu("phones")["Phones"].trigger()            # no longer the Phones
        self.assertEqual(self.cr["phones"], [1])
        self.assertEqual(self.talkback_pairs(), [1])
        self.assertEqual(self.panel.choices["phones"].currentText(), "AD1 3/4")
        self.assertEqual(self.panel.choices["talkback_dests"].currentText(), "AD1 3/4")

    def test_up_to_four_phones(self):
        for name in ("AD1 3/4", "AD1 5/6", "AD1 7/8"):
            self.menu("phones")[name].trigger()
        self.assertEqual(self.cr["phones"], [16, 1, 2, 3])      # in the order they were ticked
        self.assertEqual(self.panel.choices["phones"].currentText(), "Phones +3")
        menu = self.menu("phones")
        self.assertEqual([n for n, a in menu.items() if a.isChecked()],
                         ["AD1 3/4", "AD1 5/6", "AD1 7/8", "Phones"])
        self.assertEqual([n for n, a in menu.items() if a.isEnabled() and n],
                         ["None", "AD1 3/4", "AD1 5/6", "AD1 7/8", "Phones"])
        menu["None"].trigger()
        self.assertEqual(self.cr["phones"], [])
        self.assertEqual(self.panel.choices["phones"].currentText(), "None")
        self.assertTrue(all(a.isEnabled() for a in self.menu("phones").values()))

    def test_talkback_to_further_outputs(self):
        self.cr["talkback"] = True
        menu = self.menu("talkback_dests")
        self.assertEqual([n for n, a in menu.items() if a.isChecked()], ["Phones"])
        self.assertFalse(menu["Phones"].isEnabled())         # the Phones always get it
        menu["AD2 1/2"].trigger()
        self.assertEqual(self.cr["talkback_dests"], [4])
        self.assertEqual(self.talkback_pairs(), [4, 16])
        self.assertEqual(self.panel.choices["talkback_dests"].currentText(), "Phones +1")
        self.menu("talkback_dests")["AD2 1/2"].trigger()
        self.assertEqual(self.cr["talkback_dests"], [])

    def test_the_menu_opens_without_waiting(self):
        choice = self.panel.choices["phones"]
        choice.showPopup()
        self.assertTrue(choice.menu.isVisible())
        self.assertEqual(len(choice.menu.actions()), len(self.w.out_pairs(all_pairs=True)) + 2)
        choice.menu.close()

    def test_control_mixer_tracks_assignments_and_output_controls(self):
        main = self.panel.combos["main"]
        main.setCurrentIndex(main.findData(control_room.NO_PAIR))
        main.activated.emit(main.currentIndex())
        self.assertNotIn("Main Out", [s.name for s in self.w.control_strips])
        before = [o["gain"] for o in self.st["out"]]
        self.w.arc_encoder(-1)
        self.w.recall_main()
        self.w.command("mute-main")
        self.assertEqual([o["gain"] for o in self.st["out"]], before)
        self.assertFalse(self.w.tray_view()[0][3].enabled)
        self.assertFalse(self.panel.recall_btn.isEnabled())
        main.setCurrentIndex(main.findData(0))
        main.activated.emit(main.currentIndex())
        strip = next(s for s in self.w.control_strips if s.name == "Main Out")
        ordinary = self.w.strips["out:0"]
        self.addCleanup(self.st["out"][1].update, gain=0.0)
        self.w.set_group(ordinary, 1)
        self.w.set_group(self.w.strips["out:1"], 1)
        self.assertEqual(strip.group, 1)
        strip.fader.move_to(-6)
        self.assertAlmostEqual(self.st["out"][0]["gain"], -6)
        self.assertAlmostEqual(self.st["out"][1]["gain"], -6)
        self.assertAlmostEqual(ordinary.fader.db(), -6)
        strip.mute.click()
        self.assertTrue(self.st["out"][0]["mute"])
        self.assertTrue(ordinary.mute.isChecked())
        ordinary.fader.move_to(-12)
        self.assertAlmostEqual(strip.fader.db(), -12)
        ordinary.mute.click()
        self.assertFalse(strip.mute.isChecked())
        self.menu("phones")["None"].trigger()
        self.assertNotIn("Phones", [s.name for s in self.w.control_strips])

    def test_desktop_outputs_do_not_add_control_room_strips(self):
        actions = self.w.settings.desktop_audio_actions
        self.addCleanup(self.w.settings._desktop_audio_none)
        actions[0].setChecked(True)
        actions[2].setChecked(True)
        strips = {s.output_pair: s for s in self.w.control_strips}
        self.assertEqual(sum(s.output_pair == 0 for s in self.w.control_strips), 1)
        self.assertEqual(strips[0].name, "Main Out")
        self.assertNotIn(1, strips)
        self.assertFalse(self.w.strips["out:1"].isHidden())
        self.assertEqual([s.channels for s in self.w.control_playback_strips], [[0, 1], [2, 3]])
        self.cr["phones"] = [1]
        self.w.refresh_control_mixer()
        self.assertEqual(next(s.name for s in self.w.control_strips if s.output_pair == 1), "Phones")
        self.assertTrue(self.w.strips["out:1"].isHidden())
        actions[2].setChecked(False)
        self.assertIn(1, [s.output_pair for s in self.w.control_strips])
        self.cr["phones"] = []
        self.w.refresh_control_mixer()
        self.assertFalse(self.w.strips["out:1"].isHidden())

    def test_desktop_playback_strips_control_and_follow_source_sends(self):
        actions = self.w.settings.desktop_audio_actions
        self.addCleanup(self.w.settings._desktop_audio_none)
        self.addCleanup(self.st["sends"].__setitem__, "play", copy.deepcopy(self.st["sends"]["play"]))
        actions[0].setChecked(True)
        actions[2].setChecked(True)
        self.assertEqual([s.channels for s in self.w.control_playback_strips],
                         [[0, 1], [2, 3]])
        strip = self.w.control_playback_strips[0]
        ordinary = self.w.strips["play:0"]
        self.w.select_out(1, by_pair=True, reset_strips=True)
        before = self.st["sends"]["play"][0][0][0]
        strip.fader.move_to(-13)
        self.assertEqual(self.st["sends"]["play"][0][1][0], -13)
        self.assertEqual(self.st["sends"]["play"][1][1][0], -13)
        self.assertEqual(self.st["sends"]["play"][0][0][0], before)
        self.assertAlmostEqual(ordinary.fader.db(), -13)
        ordinary.fader.move_to(-9)
        self.assertAlmostEqual(strip.fader.db(), -9)
        strip.mute.click()
        self.assertTrue(ordinary.mute.isChecked())
        ordinary.mute.click()
        self.assertFalse(strip.mute.isChecked())
        strip.solo.click()
        self.assertTrue(ordinary.solo.isChecked())
        ordinary.solo.click()
        self.assertFalse(strip.solo.isChecked())
        strip.pan.changed.emit(0.25)
        self.assertEqual(ordinary.pan.value, 0.25)
        self.w.set_pan("play", [0, 1], -0.5)
        self.assertEqual(strip.pan.value, -0.5)
        self.w.row_play.set_folded(True)
        self.assertTrue(strip.folded)
        self.w.row_play.set_folded(False)
        actions[2].setChecked(False)
        self.assertEqual([s.channels for s in self.w.control_playback_strips], [[0, 1]])

    def test_desktop_playback_destination_and_hidden_source_solo(self):
        self.addCleanup(self.w.settings._desktop_audio_none)
        self.addCleanup(self.st["sends"].__setitem__, "play", copy.deepcopy(self.st["sends"]["play"]))
        self.addCleanup(self.w.unhide_all)
        box = self.w.settings.show_boxes[m.CONTROL_ROOM_VIEW]
        self.addCleanup(box.setChecked, True)
        self.w.settings.desktop_audio_actions[0].setChecked(True)
        strip = self.w.control_playback_strips[0]
        self.w.select_strip_output(strip, 2)
        strip.fader.move_to(-15)
        self.assertEqual(self.st["sends"]["play"][0][2][0], -15)
        self.assertAlmostEqual(self.w.strips["play:0"].fader.db(), -15)
        self.w.hide_strip(self.w.strips["play:0"])
        strip = self.w.control_playback_strips[0]
        strip.solo.click()
        self.assertTrue(self.st["solo"]["play"][0])
        box.setChecked(False)
        self.assertFalse(self.st["solo"]["play"][0])
        box.setChecked(True)
        strip.solo.click()
        self.assertTrue(self.st["solo"]["play"][0])
        self.w.settings.desktop_audio_actions[0].setChecked(False)
        self.assertFalse(self.st["solo"]["play"][0])

    def test_desktop_playback_fader_groups_and_rate_availability(self):
        self.addCleanup(self.w.settings._desktop_audio_none)
        self.addCleanup(self.st["sends"].__setitem__, "play", copy.deepcopy(self.st["sends"]["play"]))
        actions = self.w.settings.desktop_audio_actions
        actions[0].setChecked(True)
        actions[14].setChecked(True)
        first = self.w.control_playback_strips[0]
        ordinary = self.w.strips["play:0"]
        other = self.w.strips["play:2"]
        self.w.select_out(0, by_pair=True, reset_strips=True)
        first.fader.move_to(0)
        other.fader.move_to(-10)
        self.w.set_group(first, 1)
        self.w.set_group(other, 1)
        self.assertEqual(ordinary.group, 1)
        first.fader.move_to(-6)
        self.assertAlmostEqual(ordinary.fader.db(), -6)
        self.assertAlmostEqual(other.fader.db(), -16)
        self.w.mode = 4
        self.w.rebuild_all()
        self.assertEqual([s.channels for s in self.w.control_playback_strips], [[0, 1]])
        self.w.mode = 1
        self.w.rebuild_all()
        self.assertEqual([s.channels for s in self.w.control_playback_strips], [[0, 1], [14, 15]])
        self.st["groups"].clear()
        self.w.rebuild_all()

    def test_many_desktop_strips_scroll_inside_pinned_playback_section(self):
        self.addCleanup(self.w.settings._desktop_audio_none)
        for ch in range(0, 24, 2):
            self.w.settings.desktop_audio_actions[ch].setChecked(True)
        self.settle()
        room = self.w.control_playback
        self.assertEqual(len(self.w.control_playback_strips), 12)
        self.assertLessEqual(room.width(), self.w.width() // 2)
        bar = room.horizontalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        bar.setValue(bar.maximum())
        self.assertEqual(bar.value(), bar.maximum())
        self.assertEqual(room.geometry().right(), self.w.row_play.width() - 1)
        before = room.geometry()
        ordinary_bar = self.w.row_play.scroll.horizontalScrollBar()
        ordinary_bar.setValue(ordinary_bar.maximum())
        self.settle()
        self.assertEqual(room.geometry(), before)
        self.w.row_play.set_folded(True)
        self.settle()
        self.assertGreaterEqual(room.viewport().height(), self.w.control_playback_strips[0].height())
        self.w.row_play.set_folded(False)

    def test_display_control_room_toggle_also_hides_desktop_playback(self):
        self.addCleanup(self.w.settings._desktop_audio_none)
        box = self.w.settings.show_boxes[m.CONTROL_ROOM_VIEW]
        self.addCleanup(box.setChecked, True)
        self.w.settings.desktop_audio_actions[0].setChecked(True)
        self.assertFalse(self.w.control_playback.isHidden())
        self.assertFalse(self.w.control_playback_heading.isHidden())
        box.setChecked(False)
        self.assertTrue(self.w.control_playback.isHidden())
        self.assertTrue(self.w.control_playback_heading.isHidden())
        self.assertTrue(self.w.control_mixer.isHidden())
        box.setChecked(True)
        self.assertFalse(self.w.control_playback.isHidden())

    def test_desktop_playback_strip_stereo_and_meter(self):
        self.addCleanup(self.w.settings._desktop_audio_none)
        self.w.settings.desktop_audio_actions[0].setChecked(True)
        self.w.toggle_stereo("play", 0, False)
        self.settle()
        self.assertEqual([s.channels for s in self.w.control_playback_strips], [[0], [1]])
        src = [0.0] * m.N_SRC
        out = [0.0] * (m.N_PAIRS * 2)
        src[m.N_IN:m.N_IN + 2] = [0.6, 0.4]
        with mock.patch.object(self.w.engine, "read_peaks",
                               return_value=(src, out, src, out, src, out)):
            self.w.update_meters()
        for strip in self.w.control_playback_strips:
            self.assertEqual(strip.meter.levels, self.w.strips[strip.key].meter.levels)
        self.w.toggle_stereo("play", 0, True)
        self.settle()
        self.assertEqual([s.channels for s in self.w.control_playback_strips], [[0, 1]])

    def test_selected_speaker_b_is_controllable_without_main(self):
        old_room = dict(self.cr)
        self.addCleanup(self.cr.update, old_room)
        self.addCleanup(self.w.settings._desktop_audio_none)
        self.cr.update(main=control_room.NO_PAIR, main_b=1)
        self.w.settings.desktop_audio_actions[2].setChecked(True)
        strip = next(s for s in self.w.control_strips if s.output_pair == 1)
        self.assertTrue(strip.isEnabled())
        self.assertEqual(strip.pair, 1)

    def test_speaker_b_and_folding(self):
        combo = self.panel.combos["main_b"]
        combo.setCurrentIndex(combo.findData(1))
        combo.activated.emit(combo.currentIndex())
        b = next(s for s in self.w.control_strips if s.name == "Speaker B")
        self.assertEqual((b.pair, b.channels), (0, [2, 3]))
        self.panel.buttons["speaker_b"].click()
        b.fader.move_to(-8)
        self.assertAlmostEqual(self.st["out"][0]["gain"], -8)
        self.assertAlmostEqual(self.w.strips["out:0"].fader.db(), -8)
        self.w.row_out.set_folded(True)
        self.assertTrue(b.folded)
        self.w.row_out.set_folded(False)
        self.assertFalse(b.folded)
        combo.setCurrentIndex(combo.findData(control_room.NO_PAIR))
        combo.activated.emit(combo.currentIndex())
        self.assertNotIn("Speaker B", [s.name for s in self.w.control_strips])

    def test_destinations_and_assigned_output_visibility(self):
        self.cr.update(main=0, main_b=1, phones=[16])
        self.w.refresh_control_mixer()
        strips = {s.name: s for s in self.w.control_strips}
        for name, pair in (("Main Out", 0), ("Speaker B", 1), ("Phones", 16)):
            destination = self.w.label("out", 2 * pair, True)
            self.assertIn(destination, strips[name].destination.toolTip())
            self.assertTrue(self.w.strips[f"out:{pair}"].isHidden())
            self.assertGreaterEqual(self.w.submix.findData(pair), 0)
            self.assertIn(pair, [row[0] for row in self.w.matrix.rows])
        self.assertFalse(self.w.strips["out:2"].isHidden())
        self.st["names"]["out:1"] = "Custom speaker"
        self.w.rebuild_outputs()
        speaker = next(s for s in self.w.control_strips if s.name == "Speaker B")
        self.assertIn("Custom speaker", speaker.destination.toolTip())
        self.st["names"].pop("out:1")
        self.st["hidden"].append(m.CONTROL_ROOM_VIEW)
        self.w.refresh_control_mixer()
        self.assertTrue(self.w.control_mixer.isHidden())
        self.assertTrue(self.w.strips["out:1"].isHidden())
        self.st["hidden"].remove(m.CONTROL_ROOM_VIEW)
        self.cr["main_b"] = 2
        self.w.refresh_control_mixer()
        self.assertFalse(self.w.strips["out:1"].isHidden())
        self.assertTrue(self.w.strips["out:2"].isHidden())

    def test_control_selection_cue_menu_and_folded_destination(self):
        from PySide6.QtCore import QPoint
        from openface_mixer import app
        self.cr["main_b"] = 1
        self.w.refresh_control_mixer()
        b = next(s for s in self.w.control_strips if s.name == "Speaker B")
        b.destination.click()
        self.assertEqual(self.st["selected"], 1)
        self.assertTrue(b._selected)
        b.cue.click()
        self.assertEqual(self.w.cue, 1)
        self.assertTrue(self.w.strips["out:1"].cue.isChecked())
        self.w.set_cue(2, True)
        self.assertFalse(b.cue.isChecked())
        b.fader.move_to(-8)

        def check_menu(menu):
            actions = {a.text(): a for a in menu.actions()}
            self.assertNotIn("Hide channel", actions)
            actions["Fader to 0 dB"].trigger()

        with mock.patch.object(app, "QMenu", menu_running(check_menu)):
            self.w._control_menu(b, QPoint())
        self.assertEqual(self.st["out"][0]["gain"], 0.0)
        self.w.row_out.set_folded(True)
        self.w.refresh_control_mixer()
        self.assertTrue(b.destination.isHidden())
        self.w.row_out.set_folded(False)
        self.assertFalse(b.destination.isHidden())
        self.w.set_cue(2, False)

    def test_control_mixer_stays_at_the_right_while_outputs_scroll(self):
        self.settle()
        row = self.w.row_out
        self.assertEqual(self.w.control_mixer.geometry().right(), row.width() - 1)
        before = self.w.control_mixer.geometry()
        bar = row.scroll.horizontalScrollBar()
        bar.setValue(bar.maximum())
        self.settle()
        self.assertEqual(self.w.control_mixer.geometry(), before)

    def test_control_room_hides_when_no_outputs_are_assigned(self):
        old_room = dict(self.cr)

        def restore():
            self.cr.update(old_room)
            self.w.refresh_control_mixer()

        self.addCleanup(restore)
        self.cr.update(main=control_room.NO_PAIR, main_b=control_room.NO_PAIR, phones=[])
        self.w.refresh_control_mixer()
        before = m.extract_mix(self.st)
        self.assertTrue(self.w.control_mixer.isHidden())
        self.assertTrue(self.w.control_heading.isHidden())
        self.assertEqual(m.extract_mix(self.st), before)

    def test_multiple_phones_have_separate_strips(self):
        self.menu("phones")["AD1 3/4"].trigger()
        phones = [s for s in self.w.control_strips if s.name.startswith("Phones")]
        self.assertEqual([(s.name, s.pair) for s in phones], [("Phones 1", 16), ("Phones 2", 1)])
        phones[1].fader.move_to(-4)
        self.assertAlmostEqual(self.st["out"][1]["gain"], -4)
        self.assertAlmostEqual(self.w.strips["out:1"].fader.db(), -4)
        self.addCleanup(self.st["out"][1].update, gain=0.0)

    def test_unavailable_assignments_are_not_shown_as_none(self):
        pairs = [(label, pair) for label, pair in self.panel.pairs if pair not in (0, 16)]
        self.panel.set_channels(pairs, [], [])
        self.addCleanup(self.w.refresh_control_channels)
        self.assertEqual(self.panel.combos["main"].currentData(), 0)
        self.assertIn("unavailable", self.panel.combos["main"].currentText())
        self.assertIn("unavailable", self.panel.choices["phones"].currentText())
        self.assertNotEqual(self.panel.choices["phones"].currentText(), "None")

    def test_control_meters_reuse_output_peaks(self):
        count = m.N_PAIRS * 2
        out = [0.0] * count
        out[0:2] = [0.6, 0.4]
        src = [0.0] * m.N_SRC
        with mock.patch.object(self.w.engine, "read_peaks",
                               return_value=(src, out, src, out, src, out)) as read:
            self.w.update_meters()
        read.assert_called_once()
        main = next(s for s in self.w.control_strips if s.name == "Main Out")
        self.assertEqual(main.meter.levels, self.w.strips["out:0"].meter.levels)

    def test_dim_and_talkback_dim_amounts(self):
        pushed = []
        self.w.engine.write_matrix = lambda gains, out: pushed.append((list(gains), list(out)))
        self.addCleanup(lambda: vars(self.w.engine).pop("write_matrix"))
        self.panel.buttons["dim"].click()
        self.assertAlmostEqual(pushed[-1][1][0], 0.1, places=6)
        self.panel.amounts["dim_db"].setValue(-6.0)
        self.assertEqual(self.cr["dim_db"], -6.0)
        self.assertAlmostEqual(pushed[-1][1][0], m.db2lin(-6.0), places=6)
        self.panel.buttons["talkback"].click()
        self.panel.amounts["talkback_dim_db"].setValue(-12.0)
        self.assertEqual(self.cr["talkback_dim_db"], -12.0)
        self.assertAlmostEqual(pushed[-1][0][32 * m.N_SRC + m.N_IN + 32], m.db2lin(-12.0),
                               places=6)
        for key in ("dim_db", "talkback_dim_db"):
            self.assertEqual(self.panel.amounts[key].maximum(), 0.0)    # they only turn down

    def test_a_typed_amount_counts_when_enter_is_pressed(self):
        """Not digit by digit: "-25" must not pass through -2 dB while Dim is on."""
        spin = self.panel.amounts["dim_db"]
        spin.setFocus()
        spin.selectAll()
        QTest.keyClicks(spin, "-2")
        self.assertEqual(self.cr["dim_db"], -20.0)
        QTest.keyClicks(spin, "5")
        QTest.keyClick(spin, Qt.Key_Return)
        self.assertEqual(self.cr["dim_db"], -25.0)

    def test_a_comma_and_a_point_both_mean_the_decimal_mark(self):
        """Whatever the system's language: "2.5" must never become 25 dB (so +6) for Recall."""
        from PySide6.QtCore import QLocale
        from openface_mixer.control_panel import Amount
        was = QLocale()
        try:
            for name in ("en_US", "de_DE"):
                QLocale.setDefault(QLocale(name))
                spin = Amount(-65.0, 6.0, 0.5)
                for typed, db in (("-7,5", -7.5), ("-7.5", -7.5), ("2,5", 2.5), ("2.5", 2.5),
                                  ("-12", -12.0), ("3 dB", 3.0), ("-90", -65.0), ("40", 6.0)):
                    spin.setValue(-30.0)
                    spin.lineEdit().setText(typed)
                    spin.interpretText()
                    self.assertEqual(spin.value(), db, (name, typed))
                spin.lineEdit().setText("loud")             # not a level: nothing changes
                spin.interpretText()
                self.assertEqual(spin.value(), 6.0, name)
                spin.deleteLater()
        finally:
            QLocale.setDefault(was)

    def test_the_wheel_scrolls_the_settings_over_an_amount(self):
        spin = self.panel.amounts["dim_db"]
        scroll = self.w.sidebar.findChild(QScrollArea)
        scroll.ensureWidgetVisible(spin)
        at = scroll.verticalScrollBar().value()
        self.wheel(spin, 0, -120)
        self.assertEqual((spin.value(), self.cr["dim_db"]), (-20.0, -20.0))
        self.assertGreater(scroll.verticalScrollBar().value(), at)
        scroll.ensureWidgetVisible(spin)
        self.w.activateWindow()         # offscreen, an earlier test's menu may have taken it
        self.settle()
        QTest.mouseClick(spin, Qt.LeftButton)               # clicked first: now it is meant
        self.assertTrue(spin.hasFocus())
        self.wheel(spin, 0, 120)
        self.assertEqual(self.cr["dim_db"], -19.0)

    def test_recall_sets_main_out_and_its_group_follows(self):
        self.panel.amounts["recall_db"].setValue(-12.5)
        self.assertEqual(self.cr["recall_db"], -12.5)
        self.st["groups"].update({"out:0": 1, "out:1": 1})
        self.w.rebuild_all()
        recall = next(b for b in self.panel.findChildren(type(self.panel.buttons["dim"]))
                      if b.text() == "Recall")
        recall.click()
        self.assertEqual((self.st["out"][0]["gain"], self.st["out"][1]["gain"]), (-12.5, -12.5))
        self.assertAlmostEqual(self.w.strips["out:0"].fader.db(), -12.5)
        self.assertAlmostEqual(self.w.strips["out:1"].fader.db(), -12.5)
        self.cr["main"] = 2                                 # and with Main Out hidden
        self.st["groups"]["out:2"] = 1
        self.st["hidden_strips"].append("out:2")
        self.w.rebuild_all()
        recall.click()
        self.assertEqual(self.st["out"][2]["gain"], -12.5)
        self.assertEqual(self.st["out"][0]["gain"], -25.0)  # its group follows all the same
        self.assertAlmostEqual(self.w.strips["out:0"].fader.db(), -25.0)
        self.st["hidden_strips"].remove("out:2")
        for p in range(3):
            self.st["out"][p]["gain"] = 0.0

    def test_the_arcs_phones_keys_pick_the_first_and_second_phones(self):
        self.cr["phones"] = [3, 16]
        phones1, phones2 = 9, 10                            # the keys printed Phones 1 and 2
        self.w.arc_key(phones2, True)
        self.assertEqual(self.cr["encoder"], "phones2")
        self.w.arc_encoder(-4)
        self.assertEqual((self.st["out"][16]["gain"], self.st["out"][3]["gain"]), (-2.0, 0.0))
        self.w.arc_key(phones1, True)
        self.w.arc_encoder(-2)
        self.assertEqual(self.st["out"][3]["gain"], -1.0)
        self.w.arc_key(phones1, True)                       # the lit key again: Main Out
        self.assertEqual(self.cr["encoder"], "main")
        self.st["out"][16]["gain"] = self.st["out"][3]["gain"] = 0.0

    def test_with_one_phones_pair_both_arc_keys_are_its_key(self):
        """As before there could be several: either key selects the Phones and lights both,
        and either takes the encoder back to Main Out."""
        from openface_mixer import arc
        phones1, phones2 = 9, 10

        def lit():
            return [arc.key_lit(self.st, arc.DEFAULT_KEYS[k], None) for k in (phones1, phones2)]

        for first, second in ((phones1, phones2), (phones2, phones1), (phones2, phones2)):
            self.w.arc_key(first, True)
            self.assertEqual(lit(), [True, True])
            self.assertEqual(control_room.encoder_pair(self.st), 16)
            self.w.arc_key(second, True)
            self.assertEqual((self.cr["encoder"], lit()), ("main", [False, False]))

    def test_any_arc_key_does_any_action_and_its_light_follows(self):
        import json
        from unittest import mock
        from openface_mixer import arc, config
        panel, w = self.panel, self.w
        lights = []
        self.addCleanup(panel._arc_assign, None)

        def assign(key, action):
            combo = panel.arc_combos[key]
            combo.setCurrentIndex(combo.findData(action))
            combo.activated.emit(combo.currentIndex())

        panel.arc_btn.click()
        self.assertTrue(all(row.isVisible() for row in panel.arc_rows))
        self.assertEqual([c.currentData() for c in panel.arc_combos], arc.DEFAULT_KEYS)
        with mock.patch.object(w.arc, "set_leds", lights.append):
            assign(0, "dim")                                # Key 1: Dim instead of preset 1
            self.assertEqual(w.arc_keys[0], "dim")
            self.assertEqual(json.loads(config.UI_FILE.read_text())["arc_keys"][:2],
                             ["dim", "snapshot:2"])
            self.assertFalse(lights[-1][0])
            w.arc_key(0, True)
            self.assertTrue(self.cr["dim"])
            self.assertTrue(lights[-1][0] and lights[-1][14])   # and the Dim key's own light
            w.arc_key(0, True)
            self.assertFalse(self.cr["dim"] or lights[-1][0])
            # the Mono key takes the encoder back to Main Out, and stays lit while it has it
            assign(8, "main")
            w.arc_key(9, True)                              # Phones 1
            self.assertEqual(self.cr["encoder"], "phones")
            self.assertEqual(lights[-1][8:10], [False, True])
            for _ in range(2):
                w.arc_key(8, True)
                self.assertEqual((self.cr["encoder"], self.cr["main"]), ("main", 0))
                self.assertEqual(lights[-1][8:10], [True, False])
            self.assertFalse(self.cr["mono"])
            # the second Phones on another key, with two Phones pairs
            self.cr["phones"] = [3, 16]
            assign(14, "phones2")
            w.arc_key(14, True)
            self.assertEqual(control_room.encoder_pair(self.st), 16)
            self.assertTrue(lights[-1][14] and lights[-1][10])
            w.arc_key(14, True)
            self.assertEqual(self.cr["encoder"], "main")
            # back to the printed layout, for this computer
            panel.arc_rows[-1].click()
            self.assertEqual(w.arc_keys, arc.DEFAULT_KEYS)
            self.assertEqual([c.currentData() for c in panel.arc_combos], arc.DEFAULT_KEYS)
            self.assertEqual(json.loads(config.UI_FILE.read_text())["arc_keys"],
                             arc.DEFAULT_KEYS)
        panel.arc_btn.click()
        self.assertFalse(any(row.isVisible() for row in panel.arc_rows))
        self.settle()                   # the settings laid out again without the list


class ControlRoomEffectsTest(WindowCase):
    device = "ufxfw"

    def test_desktop_playback_strip_tracks_ufx_source(self):
        self.addCleanup(self.w.settings._desktop_audio_none)
        ch = next(iter(self.w.settings.desktop_audio_actions))
        self.w.settings.desktop_audio_actions[ch].setChecked(True)
        strip = next(s for s in self.w.control_playback_strips if s.channels[0] == ch)
        ordinary = self.w.strips[strip.key]
        strip.fader.move_to(-11)
        self.assertAlmostEqual(ordinary.fader.db(), -11)
        ordinary.mute.click()
        self.assertTrue(strip.mute.isChecked())
        ordinary.mute.click()

    def test_speaker_b_uses_physical_output_settings_and_effects(self):
        from PySide6.QtCore import QPoint
        from openface_mixer import app
        cr = control_room.control_room(self.w.st)
        cr.update(main=0, main_b=1)
        self.w.refresh_control_mixer()
        speaker = next(s for s in self.w.control_strips if s.name == "Speaker B")
        physical = self.w.strips["out:1"]
        self.assertTrue(physical.isHidden())
        with mock.patch.object(self.w, "channel_settings") as settings:
            speaker.settings_btn.click()
            self.assertIs(settings.call_args.args[0], physical)
        with (mock.patch.object(app, "QMenu", menu_running(
                lambda menu: next(a for a in menu.actions() if a.text() == "EQ…").trigger())),
              mock.patch.object(self.w, "open_fx_panel") as open_panel):
            self.w._control_menu(speaker, QPoint())
            open_panel.assert_called_once_with(physical, "eq")
        speaker.eq_btn.click()
        self.settle()
        panel = self.w.fx_panels[("eq", "out:1")]
        self.assertEqual(panel.channels, [2, 3])
        panel.switches["eq"].setChecked(True)
        self.assertTrue(speaker.eq_btn.property("on"))
        self.assertFalse(next(s for s in self.w.control_strips
                              if s.name == "Main Out").eq_btn.property("on"))
        panel.close()
        self.settle()


class ControlRoomHdspeTest(WindowCase):
    device = "aio"

    def test_limit_warning_follows_assigned_output(self):
        cr = control_room.control_room(self.w.st)
        cr.update(main=0, main_b=1)
        self.w._limited = {(2, 0)}
        self.w.refresh_control_mixer()
        speaker = next(s for s in self.w.control_strips if s.name == "Speaker B")
        main = next(s for s in self.w.control_strips if s.name == "Main Out")
        self.assertIn("+6 dB", speaker.value.toolTip())
        self.assertNotIn("held at +6 dB", main.value.toolTip())
        self.w._limited = set()
        self.w.show_limited()
        self.assertNotIn("held at +6 dB", speaker.value.toolTip())


if __name__ == "__main__":
    unittest.main()
