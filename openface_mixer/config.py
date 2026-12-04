"""Where things live on disk, and loading/saving the mixer state.

Each device has its own state, matrix and presets: the Digiface's in the config directory itself
(where they always were), other devices' in a subdirectory named after the device key.
"""
import json
import math
import os
import struct
from pathlib import Path

from . import APP_ID
from . import control_room, sinks
from .devices import DEFAULT, DEVICES, UFX_INPUT_DEVICES
from .model import (
    clear_sends_outside, compute_matrix, compute_out_gains, is_index, is_num, upgrade_state,
)

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / APP_ID
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / APP_ID

MATRIX_MAGIC = 0x354D464F                   # "OFM5", see engine/matrix_file.c
DEVICE_MAGIC = 0x3244464F                   # "OFD2": device settings block after the gains
N_DEV_CMD = 4096                            # OFM_N_DEV_CMD in engine/shm_layout.h
DEVICE_FILE = CONFIG_DIR / "device"         # key of the device the GUI opened last
UI_FILE = CONFIG_DIR / "ui.json"            # UI scale, shared by all devices
# what reading and parsing a missing, unreadable or damaged JSON file can raise
BAD_FILE = (OSError, ValueError, RecursionError)

UI_SCALE_DEFAULT = 1.0
UI_SCALE_MIN, UI_SCALE_MAX = 0.5, 3.0
UI_SCALES = (0.8, 1.0, 1.25, 1.5, 1.75, 2.0)
PEAK_HOLD_DEFAULT = 1.5
PEAK_HOLDS = (0.5, 1.0, 1.5, 2.0, 3.0, 5.0, 9.9)   # seconds, offered in the settings


def device_dir(dev=DEFAULT):
    return CONFIG_DIR / dev.config_subdir if dev.config_subdir else CONFIG_DIR


def state_file(dev=DEFAULT):
    return device_dir(dev) / "state.json"         # full GUI state (mix + UI bits)


def matrix_file(dev=DEFAULT):
    return device_dir(dev) / "matrix.bin"         # gains, read by the engine at startup


def sinks_file(dev=DEFAULT):
    return device_dir(dev) / "sinks.conf"         # selected ports for the aggregate virtual sink


def presets_file(dev=DEFAULT):
    return device_dir(dev) / "presets.json"       # the 8 snapshot slots


def channel_fx_presets_file():
    return CONFIG_DIR / "channel-fx-presets.json"  # shared across supported interfaces


def previous_mix_file(dev=DEFAULT):
    return device_dir(dev) / "previous-mix.json"  # the mix before the last recall, import or reset


def backup_file(path):
    return path.with_suffix(path.suffix + ".bak")


def atomic_write(path, data, keep_backup=False):
    """Write data to path so that a crash or power cut leaves either the old file or the new
    one, never a part of one: to a temporary file, synced to disk, then renamed over path.
    keep_backup first moves the file being replaced to backup_file(path)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f"{path.suffix}.{os.getpid()}.tmp")     # two windows may save at once
    try:
        with open(tmp, "w" if isinstance(data, str) else "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if keep_backup and path.exists():
            path.replace(backup_file(path))
        tmp.replace(path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def _read_state(path, phones, strict):
    """The state in path, or None if it can't be read (strict: or its mix is damaged)."""
    try:
        return upgrade_state(json.loads(path.read_text()), phones, strict)
    except BAD_FILE:
        return None


def load_state(dev=DEFAULT):
    """(state, problem). The state comes from state.json or, if that can't be read or its mix
    is damaged, from state.json.bak, the save before it. With no usable backup, what can be
    kept of state.json is repaired and the rest is the default mix. problem is None, or
    "backup" or "reset" for those two cases, so the window can say what happened."""
    phones = dev.phones_pair(1)
    path = state_file(dev)
    bak = backup_file(path)
    first_install = not any(CONFIG_DIR.glob("state.json*")) and not any(
        CONFIG_DIR.glob("*/state.json*"))   # no interface has ever been configured
    problem = None
    st = _read_state(path, phones, True)
    if st is None:
        st = _read_state(bak, phones, True)
        if st is not None:
            problem = "backup"
            try:
                bak.replace(path)   # or the next save would keep the damaged file as the backup
            except OSError:
                pass
        else:
            problem = "reset" if path.exists() else None
            st = _read_state(path, phones, False) or upgrade_state(None, phones)
            if first_install:
                st["desktop_endpoints"] = sinks.default_endpoints(dev)
                mono, _stereo = sinks.capture_choices(dev)
                if mono:
                    st["desktop_endpoints"][0]["inputs"] = [
                        {"ch": mono[0][0], "stereo": False}]
    return ready_state(st, dev), problem


