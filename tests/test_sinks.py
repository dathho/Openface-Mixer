"""The desktop sinks and sources (sinks.py): the list in the device's state, a damaged one, the
sinks.conf the engine reads, the Desktop audio status row and PipeWire's rate and buffer. No Qt;
the strip menus and the Clock rows are in tests/test_desktop_window.py."""
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from openface_mixer import config, hardware, sinks
from openface_mixer.devices import DEVICES
from openface_mixer.model import N_IN, N_PLAY

REPO = Path(__file__).resolve().parent.parent


def sink(ch, name="Music"):
    return {"kind": "sink", "ch": ch, "stereo": True, "name": name}


def source(ch, stereo=False, name="Mic"):
    return {"kind": "source", "ch": ch, "stereo": stereo, "name": name}


class ListTest(unittest.TestCase):
    dig = DEVICES["digiface"]

    def test_the_default_is_the_playback_sink_on_the_drivers_first_pair(self):
        self.assertEqual(sinks.default_list(self.dig),
                         [{**sink(0, "Openface Mixer Playback"), "primary": True}])
        self.assertEqual(sinks.default_list(DEVICES["ff802usb"]),
                         [{**sink(0, "Openface Mixer Playback (Fireface 802 USB)"),
                           "primary": True}])
        raydat = DEVICES["raydat"]       # its PCM 1/2 are ADAT 1 1/2, mixer channels 4/5
        self.assertEqual(sinks.default_list(raydat)[0]["ch"], 4)
        for dev in DEVICES.values():
            entry = sinks.default_list(dev)[0]
            self.assertEqual(sinks.pcm_map(dev, entry), [(0, 1)] * 3, dev.key)
            self.assertEqual(sinks.checked(sinks.default_list(dev), dev), [entry], dev.key)
        self.assertEqual(sinks.playback_pairs(self.dig)[:3], [0, 2, 4])
        self.assertEqual(sinks.checked_playback_ports(None, self.dig), [])
        self.assertEqual(sinks.checked_playback_ports(2, self.dig), [2])
        self.assertEqual(sinks.checked_playback_ports([4, 2, 4, True, 999], self.dig), [2, 4])
        ufx3_pairs = sinks.playback_pairs(DEVICES["ufx3"])
        self.assertEqual(len(ufx3_pairs), 47)
        self.assertEqual(len(sinks.checked_playback_ports(
            ufx3_pairs, DEVICES["ufx3"])), sinks.MAX_DESKTOP_PAIRS)

    def test_the_names_the_engine_gives_the_interfaces(self):
        src = "".join(p.read_text() for p in (REPO / "engine").glob("*.c"))
        names = dict(re.findall(r'\.key = "(\w+)",\s*\.name = "([^"]+)"', src))
        names.update(re.findall(r'BACKEND\("(\w+)", "([^"]+)"', src))
        for key, dev in DEVICES.items():
            if key != "digiface":       # its sink has no interface in its name
                self.assertEqual(sinks.engine_name(dev), names[key], key)

    def test_selected_pairs_use_each_devices_pcm_order_at_every_speed(self):
        for dev in DEVICES.values():
            pairs = sinks.playback_pairs(dev)[-sinks.MAX_DESKTOP_PAIRS:]
            lines = sinks.file_text([], dev, pairs).splitlines()[1:]
            self.assertEqual(len(lines), len(pairs), dev.key)
            for ch, line in zip(pairs, lines):
                fields = line.split()
                self.assertEqual(fields[0], "sink-unlinked", dev.key)
                expected = []
                for mode in (1, 2, 4):
                    pcm = dev.pcm_channels("play", mode)
                    expected.extend((pcm.index(ch), pcm.index(ch + 1))
                                    if ch in pcm and ch + 1 in pcm else (-1, -1))
                self.assertEqual([int(v) for v in fields[2:8]], expected, (dev.key, ch))

    def test_node_names_follow_the_channels(self):
        self.assertEqual(sinks.node_name(self.dig, sink(0, "Anything")),
                         "openface_mixer_playback")
        self.assertEqual(sinks.node_name(self.dig, sink(2)), "openface_mixer_play_3_4")
        self.assertEqual(sinks.node_name(self.dig, source(5)), "ofm_in_6")
        self.assertEqual(sinks.node_name(self.dig, source(4, True)), "ofm_in_5_6")
        self.assertEqual(sinks.node_name(DEVICES["ufxfw"], source(8)), "ofm_ufxfw_in_9")
        ff802 = DEVICES["ff802"]
        self.assertEqual(sinks.node_name(ff802, sink(0)), "openface_mixer_playback_ff802")
        self.assertEqual(sinks.node_name(ff802, sink(8)), "openface_mixer_ff802_play_9_10")
        self.assertEqual(sinks.node_name(DEVICES["raydat"], sink(0)),
                         "openface_mixer_raydat_play_1_2")      # AES, not its first pair

    def test_descriptions_and_typed_names(self):
        self.assertEqual(sinks.description("Music"), "ofm:Music")
        self.assertEqual(sinks.description("ofm:Music"), "ofm:Music")
        self.assertEqual(sinks.clean_name('  Chat\t"mic"\\ \x7f one\n'), "Chat mic one")
        self.assertEqual(sinks.clean_name(" \x01 "), "")
        long = sinks.clean_name("é" * 200)
        self.assertLessEqual(len(sinks.description(long).encode()), sinks.DESC_BYTES)
        self.assertGreater(len(long), 30)

    def test_pcm_channels_at_each_speed(self):
        # the Digiface: in mixer order; a channel of the second ADAT port leaves at 2x and 4x
        self.assertEqual(sinks.pcm_map(self.dig, sink(2)), [(2, 3)] * 3)
        self.assertEqual(sinks.pcm_map(self.dig, source(20)), [(20, -1), (-1, -1), (-1, -1)])
        # the phones: channel 32 at 1x only (16 at 2x, which is ADAT 3 1/2 at 1x)
        self.assertEqual(sinks.pcm_map(self.dig, sink(32)), [(32, 33), (-1, -1), (-1, -1)])
        self.assertEqual(sinks.pcm_map(self.dig, sink(16)), [(16, 17), (16, 17), (-1, -1)])
        raydat = DEVICES["raydat"]       # ADAT 1-4 first, then AES and S/PDIF
        self.assertEqual(sinks.pcm_map(raydat, sink(0)), [(32, 33), (16, 17), (8, 9)])
        self.assertEqual(sinks.pcm_map(raydat, source(2, True)), [(34, 35), (18, 19), (10, 11)])
        aio = DEVICES["aio"]             # AN, AES, S/PDIF, ADAT, then the phones (playback)
        self.assertEqual(sinks.pcm_map(aio, sink(8)), [(2, 3)] * 3)
        self.assertEqual(sinks.pcm_map(aio, sink(12)), [(6, 7)] * 3)
        self.assertEqual(sinks.pcm_map(aio, sink(6)), [(14, 15), (10, 11), (8, 9)])
        self.assertEqual(sinks.pcm_map(aio, source(6, True)), [(-1, -1)] * 3)
        self.assertEqual(sinks.pcm_map(aio, sink(2)), [(-1, -1)] * 3)   # the AI4S/AO4S board
        usb = DEVICES["ff802usb"]        # its inputs stream as the 22 playback channels do
        self.assertEqual(sinks.pcm_map(usb, source(0)), [(0, -1)] * 3)
        self.assertEqual([len(usb.pcm_channels("in", m)) for m in (1, 2, 4)], [22, 18, 14])

    def test_a_damaged_list(self):
        dev, default = self.dig, sinks.default_list(self.dig)
        for bad in (None, "sink", {"kind": "sink"}, 3):
            self.assertEqual(sinks.checked(bad, dev), default, bad)
        good = [sink(2), source(0), source(4, True)]
        junk = [
            "sink", None, {}, [2],
            {**sink(4), "kind": "monitor"}, {**sink(4), "ch": "4"}, {**sink(4), "ch": 4.0},
            {**sink(4), "ch": True}, {**sink(4), "ch": -2}, {**sink(4), "ch": N_PLAY},
            {**sink(4), "ch": N_PLAY - 1}, {**sink(4), "ch": 5}, {**sink(4), "stereo": 1},
            {**sink(4), "stereo": False}, {**sink(4), "name": 4}, {**sink(4), "name": " \t "},
            {k: v for k, v in sink(4).items() if k != "name"},
            {**source(0), "ch": N_IN}, {**source(1, True)},
            sink(3), source(5, True),                               # on channels taken already
            sink(50), source(40),           # channels the Digiface has at no sample rate
        ]
        lst = good[:1] + junk + good[1:]
        self.assertEqual(sinks.checked(lst, dev), good)
        self.assertEqual(sinks.checked([], dev), [])
        self.assertEqual(sinks.checked([{**sink(2), "name": 'A "b"', "extra": 1}], dev),
                         [sink(2, "A b")])
        many = [source(c) for c in range(N_IN)]
        self.assertEqual(len(sinks.checked(many, dev)), sinks.MAX)
        both = [sink(2), source(2, True)]           # a sink and a source on the same numbers
        self.assertEqual(sinks.checked(both, dev), both)

    def test_the_file_for_the_engine(self):
        entries = sinks.default_list(self.dig) + [sink(32), source(20, name="Chat mic")]
        text = sinks.file_text(entries, self.dig, [0, 32])
        self.assertEqual(text.splitlines(), [
            "# The desktop sinks and sources of Openface Mixer's engine. Written by the app:"
            " change them there.",
            "sink-unlinked openface_mixer_playback 0 1 0 1 0 1 ofm:Openface Mixer Playback",
            "sink-unlinked openface_mixer_play_33_34 32 33 -1 -1 -1 -1 ofm:Music"])
        self.assertEqual(sinks.file_text(entries, self.dig).count("\n"), 1)
        self.assertIn("sink-unlinked openface_mixer_playback 0 1 0 1 0 1",
                      sinks.file_text(entries, self.dig, [0]))
        self.assertEqual(sinks.file_text([], self.dig).count("\n"), 1)

    def test_named_endpoints_validate_layout_mappings_and_disabled_overlap(self):
        studio = {"id": "studio_a", "name": " Studio   A ", "layout": "5.1",
                  "pairs": [0, 2, 4], "enabled": True}
        booth = {"id": "booth", "name": "Booth", "layout": "stereo",
                 "pairs": [0], "enabled": False}
        invalid = [
            {**studio, "id": "studio_a"},
            {**studio, "id": "bad-id!"},
            {**studio, "layout": "7.1"},
            {**studio, "pairs": [0, 2, 2]},
            {**studio, "enabled": 1},
        ]
        endpoints = sinks.checked_endpoints([studio, booth, *invalid], self.dig)
        self.assertEqual(endpoints, [
            {"id": "studio_a", "name": "Studio A", "layout": "5.1",
             "pairs": [0, 2, 4], "enabled": True, "inputs": []},
            {**booth, "name": "Booth", "inputs": []},
        ])
        self.assertEqual(sinks.active_playback_pairs(endpoints), [0, 2, 4])
        conflicting = {**booth, "id": "conflict", "enabled": True}
        self.assertEqual(len(sinks.checked_endpoints([studio, conflicting], self.dig)), 1)

    def test_named_endpoint_file_keeps_devices_separate(self):
        studio = {"id": "studio_a", "name": "Studio A", "layout": "5.1",
                  "pairs": [0, 2, 4], "enabled": True}
        booth = {"id": "booth", "name": "Booth", "layout": "cube",
                 "pairs": [6, 8, 10, 12], "enabled": True}
        text = sinks.file_text([], self.dig, desktop_endpoints=[studio, booth])
        devices = [line for line in text.splitlines() if line.startswith("sink-device ")]
        self.assertEqual(len(devices), 2)
        self.assertIn("sink-device ofm_sink_studio_a_digiface 5.1 0 1 0 1 0 1 2 3",
                      devices[0])
        self.assertTrue(devices[0].endswith("Studio A"))
        self.assertTrue(devices[1].endswith("Booth"))
        self.assertNotEqual(sinks.playback_node_name(studio, self.dig),
                            sinks.playback_node_name(studio, DEVICES["ufx3"]))
        self.assertFalse(any(line.startswith("sink-device") for line in
                             sinks.file_text([], self.dig, desktop_endpoints=[]).splitlines()))

    def test_disabling_device_suspends_both_directions_but_keeps_assignments(self):
        endpoint = sinks.new_endpoint(
            "Studio", "stereo", [0], inputs=[{"ch": 0, "stereo": False}])
        disabled = {**endpoint, "enabled": False}
        checked = sinks.checked_endpoints([disabled], self.dig)
        self.assertEqual(checked[0]["inputs"], endpoint["inputs"])
        self.assertEqual(sinks.active_playback_pairs(checked), [])
        self.assertEqual(sinks.active_capture_ports(checked), [])
        self.assertEqual(len(sinks.file_text([], self.dig, desktop_endpoints=checked).splitlines()), 1)
        enabled = [{**checked[0], "enabled": True}]
        text = sinks.file_text([], self.dig, desktop_endpoints=enabled)
        self.assertIn("sink-device ", text)
        self.assertIn("source-device ", text)
        self.assertEqual(sinks.active_capture_ports(enabled), endpoint["inputs"])

    def test_legacy_playback_migration_preserves_pair_count_with_named_layouts(self):
        self.assertEqual(sinks.migrate_playback([0], self.dig)[0]["layout"], "stereo")
        self.assertEqual(sinks.migrate_playback([0, 2], self.dig)[0]["layout"], "quad")
        self.assertEqual(sinks.migrate_playback([0, 2, 4], self.dig)[0]["layout"],
                         "6.0-front")
        self.assertEqual(sinks.migrate_playback([0, 2, 4, 6], self.dig)[0]["layout"], "cube")
        migrated = sinks.migrate_playback([0, 2, 4, 6, 8], self.dig)
        self.assertEqual(sinks.active_playback_pairs(migrated), [0, 2, 4, 6, 8])

    def test_existing_renamed_playback_sink_stays_virtual_only(self):
        entries = sinks.checked([source(2), sink(0, "Renamed")], self.dig)
        self.assertTrue(entries[1]["primary"])
        text = sinks.file_text(entries, self.dig, [0])
        self.assertIn("sink-unlinked openface_mixer_playback", text)
        self.assertNotIn("source ", text)

    def test_selected_pairs_without_custom_names_use_the_hardware_label(self):
        text = sinks.file_text([], self.dig, [sinks.playback_pairs(self.dig)[-1]])
        self.assertIn("ofm:Phones", text)

    def test_selected_capture_ports_generate_named_mono_and_stereo_sources(self):
        dev = DEVICES["raydat"]
        ports = [{"ch": 4, "stereo": False}, {"ch": 4, "stereo": True},
                 {"ch": 0, "stereo": True}]
        text = sinks.file_text([], dev, [4], ports)
        self.assertIn("sink-unlinked ", text)
        self.assertIn("source ofm_raydat_in_5 0 -1 0 -1 0 -1", text)
        self.assertIn("source ofm_raydat_in_5_6 0 1 0 1 0 1", text)
        self.assertIn("source ofm_raydat_in_1_2 32 33 16 17 8 9", text)
        self.assertIn("ofm:RayDAT Input", text)

    def test_invalid_or_duplicate_capture_ports_and_the_limit(self):
        dev = DEVICES["ufx3"]
        good = {"ch": 0, "stereo": False}
        ports = [good, good, {"ch": True, "stereo": False}, {"ch": 1, "stereo": True},
                 {"ch": 0, "stereo": 1}, {"ch": 999, "stereo": False}, None]
        self.assertEqual(sinks.checked_capture_ports(ports, dev), [good])
        self.assertEqual(sinks.checked_capture_ports(None, dev), [])
        mono, _ = sinks.capture_choices(dev)
        selected = [{"ch": ch, "stereo": stereo} for ch, stereo in mono]
        self.assertEqual(len(sinks.checked_capture_ports(selected, dev)),
                         sinks.MAX_DESKTOP_SOURCES)

    def test_capture_identity_survives_remapping_and_shared_sources(self):
        dev = self.dig
        ports = [{"ch": 2, "stereo": False, "id": 0}, {"ch": 2, "stereo": False},
                 {"ch": 3, "stereo": False, "id": 0},
                 {"ch": 2, "stereo": False, "id": True},
                 {"ch": 2, "stereo": False, "id": 1}]
        selected = sinks.checked_capture_ports(ports, dev)
        self.assertEqual(selected, ports[:2])
        text = sinks.file_text([], dev, [], selected)
        self.assertIn("source ofm_in_1 2 -1", text)
        self.assertIn("source ofm_in_3 2 -1", text)
        levels = sinks.capture_levels_text(dev, selected, {"0": -6, "4": -12})
        self.assertIn("ofm_in_1 0 0.501187", levels)
        self.assertIn("ofm_in_3 4 0.251188", levels)


class StateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.object(config, "CONFIG_DIR", Path(tmp.name))
        patch.start()
        self.addCleanup(patch.stop)

    def load_with(self, value, dev=DEVICES["digiface"]):
        st, _ = config.load_state(dev)
        if value is ...:
            del st["sinks"]
        else:
            st["sinks"] = value
        config.state_file(dev).parent.mkdir(parents=True, exist_ok=True)
        config.state_file(dev).write_text(json.dumps(st))
        loaded, problem = config.load_state(dev)
        self.assertIsNone(problem)
        return loaded["sinks"]

    def test_a_missing_or_damaged_list_falls_back(self):
        dev = DEVICES["digiface"]
        self.assertEqual(config.load_state(dev)[0]["sinks"], sinks.default_list(dev))
        endpoints = config.load_state(dev)[0]["desktop_endpoints"]
        self.assertEqual(sinks.active_playback_pairs(endpoints), sinks.playback_pairs(dev)[:1])
        self.assertEqual(endpoints[0]["layout"], "stereo")
        mono, _stereo = sinks.capture_choices(dev)
        self.assertEqual(endpoints[0]["inputs"], [{"ch": mono[0][0], "stereo": False}])
        self.assertEqual(self.load_with(...), sinks.default_list(dev))
        self.assertEqual(self.load_with("sink"), sinks.default_list(dev))
        self.assertEqual(self.load_with([sink(2), "x", {"kind": 1}]), [sink(2)])
        self.assertEqual(self.load_with([]), [])
        raydat = DEVICES["raydat"]
        self.assertEqual(self.load_with({"a": 1}, raydat), sinks.default_list(raydat))

    def test_selected_playback_ports_are_checked_and_persisted(self):
        dev = DEVICES["digiface"]
        st, _ = config.load_state(dev)
        st["desktop_endpoints"] = None
        st["desktop_playback"] = [4, 2, 4]
        config.save_state(st, dev)
        loaded, _ = config.load_state(dev)
        self.assertEqual(sinks.active_playback_pairs(loaded["desktop_endpoints"]), [2, 4])
        self.assertEqual(loaded["desktop_endpoints"][0]["layout"], "quad")
        config.save_sinks(loaded, dev)
        self.assertIn("sink-device ofm_sink_", config.sinks_file(dev).read_text())
        self.assertEqual(sinks.active_playback_pairs(config.ready_state(
            {**st, "desktop_playback": [3]}, dev)["desktop_endpoints"]), [])

    def test_selected_capture_ports_are_persisted_and_written(self):
        dev = DEVICES["ufxfw"]
        st, _ = config.load_state(dev)
        ports = [{"ch": 2, "stereo": True}, {"ch": 0, "stereo": False}]
        st["desktop_endpoints"][0].pop("inputs")
        st["desktop_capture"] = ports
        st["desktop_capture_levels"] = {
            "0": -6.0, "5": None, "01": -3.0, "999": 0.0, "2": float("nan")
        }
        config.save_state(st, dev)
        loaded, _ = config.load_state(dev)
        self.assertEqual(sinks.active_capture_ports(loaded["desktop_endpoints"]),
                         list(reversed(ports)))
        self.assertNotIn("desktop_capture", loaded)
        self.assertEqual(loaded["desktop_capture_levels"], {"0": -6.0, "5": None})
        config.save_capture_levels(loaded, dev)
        levels = (config.device_dir(dev) / "capture-levels.conf").read_text()
        self.assertIn("ofm_ufxfw_in_1 0 0.501187", levels)
        self.assertIn("ofm_ufxfw_in_3_4 5 0", levels)
        self.assertTrue(config.save_sinks(loaded, dev))
        text = config.sinks_file(dev).read_text()
        self.assertIn("source-device ", text)
        self.assertIn("ofm_ufxfw_in_1 0 -1", text)
        self.assertIn("ofm_ufxfw_in_3_4 2 3", text)
        self.assertFalse(config.save_sinks(loaded, dev))

    def test_the_file_is_written_only_when_it_changes(self):
        dev = DEVICES["ff802"]
        st, _ = config.load_state(dev)
        self.assertTrue(config.save_sinks(st, dev))
        path = config.sinks_file(dev)
        self.assertEqual(path, config.CONFIG_DIR / "ff802" / "sinks.conf")
        self.assertEqual(path.read_text(), sinks.file_text(
            sinks.default_list(dev), dev, desktop_endpoints=st["desktop_endpoints"]))
        self.assertFalse(config.save_sinks(st, dev))
        st["desktop_endpoints"] = [sinks.new_endpoint("Second room", "stereo", [8])]
        st["sinks"].append(sink(8))
        self.assertTrue(config.save_sinks(st, dev))
        self.assertIn("sink-device ofm_sink_", path.read_text())
        path.write_bytes(b"\xff\xfe")                   # not text: written again
        self.assertTrue(config.save_sinks(st, dev))
        self.assertFalse(config.save_sinks(st, dev))


