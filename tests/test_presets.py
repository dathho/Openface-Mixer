import json
import tempfile
import unittest
from pathlib import Path

from openface_mixer import fx, model as m
from openface_mixer.presets import (
    VERSION, PresetBank, export_mix, import_mix, load_channel_fx_presets, save_channel_fx_presets,
)


class ChannelFxPresetTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "channel-fx-presets.json"

    def test_shared_banks_persist_more_than_ten_presets(self):
        banks = load_channel_fx_presets(self.path)
        data = fx.copy_channel_preset(fx.default_channel(fx.MODELS["ff802"]), "eq")
        for i in range(12):
            banks["eq"][f"EQ {i}"] = {"model": "ff802", "data": data}
        banks["dyn"]["Voice"] = {
            "model": "ucx2", "data": fx.copy_channel_preset(fx.default_channel(
                fx.MODELS["ucx2"]), "dyn")}
        save_channel_fx_presets(self.path, banks)
        self.assertEqual(load_channel_fx_presets(self.path), banks)

    def test_damaged_banks_are_rejected_without_overwriting(self):
        for content in ('{bad', '{"version": 1, "eq": {}, "dyn": []}',
                        '{"version": 1, "eq": {"bad": {"model": [], "data": {}}}, "dyn": {}}',
                        '{"version": 1, "eq": {"bad": {"model": "ff802", "data": {}}}, "dyn": {}}'):
            with self.subTest(content=content):
                self.path.write_text(content)
                with self.assertRaises(ValueError):
                    load_channel_fx_presets(self.path)
                self.assertEqual(self.path.read_text(), content)

    def test_cross_model_adjustments_and_validation(self):
        src, dst = fx.MODELS["ucx2"], fx.MODELS["ff802"]
        channel = fx.default_channel(src)
        channel.update(eq=True, eq_t1=3, eq_q1=9.9)
        data = fx.copy_channel_preset(channel, "eq")
        converted, changes = fx.prepare_channel_preset("eq", data, src, dst)
        self.assertTrue(converted["eq"])
        self.assertEqual((converted["eq_t1"], converted["eq_q1"]), (0, 5.0))
        self.assertEqual(len(changes), 2)
        self.assertNotIn("dyn", converted)
        data["eq_q1"] = float("nan")
        with self.assertRaises(ValueError):
            fx.prepare_channel_preset("eq", data, src, dst)


class PresetBankTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "presets.json"

    def tearDown(self):
        self.dir.cleanup()

    def test_empty_bank(self):
        bank = PresetBank(self.path)
        self.assertEqual(bank.slots, [None] * m.N_SLOTS)

    def test_store_persists(self):
        mix = m.extract_mix(m.default_state())
        PresetBank(self.path).store(2, "Tracking", mix)
        bank = PresetBank(self.path)
        self.assertEqual(bank.name(2), "Tracking")
        self.assertEqual(bank.slots[2]["mix"], mix)

    def test_rename_and_clear(self):
        bank = PresetBank(self.path)
        bank.store(0, "A", {})
        bank.rename(0, "B")
        self.assertEqual(PresetBank(self.path).name(0), "B")
        bank.clear(0)
        self.assertIsNone(PresetBank(self.path).slots[0])

    def test_corrupt_file_is_ignored(self):
        self.path.write_text("{not json")
        self.assertEqual(PresetBank(self.path).slots, [None] * m.N_SLOTS)

    def test_damaged_file_gives_empty_slots(self):
        slot = {"name": "A", "mix": m.extract_mix(m.default_state())}
        whole = json.dumps({"version": 1, "slots": [slot]})
        for content in ("", whole[:500], "[1, 2]", '"x"', "5", "null", "{}",
                        '{"slots": {"a": 1}}', '{"slots": 4}', '{"slots": "abc"}',
                        '{"slots": null}'):
            with self.subTest(content=content[:20]):
                self.path.write_text(content)
                bank = PresetBank(self.path)
                self.assertEqual(bank.slots, [None] * m.N_SLOTS)
                bank.store(1, "B", slot["mix"])            # and the bank still works
                self.assertEqual(PresetBank(self.path).name(1), "B")

    def test_damaged_slot_is_left_empty(self):
        mix = m.extract_mix(m.default_state())
        bad = ["x", 5, [1], {}, {"name": "no mix"}, {"name": "A", "mix": [1]},
               {"name": "A", "mix": "x"}, {"name": "A", "mix": dict(mix, sends="x")},
               {"name": "A", "mix": dict(mix, out=[5])}]
        for slot in bad:
            with self.subTest(slot=str(slot)[:40]):
                good = {"name": "Good", "mix": mix}
                self.path.write_text(json.dumps({"slots": [slot, good, None]}))
                bank = PresetBank(self.path)
                self.assertEqual(bank.slots, [None, good] + [None] * (m.N_SLOTS - 2))

    def test_a_file_that_was_not_used_in_full_is_kept_as_the_backup(self):
        mix = m.extract_mix(m.default_state())
        bak = self.path.with_name(self.path.name + ".bak")
        damaged = json.dumps({"slots": [{"name": "Lost", "mix": dict(mix, out=[5])},
                                        {"name": "Good", "mix": mix}]})
        for content in (damaged, "{not json", "[1, 2]"):
            with self.subTest(content=content[:20]):
                bak.unlink(missing_ok=True)
                self.path.write_text(content)
                bank = PresetBank(self.path)
                self.assertFalse(bak.exists())              # nothing is written by loading
                bank.store(2, "New", mix)
                self.assertEqual(bak.read_text(), content)
                bank.store(3, "Newer", mix)                 # later saves leave the backup alone
                self.assertEqual(bak.read_text(), content)

    def test_a_good_file_leaves_no_backup(self):
        mix = m.extract_mix(m.default_state())
        PresetBank(self.path).store(0, "A", mix)
        bank = PresetBank(self.path)
        bank.store(1, "B", mix)
        bank.clear(0)
        self.assertEqual([f.name for f in self.path.parent.iterdir()], [self.path.name])

    def test_slot_without_a_usable_name_gets_one(self):
        mix = m.extract_mix(m.default_state())
        self.path.write_text(json.dumps({"slots": [None, {"mix": mix}, {"name": 5, "mix": mix},
                                                   {"name": "", "mix": mix}]}))
        bank = PresetBank(self.path)
        self.assertEqual([bank.name(i) for i in range(4)], [None, "Mix 2", "Mix 3", "Mix 4"])

    def test_old_and_long_files(self):
        mix = m.extract_mix(m.default_state())
        old = dict(mix, out=mix["out"][:17], mute={"in": [True] * 32, "play": [False] * 34})
        self.path.write_text(json.dumps({"slots": [{"name": "Old", "mix": old}] * 12}))
        bank = PresetBank(self.path)
        self.assertEqual(len(bank.slots), m.N_SLOTS)
        st = m.apply_mix(m.default_state(), bank.slots[7]["mix"])
        self.assertEqual((len(st["out"]), len(st["mute"]["in"])), (m.N_PAIRS, m.N_IN))
        self.assertEqual(st["mute"]["in"][31:33], [True, False])


class MixFileTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "x.json"

    def file(self, **changes):
        return dict({"format": "openface-mixer-mix", "version": VERSION, "name": "Live",
                     "mix": m.extract_mix(m.default_state())}, **changes)

    def test_export_import(self):
        mix = m.extract_mix(m.default_state())
        export_mix(self.path, "Live", mix)
        self.assertEqual(import_mix(self.path), ("Live", mix))
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["x.json"])

    def test_rejects_foreign_json(self):
        self.path.write_text(json.dumps({"hello": 1}))
        with self.assertRaises(ValueError):
            import_mix(self.path)

    def test_rejects_what_is_not_a_mix_file(self):
        whole = json.dumps(self.file())
        for content in ("", whole[:800], "{not json", "[1, 2]", '"x"', "5", "null", "{}",
                        json.dumps(self.file(format="other")), json.dumps(self.file(mix=[1])),
                        json.dumps(self.file(mix="x")), json.dumps(self.file(mix=None)),
                        json.dumps(self.file(mix={})), json.dumps(self.file(mix={"names": {}})),
                        "[" * 100000):
            with self.subTest(content=content[:30]):
                self.path.write_text(content)
                with self.assertRaises(ValueError):
                    import_mix(self.path)
        self.path.write_bytes(bytes([0xff, 0xfe, 0x00, 0x80]))
        with self.assertRaises(ValueError):
            import_mix(self.path)

    def test_rejects_a_damaged_mix(self):
        mix = m.extract_mix(m.default_state())
        for key in m.MIX_KEYS:
            for value in ("x", 7, None, [1]):
                if key in ("input_width", "play_width") and value == [1]:
                    continue
                with self.subTest(key=key, value=value):
                    self.path.write_text(json.dumps(self.file(mix=dict(mix, **{key: value}))))
                    with self.assertRaises(ValueError):
                        import_mix(self.path)
        broken = json.loads(json.dumps(mix))
        del broken["sends"]["play"]
        self.path.write_text(json.dumps(self.file(mix=broken)))
        with self.assertRaises(ValueError):
            import_mix(self.path)

    def test_missing_file_is_an_os_error(self):
        with self.assertRaises(OSError):
            import_mix(self.path)

    def test_name_falls_back_to_the_file_name(self):
        for name in (None, "", [1], 5):
            self.path.write_text(json.dumps(self.file(name=name)))
            self.assertEqual(import_mix(self.path)[0], "x")

    def test_a_mix_saved_with_fewer_channels_is_padded(self):
        mix = m.extract_mix(m.default_state())
        mix["out"] = mix["out"][:17]
        mix["sends"]["in"] = [ch[:17] for ch in mix["sends"]["in"][:32]]
        mix["sends"]["in"][31][16] = [-3.0, 0.0]
        self.path.write_text(json.dumps(self.file(mix=mix)))
        _name, loaded = import_mix(self.path)
        self.assertEqual(len(loaded["out"]), m.N_PAIRS)
        self.assertEqual(loaded["sends"]["in"][31][16:18], [[-3.0, 0.0], [None, 0.0]])
        self.assertEqual(loaded["sends"]["in"][35], [[None, 0.0]] * m.N_PAIRS)

    def test_export_to_a_place_that_cannot_be_written_is_an_os_error(self):
        mix = m.extract_mix(m.default_state())
        blocker = self.path.parent / "file"
        blocker.write_text("")
        folder = self.path.parent / "folder"
        folder.mkdir()
        (folder / "kept").write_text("")
        with self.assertRaises(OSError):
            export_mix(blocker / "sub" / "mix.json", "Live", mix)     # under a file
        with self.assertRaises(OSError):
            export_mix(folder, "Live", mix)                           # a folder with files
        # nothing is left behind
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), ["file", "folder"])
        self.assertEqual(blocker.read_text(), "")


if __name__ == "__main__":
    unittest.main()
