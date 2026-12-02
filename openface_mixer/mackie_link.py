"""Opt-in Mackie Control bridge between a surface, Openface, and a DAW."""

import os

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QCheckBox, QComboBox, QGridLayout, QLabel, QPushButton

from . import mackie
from .theme import Section


class MackiePanel(Section):
    def __init__(self, hardware_values, move_hardware, parent=None):
        super().__init__("MACKIE CONTROL", parent)
        self.hardware_values = hardware_values
        self.move_hardware = move_hardware
        self.router = mackie.FocusRouter()
        self.midi_errors = (RuntimeError, OSError)
        self.ports = {}
        self.sent_hardware = {}
        self.pending_daw = {}
        self.hardware_binding = {}
        self.blocked_hardware = set()
        self.moving_hardware = False
        self.timer = QTimer(self, interval=10, timeout=self.poll)
        layout = QGridLayout(self)
        self.enabled = QCheckBox("Enable controller sharing")
        self.enabled.toggled.connect(self.enable)
        layout.addWidget(self.enabled, 0, 0, 1, 2)
        self.focus = QComboBox()
        self.focus.addItem("Hardware mixer", "hardware")
        self.focus.addItem("DAW", "daw")
        self.focus.setEnabled(False)
        self.focus.activated.connect(self.change_focus)
        layout.addWidget(self.focus, 1, 0)
        self.refresh = QPushButton("Refresh hardware faders")
        self.refresh.setEnabled(False)
        self.refresh.clicked.connect(lambda: self.sync_hardware(force=True))
        layout.addWidget(self.refresh, 1, 1)
        self.status = QLabel("Off")
        self.status.setWordWrap(True)
        layout.addWidget(self.status, 2, 0, 1, 2)

    def enable(self, enabled):
        if not enabled:
            self.stop()
            return
        try:
            import rtmidi
        except ImportError:
            self.fail("Install python-rtmidi to enable controller sharing")
            return
        self.midi_errors = (rtmidi.RtMidiError, RuntimeError, OSError)
        try:
            for name, cls in (("surface_in", rtmidi.MidiIn), ("surface_out", rtmidi.MidiOut),
                              ("daw_in", rtmidi.MidiIn), ("daw_out", rtmidi.MidiOut)):
                port = cls(rtmidi.API_LINUX_ALSA, f"Openface Mackie {os.getpid()}")
                self.ports[name] = port
                if isinstance(port, rtmidi.MidiIn):
                    port.ignore_types(sysex=False, timing=False, active_sense=False)
                port.open_virtual_port("Openface " + name.replace("_", " "))
        except (rtmidi.RtMidiError, OSError) as exc:
            self.fail(f"MIDI ports could not be opened: {exc}")
            return
        self.focus.setEnabled(True)
        self.refresh.setEnabled(True)
        self.status.setText("Ports open; connect a surface and DAW. Connections are not verified.")
        self.timer.start()
        self.sync_hardware(force=True)

    def fail(self, message):
        self.stop()
        self.enabled.blockSignals(True)
        self.enabled.setChecked(False)
        self.enabled.blockSignals(False)
        self.status.setText(message)

    def stop(self):
        self.timer.stop()
        error = None
        if self.router.focus == "daw" and "daw_out" in self.ports:
            for note in self.router.held:
                try:
                    self.ports["daw_out"].send_message([0x90, note, 0])
                except self.midi_errors as exc:
                    error = f"Could not release DAW button: {exc}"
        for port in self.ports.values():
            port.delete()
        self.ports.clear()
        self.router = mackie.FocusRouter()
        self.sent_hardware.clear()
        self.pending_daw.clear()
        self.hardware_binding.clear()
        self.blocked_hardware.clear()
        self.focus.blockSignals(True)
        self.focus.setCurrentIndex(0)
        self.focus.blockSignals(False)
        self.focus.setEnabled(False)
        self.refresh.setEnabled(False)
        self.status.setText(error or "Off")

    def change_focus(self, _index):
        wanted = self.focus.currentData()
        if not self.router.set_focus(wanted):
            self.focus.setCurrentIndex(self.focus.findData(self.router.focus))
            self.status.setText("Release all surface buttons and faders before switching focus.")
            return
        self.sent_hardware.clear()
        self.pending_daw.clear()
        self.hardware_binding.clear()
        self.blocked_hardware.clear()
        if wanted == "hardware":
            self.status.setText("Hardware focus; playback sends follow the selected submix.")
            self.sync_hardware(force=True)
        else:
            self.status.setText("DAW focus; faders wait for current DAW feedback before pickup.")

    def send(self, port, message):
        try:
            self.ports[port].send_message(message)
            return True
        except self.midi_errors as exc:
            self.fail(f"MIDI send failed: {exc}")
            return False

    def sync_hardware(self, force=False):
        if not self.ports or self.router.focus != "hardware":
            return
        values = self.hardware_values()[:mackie.FADER_COUNT]
        for channel in set(self.router.target) - set(range(len(values))):
            self.router.target.pop(channel)
            self.router.previous.pop(channel, None)
            self.router.picked_up.discard(channel)
            self.sent_hardware.pop(channel, None)
            self.hardware_binding.pop(channel, None)
            if 0x68 + channel in self.router.held:
                self.blocked_hardware.add(channel)
        for channel, (binding, db) in enumerate(values):
            if self.hardware_binding.get(channel) != binding:
                self.hardware_binding[channel] = binding
                self.router.target.pop(channel, None)
                self.router.previous.pop(channel, None)
                self.router.picked_up.discard(channel)
                self.sent_hardware.pop(channel, None)
                if 0x68 + channel in self.router.held:
                    self.blocked_hardware.add(channel)
            if channel in self.blocked_hardware:
                continue
            message = mackie.fader_message(channel, db)
            _, value = mackie.fader_position(message)
            self.router.set_target(channel, value, keep_pickup=self.moving_hardware)
            if 0x68 + channel in self.router.held:
                continue
            if force or self.sent_hardware.get(channel) != value:
                if not self.send("surface_out", message):
                    return
                self.sent_hardware[channel] = value

    def poll(self):
        for name in ("surface_in", "daw_in"):
            for _ in range(256):
                if name not in self.ports:
                    return
                try:
                    item = self.ports[name].get_message()
                except self.midi_errors as exc:
                    self.fail(f"MIDI receive failed: {exc}")
                    return
                if item is None:
                    break
                message, _delta = item
                if name == "surface_in":
                    self.surface_message(message)
                else:
                    self.daw_message(message)
        self.sync_hardware()

    def surface_message(self, message):
        event = self.router.note(message)
        fader = mackie.fader_position(message)
        if self.router.focus == "daw":
            if (fader is None or (self.router.accept_fader(*fader)
                                  and abs(fader[1] - self.router.target[fader[0]]) > 1)):
                self.send("daw_out", message)
            if event is not None and not event[1] and 0x68 <= event[0] <= 0x70:
                pending = self.pending_daw.pop(event[0] - 0x68, None)
                if pending is not None and self.ports:
                    self.send("surface_out", pending)
            return
        if event is not None and not event[1] and 0x68 <= event[0] < 0x70:
            self.blocked_hardware.discard(event[0] - 0x68)
            self.sync_hardware(force=True)
        if fader is not None:
            self.sync_hardware()
        if (fader is not None and self.router.accept_fader(*fader)
                and abs(fader[1] - self.router.target[fader[0]]) > 1):
            self.moving_hardware = True
            try:
                self.move_hardware(fader[0], mackie.decode_fader(message)[1])
                self.sync_hardware()
            finally:
                self.moving_hardware = False

    def daw_message(self, message):
        if self.router.focus != "daw":
            return
        fader = mackie.fader_position(message)
        if fader is not None:
            channel, value = fader
            previous = self.router.previous.get(channel)
            keep = previous is not None and abs(previous - value) <= mackie.PICKUP_DISTANCE
            self.router.set_target(channel, value, keep_pickup=keep)
            if 0x68 + channel in self.router.held:
                self.pending_daw[channel] = message
                return
        self.send("surface_out", message)