def ready_state(st, dev=DEFAULT):
    """A state read with upgrade_state, finished for dev: the control room and the device
    settings checked, and no sends on channels the device doesn't have."""
    control_room.load(st, dev.phones_pair(1))
    dev.upgrade_settings(st)
    st["sinks"] = sinks.checked(st.get("sinks"), dev)
    if not isinstance(st.get("desktop_endpoints"), list):
        st["desktop_endpoints"] = sinks.migrate_playback(st.get("desktop_playback"), dev)
    legacy_capture = sinks.checked_capture_ports(st.get("desktop_capture"), dev)
    if legacy_capture and not any(isinstance(endpoint, dict) and "inputs" in endpoint
                                  for endpoint in st["desktop_endpoints"]):
        if not st["desktop_endpoints"]:
            endpoint = sinks.new_endpoint(
                "Openface Mixer", "stereo", [sinks.default_pair(dev)], enabled=False)
            endpoint["inputs"] = legacy_capture
            st["desktop_endpoints"] = [endpoint]
        else:
            st["desktop_endpoints"][0] = {
                **st["desktop_endpoints"][0],
                "inputs": st["desktop_endpoints"][0].get("inputs", []) + legacy_capture,
            }
    st["desktop_endpoints"] = sinks.checked_endpoints(st["desktop_endpoints"], dev)
    st.pop("desktop_playback", None)
    st.pop("desktop_capture", None)
    st["desktop_capture_levels"] = sinks.checked_capture_levels(st.get("desktop_capture_levels"))
    if dev.key not in UFX_INPUT_DEVICES:
        st["strip_submix"] = {}
        st["send_levels"] = {}
    clear_sends_outside(st, dev.all_channels)
    return st


def device_block(st, dev=DEFAULT):
    """The device settings words for the engine (shared memory and matrix.bin): the
    configuration word and N_DEV_CMD command slots (0 = unused). None if the device has none."""
    config, cmds = dev.device_words(st)
    if not config and not cmds:
        return None
    if len(cmds) > N_DEV_CMD:
        raise ValueError(f"{len(cmds)} device commands, the engine takes {N_DEV_CMD}")
    return config, cmds + [0] * (N_DEV_CMD - len(cmds))


def matrix_file_bytes(st, dev=DEFAULT):
    """matrix.bin: magic, gain matrix, output gains (all little-endian), then for devices with
    settings "OFD2", the configuration word, the number of command slots and the slots. Solo is left out, so an
    engine started without the GUI never comes up with channels soloed."""
    gains, out_gains = control_room.apply(st, compute_matrix(
        st, solo=False, input_width=dev.key in UFX_INPUT_DEVICES,
        playback_width=dev.key in UFX_INPUT_DEVICES),
                                          compute_out_gains(st), talkback=False)
    data = struct.pack("<I", MATRIX_MAGIC) + gains.tobytes() + out_gains.tobytes()
    no_solo = {k: [False] * len(v) for k, v in st["solo"].items()}   # FX sends follow solo too
    block = device_block({**st, "solo": no_solo}, dev)
    if block is not None:
        config, cmds = block
        data += struct.pack(f"<III{N_DEV_CMD}I", DEVICE_MAGIC, config, N_DEV_CMD, *cmds)
    return data


def save_state(st, dev=DEFAULT):
    atomic_write(state_file(dev), json.dumps({k: v for k, v in st.items() if k != "solo"}),
                 keep_backup=True)
    atomic_write(matrix_file(dev), matrix_file_bytes(st, dev))


