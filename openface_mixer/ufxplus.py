"""Fireface UFX+ USB Class Compliant control protocol."""
from . import fireface802 as ff802
from . import fx, ufx2, ufx3

N_IN = N_OUT = 94
N_LINE_IN = ufx2.N_LINE_IN
N_ANALOG_IN = ufx2.N_ANALOG_IN
N_LINE_OUT = ufx2.N_LINE_OUT
MIC_INPUTS = ufx2.MIC_INPUTS
PHONES_PAIRS = ufx2.PHONES_PAIRS
USB_CARD_NAME = "Fireface UFX+"
LINE_GAIN_MAX_DB, MIC_GAIN_MAX_DB = ufx2.LINE_GAIN_MAX_DB, ufx2.MIC_GAIN_MAX_DB
IN_LEVELS, OUT_LEVELS_XLR = ufx2.IN_LEVELS, ufx2.OUT_LEVELS_XLR
OUT_LEVELS, PHONES_LEVELS = ufx2.OUT_LEVELS, ufx2.PHONES_LEVELS
IN_PHASE, IN_GAIN, IN_LEVEL = ufx2.IN_PHASE, ufx2.IN_GAIN, ufx2.IN_LEVEL
IN_48V, IN_HIZ, IN_AUTOSET = ufx2.IN_48V, ufx2.IN_HIZ, ufx2.IN_AUTOSET
OUT_BALANCE, OUT_MUTE, OUT_PHASE, OUT_LEVEL = (
    ufx2.OUT_BALANCE, ufx2.OUT_MUTE, ufx2.OUT_PHASE, ufx2.OUT_LEVEL)
OUT_CH = N_IN
CLOCK_SOURCES = ufx3.CLOCK_SOURCES
STATUS_INPUTS = ()
OPTION_ROWS = ()
chan_label = ufx3.chan_label
pair_label = ufx3.pair_label
reg = ufx2.reg
decode_usb_status = ufx3.decode_usb_status
channel_has_settings = ufx2.channel_has_settings
channel_settings_active = ufx2.channel_settings_active


def mic_gain(value, hiz):
    if not hiz and value <= 0:
        return 0.0
    return max(8.0, min(50.0 if hiz else MIC_GAIN_MAX_DB, value))


def channels(kind, mode):
    if kind == "play":
        return list(range(12 if mode >= 4 else 24))
    per_adat = 8 // mode
    return (list(range(14)) + list(range(14, 14 + per_adat))
            + list(range(22, 22 + per_adat)) + list(range(30, 30 + 64 // mode)))


def usb_channels(kind, mode):
    # The host can select either the 12- or 24-channel alternate setting.
    return list(range(12))


def default_settings():
    settings = ufx3.default_settings()
    settings["out"]["level"] = [1] * N_LINE_OUT + [0] * 4
    for key in ("aes_in", "opt1_out", "opt2_out", "aes_pro"):
        del settings[key]
    return settings


def upgrade_settings(settings):
    defaults = default_settings()
    if not isinstance(settings, dict):
        return defaults
    clock = settings.get("clock")
    if isinstance(clock, str) and clock in {key for key, _, _ in CLOCK_SOURCES}:
        defaults["clock"] = clock
    if isinstance(settings.get("word_single"), bool):
        defaults["word_single"] = settings["word_single"]
    defaults["in"] = ufx2._part(settings.get("in"), defaults["in"], "in")
    defaults["out"] = ufx2._part(settings.get("out"), defaults["out"], "out")
    for n, c in enumerate(MIC_INPUTS):
        defaults["in"]["gain"][c] = mic_gain(defaults["in"]["gain"][c],
                                              defaults["in"]["hiz"][n])
    defaults["input_fx_send"] = fx.checked_input_sends(settings.get("input_fx_send"), N_IN)
    defaults["output_fx_return"] = fx.checked_input_sends(settings.get("output_fx_return"), N_OUT)
    defaults["fx_unit"] = fx.checked_global_units(settings.get("fx_unit"), fx.MODELS["ucx2"])
    return defaults


def usb_commands(settings, st=None):
    i, o = settings["in"], settings["out"]
    cmds = []
    for c in range(N_IN):
        cmds.append(reg(c, IN_PHASE, i["phase"][c]))
        if c < N_ANALOG_IN:
            cmds.append(reg(c, IN_GAIN, round(i["gain"][c] * 10)))
        if c < N_LINE_IN:
            cmds.append(reg(c, IN_LEVEL, i["level"][c]))
        elif c in MIC_INPUTS:
            n = MIC_INPUTS.index(c)
            cmds.extend((reg(c, IN_48V, i["p48"][n]), reg(c, IN_HIZ, i["hiz"][n]),
                         reg(c, IN_AUTOSET, i["autoset"][n])))
        cmds.append(ff802.with_parity(reg(c, 0, 0)))
    cmds.extend(fx.input_send_commands(settings["input_fx_send"], reg, st))
    for c in range(N_OUT):
        channel = N_IN + c
        cmds.extend((reg(channel, OUT_PHASE, o["phase"][c]),
                     reg(channel, OUT_MUTE, 0), reg(channel, OUT_BALANCE, 0)))
        if c < N_ANALOG_IN:
            cmds.append(reg(channel, OUT_LEVEL, o["level"][c]))
    cmds.extend(fx.output_return_commands(settings["output_fx_return"], reg, N_IN))
    cmds.extend(fx.global_unit_commands(settings["fx_unit"], fx.MODELS["ucx2"]))
    clock = dict((key, value) for key, _, value in CLOCK_SOURCES)[settings["clock"]]
    cmds.extend((ff802.reg_cmd(0x3064, clock),
                 ff802.reg_cmd(0x3066, settings["word_single"])))
    return cmds
