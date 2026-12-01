"""The interfaces Openface Mixer supports, and finding which ones are connected. No Qt.

Every device uses the same mix model (model.py): up to 94 hardware inputs, 94 playback channels
and 94 outputs. A device says which of those channels exist at each speed mode, what they are
called, and where its engine, config files and PipeWire nodes are.
"""
import re
import struct
from pathlib import Path

from . import fireface400, fireface800, fireface802, hdspe, ucx2, ufx, ufx2, ufx3, ufxplus
from .hardware import DIGIFACE_CARD, Hardware
from .model import chan_label as digiface_chan_label, pair_label as digiface_pair_label

FIREWIRE_DEVICES = Path("/sys/bus/firewire/devices")
USB_DEVICES = Path("/sys/bus/usb/devices")
PCI_DEVICES = Path("/sys/bus/pci/devices")
RME_OUI = 0x000A35
UFX_FW_UNIT_VERSION = 0x000003
RME_USB_VENDOR = 0x2a39
# The Digiface USB product IDs with the vendor interface the kernel quirk and the engine's
# hardware mixer use (engine/digiface_usb.c). Any other Digiface ID is its Class Compliant
# firmware, which has no hardware mixer (0x3fb2 is reported for it), or a revision we don't
# know yet.
DIGIFACE_USB_PIDS = (0x3f8c, 0x3fa0)
DIGIFACE_CC_PID = 0x3fb2
UFX_INPUT_DEVICES = frozenset(("ufx", "ufxfw", "ufx2", "ufx3", "ufxplus"))


class Device:
    key = ""
    family = None            # the settings panel's kind: "latter", "former" or "hdspe"
    name = ""
    bus = ""                 # "USB", "FireWire" or "PCIe", for messages
    phones_pairs = ()        # output pairs that are headphones
    max_routes = None        # hardware mixer crosspoint limit, or None (full matrix)
    alsa_card = None         # ALSA card short name holding its settings controls (Hardware)
    meter_rms = ()           # kinds ("in", "play", "out") whose RMS level the engine reports
    meter_overs = False      # the engine reports how many full-scale samples came in a row

    @property
    def shm_name(self):
        return "openface-mixer" if self.key == "digiface" else f"openface-mixer-{self.key}"

    @property
    def service(self):
        return ("openface-mixer-engine.service" if self.key == "digiface"
                else f"openface-mixer-engine@{self.key}.service")

    @property
    def config_subdir(self):
        return "" if self.key == "digiface" else self.key

    def channels(self, kind, mode):
        raise NotImplementedError

    def all_channels(self, kind):
        """The channels of this kind the device has at any sample rate, as a set. A mix keeps
        its sends on these only (model.clear_sends_outside)."""
        return {c for mode in (1, 2, 4) for c in self.channels(kind, mode)}

    def pcm_channels(self, kind, mode):
        """The inputs ("in") or playback channels ("play") the driver streams at speed mode
        1/2/4, in the order of its PCM channels, which PipeWire's ports follow (capture_AUXn,
        playback_AUXn): the desktop sinks and sources are routed by it (sinks.py)."""
        return self.channels(kind, mode)

    def chan_label(self, kind, c, mode):
        raise NotImplementedError

    def pair_label(self, kind, c, mode):
        raise NotImplementedError

    def channel_group(self, kind, c, mode):
        """The group channel c belongs to, for the SHOW options: the standard name's prefix
        ("AD3" for "AD3 5", "AES", "AN")."""
        return self.chan_label(kind, c, mode).split()[0]

    def channel_groups(self):
        """All of the device's channel groups, in channel order."""
        groups = {}
        for kind in ("in", "out"):
            for c in self.channels(kind, 1):
                groups.setdefault(self.channel_group(kind, c, 1), None)
        return list(groups)

    def phones_pair(self, mode):
        """The pair the mixer opens on and the control room's phones; the first pair on
        interfaces without headphones."""
        return self.phones_pairs[0] if self.phones_pairs else 0

    def present(self):
        raise NotImplementedError

    def missing_hint(self):
        """Why the device may not be found, for the settings panel; "" if nothing to add."""
        return ""

    def upgrade_settings(self, st):
        """Add or complete the device's hardware settings in st (st["hw"])."""

    def device_words(self, st):
        """(configuration word, [DSP setting commands]) for the engine; (0, []) if none."""
        return 0, []

    def channel_has_settings(self, kind, c):
        """True if hardware channel c has TotalMix-style channel settings (the strip's ⚙)."""
        return False

    def channel_settings_active(self, st, kind, c):
        """True if channel c has a setting worth flagging on its strip."""
        return False

    @property
    def fx(self):
        """The interface's TotalMix FX effects (fx.Model), or None if it has none."""
        return None


