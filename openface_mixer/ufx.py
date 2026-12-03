"""RME Fireface UFX settings and DSP commands over USB and FireWire."""
from . import fireface802 as ff802
from . import fx as fxmod
from .model import is_num

N_IN = N_OUT = 30
N_LINE_IN = 8
N_ANALOG_IN = 12
N_LINE_OUT = 8
MIC_INPUTS = tuple(range(8, 12))
PHONES_OUTPUTS = tuple(range(8, 12))
PHONES_PAIRS = (4, 5)
USB_CARD_NAME = "Fireface UFX ("
LINE_GAIN_MAX_DB, MIC_GAIN_MAX_DB = 12.0, 65.0
IN_LEVELS = ("-10 dBV", "+4 dBu", "Lo Gain")
OUT_LEVELS_XLR = ("-10 dBV", "+4 dBu", "Hi Gain", "+24 dBu")
OUT_LEVELS = ("-10 dBV", "+4 dBu", "Hi Gain")
PHONES_LEVELS = ("Low", "High")
CLOCK_SOURCES = ff802.CLOCK_SOURCES
STATUS_INPUTS = ff802.STATUS_INPUTS
OPTION_ROWS = (
    ("AES input", "aes_in", (("XLR", 0), ("Optical 2", 1))),
    ("Optical 1 out", "opt1_out", (("ADAT", 0), ("S/PDIF", 1))),
    ("Optical 2 out", "opt2_out", (("ADAT", 0), ("S/PDIF", 1))),
    ("AES output status", "aes_pro", (("Consumer", 0), ("Professional", 1))),
)
FIREWIRE_OPTION_ROWS = (
    ("AES input", "aes_in", (("XLR", 0), ("Optical 2", 1))),
    ("Optical 2 out", "opt2_out", (("ADAT", 0), ("S/PDIF", 1))),
    ("AES output status", "aes_pro", (("Consumer", 0), ("Professional", 1))),
)
REG_CLOCK, REG_WORD_SINGLE = 0x3D20, 0x3D22
FX = fxmod.MODELS["ff802"]

IN_MUTE, IN_PHASE, IN_GAIN, IN_LEVEL = 0x00, 0x06, 0x07, 0x08
IN_48V, IN_HIZ, IN_AUTOSET = 0x08, 0x09, 0x0A
OUT_BALANCE, OUT_MUTE, OUT_PHASE, OUT_LEVEL = 0x01, 0x02, 0x07, 0x08
OUT_CH = N_IN


def channels(kind, mode):
    if kind == "play":
        return usb_channels(kind, mode)
    analog_aes = list(range(14))
    if mode >= 4:
        return analog_aes
    per_port = 8 // mode
    return analog_aes + list(range(14, 14 + per_port)) + list(range(22, 22 + per_port))


