import unittest

from openface_mixer import config, devices, model, ufx3


class LayoutTest(unittest.TestCase):
    def test_channel_layout_at_each_speed(self):
        for mode, count in ((1, 94), (2, 54), (4, 34)):
            expected = list(range(count))
            for kind in ("in", "play", "out"):
                self.assertEqual(ufx3.channels(kind, mode), expected)
        self.assertEqual(ufx3.chan_label("in", 8), "AN 9")
        self.assertEqual(ufx3.chan_label("out", 8), "PH 9")
        self.assertEqual(ufx3.pair_label("out", 8), "PH 9/10")
        self.assertEqual(ufx3.chan_label("in", 93), "MADI 64")
        self.assertEqual(devices.group_title("MA"), "MADI")

    def test_registered_device(self):
        dev = devices.DEVICES["ufx3"]
        self.assertEqual((dev.family, dev.bus, dev.phones_pair(1)), ("latter", "USB", 4))
        st = model.default_state(1)
        dev.upgrade_settings(st)
        cfg, commands = dev.device_words(st)
        self.assertEqual(cfg, 0)
        self.assertIn(0x3E0467CD, commands)
        self.assertIn("Class Compliant", dev.missing_hint())


class SettingsTest(unittest.TestCase):
    def test_commands_use_ufx3_register_layout(self):
        settings = ufx3.default_settings()
        settings["in"]["phase"][93] = True
        settings["in"]["gain"][8] = 45.0
        settings["in"]["p48"][0] = True
        settings["in"]["hiz"][1] = True
        settings["in"]["autoset"][2] = True
        settings["in"]["level"][3] = 1
        settings["out"]["phase"][93] = True
        settings["out"]["level"][0] = 3
        settings.update(clock="madi_coaxial", word_single=True, aes_in=1,
                        opt1_out=1, opt2_out=2, aes_pro=1)
        commands = ufx3.usb_commands(settings)
        for word in (0x11780001, 0x018901C2, 0x018A0001, 0x009A0001, 0x01BB0001, 0x01EC0001,
                     0x23180001, 0x11A90003, 0x30640006, 0x30660001, 0x30780001,
                     0x30790001, 0x307A0002, 0x307B0001, 0x3E0467CD):
            self.assertIn(word, commands, hex(word))
        self.assertLessEqual(len(commands), config.N_DEV_CMD)
        self.assertEqual(commands.count(0), ufx3.N_IN + ufx3.N_OUT + 21)

    def test_invalid_settings_are_sanitized(self):
        settings = ufx3.default_settings()
        settings.update(clock={}, aes_in=[], word_single=1)
        settings["in"].update(gain=["invalid"] + [20.0] * 11,
                              p48=[True, 1, False, False], level=[0, 7] + [0] * 6)
        settings["out"]["level"] = [4, -1] + [0] * 10
        settings = ufx3.upgrade_settings(settings)
        self.assertEqual((settings["clock"], settings["aes_in"], settings["word_single"]),
                         ("internal", 0, False))
        self.assertEqual(settings["in"]["gain"], [0.0] + [12.0] * 7 + [20.0] * 4)
        self.assertEqual(settings["in"]["p48"], [True, False, False, False])
        self.assertEqual(settings["in"]["level"], [0] * 8)
        self.assertEqual(settings["out"]["level"], [0] * 12)
        ufx3.usb_commands(settings)

    def test_device_settings_active(self):
        settings = ufx3.default_settings()
        settings["in"]["p48"][0] = True
        settings["out"]["level"][0] = 3
        self.assertTrue(ufx3.channel_settings_active(settings, "in", 8))
        self.assertTrue(ufx3.channel_settings_active(settings, "out", 0))
        self.assertFalse(ufx3.channel_settings_active(settings, "in", 20))


if __name__ == "__main__":
    unittest.main()
