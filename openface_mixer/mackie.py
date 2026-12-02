"""Mackie Control messages used by the controller-sharing prototype."""

from .model import db2pos, pos2db

FADER_MAX = 0x3fff
FADER_COUNT = 8
DAW_FADER_COUNT = 9
PICKUP_DISTANCE = 256


def fader_message(channel, db):
    value = round(db2pos(db) * FADER_MAX)
    return [0xe0 + channel, value & 0x7f, value >> 7]


def decode_fader(message):
    if (len(message) != 3 or not 0xe0 <= message[0] < 0xe0 + DAW_FADER_COUNT
            or not 0 <= message[1] < 128 or not 0 <= message[2] < 128):
        return None
    channel = message[0] - 0xe0
    value = message[1] | (message[2] << 7)
    return channel, pos2db(value / FADER_MAX)


def fader_position(message):
    if decode_fader(message) is None:
        return None
    return message[0] - 0xe0, message[1] | (message[2] << 7)


def note_event(message):
    if len(message) != 3 or message[0] not in (0x80, 0x90):
        return None
    if not 0 <= message[1] < 128 or not 0 <= message[2] < 128:
        return None
    return message[1], message[0] == 0x90 and message[2] != 0


class FocusRouter:
    """Route one surface; no MIDI ports or mixer state are owned here."""

    def __init__(self):
        self.focus = "hardware"
        self.held = set()
        self.target = {}
        self.previous = {}
        self.picked_up = set()

    def set_focus(self, focus):
        if focus not in ("hardware", "daw"):
            raise ValueError(f"unknown focus: {focus}")
        if focus != self.focus and self.held:
            return False
        if focus != self.focus:
            self.focus = focus
            self.target.clear()
            self.previous.clear()
            self.picked_up.clear()
        return True

    def set_target(self, channel, value, keep_pickup=False):
        if not 0 <= channel < DAW_FADER_COUNT or not 0 <= value <= FADER_MAX:
            raise ValueError("invalid fader target")
        if self.target.get(channel) != value:
            self.target[channel] = value
            if not keep_pickup:
                self.previous.pop(channel, None)
                self.picked_up.discard(channel)

    def accept_fader(self, channel, value):
        target = self.target.get(channel)
        if target is None:
            return False
        previous = self.previous.get(channel)
        self.previous[channel] = value
        if channel in self.picked_up:
            return True
        if (abs(value - target) <= PICKUP_DISTANCE
                or previous is not None and (previous - target) * (value - target) <= 0):
            self.picked_up.add(channel)
            return True
        return False

    def note(self, message):
        event = note_event(message)
        if event is not None:
            note, pressed = event
            if pressed:
                self.held.add(note)
            else:
                self.held.discard(note)
        return event