def usb_channels(kind, mode):
    return list(range(14 + (8 // mode if mode < 4 else 0)))


def chan_label(kind, c):
    if c < 8:
        return f"AN {c + 1}"
    if c < 12:
        return f"PH {c + 1}" if kind != "in" else f"AN {c + 1}"
    if c < 14:
        return "AES " + ("L" if c == 12 else "R")
    if c < 22:
        return f"A {c - 13}"
    return f"B {c - 21}"


def pair_label(kind, c):
    label = chan_label(kind, c)
    if label.startswith("AES"):
        return "AES"
    return f"{label}/{chan_label(kind, c + 1).split()[1]}"


def default_settings():
    return {
        "clock": "internal",
        "known": False,
        "edited": False,
        "word_single": False,
        "aes_in": 0,
        "opt1_out": 0,
        "opt2_out": 0,
        "aes_pro": 0,
        "in": {
            "phase": [False] * N_IN,
            "gain": [0.0] * len(MIC_INPUTS),
            "level": [1] * N_LINE_IN,
            "p48": [False] * len(MIC_INPUTS),
            "hiz": [False] * len(MIC_INPUTS),
            "autoset": [False] * len(MIC_INPUTS),
        },
        "out": {"phase": [False] * N_OUT, "level": [1] * N_LINE_OUT + [0] * 4},
        "fx": fxmod.default_settings(FX),
    }


def _part(source, defaults, kind):
    source = source if isinstance(source, dict) else {}
    result = {}
    for key, values in defaults.items():
        current = source.get(key)
        if not isinstance(current, list) or len(current) != len(values):
            current = values
        if key == "gain":
            result[key] = [
                min(MIC_GAIN_MAX_DB, max(0.0, float(v))) if is_num(v) else default
                for v, default in zip(current, values)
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


def _level_count(kind, c):
    if kind == "in":
        return len(IN_LEVELS)
    if c < 2:
        return len(OUT_LEVELS_XLR)
    if c < N_LINE_OUT:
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
        ("opt2_out", {0, 1}), ("aes_pro", {0, 1}),
    ):
        value = settings.get(key)
        if type(value) is type(defaults[key]) and value in choices:
            result[key] = value
    if isinstance(settings.get("word_single"), bool):
        result["word_single"] = settings["word_single"]
    for key in ("known", "edited"):
        if isinstance(settings.get(key), bool):
            result[key] = settings[key]
    result["in"] = _part(settings.get("in"), defaults["in"], "in")
    result["out"] = _part(settings.get("out"), defaults["out"], "out")
    result["fx"] = fxmod.upgrade_settings(settings.get("fx"), FX)
    return result


def reg(channel, setting, value):
    return ff802.reg_cmd((channel << 8) | setting, value)


def usb_commands(settings, st=None):
    i, o = settings["in"], settings["out"]
    cmds = []
    for c in range(N_IN):
        cmds.append(reg(c, IN_PHASE, i["phase"][c]))
        if c < N_LINE_IN:
            cmds.append(reg(c, IN_LEVEL, i["level"][c]))
        elif c in MIC_INPUTS:
            n = MIC_INPUTS.index(c)
            cmds.extend((reg(c, IN_GAIN, round(i["gain"][n] * 10)),
                         reg(c, IN_48V, i["p48"][n]), reg(c, IN_HIZ, i["hiz"][n]),
                         reg(c, IN_AUTOSET, i["autoset"][n])))
        cmds.append(ff802.with_parity(reg(c, IN_MUTE, 0)))
    for c in range(N_OUT):
        channel = OUT_CH + c
        cmds.extend((reg(channel, OUT_PHASE, o["phase"][c]),
                     reg(channel, OUT_MUTE, 0), reg(channel, OUT_BALANCE, 0)))
        if c < N_LINE_OUT + 4:
            cmds.append(reg(channel, OUT_LEVEL, o["level"][c]))
    keys = [key for key, _, _ in CLOCK_SOURCES]
    clock = keys.index(settings["clock"]) if settings["clock"] in keys else 0   # USB takes the index, not the FireWire config bits
    cmds.extend((
        ff802.reg_cmd(REG_CLOCK, clock),
        ff802.reg_cmd(REG_WORD_SINGLE, settings["word_single"]),
        ff802.reg_cmd(0x3D40, settings["aes_in"]),
        ff802.reg_cmd(0x3D41, settings["opt2_out"]),
        ff802.reg_cmd(0x3D42, settings["aes_pro"]),
        ff802.reg_cmd(0x3D46, settings["opt1_out"]),
        ff802.reg_cmd(0x3F99, 0x0812),
    ))
    return cmds + fxmod.commands(settings["fx"], FX, st, usb=True)


def decode_usb_status(word):
    return ff802.decode_usb_status(word, CLOCK_SOURCES)


def decode_status(word):
    return ff802.decode_status(word)


def settings_from_status(settings, status):
    ff802.settings_from_status(settings, status)


def config_ready(settings):
    return ff802.config_ready(settings)


def firewire_config_word(settings):
    word = ff802.CFG_MIDI_LOW_OFFSET_0000 | ff802.CFG_DSP_EFFECT_ON_INPUT
    word |= dict((key, value) for key, _, value in CLOCK_SOURCES).get(settings["clock"], 0)
    if settings["aes_in"]:
        word |= ff802.CFG_AES_IN_OPTICAL
    if settings["opt2_out"]:
        word |= ff802.CFG_OPT_OUT_SPDIF
    if settings["aes_pro"]:
        word |= ff802.CFG_AES_OUT_PRO
    if settings["word_single"]:
        word |= ff802.CFG_WORD_OUT_SINGLE
    return word


def firewire_commands(settings, st=None):
    i, o = settings["in"], settings["out"]
    cmds = []
    for c in range(N_IN):
        cmds.append(ff802.phys_cmd(c, IN_PHASE, i["phase"][c]))
        if c < N_LINE_IN:
            cmds.append(ff802.phys_cmd(c, IN_LEVEL, i["level"][c]))
        elif c in MIC_INPUTS:
            n = MIC_INPUTS.index(c)
            cmds.extend((ff802.phys_cmd(c, IN_GAIN, round(i["gain"][n] * 10)),
                         ff802.phys_cmd(c, IN_48V, i["p48"][n]),
                         ff802.phys_cmd(c, IN_HIZ, i["hiz"][n]),
                         ff802.phys_cmd(c, IN_AUTOSET, i["autoset"][n])))
        cmds.append(ff802.phys_cmd(c, IN_MUTE, 0))
    for c in range(N_OUT):
        channel = OUT_CH + c
        cmds.extend((ff802.phys_cmd(channel, OUT_PHASE, o["phase"][c]),
                     ff802.phys_cmd(channel, OUT_MUTE, 0),
                     ff802.phys_cmd(channel, OUT_BALANCE, 0)))
        if c < N_LINE_OUT + 4:
            cmds.append(ff802.phys_cmd(channel, OUT_LEVEL, o["level"][c]))
    return cmds + fxmod.commands(settings["fx"], FX, st)


def channel_has_settings(kind, c):
    return kind in ("in", "out")


def channel_settings_active(settings, kind, c):
    if kind == "in":
        i = settings["in"]
        return bool(i["phase"][c] or
                    (c < N_LINE_IN and i["level"][c] != 1) or
                    (c in MIC_INPUTS and (
                        i["gain"][c - N_LINE_IN] or i["p48"][c - N_LINE_IN] or
                        i["hiz"][c - N_LINE_IN] or i["autoset"][c - N_LINE_IN])))
    default_level = 1 if c < N_LINE_OUT else 0
    return bool(settings["out"]["phase"][c] or
                (c < N_LINE_OUT + 4 and settings["out"]["level"][c] != default_level))