class Digiface(Device):
    key = "digiface"
    name = "RME Digiface USB"
    bus = "USB"
    phones_pairs = (16,)
    max_routes = 2048
    meter_rms = ("in", "play", "out")
    alsa_card = DIGIFACE_CARD

    @staticmethod
    def _n_adat(mode):
        return 32 // mode

    def channels(self, kind, mode):
        # the two phones channels follow the ADAT block at every speed
        n = self._n_adat(mode)
        return list(range(n if kind == "in" else n + 2))

    def chan_label(self, kind, c, mode):
        return digiface_chan_label(c, self._n_adat(mode), kind != "in")

    def pair_label(self, kind, c, mode):
        return digiface_pair_label(c, self._n_adat(mode), kind != "in")

    def phones_pair(self, mode):
        return self._n_adat(mode) // 2

    def present(self):
        return Hardware.find_card(self.alsa_card) is not None

    def missing_hint(self):
        pid = find_other_digiface()
        if pid is None:
            return ""
        return (f"A Digiface with USB ID 2a39:{pid:04x} is connected. That is most likely "
                "Class Compliant mode, which has no hardware mixer, so Openface Mixer can't "
                "control it. Switch it back to the standard firmware with RME's Firmware Update "
                "Tool (Windows or macOS), then reconnect it. If it isn't in Class Compliant "
                "mode, please open a GitHub issue with this USB ID.")


class FireWireDevice(Device):
    """An RME FireWire interface; proto is its model's protocol module."""
    bus = "FireWire"
    proto = None
    unit_version = 0

    @property
    def phones_pairs(self):
        return self.proto.PHONES_PAIRS

    def channels(self, kind, mode):
        return self.proto.channels(kind, mode)

    def chan_label(self, kind, c, mode):
        return self.proto.chan_label(kind, c)

    def pair_label(self, kind, c, mode):
        return self.proto.pair_label(kind, c)

    def present(self):
        return find_firewire_unit(RME_OUI, self.unit_version) is not None

    def upgrade_settings(self, st):
        st["hw"] = self.proto.upgrade_settings(st.get("hw"))

    def channel_settings_active(self, st, kind, c):
        return self.proto.channel_settings_active(st["hw"], kind, c)

    @property
    def fx(self):
        return getattr(self.proto, "FX", None)


class Fireface802(FireWireDevice):
    key = "ff802"
    family = "latter"
    name = "RME Fireface 802"
    proto = fireface802
    unit_version = 0x000005      # SND_FF_UNIT_VERSION_802 in the kernel driver

    def device_words(self, st):
        hw = st["hw"]
        return (fireface802.config_word(hw) if fireface802.config_ready(hw) else 0,
                fireface802.commands(hw, st))

    def channel_has_settings(self, kind, c):
        return kind in ("in", "out")      # phase invert on every hardware channel

    def missing_hint(self):
        if DEVICES["ff802usb"].present():
            return ("This 802 is connected over USB. Choose “RME Fireface 802 (USB)” "
                    "under Device.")
        return ""


class ClassCompliantUSB:
    """Mixin for an interface driven over USB in Class Compliant mode: the DSP takes SysEx on
    its model-specific USB MIDI control port (engine/fireface_usb.c)."""
    bus = "USB"
    usb_card = ""
    meter_rms = ("in", "play", "out")    # the level packets carry it (oscmix, "Protocol")

    def present(self):
        card = Hardware.find_card(self.usb_card)
        return card is not None and Hardware.card_driver(card) == "USB-Audio"

    def device_words(self, st):
        return 0, self.proto.usb_commands(st["hw"], st)

    def missing_hint(self):
        return (f"Over USB the {self.name.replace('RME ', '').replace(' (USB)', '')} works on "
                "Linux only in Class Compliant mode. Switch it to Class Compliant mode (see its "
                "manual), then reconnect the USB cable.")


