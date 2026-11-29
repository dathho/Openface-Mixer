"""RME Fireface UFX III over USB, in Class Compliant mode.

The device exposes 94 inputs, playback channels and outputs at single speed, 54 at double speed
and 34 at quad speed. Its 48-register channel blocks, 188-channel mixer matrix and settings are
based on the public oscmix UFX III mapping; physical-device verification is still required.
"""
from . import fireface802 as ff802
from . import fx
from .model import is_num

N_IN = N_OUT = 94
N_LINE_IN = 8
MIC_INPUTS = (8, 9, 10, 11)
LEVEL_INPUTS = tuple(range(N_LINE_IN))
N_ANALOG_IN = 12
N_LINE_OUT = 8
PHONES_OUTPUTS = (8, 9, 10, 11)
ANALOG_OUTPUTS = tuple(range(12))
AES, ADAT, MADI = 12, 14, 30
PHONES_PAIRS = (4, 5)
USB_CARD_NAME = "Fireface UFX III"
VOL_MIN = -650

IN_PHASE, IN_GAIN, IN_LEVEL = 0x08, 0x09, 0x0A
IN_48V, IN_HIZ, IN_AUTOSET = 0x0A, 0x0B, 0x0C
IN_MUTE = 0x00
OUT_BALANCE, OUT_MUTE, OUT_PHASE, OUT_LEVEL = 0x01, 0x02, 0x08, 0x09
OUT_CH = N_IN

IN_LEVELS = ("+13 dBu", "+19 dBu")
OUT_LEVELS_XLR = ("-10 dBV", "+4 dBu", "Hi Gain", "+24 dBu")
OUT_LEVELS = ("+4 dBu", "+13 dBu", "+19 dBu")
PHONES_LEVELS = ("Low", "High")
LINE_GAIN_MAX_DB, MIC_GAIN_MAX_DB = 12.0, 75.0

CLOCK_SOURCES = (
    ("internal", "Internal", 0),
    ("word", "Word Clock", 1),
    ("aes", "AES", 2),
    ("opt1", "Optical 1", 3),
    ("opt2", "Optical 2", 4),
    ("madi_optical", "MADI Optical", 5),
    ("madi_coaxial", "MADI Coaxial", 6),
)
STATUS_INPUTS = ()
OPTION_ROWS = (
    ("AES input", "aes_in", (("XLR", 0), ("Optical 1", 1))),
    ("Optical 1 out", "opt1_out", (("ADAT", 0), ("S/PDIF", 1))),
    ("Optical 2 out", "opt2_out", (("ADAT", 0), ("S/PDIF", 1), ("AES", 2))),
    ("AES channel status", "aes_pro", (("Consumer", 0), ("Professional", 1))),
)
REG_CLOCK, REG_WORD_SINGLE = 0x3064, 0x3066
REG_AES_IN, REG_OPT1_OUT, REG_OPT2_OUT, REG_AES_PRO = 0x3078, 0x3079, 0x307A, 0x307B


