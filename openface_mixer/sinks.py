"""Desktop playback ports and hardware capture sources. No Qt.

Selected pairs are written to sinks.conf for the engine to expose as ports on one PipeWire
Audio/Sink node, linked to the selected physical interface playback channels.
"""
import re

from .model import FADER_MAX_DB, FADER_MIN_DB, N_IN, N_PLAY, db2lin, is_index, is_num

KINDS = ("sink", "source")
MAX = 32                # maximum stored legacy sink/source names
MAX_DESKTOP_PAIRS = 32  # one PipeWire sink node supports at most 64 audio channels
MAX_DESKTOP_SOURCES = 32
NAME_MAX = 60
DESC_BYTES = 95         # what the engine takes (struct pw_node_cfg's desc, without the NUL)
PREFIX = "ofm:"
SINK_NAME = "openface_mixer_playback"      # SINK_NAME in the engine: the playback sink's node


def kind_of(entry):
    """The mixer kind a sink feeds ("play") or a source records ("in")."""
    return "play" if entry["kind"] == "sink" else "in"


def channels(entry):
    return [entry["ch"], entry["ch"] + 1] if entry["stereo"] else [entry["ch"]]


def description(name):
    """What desktop audio tools show: "ofm:Music" for "Music"."""
    return name if name.startswith(PREFIX) else f"{PREFIX}{name}"


def clean_name(text):
    """A name as typed, made fit for the engine: no quotes or backslashes, no control
    characters, one space between words, and short enough."""
    name = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", re.sub(r'["\\]', "", text)).split())
    name = name[:NAME_MAX]
    while len(description(name).encode()) > DESC_BYTES:
        name = name[:-1].rstrip()
    return name


def engine_name(dev):
    """The interface as the engine names it in the playback sink ("Fireface 802 USB")."""
    return (dev.name.replace("RME ", "").replace("HDSPe ", "")
            .replace(" (USB)", " USB").replace(" (FireWire)", " FireWire"))


def default_pair(dev):
    """The playback pair the driver's first two channels feed: the playback sink's."""
    return dev.pcm_channels("play", 1)[0]


def default_list(dev):
    name = "Openface Mixer Playback" + ("" if dev.key == "digiface" else
                                        f" ({engine_name(dev)})")
    return [{"kind": "sink", "ch": default_pair(dev), "stereo": True, "name": name,
             "primary": True}]


def playback_pairs(dev, mode=1):
    """The interface's stereo playback ports as mixer-channel starts, in PipeWire order."""
    pcm = dev.pcm_channels("play", mode)
    return [pcm[i] for i in range(0, len(pcm) - 1, 2)
            if pcm[i + 1] == pcm[i] + 1]


def checked_playback_ports(channels, dev):
    """Selected stereo playback ports in device order, capped to the sink node's channel limit."""
    if isinstance(channels, int) and not isinstance(channels, bool):
        channels = [channels]   # accept the former single-selection setting
    if not isinstance(channels, list):
        return []
    selected = {ch for ch in channels if isinstance(ch, int) and not isinstance(ch, bool)}
    return [ch for ch in playback_pairs(dev) if ch in selected][:MAX_DESKTOP_PAIRS]


def capture_choices(dev):
    """Available mono channels and stereo pairs, in the driver's PCM order."""
    pcm = dev.pcm_channels("in", 1)
    mono = [(ch, False) for ch in pcm]
    stereo = [(pcm[i], True) for i in range(0, len(pcm) - 1, 2)
              if pcm[i] % 2 == 0 and pcm[i + 1] == pcm[i] + 1]
    return mono, stereo