class Fireface802USB(ClassCompliantUSB, Fireface802):
    """The Fireface 802 over USB, in Class Compliant mode: the same DSP. Its own mix, files and
    engine."""
    key = "ff802usb"
    name = "RME Fireface 802 (USB)"
    usb_card = fireface802.USB_CARD_NAME

    def channels(self, kind, mode):
        return fireface802.usb_channels(kind, mode)

    def pcm_channels(self, kind, mode):
        return fireface802.usb_channels("play", mode)   # the same 22 channels both ways

    def missing_hint(self):
        if find_firewire_unit(RME_OUI, self.unit_version) is not None:
            return ("This 802 is connected over FireWire. Choose “RME Fireface 802” "
                    "under Device.")
        return super().missing_hint()


class FirefaceUCX2(ClassCompliantUSB, FireWireDevice):
    key = "ucx2"
    family = "latter"
    name = "RME Fireface UCX II"
    proto = ucx2
    usb_card = ucx2.USB_CARD_NAME

    def channel_has_settings(self, kind, c):
        return ucx2.channel_has_settings(kind, c)


class FirefaceUFX3(ClassCompliantUSB, FireWireDevice):
    key = "ufx3"
    family = "latter"
    name = "RME Fireface UFX III"
    proto = ufx3
    usb_card = ufx3.USB_CARD_NAME

    def channels(self, kind, mode):
        return ufx3.channels(kind, mode)

    def chan_label(self, kind, c, mode):
        return ufx3.chan_label(kind, c)

    def pair_label(self, kind, c, mode):
        return ufx3.pair_label(kind, c)

    def channel_has_settings(self, kind, c):
        return ufx3.channel_has_settings(kind, c)


class FirefaceUFX(ClassCompliantUSB, FireWireDevice):
    key = "ufx"
    family = "latter"
    name = "RME Fireface UFX"
    proto = ufx
    usb_card = ufx.USB_CARD_NAME

    def channels(self, kind, mode):
        return ufx.channels(kind, mode)

    def pcm_channels(self, kind, mode):
        return ufx.usb_channels(kind, mode)

    def chan_label(self, kind, c, mode):
        return ufx.chan_label(kind, c)

    def pair_label(self, kind, c, mode):
        return ufx.pair_label(kind, c)

    def channel_has_settings(self, kind, c):
        return ufx.channel_has_settings(kind, c)

    def missing_hint(self):
        if find_firewire_unit(RME_OUI, UFX_FW_UNIT_VERSION) is not None:
            return ("This Fireface UFX is connected over FireWire. Choose "
                    "“RME Fireface UFX (FireWire)” under Device.")
        return super().missing_hint()


class FirefaceUFXFireWire(FireWireDevice):
    key = "ufxfw"
    family = "latter"
    name = "RME Fireface UFX (FireWire)"
    proto = ufx
    unit_version = UFX_FW_UNIT_VERSION

    def channels(self, kind, mode):
        return ufx.channels("out" if kind == "play" else kind, mode)

    def device_words(self, st):
        hw = st["hw"]
        return (ufx.firewire_config_word(hw) if ufx.config_ready(hw) else 0,
                ufx.firewire_commands(hw, st))

    def channel_has_settings(self, kind, c):
        return ufx.channel_has_settings(kind, c)

    def missing_hint(self):
        if Hardware.find_card(ufx.USB_CARD_NAME) is not None:
            return ("This Fireface UFX is connected over USB. Choose “RME Fireface UFX” "
                    "under Device.")
        return ""


