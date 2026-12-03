import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openface_mixer import config, devices, fx, model, ufx, ufx2, ufx3


class LayoutTest(unittest.TestCase):
    def test_device_layouts(self):
        for proto in (ufx, ufx2):
            with self.subTest(device=proto.USB_CARD_NAME):
                self.assertEqual(len(proto.channels("in", 1)), 30)
                self.assertEqual(len(proto.channels("in", 2)), 22)
                self.assertEqual(len(proto.channels("in", 4)), 14)
                self.assertEqual([len(proto.channels("play", mode)) for mode in (1, 2, 4)],
                                 [22, 18, 14])
                self.assertEqual([len(proto.usb_channels("play", mode)) for mode in (1, 2, 4)],
                                 [22, 18, 14])
                self.assertEqual(proto.chan_label("in", 8), "AN 9")
                self.assertEqual(proto.chan_label("out", 8), "PH 9")
                self.assertEqual(proto.chan_label("play", 8), "PH 9")
                self.assertEqual(proto.pair_label("out", 8), "PH 9/10")

    def test_devices_registered_and_match_usb_names(self):
        for key, name, proto in (
            ("ufx", "RME Fireface UFX", ufx),
            ("ufx2", "RME Fireface UFX II", ufx2),
        ):
            with self.subTest(device=key):
                dev = devices.DEVICES[key]
                self.assertEqual((dev.name, dev.bus, dev.phones_pair(1)), (name, "USB", 4))
                self.assertEqual(dev.pcm_channels("in", 1), list(range(22)))
                st = model.default_state(1)
                dev.upgrade_settings(st)
                cfg, commands = dev.device_words(st)
                self.assertEqual(cfg, 0)
                self.assertLessEqual(len(commands), config.N_DEV_CMD)
                with patch("openface_mixer.devices.find_firewire_unit", return_value=None), \
                        patch.object(devices.Hardware, "find_card", return_value=None):
                    self.assertIn("Class Compliant", dev.missing_hint())

        with patch("openface_mixer.devices.find_firewire_unit",
                   return_value="/sys/bus/firewire/devices/fw0"):
            self.assertIn("FireWire", devices.DEVICES["ufx"].missing_hint())
            self.assertIn("Class Compliant", devices.DEVICES["ufx2"].missing_hint())
        self.assertIs(devices.DEVICES["ufx"].fx, fx.MODELS["ff802"])
        self.assertIsNone(devices.DEVICES["ufx2"].fx)

    def test_firewire_device_uses_latter_pcm_layout(self):
        dev = devices.DEVICES["ufxfw"]
        self.assertEqual((dev.name, dev.bus, dev.phones_pair(1)),
                         ("RME Fireface UFX (FireWire)", "FireWire", 4))
        for mode, count in ((1, 30), (2, 22), (4, 14)):
            self.assertEqual(len(dev.channels("in", mode)), count)
            self.assertEqual(len(dev.channels("play", mode)), count)
            self.assertEqual(len(dev.pcm_channels("in", mode)), count)
            self.assertEqual(len(dev.pcm_channels("play", mode)), count)

        st = model.default_state(1)
        dev.upgrade_settings(st)
        cfg, commands = dev.device_words(st)
        self.assertEqual(cfg, 0)
        self.assertLessEqual(len(commands), config.N_DEV_CMD)


