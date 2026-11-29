import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

from openface_mixer import config, devices, hardware, model, sinks, ufxplus


class UFXPlusTest(unittest.TestCase):
    def test_device_layout_and_pcm_are_separate(self):
        dev = devices.DEVICES["ufxplus"]
        self.assertEqual((dev.name, dev.bus), ("RME Fireface UFX+", "USB"))
        for mode, count in ((1, 94), (2, 54), (4, 34)):
            self.assertEqual(len(dev.channels("in", mode)), count)
            self.assertEqual(len(dev.channels("out", mode)), count)
            self.assertEqual(dev.pcm_channels("in", mode), list(range(12)))
            self.assertEqual(dev.pcm_channels("play", mode), list(range(12)))
        self.assertIn(22, dev.channels("in", 2))
        self.assertNotIn(18, dev.channels("in", 2))
        self.assertIn(30, dev.channels("out", 4))
        self.assertEqual(dev.chan_label("out", 93, 1), "MADI 64")
        self.assertEqual(len(dev.channels("play", 1)), 24)
        self.assertEqual(len(dev.channels("play", 4)), 12)
        self.assertEqual(sinks.pcm_map(dev, {"kind": "sink", "ch": 12, "stereo": True}),
                         [(-1, -1)] * 3)

    def test_registers_and_unknown_effects(self):
        dev = devices.DEVICES["ufxplus"]
        st = model.default_state()
        dev.upgrade_settings(st)
        hw = st["hw"]
        hw["in"]["phase"][93] = True
        hw["in"]["gain"][8] = 45
        hw["in"]["p48"][0] = True
        hw["out"]["phase"][93] = True
        hw["out"]["level"][0] = 3
        hw["input_fx_send"][0] = -12
        hw["output_fx_return"][0] = -6
        hw["clock"] = "madi_coaxial"
        _, words = dev.device_words(st)
        for word in (0x11770001, 0x018801c2, 0x01890001, 0x23170001,
                     0x11a80003, 0x0001ff88, 0x11a3ffc4, 0x30640006):
            self.assertIn(word, words, hex(word))
        self.assertNotIn(0x30000000, words)
        self.assertNotIn(0x30140000, words)
        self.assertFalse(any(0x3078 <= (w >> 16) & 0x7fff <= 0x307f for w in words))
        self.assertLessEqual(len(words), config.N_DEV_CMD)
        hw["fx_unit"]["controlled"]["reverb"] = True
        hw["fx_unit"]["reverb"]["on"] = True
        self.assertIn(0x30000001, dev.device_words(st)[1])

    def test_invalid_saved_settings(self):
        hw = ufxplus.default_settings()
        hw["in"]["gain"] = [999] * 12
        hw["out"]["level"][0] = 9
        hw["clock"] = []
        hw = ufxplus.upgrade_settings(hw)
        self.assertEqual(hw["in"]["gain"], [12.0] * 8 + [75.0] * 4)
        self.assertEqual(hw["out"]["level"][0], 1)
        self.assertEqual(hw["clock"], "internal")
        ufxplus.usb_commands(hw)

    def test_device_detection_and_settings_persistence(self):
        cards = (" 0 [UFXII]: USB-Audio - Fireface UFX II (123)\n"
                 " 1 [UFXPlus]: USB-Audio - Fireface UFX+ (456)\n"
                 " 2 [UFXIII]: USB-Audio - Fireface UFX III (789)\n")
        dev = devices.DEVICES["ufxplus"]
        with patch.object(hardware, "ASOUND_CARDS") as cards_file:
            cards_file.read_text.return_value = cards
            self.assertEqual(hardware.Hardware.find_card(dev.usb_card), 1)
            self.assertTrue(dev.present())
        with tempfile.TemporaryDirectory() as tmp, patch.object(config, "CONFIG_DIR", Path(tmp)):
            st = model.default_state()
            dev.upgrade_settings(st)
            st["hw"]["in"]["gain"][8] = 18
            st["hw"]["input_fx_send"][0] = -12
            config.save_state(st, dev)
            saved, problem = config.load_state(dev)
            self.assertIsNone(problem)
            self.assertEqual(saved["hw"]["in"]["gain"][8], 18)
            self.assertEqual(saved["hw"]["input_fx_send"][0], -12)