class FirefaceUFX2(FirefaceUFX):
    key = "ufx2"
    name = "RME Fireface UFX II"
    proto = ufx2
    usb_card = ufx2.USB_CARD_NAME

    def channels(self, kind, mode):
        return ufx2.channels(kind, mode)

    def pcm_channels(self, kind, mode):
        return ufx2.usb_channels(kind, mode)

    def chan_label(self, kind, c, mode):
        return ufx2.chan_label(kind, c)

    def pair_label(self, kind, c, mode):
        return ufx2.pair_label(kind, c)

    def channel_has_settings(self, kind, c):
        return ufx2.channel_has_settings(kind, c)

    def missing_hint(self):
        return ClassCompliantUSB.missing_hint(self)


class FirefaceUFXPlus(FirefaceUFX2):
    key = "ufxplus"
    name = "RME Fireface UFX+"
    proto = ufxplus
    usb_card = ufxplus.USB_CARD_NAME

    def channels(self, kind, mode):
        return self.proto.channels(kind, mode)

    def pcm_channels(self, kind, mode):
        return self.proto.usb_channels(kind, mode)

    def chan_label(self, kind, c, mode):
        return self.proto.chan_label(kind, c)

    def pair_label(self, kind, c, mode):
        return self.proto.pair_label(kind, c)

    def channel_has_settings(self, kind, c):
        return self.proto.channel_has_settings(kind, c)


class FormerFireface(FireWireDevice):
    """Fireface 800 and 400: write-only configuration that follows the device's status until
    the user changes a setting."""
    family = "former"

    def device_words(self, st):
        return self.proto.device_words(st["hw"])

    def channel_has_settings(self, kind, c):
        return self.proto.channel_has_settings(kind, c)


class Fireface800(FormerFireface):
    key = "ff800"
    name = "RME Fireface 800"
    proto = fireface800
    unit_version = 0x000001      # SND_FF_UNIT_VERSION_FF800 in the kernel driver


class Fireface400(FormerFireface):
    key = "ff400"
    name = "RME Fireface 400"
    proto = fireface400
    unit_version = 0x000002      # SND_FF_UNIT_VERSION_FF400 in the kernel driver


class HDSPeCard(Device):
    """An HDSPe PCIe card (hdspe.MODELS) under snd-hdspm or snd-hdspe."""
    family = "hdspe"
    bus = "PCIe"
    meter_rms = ("in", "play")     # hdspmixer shows no RMS for the outputs of these cards
    meter_overs = True

    def __init__(self, model, name):
        self.model = model
        self.key = model.key
        self.name = name
        self.alsa_card = model.card
        self.phones_pairs = model.phones_pairs

    def channels(self, kind, mode):
        return self.model.channels(kind, mode)

    def all_channels(self, kind):
        return super().all_channels(kind) | set(self.model.extension)

    def pcm_channels(self, kind, mode):
        return self.model.pcm_channels(kind, mode)

    def chan_label(self, kind, c, mode):
        return self.model.chan_label(kind, c, mode)

    def pair_label(self, kind, c, mode):
        return self.model.pair_label(kind, c, mode)

    def present(self):
        return Hardware.find_card(self.alsa_card) is not None

    def upgrade_settings(self, st):
        hw = st.get("hw") if isinstance(st.get("hw"), dict) else {}
        card = hw.get("card")
        st["hw"] = {"use_anyway": hw.get("use_anyway") is True,
                    "card": card if isinstance(card, str) else None}

    def device_words(self, st):
        """The configuration word tells the engine to drive a card its driver rule doubts; the
        commands hold the name of the card chosen among several, as a C string."""
        name = (st["hw"]["card"] or "").encode()[:31]
        name += bytes(-len(name) % 4)
        return int(st["hw"]["use_anyway"]), list(struct.unpack(f"<{len(name) // 4}I", name))

    def missing_hint(self):
        if self.key == "aio" and Hardware.find_card(hdspe.MODELS["aiopro"].card) is not None:
            return "The card in the computer is an AIO Pro: choose RME HDSPe AIO Pro as the device."
        if self.key == "aiopro" and Hardware.find_card(hdspe.MODELS["aio"].card) is not None:
            return ("There is an “RME AIO” card. If it is an AIO Pro, the kernel's snd-hdspm "
                    "driver gives it that name: install the snd-hdspe driver (see the README), "
                    "or choose RME HDSPe AIO as the device.")
        if find_pci_card(self.model.pci_revisions):
            return ("The card is in the computer, but no driver is running it. An snd-hdspe "
                    "built for an older kernel has to be built again after a kernel update; "
                    "<tt>sudo dmesg | grep -i hdsp</tt> shows what went wrong.")
        return ""