class SettingsTest(unittest.TestCase):
    def test_newer_global_fx_does_not_change_unknown_units(self):
        for proto in (ufx2, ufx3):
            with self.subTest(device=proto.USB_CARD_NAME):
                settings = proto.default_settings()
                words = proto.usb_commands(settings)
                self.assertNotIn(0x30000000, words)
                self.assertNotIn(0x30140000, words)
                units = settings["fx_unit"]
                units["reverb"]["on"] = True
                units["controlled"]["reverb"] = True
                words = proto.usb_commands(settings)
                self.assertIn(0x30000001, words)
                self.assertNotIn(0x30140000, words)
                self.assertTrue(proto.upgrade_settings(settings)["fx_unit"]["controlled"]["reverb"])
                units["reverb"]["type"] = "invalid"
                self.assertFalse(proto.upgrade_settings(settings)["fx_unit"]["controlled"]["reverb"])

    def test_newer_ufx_sends_survive_restart_and_saved_matrix_ignores_solo(self):
        for key in ("ufx2", "ufx3"):
            with self.subTest(device=key), tempfile.TemporaryDirectory() as tmp, \
                    patch.object(config, "CONFIG_DIR", Path(tmp)):
                dev = devices.DEVICES[key]
                st = model.default_state()
                dev.upgrade_settings(st)
                st["hw"]["input_fx_send"][0] = -12.0
                st["solo"]["in"][1] = True
                st["input_width"][0] = 0.0
                config.save_state(st, dev)
                loaded, problem = config.load_state(dev)
                self.assertIsNone(problem)
                self.assertEqual(loaded["hw"]["input_fx_send"][:2], [-12.0, None])
                self.assertEqual(loaded["input_width"][0], 0.0)
                data = config.matrix_file(dev).read_bytes()
                offset = 4 + model.N_OUT * model.N_SRC * 4 + model.N_OUT * 4 + 12
                commands = struct.unpack_from(f"<{config.N_DEV_CMD}I", data, offset)
                self.assertIn(dev.proto.reg(0, 1, -120), commands)
                self.assertNotIn(dev.proto.reg(1, 1, -650), commands)

    def test_newer_ufx_input_fx_sends_preserve_unknowns_and_follow_mute_solo(self):
        for proto in (ufx2, ufx3):
            with self.subTest(device=proto.USB_CARD_NAME):
                settings = proto.upgrade_settings({})
                self.assertEqual(settings["input_fx_send"], [None] * proto.N_IN)
                st = model.default_state()
                sends = settings["input_fx_send"]
                sends[0], sends[1], sends[-1] = -12.0, -65.0, 0.0
                words = proto.usb_commands(settings, st)
                self.assertIn(proto.reg(0, 1, -120), words)
                self.assertIn(proto.reg(1, 1, -650), words)
                self.assertIn(proto.reg(proto.N_IN - 1, 1, 0), words)
                self.assertEqual(words.count(0), proto.N_IN - 3 + proto.N_OUT + 21)
                st["mute"]["in"][0] = True
                self.assertIn(proto.reg(0, 1, -650), proto.usb_commands(settings, st))
                st["mute"]["in"][0] = False
                st["solo"]["in"][1] = True
                self.assertIn(proto.reg(0, 1, -650), proto.usb_commands(settings, st))
                self.assertIn(proto.reg(0, 1, -120), proto.usb_commands(settings))
                settings["input_fx_send"] = [True, float("nan"), -100, 2] + [None] * (proto.N_IN - 4)
                self.assertEqual(proto.upgrade_settings(settings)["input_fx_send"][:4],
                                 [None, None, -65.0, 0.0])

    def test_ufx_uses_original_register_map(self):
        settings = ufx.default_settings()
        settings["in"]["phase"][29] = True
        settings["in"]["gain"][0] = 45.0
        settings["in"]["p48"][0] = True
        settings["out"]["phase"][29] = True
        settings["out"]["level"][0] = 3
        settings.update(clock="adat_b", word_single=True, aes_in=1,
                        opt1_out=1, opt2_out=1, aes_pro=1)
        commands = ufx.usb_commands(settings)
        for word in (0x1D060001, 0x080701C2, 0x08080001, 0x3B070001,
                     0x1E080003, 0x3D200004, 0x3D220001, 0x3D400001,
                     0x3D410001, 0x3D420001, 0x3D460001, 0x3F990812):
            self.assertIn(word, commands, hex(word))
        self.assertNotIn(0, commands)

    def test_ufx_firewire_commands_and_write_only_options(self):
        settings = ufx.default_settings()
        settings["in"]["phase"][29] = True
        settings["in"]["gain"][0] = 45.0
        settings["in"]["p48"][0] = True
        settings["in"]["autoset"][1] = True
        settings["out"]["phase"][29] = True
        settings["out"]["level"][0] = 3
        commands = ufx.firewire_commands(settings)
        for word in (0x1D060001, 0x080701C2, 0x08080001, 0x090A0001,
                     0x3B070001, 0x1E080003):
            self.assertIn(word, commands, hex(word))

        self.assertFalse(ufx.config_ready(settings))
        ufx.settings_from_status(settings, 0x20000E00)
        self.assertEqual((settings["clock"], settings["known"]), ("internal", True))
        self.assertFalse(ufx.config_ready(settings))
        settings.update(clock="adat_b", edited=True, word_single=True, aes_in=1,
                        opt2_out=1, aes_pro=1)
        self.assertTrue(ufx.config_ready(settings))
        self.assertEqual(ufx.firewire_config_word(settings), 0x3370)
        self.assertEqual(ufx.decode_status(0x20000E00)["rate"], 48000)

    def test_ufx_effects_are_available_over_both_buses(self):
        settings = ufx.default_settings()
        settings["fx"]["in"][0].update(eq=True, eq_g2=6.0)
        settings["fx"]["send"]["in"][0] = -12.0
        settings["fx"]["send"]["play"][0] = -12.0
        settings["fx"]["ret"][0] = -6.0
        settings["fx"]["reverb"]["on"] = True
        settings["fx"]["echo"]["on"] = True

        for bus, commands in (("USB", ufx.usb_commands(settings)),
                              ("FireWire", ufx.firewire_commands(settings))):
            with self.subTest(bus=bus):
                for word in (0x00400001, 0x0045003C, 0x0001FF88, 0x1E03FFC4,
                             0x3C000001, 0x3C200001):
                    self.assertIn(word, commands, hex(word))
                play_send = 0x47A02027 if bus == "USB" else 0x47A08405
                self.assertIn(play_send, commands, hex(play_send))
                self.assertLessEqual(len(commands), config.N_DEV_CMD)

    def test_ufx2_uses_ufx2_register_map(self):
        settings = ufx2.default_settings()
        settings["in"]["phase"][29] = True
        settings["in"]["gain"][8] = 45.0
        settings["in"]["p48"][0] = True
        settings["in"]["hiz"][0] = True
        settings["in"]["autoset"][1] = True
        settings["out"]["phase"][29] = True
        settings["out"]["level"][0] = 3
        settings.update(clock="opt2", word_single=True, aes_in=1,
                        opt1_out=1, opt2_out=1, aes_pro=1)
        commands = ufx2.usb_commands(settings)
        for word in (0x05770001, 0x018801C2, 0x01890001, 0x018A0001,
                     0x01BB0001, 0x0B170001, 0x05A80003, 0x30640004,
                     0x30660001, 0x30780001, 0x30790001, 0x307A0001,
                     0x307B0001, 0x3E03234A):
            self.assertIn(word, commands, hex(word))
        self.assertLessEqual(len(commands), config.N_DEV_CMD)
        self.assertEqual(commands.count(0), ufx2.N_IN + ufx2.N_OUT + 21)

    def test_settings_are_sanitized_and_flagged(self):
        for proto in (ufx, ufx2):
            with self.subTest(device=proto.USB_CARD_NAME):
                settings = proto.default_settings()
                settings["clock"] = []
                settings["in"]["gain"][0] = 10 ** 400
                settings["in"]["phase"][0] = 1
                settings["in"]["p48"][0] = True
                settings = proto.upgrade_settings(settings)
                self.assertEqual(settings["clock"], "internal")
                self.assertEqual(settings["in"]["gain"][0], 0.0)
                self.assertFalse(settings["in"]["phase"][0])
                self.assertTrue(proto.channel_settings_active(settings, "in", 8))
                proto.usb_commands(settings)


if __name__ == "__main__":
    unittest.main()