def checked_capture_ports(ports, dev):
    """Selected capture devices in stable identity order; sources may be shared."""
    if not isinstance(ports, list):
        return []
    mono, stereo = capture_choices(dev)
    choices = set(mono + stereo)
    selected = {}
    for port in ports:
        if not isinstance(port, dict):
            continue
        ch, paired = port.get("ch"), port.get("stereo")
        if not is_index(ch, N_IN) or not isinstance(paired, bool) or (ch, paired) not in choices:
            continue
        identity = port.get("id", capture_slot(ch, paired))
        if not is_index(identity, N_IN * 2) or bool(identity % 2) != paired:
            continue
        if (identity // 2, paired) not in choices or identity in selected:
            continue
        item = {"ch": ch, "stereo": paired}
        if identity != capture_slot(ch, paired):
            item["id"] = identity
        selected[identity] = item
    order = [capture_slot(ch, paired) for ch, paired in mono + stereo]
    return [selected[identity] for identity in order if identity in selected][:MAX_DESKTOP_SOURCES]


def capture_slot(ch, stereo):
    return ch * 2 + int(stereo)


def capture_identity(port):
    return port.get("id", capture_slot(port["ch"], port["stereo"]))


def checked_capture_levels(levels):
    if not isinstance(levels, dict):
        return {}
    return {key: value for key, value in levels.items()
            if isinstance(key, str) and key.isascii() and key.isdigit()
            and len(key) <= len(str(N_IN * 2 - 1))
            and str(int(key)) == key and int(key) < N_IN * 2
            and (value is None or (is_num(value) and FADER_MIN_DB <= value <= FADER_MAX_DB))}


def capture_levels_text(dev, ports, levels):
    lines = ["# Desktop recording gains. Written by Openface Mixer."]
    for port in checked_capture_ports(ports, dev):
        slot = capture_identity(port)
        entry = {"kind": "source", **port}
        gain = db2lin(levels.get(str(slot), 0.0))
        lines.append(f"{node_name(dev, entry)} {slot} {gain:.9g}")
    return "\n".join(lines) + "\n"


def node_name(dev, entry):
    """The PipeWire node name, which the desktop remembers its choices by: it follows the
    device identity, not its current source or display name."""
    key = "" if dev.key == "digiface" else f"_{dev.key}"
    if entry["kind"] == "sink" and entry["ch"] == default_pair(dev):
        return SINK_NAME + key
    if entry["kind"] == "source":
        identity = capture_identity(entry)
        ch = identity // 2
        where = "_".join(str(c + 1) for c in channels({"ch": ch, "stereo": entry["stereo"]}))
    else:
        where = "_".join(str(c + 1) for c in channels(entry))
    return f"openface_mixer{key}_{'play' if entry['kind'] == 'sink' else 'in'}_{where}"


def pcm_map(dev, entry):
    """The entry's PCM channels at 1x, 2x and 4x speed: [(left, right)], -1 for none (the
    right of a mono source, or both where the interface lacks one of its channels)."""
    out = []
    for mode in (1, 2, 4):
        pcm = dev.pcm_channels(kind_of(entry), mode)
        chans = channels(entry)
        if all(c in pcm for c in chans):
            idx = [pcm.index(c) for c in chans]
            out.append((idx[0], idx[1] if len(idx) > 1 else -1))
        else:
            out.append((-1, -1))
    return out


def find(lst, kind, chans):
    """The index of the entry of this kind on any of these channels, or None."""
    return next((i for i, e in enumerate(lst)
                 if e["kind"] == kind and set(channels(e)) & set(chans)), None)


def checked(lst, dev):
    """st["sinks"] as read from a file. Not a list: the default. An entry that is damaged, on
    channels the interface never has, or on a channel an earlier one has is left out."""
    if not isinstance(lst, list):
        return default_list(dev)
    out = []
    for e in lst:
        if not isinstance(e, dict) or len(out) == MAX:
            continue
        kind, ch, stereo = e.get("kind"), e.get("ch"), e.get("stereo")
        name = clean_name(e["name"]) if isinstance(e.get("name"), str) else ""
        n = N_PLAY if kind == "sink" else N_IN
        if (kind not in KINDS or not isinstance(stereo, bool) or not name
                or (kind == "sink" and not stereo) or not is_index(ch, n)
                or (stereo and (ch % 2 or ch + 1 >= n))):
            continue
        is_primary = kind == "sink" and ch == default_pair(dev)
        entry = {"kind": kind, "ch": ch, "stereo": stereo, "name": name}
        if is_primary:
            entry["primary"] = True
        if pcm_map(dev, entry) == [(-1, -1)] * 3 or find(out, kind, channels(entry)) is not None:
            continue
        out.append(entry)
    return out


def file_text(lst, dev, playback_ports=None, capture_ports=None):
    """Port definitions for the desktop sink and capture sources."""
    playback_ports = checked_playback_ports(playback_ports, dev)
    configured = {e["ch"]: e for e in checked(lst, dev) if e["kind"] == "sink"}
    lines = ["# The desktop sinks and sources of Openface Mixer's engine. Written by the app:"
             " change them there."]
    for ch in playback_ports:
        e = configured.get(ch)
        if e is None:
            label = dev.pair_label("play", ch, 1)
            e = {"kind": "sink", "ch": ch, "stereo": True,
                 "name": "Openface Mixer Playback" if ch == default_pair(dev) else label}
        pcm = " ".join(f"{a} {b}" for a, b in pcm_map(dev, e))
        lines.append(f"sink-unlinked {node_name(dev, e)} {pcm} {description(e['name'])}")
    for port in checked_capture_ports(capture_ports, dev):
        identity, stereo = capture_identity(port), port["stereo"]
        ch = identity // 2
        label = dev.pair_label("in", ch, 1) if stereo else dev.chan_label("in", ch, 1)
        e = {"kind": "source", **port, "name": clean_name(
            f"{engine_name(dev)} Input {label}")}
        pcm = " ".join(f"{a} {b}" for a, b in pcm_map(dev, e))
        lines.append(f"source {node_name(dev, e)} {pcm} {description(e['name'])}")
    return "\n".join(lines) + "\n"