DEVICES = {d.key: d for d in (
    Digiface(), Fireface802(), Fireface802USB(), FirefaceUCX2(), FirefaceUFX(),
    FirefaceUFXFireWire(), FirefaceUFX2(), FirefaceUFX3(), FirefaceUFXPlus(),
    Fireface800(), Fireface400(),
    HDSPeCard(hdspe.MODELS["raydat"], "RME HDSPe RayDAT"),
    HDSPeCard(hdspe.MODELS["aio"], "RME HDSPe AIO"),
    HDSPeCard(hdspe.MODELS["aiopro"], "RME HDSPe AIO Pro"),
    HDSPeCard(hdspe.MODELS["aes"], "RME HDSPe AES"),
)}
DEFAULT = DEVICES["digiface"]


def group_title(group):
    """'ADAT 3' for "AD3" or "A3", 'ADAT A' for the 802's "A", ..."""
    if group in ("A", "B"):
        return f"ADAT {group}"
    m = re.fullmatch(r"AD?(\d)", group)
    if m:
        return f"ADAT {m[1]}"
    return {"AN": "Analog", "PH": "Phones", "Ph": "Phones", "SPDIF": "S/PDIF",
            "MA": "MADI"}.get(group, group)


def _read_hex(path):
    try:
        return int(path.read_text().strip(), 16)
    except (OSError, ValueError):
        return None


def find_firewire_unit(specifier_id, version, root=None):
    """Name of the FireWire node ("fw1") with a unit of this specifier and version, or None."""
    try:
        units = sorted(p for p in (root or FIREWIRE_DEVICES).iterdir()
                       if re.fullmatch(r"fw\d+\.\d+", p.name))
    except OSError:
        return None
    for u in units:
        if _read_hex(u / "specifier_id") == specifier_id and _read_hex(u / "version") == version:
            return u.name.split(".")[0]
    return None


def find_pci_card(revisions, root=PCI_DEVICES):
    """True if an RME HDSPe card with one of these PCI revisions is in the computer, with or
    without a driver."""
    try:
        devs = list(root.iterdir())
    except OSError:
        return False
    return any(_read_hex(d / "vendor") in hdspe.PCI_VENDORS
               and _read_hex(d / "device") == hdspe.PCI_DEVICE
               and _read_hex(d / "revision") in revisions for d in devs)


def usb_devices(vendor, root=USB_DEVICES):
    """[(product ID, product string)] of the USB devices from this vendor."""
    try:
        devs = sorted(p for p in root.iterdir() if (p / "idVendor").exists())
    except OSError:
        return []
    found = []
    for d in devs:
        if _read_hex(d / "idVendor") != vendor:
            continue
        pid = _read_hex(d / "idProduct")
        try:
            product = (d / "product").read_text().strip()
        except OSError:
            product = ""
        if pid is not None:
            found.append((pid, product))
    return found


def find_other_digiface(root=USB_DEVICES):
    """The product ID of a connected Digiface USB that the hardware mixer can't drive (Class
    Compliant mode), or None."""
    for pid, product in usb_devices(RME_USB_VENDOR, root):
        if pid in DIGIFACE_USB_PIDS:
            continue
        if pid == DIGIFACE_CC_PID or "digiface" in product.lower():
            return pid
    return None


def connected():
    """The keys of the devices that are connected, from /proc/asound and sysfs only: no device
    is opened, so this is cheap enough to run whenever the Device list is opened."""
    return {key for key, d in DEVICES.items() if d.present()}


def detect(saved=None):
    """The device to open: the saved choice if it is connected, else the first one connected,
    else the saved one, else the Digiface."""
    present = [d for d in DEVICES.values() if d.present()]
    if saved in DEVICES and DEVICES[saved] in present:
        return DEVICES[saved]
    if present:
        return present[0]
    return DEVICES.get(saved, DEFAULT)