def save_sinks(st, dev=DEFAULT):
    """Write sinks.conf for the engine if the list changed. Returns True if it was written
    (the engine is then told to read it, Engine.reload_sinks)."""
    text = sinks.file_text(st["sinks"], dev, desktop_endpoints=st.get("desktop_endpoints"))
    path = sinks_file(dev)
    try:
        if path.read_text() == text:
            return False
    except (OSError, ValueError):
        pass
    atomic_write(path, text)
    return True


def save_capture_levels(st, dev=DEFAULT):
    text = sinks.capture_levels_text(
        dev, st["desktop_endpoints"], st["desktop_capture_levels"])
    path = device_dir(dev) / "capture-levels.conf"
    try:
        if path.read_text() == text:
            return
    except FileNotFoundError:
        pass
    atomic_write(path, text)


def load_ui():
    """ui.json: the UI scale, the window size, whether the settings sidebar is open, the
    Updates section's two choices, the meter options and the ARC USB keys."""
    try:
        ui = json.loads(UI_FILE.read_text())
    except BAD_FILE:
        return {}
    return ui if isinstance(ui, dict) else {}


def save_ui(**changes):
    atomic_write(UI_FILE, json.dumps({**load_ui(), **changes}))


def load_window():
    """(width, height, sidebar open) of the last window, so the app reopens as it was left.
    Size is None when there is none saved."""
    ui = load_ui()
    size = ui.get("window")
    if not (isinstance(size, list) and len(size) == 2 and all(isinstance(v, int) and v > 0
                                                              for v in size)):
        size = None
    return size, ui.get("sidebar", True) is not False


def save_window(width, height, sidebar):
    save_ui(window=[int(width), int(height)], sidebar=bool(sidebar))


def load_update_prefs():
    """(check for updates at startup, the key of the channel updates follow: "releases",
    "latest" or a preview's, see updater.CHANNELS). Saved with save_ui(update_check=...,
    update_channel=...); a channel that isn't (or is no longer) listed is "releases"."""
    from .updater import CHANNELS      # updater imports this module
    ui = load_ui()
    chosen = ui.get("update_channel")
    known = any(chosen == key for key, *_rest in CHANNELS)
    return ui.get("update_check") is not False, chosen if known else "releases"


def load_meter_prefs(ui=None):
    """The viewer's meter options from ui.json (or the dict ui): RMS shown, the peak hold
    time in seconds (0.1 to 9.9, as in TotalMix) and the full-scale samples in a row that
    count as an over (1 to 10). Saved with save_ui(meter_rms=..., peak_hold=...,
    over_samples=...); a missing or damaged value is its default."""
    ui = load_ui() if ui is None else ui
    hold, over = ui.get("peak_hold"), ui.get("over_samples")
    return {
        "meter_rms": ui.get("meter_rms") is not False,
        "peak_hold": round(min(9.9, max(0.1, hold)), 1) if is_num(hold) else PEAK_HOLD_DEFAULT,
        "over_samples": over if is_index(over, 11) and over else 1,
    }


def load_ui_scale():
    """The saved UI scale (1.0 = the desktop's own scale). It is applied by laying the widgets
    out larger (theme.px), not through QT_SCALE_FACTOR, so nothing is rasterised and stretched."""
    try:
        scale = float(load_ui()["scale"])
    except (ValueError, TypeError, KeyError):
        return UI_SCALE_DEFAULT
    if not math.isfinite(scale):
        return UI_SCALE_DEFAULT
    return max(UI_SCALE_MIN, min(UI_SCALE_MAX, scale))


def save_ui_scale(scale):
    scale = max(UI_SCALE_MIN, min(UI_SCALE_MAX, float(scale)))
    save_ui(scale=scale)


def load_device_choice():
    try:
        key = DEVICE_FILE.read_text().strip()
    except (OSError, ValueError):       # ValueError: damaged, not text
        return None
    return key if key in DEVICES else None


def save_device_choice(dev):
    atomic_write(DEVICE_FILE, dev.key + "\n")