def channels(kind, mode):
    return list(range(14 + 16 // mode + 64 // mode))


def chan_label(kind, c):
    if kind == "out" and c in PHONES_OUTPUTS:
        return f"PH {c + 1}"
    if c < 12:
        return f"AN {c + 1}"
    if c < ADAT:
        return "AES " + ("L" if c == AES else "R")
    if c < MADI:
        return f"ADAT {c - ADAT + 1}"
    return f"MADI {c - MADI + 1}"


def pair_label(kind, c):
    label = chan_label(kind, c)
    if label.startswith("AES"):
        return "AES"
    return f"{label}/{chan_label(kind, c + 1).split()[1]}"


def default_settings():
    return {
        "clock": "internal",
        "word_single": False,
        "aes_in": 0,
        "opt1_out": 0,
        "opt2_out": 0,
        "aes_pro": 0,
        "input_fx_send": [None] * N_IN,
        "output_fx_return": [None] * N_OUT,
        "fx_unit": fx.default_global_units(fx.MODELS["ucx2"]),
        "in": {
            "phase": [False] * N_IN,
            "gain": [0.0] * N_ANALOG_IN,
            "level": [0] * N_LINE_IN,
            "p48": [False] * len(MIC_INPUTS),
            "hiz": [False] * len(MIC_INPUTS),
            "autoset": [False] * len(MIC_INPUTS),
        },
        "out": {"phase": [False] * N_OUT, "level": [0] * len(ANALOG_OUTPUTS)},
    }


def _settings_part(source, defaults, kind):
    source = source if isinstance(source, dict) else {}
    result = {}
    for key, values in defaults.items():
        current = source.get(key)
        if not isinstance(current, list) or len(current) != len(values):
            current = values
        if key == "gain":
            result[key] = [
                min(MIC_GAIN_MAX_DB if c in MIC_INPUTS else LINE_GAIN_MAX_DB,
                    max(0.0, float(v))) if is_num(v) else default
                for c, (v, default) in enumerate(zip(current, values))
            ]
        elif key == "level":
            result[key] = [
                v if type(v) is int and 0 <= v < _level_count(kind, c) else default
                for c, (v, default) in enumerate(zip(current, values))
            ]
        else:
            result[key] = [v if isinstance(v, bool) else default
                           for v, default in zip(current, values)]
    return result


def _level_count(kind, index):
    if kind == "in":
        return len(IN_LEVELS)
    if index < 2:
        return len(OUT_LEVELS_XLR)
    if index < N_LINE_OUT:
        return len(OUT_LEVELS)
    return len(PHONES_LEVELS)


def upgrade_settings(settings):
    defaults = default_settings()
    if not isinstance(settings, dict):
        return defaults
    result = defaults
    clocks = {key for key, _, _ in CLOCK_SOURCES}
    for key, choices in (
        ("clock", clocks), ("aes_in", {0, 1}), ("opt1_out", {0, 1}),
        ("opt2_out", {0, 1, 2}), ("aes_pro", {0, 1}),
    ):
        value = settings.get(key)
        if type(value) is type(defaults[key]) and value in choices:
            result[key] = value
    if isinstance(settings.get("word_single"), bool):
        result["word_single"] = settings["word_single"]
    result["in"] = _settings_part(settings.get("in"), defaults["in"], "in")
    result["out"] = _settings_part(settings.get("out"), defaults["out"], "out")
    result["input_fx_send"] = fx.checked_input_sends(settings.get("input_fx_send"), N_IN)
    result["output_fx_return"] = fx.checked_input_sends(settings.get("output_fx_return"), N_OUT)
    result["fx_unit"] = fx.checked_global_units(settings.get("fx_unit"), fx.MODELS["ucx2"])
    return result


def reg(channel, setting, value):
    return ff802.reg_cmd(channel * 0x30 + setting, value)


def usb_commands(settings, st=None):
    i, o = settings["in"], settings["out"]
    cmds = []
    for c in range(N_IN):
        cmds.append(reg(c, IN_PHASE, i["phase"][c]))
        if c < N_ANALOG_IN:
            maximum = MIC_GAIN_MAX_DB if c in MIC_INPUTS else LINE_GAIN_MAX_DB
            cmds.append(reg(c, IN_GAIN, round(max(0.0, min(maximum, i["gain"][c])) * 10)))
        if c < N_LINE_IN:
            cmds.append(reg(c, IN_LEVEL, i["level"][c]))
        elif c in MIC_INPUTS:
            n = MIC_INPUTS.index(c)
            cmds.extend((reg(c, IN_48V, i["p48"][n]), reg(c, IN_HIZ, i["hiz"][n]),
                         reg(c, IN_AUTOSET, i["autoset"][n])))
        cmds.append(ff802.with_parity(reg(c, IN_MUTE, 0)))

    cmds.extend(fx.input_send_commands(settings["input_fx_send"], reg, st))

    for c in range(N_OUT):
        channel = OUT_CH + c
        cmds.extend((reg(channel, OUT_PHASE, o["phase"][c]),
                     reg(channel, OUT_MUTE, 0), reg(channel, OUT_BALANCE, 0)))
        if c < len(ANALOG_OUTPUTS):
            cmds.append(reg(channel, OUT_LEVEL, o["level"][c]))

    cmds.extend(fx.output_return_commands(settings["output_fx_return"], reg, OUT_CH))
    cmds.extend(fx.global_unit_commands(settings["fx_unit"], fx.MODELS["ucx2"]))

    clock = dict((key, value) for key, _, value in CLOCK_SOURCES).get(settings["clock"], 0)
    cmds.extend((
        ff802.reg_cmd(REG_CLOCK, clock),
        ff802.reg_cmd(REG_WORD_SINGLE, settings["word_single"]),
        ff802.reg_cmd(REG_AES_IN, settings["aes_in"]),
        ff802.reg_cmd(REG_OPT1_OUT, settings["opt1_out"]),
        ff802.reg_cmd(REG_OPT2_OUT, settings["opt2_out"]),
        ff802.reg_cmd(REG_AES_PRO, settings["aes_pro"]),
        ff802.reg_cmd(0x3E04, 0x67CD),
    ))
    return cmds


def decode_usb_status(word):
    return ff802.decode_usb_status(word, CLOCK_SOURCES)


def channel_has_settings(kind, c):
    return kind in ("in", "out")


def channel_settings_active(settings, kind, c):
    if kind == "in":
        i = settings["in"]
        return bool(i["phase"][c] or
                    (c < N_ANALOG_IN and i["gain"][c]) or
                    (c < N_LINE_IN and i["level"][c]) or
                    (settings["input_fx_send"][c] is not None
                     and settings["input_fx_send"][c] > fx.FX_MIN_DB) or
                    (c in MIC_INPUTS and any(i[key][MIC_INPUTS.index(c)]
                                             for key in ("p48", "hiz", "autoset"))))
    o = settings["out"]
    return bool(o["phase"][c] or (c < len(ANALOG_OUTPUTS) and o["level"][c]) or
                (settings["output_fx_return"][c] is not None
                 and settings["output_fx_return"][c] > fx.FX_MIN_DB))