def done(stdout="", code=0, stderr=""):
    return subprocess.CompletedProcess([], code, stdout, stderr)


SETTINGS = """Found "settings" metadata 32
update: id:0 key:'log.level' value:'2' type:''
update: id:0 key:'clock.rate' value:'48000' type:''
update: id:0 key:'clock.allowed-rates' value:'[ 48000 ]' type:''
update: id:0 key:'clock.quantum' value:'1024' type:''
update: id:0 key:'clock.min-quantum' value:'32' type:''
update: id:0 key:'clock.max-quantum' value:'2048' type:''
update: id:0 key:'clock.force-quantum' value:'256' type:''
update: id:0 key:'clock.force-rate' value:'0' type:''
"""


class PipeWireClockTest(unittest.TestCase):
    def test_reading(self):
        with mock.patch.object(hardware.subprocess, "run", return_value=done(SETTINGS)) as run:
            values = hardware.pw_clock()
        self.assertEqual(run.call_args.args[0], ["pw-metadata", "-n", "settings", "0"])
        self.assertEqual(run.call_args.kwargs["timeout"], 2)
        self.assertEqual(values["clock.force-rate"], 0)
        self.assertEqual(values["clock.force-quantum"], 256)
        self.assertEqual(values["clock.max-quantum"], 2048)
        self.assertNotIn("clock.allowed-rates", values)
        # pw-metadata -d took both keys away (not forced): still read, both Auto
        cleared = "\n".join(l for l in SETTINGS.splitlines() if "force" not in l)
        with mock.patch.object(hardware.subprocess, "run", return_value=done(cleared)):
            self.assertEqual(hardware.pw_clock().get(hardware.FORCE_RATE, 0), 0)
        for answer in (done(code=255, stderr="can't connect: Host is down"), done("nothing")):
            with mock.patch.object(hardware.subprocess, "run", return_value=answer):
                self.assertIsNone(hardware.pw_clock())
        for error in (FileNotFoundError(), subprocess.TimeoutExpired("pw-metadata", 2)):
            with mock.patch.object(hardware.subprocess, "run", side_effect=error):
                self.assertIsNone(hardware.pw_clock())

    def test_setting(self):
        with mock.patch.object(hardware.subprocess, "run", return_value=done()) as run:
            self.assertIsNone(hardware.set_pw_clock(hardware.FORCE_RATE, 96000))
            self.assertIsNone(hardware.set_pw_clock(hardware.FORCE_QUANTUM, 0))
        self.assertEqual([c.args[0] for c in run.call_args_list], [
            ["pw-metadata", "-n", "settings", "0", "clock.force-rate", "96000"],
            ["pw-metadata", "-n", "settings", "0", "clock.force-quantum", "0"]])
        with mock.patch.object(hardware.subprocess, "run",
                               return_value=done(code=255, stderr="can't connect: Host is down")):
            self.assertEqual(hardware.set_pw_clock(hardware.FORCE_RATE, 48000),
                             "can't connect: Host is down")


try:
    from openface_mixer import settings_panel
except ImportError:                     # no PySide6
    settings_panel = None


@unittest.skipUnless(settings_panel, "needs PySide6")
class PipeWireErrorMessageTest(unittest.TestCase):
    dev = DEVICES["digiface"]

    def test_failure_messages(self):
        fail = settings_panel.write_failure
        self.assertEqual(fail("can't connect: Host is down", self.dev, "pw-metadata"),
                         "Not changed: PipeWire is not running")
        self.assertEqual(fail("missing", self.dev, "pw-metadata"),
                         "Not changed: pw-metadata is not installed")
        self.assertEqual(fail("timeout", self.dev, "pw-metadata"),
                         "Not changed: pw-metadata did not answer")


if __name__ == "__main__":
    unittest.main()
