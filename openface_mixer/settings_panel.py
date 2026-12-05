"""Right-hand panel: device choice, the device's clock/port settings, card profile and hardware
mixer status."""
import html
import threading

from PySide6.QtCore import QEasingCurve, QEvent, QPropertyAnimation, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QScrollArea,
    QSizePolicy, QSpinBox, QToolButton, QVBoxLayout, QWidget,
)

from . import hdspe, sinks, theme, updater
from .config import PEAK_HOLDS, UI_SCALES, load_meter_prefs, load_update_prefs, save_ui
from .devices import DEVICES, UFX_INPUT_DEVICES, connected, group_title
from .hardware import (
    FORCE_QUANTUM, FORCE_RATE, PW_QUANTA, PW_RATES, Hardware, pw_clock, set_card_profile,
    set_pw_clock,
)
from .model import CONTROL_ROOM_VIEW, N_SLOTS
from .theme import SANS, Section, caption_html, font, key_label, px

# Every keyboard shortcut, by where it works: (where, ((keys, what they do), ...)). The list at
# the bottom of the sidebar shows them, and README.md has the same list under "Keyboard
# shortcuts" (tests/test_layout.py holds the two together). The Effects groups are for devices
# with TotalMix FX.
SHORTCUTS = (
    ("Window", (
        ("Ctrl+,", "Show or hide settings"),
        ("Ctrl+1, Ctrl+2", "Mixer, Matrix"),
        ("Tab, Shift+Tab", "Next, previous control"),
        ("Esc", "Cancel Store or typing"),
        ("Ctrl+Q", "Quit"),
    )),
    ("Row title", (
        ("Space, Enter", "Fold or unfold the row"),
    )),
    ("Fader", (
        ("Up, Down", "1 dB (Ctrl: 0.5 dB)"),
        ("Page Up / Down", "6 dB"),
        ("Home", "0 dB"),
        ("End", "Off (-∞)"),
        ("Enter", "Type a level"),
    )),
    ("Pan knob", (
        ("Left, Right", "Pan"),
        ("Home", "Centre"),
    )),
    ("Matrix", (
        ("Arrow keys", "Move the selection"),
        ("Enter", "Type a level"),
        ("Delete", "Clear the cell"),
    )),
    ("Effects", (
        ("Ctrl+E", "Reverb and Echo"),
        ("Esc, Ctrl+W", "Close a panel"),
    )),
    ("Effects knob", (
        ("Arrow keys", "Turn (Shift: fine)"),
        ("Page Up / Down", "Ten steps"),
        ("Home", "Default value"),
        ("Enter", "Type a value"),
    )),
)

UDEV_RULES = {"digiface": "70-rme-digiface.rules", "ff802": "70-rme-fireface.rules",
              "ff800": "70-rme-fireface.rules", "ff400": "70-rme-fireface.rules"}


def udev_rule_hint(dev):
    if dev.key not in UDEV_RULES:     # plain ALSA devices (PCIe cards, USB MIDI)
        return ("Openface Mixer opens the device's ALSA devices in /dev/snd. "
                "Make sure your user may use audio devices (the <tt>audio</tt> group, or a "
                "local login session).")
    rule = UDEV_RULES[dev.key]
    if updater.packaged():
        return (f"Openface Mixer needs write access to the {dev.name}'s {dev.bus} device. The "
                "package installed the udev rule for it. Reconnect the interface, or restart "
                "the computer, so the rule applies.")
    return (f"Openface Mixer needs write access to the {dev.name}'s {dev.bus} device. Install "
            f"the udev rule once:<br><tt>sudo install -m644 packaging/{rule} "
            "/etc/udev/rules.d/</tt><br>"
            "<tt>sudo udevadm control --reload &amp;&amp; sudo udevadm trigger</tt>")


# a status light is cyan when on (active, locked, linked), red when something needs attention
# and grey when off or not known yet
CYAN, RED, OFF = theme.CYAN.name(), theme.RED.name(), theme.MUTED


def light(color, text=""):
    """A status value: a dot in the state's colour, then the words (the state never depends
    on telling the colours apart)."""
    return f"<span style='color:{color}'>●</span>" + (text and f"&nbsp;{text}")


def desktop_audio_status(dev, st, status):
    """Status and per-selection hardware links, not application connections."""
    entries = []
    for endpoint in st.get("desktop_endpoints") or []:
        if not endpoint["enabled"]:
            continue
        for port in endpoint.get("inputs", []):
            ch, stereo = port["ch"], port["stereo"]
            name = dev.pair_label("in", ch, 1) if stereo else dev.chan_label("in", ch, 1)
            original = sinks.capture_identity(port) // 2
            if original != ch:
                identity = (dev.pair_label("in", original, 1) if stereo
                            else dev.chan_label("in", original, 1))
                name += f" (device {identity})"
            entries.append(("Input", f"{endpoint['name']}: {name}",
                            "desktop_capture_links", sinks.capture_identity(port)))
        if endpoint["enabled"]:
            for ch in endpoint["pairs"]:
                pcm = dev.pcm_channels("play", 1).index(ch)
                entries.append(("Output", f"{endpoint['name']}: {dev.pair_label('play', ch, 1)}",
                                "desktop_play_links", pcm // 2))
    if not entries:
        return light(OFF, "None selected"), "No Desktop Audio hardware ports selected."

    known = bool(status and status["processing"] and status.get("pipewire") and
                 "desktop_play_links" in status and "desktop_capture_links" in status)
    lines, linked = [], 0
    for kind, name, key, bit in entries:
        is_linked = known and bool(status[key][bit // 32] & (1 << (bit % 32)))
        linked += is_linked
        lines.append(f"{kind}: {name} — {'Linked' if is_linked else 'Not linked' if known else 'Unknown'}")
    if not status:
        value = light(RED, "Engine stopped")
    elif not status["processing"]:
        value = light(RED, "Engine not responding")
    elif not status.get("pipewire"):
        value = light(RED, "PipeWire unavailable")
    elif not known:
        value = light(OFF, "Link status unavailable")
    elif linked == len(entries):
        value = light(CYAN, "Linked")
    else:
        value = light(RED, f"{linked} of {len(entries)} linked")
    return value, "Desktop Audio hardware links:\n" + "\n".join(lines)


class DesktopEndpointEditor(QDialog):
    """Create or edit one named duplex desktop device."""

    def __init__(self, dev, endpoints, endpoint=None, parent=None):
        super().__init__(parent)
        self.dev = dev
        self.original = endpoint
        self._endpoints = endpoints
        self.setWindowTitle("Desktop Audio device")
        layout = QVBoxLayout(self)
        form = QGridLayout()
        form.addWidget(QLabel("Device name"), 0, 0)
        self.name = QLineEdit(endpoint["name"] if endpoint else "")
        self.name.setPlaceholderText("Studio A")
        form.addWidget(self.name, 0, 1)
        form.addWidget(QLabel("Layout"), 1, 0)
        self.layout_combo = QComboBox()
        for title, (code, _pairs) in sinks.LAYOUTS.items():
            self.layout_combo.addItem(title, code)
        self.layout_combo.setCurrentIndex(
            max(0, self.layout_combo.findData(endpoint["layout"] if endpoint else "stereo")))
        form.addWidget(self.layout_combo, 1, 1)
        layout.addLayout(form)
        self.pairs_grid = QGridLayout()
        layout.addLayout(self.pairs_grid)
        input_row = QHBoxLayout()
        input_row.addWidget(QLabel("Hardware inputs"))
        self.input_menu = QMenu(self)
        self.input_none_action = QAction("None", self)
        self.input_none_action.triggered.connect(self._inputs_none)
        self.input_menu.addAction(self.input_none_action)
        selected = {(port["ch"], port["stereo"])
                    for port in (endpoint or {}).get("inputs", [])}
        self.input_actions = {}
        self.selected_inputs = set(selected)
        for title, choices in zip(("Mono", "Stereo"), sinks.capture_choices(dev)):
            menu = self.input_menu.addMenu(title)
            for ch, stereo in choices:
                label = (dev.pair_label("in", ch, 1) if stereo else
                         dev.chan_label("in", ch, 1))
                action = QAction(label, self)
                action.setCheckable(True)
                action.setChecked((ch, stereo) in selected)
                action.toggled.connect(
                    lambda on, ch=ch, stereo=stereo: self._input_toggled(ch, stereo, on))
                menu.addAction(action)
                self.input_actions[(ch, stereo)] = action
        self.input_btn = QToolButton()
        self.input_btn.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.input_btn.setPopupMode(QToolButton.InstantPopup)
        self.input_btn.setMenu(self.input_menu)
        input_row.addWidget(self.input_btn, 1)
        layout.addLayout(input_row)
        self._refresh_inputs()
        self.layout_combo.currentIndexChanged.connect(self._build_pairs)
        self._build_pairs()
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(440, 220)

    def _input_toggled(self, ch, stereo, checked):
        choice = (ch, stereo)
        if checked:
            self.selected_inputs.add(choice)
        else:
            self.selected_inputs.discard(choice)
        self._refresh_inputs()

    def _inputs_none(self):
        self.selected_inputs.clear()
        for action in self.input_actions.values():
            action.blockSignals(True)
            action.setChecked(False)
            action.blockSignals(False)
        self._refresh_inputs()

    def _refresh_inputs(self):
        labels = [self.input_actions[choice].text() for choice in self.input_actions
                  if choice in self.selected_inputs]
        self.input_btn.setText(", ".join(labels) if labels else "None")

    def _build_pairs(self):
        while self.pairs_grid.count():
            item = self.pairs_grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        code = self.layout_combo.currentData()
        pair_count = next(count for _name, (value, count) in sinks.LAYOUTS.items()
                          if value == code)
        assigned = {ch for other in self._endpoints
                    if other is not self.original and other["enabled"] for ch in other["pairs"]}
        old_pairs = self.original["pairs"] if self.original else []
        options = [ch for ch in sinks.playback_pairs(self.dev)
                   if ch not in assigned or ch in old_pairs]
        selected = set()
        self.pair_combos = []
        for index in range(pair_count):
            combo = QComboBox()
            for ch in options:
                combo.addItem(self.dev.pair_label("play", ch, 1), ch)
            preferred = old_pairs[index] if index < len(old_pairs) else None
            if (preferred is not None and combo.findData(preferred) >= 0
                    and preferred not in selected):
                combo.setCurrentIndex(combo.findData(preferred))
            else:
                available = next((i for i in range(combo.count())
                                  if combo.itemData(i) not in selected), None)
                if available is not None:
                    combo.setCurrentIndex(available)
            if combo.currentData() is not None:
                selected.add(combo.currentData())
            self.pairs_grid.addWidget(
                QLabel(sinks.LAYOUT_PAIR_LABELS[code][index]), index, 0)
            self.pairs_grid.addWidget(combo, index, 1)
            self.pair_combos.append(combo)

    def endpoint(self):
        name = sinks.clean_name(self.name.text())
        pairs = [combo.currentData() for combo in self.pair_combos]
        if (not name or any(ch is None for ch in pairs) or len(set(pairs)) != len(pairs)):
            QMessageBox.warning(self, "Desktop playback device",
                                "Enter a name and choose a different available pair for each "
                                "speaker pair.")
            return None
        identity = self.original["id"] if self.original else sinks.new_endpoint(
            name, self.layout_combo.currentData(), pairs)["id"]
        inputs = [{"ch": ch, "stereo": stereo}
                  for ch, stereo in sinks.capture_choices(self.dev)[0] +
                  sinks.capture_choices(self.dev)[1] if (ch, stereo) in self.selected_inputs]
        if sum(2 if port["stereo"] else 1 for port in inputs) > sinks.MAX_CAPTURE_CHANNELS:
            QMessageBox.warning(self, "Desktop Audio device",
                                f"Select at most {sinks.MAX_CAPTURE_CHANNELS} input channels "
                                "per device "
                                "(each stereo input counts as two).")
            return None
        return {"id": identity, "name": name, "layout": self.layout_combo.currentData(),
                "pairs": pairs, "enabled": self.original["enabled"] if self.original else True,
                "inputs": inputs}

    def accept(self):
        self.result_endpoint = self.endpoint()
        if self.result_endpoint is not None:
            super().accept()


class DesktopEndpointsDialog(QDialog):
    """Manage named duplex desktop devices; unchecked entries remain inactive."""

    def __init__(self, dev, endpoints, parent=None):
        super().__init__(parent)
        self.dev = dev
        self.endpoints = [dict(endpoint, pairs=list(endpoint["pairs"])) for endpoint in endpoints]
        self.setWindowTitle("Desktop Audio devices")
        layout = QVBoxLayout(self)
        self.items = QListWidget()
        self.items.itemChanged.connect(self._enabled_changed)
        layout.addWidget(self.items)
        row = QHBoxLayout()
        self.add_btn = QPushButton("Add")
        self.edit_btn = QPushButton("Edit")
        self.remove_btn = QPushButton("Remove")
        self.none_btn = QPushButton("Disable all")
        for button in (self.add_btn, self.edit_btn, self.remove_btn, self.none_btn):
            row.addWidget(button)
        layout.addLayout(row)
        self.add_btn.clicked.connect(self._add)
        self.edit_btn.clicked.connect(self._edit)
        self.remove_btn.clicked.connect(self._remove)
        self.none_btn.clicked.connect(self._disable_all)
        self.items.currentRowChanged.connect(self._selection_changed)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._refresh()
        self.resize(560, 300)

    def _refresh(self, selected=0):
        self.items.blockSignals(True)
        self.items.clear()
        for endpoint in self.endpoints:
            output = ", ".join(self.dev.pair_label("play", ch, 1)
                               for ch in endpoint["pairs"])
            inputs = ", ".join(
                self.dev.pair_label("in", port["ch"], 1) if port["stereo"] else
                self.dev.chan_label("in", port["ch"], 1)
                for port in endpoint.get("inputs", []))
            detail = (f"Out: {output or 'None'} · In: {inputs or 'None'}")
            item = QListWidgetItem(f"{endpoint['name']} — {detail}")
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable |
                          Qt.ItemIsEnabled)
            item.setCheckState(Qt.Checked if endpoint["enabled"] else Qt.Unchecked)
            self.items.addItem(item)
        if self.items.count():
            self.items.setCurrentRow(min(max(0, selected), self.items.count() - 1))
        self.items.blockSignals(False)
        self._selection_changed(self.items.currentRow())

    def _enabled_changed(self, item):
        index = self.items.row(item)
        if index >= 0:
            self.endpoints[index]["enabled"] = item.checkState() == Qt.Checked

    def _selection_changed(self, index):
        selected = 0 <= index < len(self.endpoints)
        self.edit_btn.setEnabled(selected)
        self.remove_btn.setEnabled(selected)
        self.add_btn.setEnabled(len(self.endpoints) < sinks.MAX_DESKTOP_ENDPOINTS)

    def _editor(self, endpoint=None):
        editor = DesktopEndpointEditor(self.dev, self.endpoints, endpoint, self)
        return editor

    def _add(self):
        editor = self._editor()
        if editor.exec() == QDialog.Accepted:
            self.endpoints.append(editor.result_endpoint)
            self._refresh(len(self.endpoints) - 1)

    def _edit(self):
        index = self.items.currentRow()
        if not 0 <= index < len(self.endpoints):
            return
        editor = self._editor(self.endpoints[index])
        if editor.exec() == QDialog.Accepted:
            self.endpoints[index] = editor.result_endpoint
            self._refresh(index)

    def _remove(self):
        index = self.items.currentRow()
        if 0 <= index < len(self.endpoints):
            self.endpoints.pop(index)
            self._refresh(index)

    def _disable_all(self):
        for endpoint in self.endpoints:
            endpoint["enabled"] = False
        self._refresh()

    def accept(self):
        checked = sinks.checked_endpoints(self.endpoints, self.dev)
        if len(checked) != len(self.endpoints):
            QMessageBox.warning(
                self, "Desktop Audio devices",
                "Each enabled device must use available hardware output pairs that are not "
                "assigned to another enabled device.")
            return
        self.endpoints = checked
        super().accept()


def hw_color(state):
    """The light of an engine hardware state (engine.HW_STATES), here and in the top bar."""
    return {"active": CYAN, "starting": OFF}.get(state, RED)


def hw_state(dev, state):
    """(short value for the Hardware mixer row, what to do about it or "")."""
    text, note = hw_words(dev, state)
    return light(hw_color(state), text), note


def hw_words(dev, state):
    """(the words of the Hardware mixer row, what to do about it or "")."""
    short = dev.name.replace("RME ", "")
    hint = dev.missing_hint() if state == "no-device" else ""
    return {
        "starting": ("Connecting…", ""),
        "no-device": ("Not found", f"{short} not found on {dev.bus}."
                      + (hint and f"<br>{hint}")),
        "no-access": ("No permission",
                      f"No permission to open the {short}.<br>" + udev_rule_hint(dev)),
        "busy": ("In use",
                 f"The {short} driver refuses mixer changes while playback and recording are "
                 "open in two different programs. Let one program (PipeWire or JACK) use both."
                 if dev.bus == "PCIe" else
                 f"The {short} mixer interface is in use by another program."),
        "active": ("Active", ""),
        "no-nodes": ("Active, routes full",
                     f"This mix needs more than {dev.max_routes} routes; some sends are "
                     "missing."),
        "error": (f"{dev.bus} error", f"{dev.bus} error talking to the {short}; retrying."),
        "wrong-driver": ("Check driver",
                         f"This {short} looks like a card from 2022 on. Those need the snd-hdspe "
                         "driver, and this one runs on snd-hdspm, so the mixer is left alone. "
                         "Install snd-hdspe and blacklist snd-hdspm (see the README), or choose "
                         "Use anyway if the card works for you as it is."),
        "no-reply": ("Connected, no reply from the DSP",
                     f"The {short} is connected but has not answered, so changes may not "
                     "reach it."),
    }.get(state, (state, ""))


def read_failure(hw, short):
    """(short text, tooltip) for the Sample rate row when the card's settings can't be shown
    (hw: the Hardware after a read() that gave nothing usable)."""
    if hw.card is None:
        return f"{short} not found", ""
    if hw.error == "missing":
        return "amixer is not installed", "Install the alsa-utils package."
    if hw.error == "timeout":
        return "amixer did not answer", ""
    return "Can't read settings", hw.error or "The card's ALSA controls are not the expected ones."


def write_failure(why, dev, tool="amixer"):
    """The toast for a setting tool could not change (why: hardware.run()'s answer)."""
    if why == "missing":
        why = f"{tool} is not installed"
    elif why == "timeout":
        why = f"{tool} did not answer"
    elif tool == "pw-metadata" and "connect" in why:
        why = "PipeWire is not running"
    elif dev.family == "hdspe" and "busy" in why:
        why = "the driver is busy while playback and recording are open in two programs"
    else:   # "amixer: Control hw:1 element write error: Device or resource busy": the reason
        why = why.rsplit(": ", 1)[-1]
    return f"Not changed: {why}"


def ask(parent, title, text, action):
    """A question with a button named for what it does and Cancel (the safe default), instead
    of Yes / No."""
    box = QMessageBox(QMessageBox.Question, title, text, parent=parent)
    go = box.addButton(action, QMessageBox.AcceptRole)
    box.setDefaultButton(box.addButton(QMessageBox.Cancel))
    box.exec()
    return box.clickedButton() is go


class Led(QLabel):
    """Lock state: lit when locked or in sync, grey when not; the word says which."""

    def set_state(self, s):
        self.setText(light(CYAN if s in ("Lock", "Sync") else OFF, s or "—"))


class SyncLight(QLabel):
    """A small light beside a clock source combo: green while the interface actually runs
    from the chosen source, grey while it does not (or the state is unknown). The tooltip
    names the current source; item is the combo's entry for it where the two differ."""
    ON = "#56e39f"

    def __init__(self, combo, parent=None):
        super().__init__(parent)
        self.combo = combo
        self.current = self.item = None
        self.setFont(font(SANS, 9))
        combo.currentIndexChanged.connect(lambda _i: self.refresh())
        self.refresh()

    def set_current(self, source, item=None):
        self.current, self.item = source, item or source
        self.refresh()

    def refresh(self):
        on = self.current not in (None, "—") and self.item == self.combo.currentText()
        self.setText(light(self.ON if on else OFF))
        self.setToolTip(("Running from this source" if on else
                         f"Running from: {self.current}") if self.current else
                        "Current source unknown")


class SidebarHead(QWidget):
    """The Settings window's own title row: a double click fills the display's height."""
    double_clicked = Signal()

    def mouseDoubleClickEvent(self, e):
        self.double_clicked.emit()


class Sidebar(QFrame):
    """The settings panel beside the mixer. Docked, it is a frameless slide-out flush with the
    mixer's window; a double click on its header makes it a separate window of the display's
    height, and another docks it again."""
    closed = Signal()
    WIDTH = 268
    SLIDE_MS = 160

    def __init__(self, panel, parent=None):
        super().__init__(parent, Qt.Tool | Qt.FramelessWindowHint)
        self.setObjectName("sidebar")
        self.setWindowTitle("Settings")
        self.full_width = px(self.WIDTH) + px(8)     # room for the scroll bar
        self.setMaximumWidth(self.full_width)
        self.setMinimumWidth(0)
        self.resize(self.full_width, self.height())
        self._docked = True
        self._shown_once = False   # map at full width before allowing slide animations
        self._slide = QPropertyAnimation(self, b"geometry", self)
        self._slide.setDuration(self.SLIDE_MS)
        self._slide.setEasingCurve(QEasingCurve.OutCubic)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head_bar = SidebarHead()
        head_bar.double_clicked.connect(self.toggle_docked)
        head = QHBoxLayout(head_bar)
        head.setContentsMargins(px(14), px(12), px(8), px(10))
        title = QLabel(caption_html("Settings", QColor("white")))
        head.addWidget(title, 1)
        close = QToolButton()
        close.setText("×")
        close.setObjectName("sidebarclose")
        close.setCursor(Qt.PointingHandCursor)
        close.setToolTip("Hide settings (Ctrl+,)")
        close.clicked.connect(self.closed.emit)
        head.addWidget(close)
        lay.addWidget(head_bar)
        # the panel scrolls instead of squashing its sections when the window is short
        scroll = QScrollArea()
        scroll.setWidget(panel)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lay.addWidget(scroll, 1)
        # the shortcut list opens at the very bottom: scroll down to it once it is laid out
        panel.keys_box.fold_changed.connect(lambda folded: not folded and QTimer.singleShot(
            0, lambda: scroll.ensureWidgetVisible(panel.keys_list, 0, px(8))))
        self._open = True

    def is_open(self):
        return self._open

    def is_docked(self):
        return self._docked

    def set_open(self, on, animate=True):
        if on == self._open:
            return
        self._open = on
        if on and self.parentWidget().isVisible():
            self.show_next_to_parent()
        else:
            self._slide.stop()
            self.hide()

    def _set_flags(self, flags):
        self._slide.stop()
        self.setWindowFlags(flags)
        self.setMinimumWidth(0)
        self.setMaximumWidth(self.full_width)

    def toggle_docked(self):
        if self._docked:
            self.undock()
        else:
            self.show_next_to_parent(animate=False)

    def undock(self):
        """A separate window, as tall as the display, where it was."""
        x = self.x()
        self._docked = False
        self._set_flags(Qt.Tool)
        self.resize(self.full_width, self.height())
        self.show()
        screen = self.screen().availableGeometry()
        self.move(x, screen.top())      # x() and y() are the frame's, so move(), not setGeometry()
        frame_height = self.frameGeometry().height() - self.height()
        if frame_height <= 0:
            # The window manager may not have supplied this window's frame yet.
            parent = self.parentWidget()
            frame_height = max(0, parent.frameGeometry().height() - parent.height())
        self.resize(self.full_width, max(1, screen.height() - frame_height))
        extra = self.frameGeometry().height() - screen.height()     # the title bar and borders
        if extra > 0:
            self.resize(self.full_width, self.height() - extra)

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.WindowStateChange and self.isMaximized():
            self.showNormal()       # a maximize fills the height only; the width stays
            if self._docked:
                self.undock()

    def dock_rect(self):
        """Where the docked window sits: beside the mixer's frame, as tall as it."""
        parent = self.parentWidget()
        screen = parent.screen().availableGeometry()
        frame = parent.frameGeometry()
        height = min(frame.height(), screen.height())
        x = frame.right() + 1
        if x + self.full_width > screen.right() + 1:
            x = frame.left() - self.full_width
        x = max(screen.left(), min(x, screen.right() + 1 - self.full_width))
        y = max(screen.top(), min(frame.top(), screen.bottom() + 1 - height))
        return QRect(x, y, self.full_width, height)

    def show_next_to_parent(self, animate=True):
        rect = self.dock_rect()
        animate = animate and self._shown_once
        self._shown_once = True
        if not self._docked or not self.windowFlags() & Qt.FramelessWindowHint:
            self._docked = True
            self._set_flags(Qt.Tool | Qt.FramelessWindowHint)
            animate = False
        self._slide.stop()
        if animate and not self.isVisible():
            on_left = rect.left() < self.parentWidget().frameGeometry().left()
            edge = rect.right() + 1 if on_left else rect.left()     # grows out of the mixer's edge
            self.setGeometry(QRect(edge, rect.y(), 0, rect.height()))
            self.show()
            self._slide.setStartValue(self.geometry())
            self._slide.setEndValue(rect)
            self._slide.start()
        else:
            self.setGeometry(rect)
            self.show()

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)


class ClickOnlyComboBox(QComboBox):
    """A settings list changes only when its popup is clicked."""

    def wheelEvent(self, e):
        e.ignore()


class ClickOnlySpinBox(QSpinBox):
    """A settings value changes only by clicking its arrows or typing."""

    def wheelEvent(self, e):
        e.ignore()


class WideList(ClickOnlyComboBox):
    """A box whose open list is as wide as its longest entry, however narrow the box is. The
    wheel scrolls the settings past it and never changes it (as ChannelBox)."""

    def showPopup(self):
        # the entries' own width, plus the tick column and the list's padding and frame
        self.view().setMinimumWidth(self.view().sizeHintForColumn(0) + px(40))
        super().showPopup()


class DeviceBox(WideList):
    """The Device list. While it is open, the interfaces that are connected say so; they keep
    their place, so nothing moves under the mouse."""

    def showPopup(self):
        found = connected()
        for i in range(self.count()):
            d = DEVICES[self.itemData(i)]
            self.setItemText(i, f"{d.name} (connected)" if d.key in found else d.name)
        super().showPopup()

    def hidePopup(self):
        super().hidePopup()
        for i in range(self.count()):
            self.setItemText(i, DEVICES[self.itemData(i)].name)


class ChannelBox(ClickOnlyComboBox):
    """What updates follow. The wheel scrolls the settings past it and never changes it, so
    nobody lands on the testers' channel by scrolling."""


class SettingsPanel(QWidget):
    device_selected = Signal(str)    # device key
    hw_changed = Signal()            # a device setting (Fireface) changed in st["hw"]
    desktop_audio_changed = Signal() # selected desktop audio ports changed
    notice = Signal(str)             # a short message for the window to show
    card_chosen = Signal()           # another card of the model (HDSPe): the engine restarts
    shown_changed = Signal()         # a SHOW option changed st["hidden"]
    control_mixer_shown_changed = Signal()
    names_changed = Signal(bool)     # custom channel names on / off (st["custom_names"])
    meters_changed = Signal()        # a meter option changed (meter_prefs, saved in ui.json)
    layout_stored = Signal(int)      # store the channel layout shown in this slot
    layout_recalled = Signal(int)    # show the channels as this slot has them
    ui_scale_changed = Signal(float) # chosen scale; the window reopens laid out at it
    restart_requested = Signal()
    update_waiting = Signal(bool)    # a check found an update (the gear button shows a dot)
    _update_result = Signal(str, object)  # (step, result or UpdateError), from a worker thread
    UPDATE_PROMPT = "Check GitHub for a newer Openface Mixer."
    STARTUP_CHECK_MS = 5000          # the quiet check, once the window has settled

    def __init__(self, hw, dev, st, ui_scale=1.0, parent=None):
        super().__init__(parent)
        self.hw = hw
        self.dev = dev
        self.st = st
        self.setFixedWidth(px(268))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        box = Section("DEVICE", collapsible=False)
        bl = QVBoxLayout(box)
        self.device = DeviceBox()
        for d in DEVICES.values():
            self.device.addItem(d.name, d.key)
        self.device.setCurrentIndex(self.device.findData(dev.key))
        self.device.activated.connect(lambda i: self.device_selected.emit(self.device.itemData(i)))
        bl.addWidget(self.device)
        self.card_combo = ClickOnlyComboBox()  # shown while there are several HDSPe cards
        self.card_combo.setToolTip("Which of these cards to mix")
        self.card_combo.activated.connect(self._card_chosen)
        self.card_combo.hide()
        bl.addWidget(self.card_combo)
        lay.addWidget(box)
        self._card_name = None
        self._updating = False

        if dev.key in UFX_INPUT_DEVICES:
            global_box = Section("GLOBAL")
            gl = QGridLayout(global_box)
            self.mutes_toggle = QPushButton("Mute")
            self.solos_toggle = QPushButton("Solo")
            self.mutes_toggle.setCheckable(True)
            self.solos_toggle.setCheckable(True)
            for button, color in ((self.mutes_toggle, theme.MUTE), (self.solos_toggle, theme.SOLO)):
                button.setStyleSheet(
                    "QPushButton:checked, QPushButton:checked:hover{"
                    f"background:{color.name()};border-color:{color.name()};color:#0b0f1c}}")
            self.mutes_toggle.setToolTip("Temporarily clear or restore the active mutes")
            self.solos_toggle.setToolTip("Temporarily clear or restore the active solos")
            self.reverb_toggle = QPushButton("Reverb")
            self.delay_toggle = QPushButton("Delay")
            self.reverb_toggle.setCheckable(True)
            self.delay_toggle.setCheckable(True)
            self.global_fx_btn = QPushButton("FX controls…")
            self.fx_presets_btn = QPushButton("FX presets")
            gl.addWidget(self.mutes_toggle, 0, 0)
            gl.addWidget(self.solos_toggle, 0, 1)
            gl.addWidget(self.reverb_toggle, 1, 0)
            gl.addWidget(self.delay_toggle, 1, 1)
            gl.addWidget(self.global_fx_btn, 2, 0)
            gl.addWidget(self.fx_presets_btn, 2, 1)
            lay.addWidget(global_box)

        # one value per row, as the other sections, so the state can be read at a glance; what
        # to do about a problem goes in the note below the rows
        eng = Section("STATUS")
        el = QGridLayout(eng)
        if dev.key == "digiface":
            self._build_card_profile(el)
        self.hw_label, self.routes_label, self.eng_label, self.desktop_audio_label = (
            self._status_row(el, key) for key in ("Hardware mixer", "Routes", "Engine",
                                                  "Desktop Audio"))
        self.status_note = QLabel()
        self.status_note.setObjectName("note")
        self.status_note.setWordWrap(True)
        self.status_note.setTextInteractionFlags(Qt.TextSelectableByMouse)   # commands to copy
        self.status_note.hide()
        el.addWidget(self.status_note, el.rowCount(), 0, 1, 2)
        self.use_btn = QPushButton("Use anyway")      # for the HDSPe driver warning
        self.use_btn.setToolTip("Let Openface Mixer drive this card on snd-hdspm from now on")
        self.use_btn.clicked.connect(lambda: self._set_hw("use_anyway", True))
        self.use_btn.hide()
        el.addWidget(self.use_btn, el.rowCount(), 0, 1, 2)
        self.eng_btn = QPushButton("Restart engine")
        el.addWidget(self.eng_btn, el.rowCount(), 0, 1, 2)
        el.setColumnStretch(1, 1)
        lay.addWidget(eng)

        if dev.family == "latter":
            self._build_latter(lay)
        elif dev.family == "former":
            self._build_former(lay)
        elif dev.family == "hdspe":
            self._build_hdspe(lay)
        else:
            self._build_digiface(lay)
        self._build_pw_clock(self.clock_grid)
        self._build_desktop_audio(lay)
        self._control_room_at = lay.count()   # add_control_room() slots its section here

        self._build_ui_scale(lay, ui_scale)
        self._build_mix(lay)
        self._build_updates(lay)
        self._build_shortcuts(lay)

        eng.setToolTip(
            f"All mixing happens in the {dev.name}'s own DSP, like TotalMix: input monitoring "
            "has no added latency and the mix keeps running with the computer idle or the "
            "engine stopped.")
        lay.addStretch()

    def _build_desktop_audio(self, lay):
        box = Section("DESKTOP AUDIO")
        box.setObjectName("desktopAudio")
        grid = QGridLayout(box)
        self.desktop_audio_box = box
        content = QWidget()
        controls = QGridLayout(content)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(0)
        self.desktop_audio_key = key_label("Devices")
        controls.addWidget(self.desktop_audio_key, 0, 0)
        self.desktop_audio_btn = QToolButton()
        self.desktop_audio_btn.setFont(font(size=9))
        self.desktop_audio_btn.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.desktop_audio_btn.clicked.connect(self._desktop_audio_manage)
        self.desktop_audio_btn.setToolTip(
            "No Desktop Audio devices yet. Click to create one: name it, choose a layout and "
            "output pairs, and pick capture inputs. It then appears in your sound settings.")
        controls.addWidget(self.desktop_audio_btn, 0, 1)
        self.desktop_audio_devices = QListWidget()
        self.desktop_audio_devices.setSelectionMode(QListWidget.NoSelection)
        self.desktop_audio_devices.setFont(font(size=9))
        self.desktop_audio_devices.setTextElideMode(Qt.ElideRight)
        self.desktop_audio_devices.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.desktop_audio_devices.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.desktop_audio_devices.itemDoubleClicked.connect(self._desktop_audio_edit)
        self.desktop_audio_devices.setContextMenuPolicy(Qt.CustomContextMenu)
        self.desktop_audio_devices.customContextMenuRequested.connect(self._desktop_audio_menu)
        controls.addWidget(self.desktop_audio_devices, 1, 0, 1, 2)
        controls.setColumnStretch(1, 1)
        grid.addWidget(content, 0, 0, Qt.AlignTop)
        box.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        self._refresh_desktop_audio_button()
        lay.addWidget(box)

    def _desktop_audio_manage(self):
        dialog = DesktopEndpointsDialog(self.dev, self.st.get("desktop_endpoints") or [], self)
        if dialog.exec() == QDialog.Accepted:
            self._desktop_audio_apply(dialog.endpoints)

    def _desktop_audio_edit(self, item):
        index = self.desktop_audio_devices.row(item)
        endpoints = self.st.get("desktop_endpoints") or []
        if not 0 <= index < len(endpoints):
            return
        endpoint = endpoints[index]
        if not endpoint["enabled"]:
            self._desktop_audio_manage()
            return
        editor = DesktopEndpointEditor(self.dev, endpoints, endpoint, self)
        if editor.exec() == QDialog.Accepted:
            updated = list(endpoints)
            updated[index] = editor.result_endpoint
            self._desktop_audio_apply(updated)

    def _desktop_audio_menu(self, pos):
        menu = QMenu(self.desktop_audio_devices)
        item = self.desktop_audio_devices.itemAt(pos)
        index = self.desktop_audio_devices.row(item) if item else -1
        endpoints = self.st.get("desktop_endpoints") or []
        if 0 <= index < len(endpoints):
            endpoint = endpoints[index]
            enabled = endpoint["enabled"]
            toggle = menu.addAction("Disable" if enabled else "Enable")
            toggle.triggered.connect(lambda: self._desktop_audio_toggle(endpoint["id"]))
            menu.addSeparator()
        menu.addAction("Manage devices…").triggered.connect(self._desktop_audio_manage)
        menu.exec(self.desktop_audio_devices.viewport().mapToGlobal(pos))

    def _desktop_audio_toggle(self, identity):
        endpoints = self.st.get("desktop_endpoints") or []
        for index, endpoint in enumerate(endpoints):
            if endpoint["id"] == identity:
                updated = list(endpoints)
                updated[index] = dict(endpoint, enabled=not endpoint["enabled"])
                self._desktop_audio_apply(updated)
                return

    def _desktop_audio_apply(self, endpoints):
        checked = sinks.checked_endpoints(endpoints, self.dev)
        if len(checked) != len(endpoints):
            QMessageBox.warning(
                self, "Desktop Audio devices",
                "Each enabled device must use available hardware output pairs that are not "
                "assigned to another enabled device.")
            return
        if checked != self.st["desktop_endpoints"]:
            self.st["desktop_endpoints"] = checked
            self._refresh_desktop_audio_button()
            self.desktop_audio_changed.emit()

    def _desktop_audio_none(self):
        if self.st["desktop_endpoints"]:
            self.st["desktop_endpoints"] = []
            self._refresh_desktop_audio_button()
            self.desktop_audio_changed.emit()

    def _refresh_desktop_audio_button(self):
        endpoints = self.st.get("desktop_endpoints") or []
        show_controls = not endpoints
        self.desktop_audio_key.setVisible(show_controls)
        self.desktop_audio_btn.setVisible(show_controls)
        self.desktop_audio_btn.setText("None")
        self.desktop_audio_devices.clear()
        for endpoint in endpoints:
            output = ", ".join(self.dev.pair_label("play", ch, 1)
                               for ch in endpoint["pairs"]) if endpoint["enabled"] else "None"
            inputs = ", ".join(self.dev.pair_label("in", p["ch"], 1) if p["stereo"] else
                               self.dev.chan_label("in", p["ch"], 1)
                               for p in endpoint.get("inputs", [])) or "None"
            active = endpoint["enabled"]
            item = QListWidgetItem(endpoint["name"])
            item.setToolTip(f"{endpoint['name']}\n{'Active' if active else 'Disabled'}"
                            f" · Out: {output} · In: {inputs}\n"
                            "Double-click to edit or manage; right-click for device actions.")
            if not active:
                item.setForeground(QColor(theme.MUTED))
            self.desktop_audio_devices.addItem(item)
        height = sum(self.desktop_audio_devices.sizeHintForRow(i)
                     for i in range(self.desktop_audio_devices.count()))
        self.desktop_audio_devices.setFixedHeight(
            height + 2 * self.desktop_audio_devices.frameWidth() if endpoints else 0)

    def add_control_room(self, section):
        """The main window's Control Room section, between the device sections and Display."""
        self.layout().insertWidget(self._control_room_at, section)

    def add_before_updates(self, section):
        """A section of the main window, just above Updates."""
        self.layout().insertWidget(self.layout().indexOf(self._updates_box), section)

    def _build_ui_scale(self, lay, scale):
        self._scale_at_start = scale
        disp = Section("DISPLAY")
        dl = QGridLayout(disp)
        dl.addWidget(key_label("UI scale"), 0, 0)
        self.scale_combo = ClickOnlyComboBox()
        for s in UI_SCALES:
            self.scale_combo.addItem(f"{s * 100:g}%", s)
        if all(abs(scale - s) > 1e-6 for s in UI_SCALES):
            self.scale_combo.addItem(f"{scale * 100:g}%", scale)
        self.scale_combo.setCurrentIndex(self._scale_index(scale))
        self.scale_combo.activated.connect(self._scale_activated)
        dl.addWidget(self.scale_combo, 0, 1)
        self.scale_combo.setToolTip("Lays the whole window out larger or smaller, on top of the "
                                    "desktop's display scale. Applies right away.")
        self.names_box = QCheckBox("Custom channel names")
        self.names_box.setChecked(self.st["custom_names"])
        self.names_box.setToolTip("Show the names given with right-click > Rename, or the "
                                  "standard channel names.")
        self.names_box.toggled.connect(self.names_changed.emit)
        dl.addWidget(self.names_box, 1, 0, 1, 2)
        # SHOW: hide channel groups or the Control Room mixer section
        dl.addWidget(key_label("Show"), 2, 0, 1, 2)
        show = QGridLayout()
        show.setHorizontalSpacing(px(8))
        show.setVerticalSpacing(px(3))
        self.show_boxes = {}
        groups = [(g, group_title(g)) for g in self.dev.channel_groups()]
        groups.append((CONTROL_ROOM_VIEW, "Cntrl Rm"))
        for i, (g, label) in enumerate(groups):
            cb = self.show_boxes[g] = QCheckBox(label)
            cb.setChecked(g not in self.st["hidden"])
            if g == CONTROL_ROOM_VIEW:
                cb.setToolTip("Show the Control Room mixer section in Hardware Outputs")
            cb.toggled.connect(lambda on, grp=g: self._show_toggled(grp, on))
            show.addWidget(cb, i // 3, i % 3)
        dl.addLayout(show, 3, 0, 1, 2)
        # TotalMix's layout presets: which channels and rows are shown, never the mix
        dl.addWidget(key_label("Layouts"), 4, 0)
        slots = QHBoxLayout()
        slots.setSpacing(px(3))
        self.layout_btns = []
        for i in range(N_SLOTS):
            b = QPushButton(str(i + 1))
            b.setObjectName("slot")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, n=i: self._layout_clicked(n))
            slots.addWidget(b)
            self.layout_btns.append(b)
        slots.addStretch()
        dl.addLayout(slots, 5, 0, 1, 2)
        self.layout_store = QPushButton("Store")
        self.layout_store.setObjectName("store")
        self.layout_store.setCheckable(True)
        self.layout_store.setToolTip("Click, then click a number to save which channels and rows "
                                     "are shown. An empty number saves with one click.")
        dl.addWidget(self.layout_store, 4, 1, Qt.AlignRight)
        self.refresh_layouts()
        # meter options, for this computer (ui.json), as in TotalMix's preferences
        self.meter_prefs = prefs = load_meter_prefs()
        row = 6
        self.rms_box = None         # a device that reports no RMS: peak only, nothing to choose
        if self.dev.meter_rms:
            self.rms_box = QCheckBox("Show RMS level")
            self.rms_box.setChecked(prefs["meter_rms"])
            self.rms_box.setToolTip("Light each meter up to the average (RMS) level and dim it "
                                    "above, up to the peak.")
            self.rms_box.toggled.connect(lambda on: self._set_meters(meter_rms=on))
            dl.addWidget(self.rms_box, row, 0, 1, 2)
            row += 1
        self.hold_combo = self._meter_combo(
            dl, row, "Peak hold", "How long the line above a meter stays at a peak", PEAK_HOLDS,
            prefs["peak_hold"], lambda v: f"{v:g} s", "peak_hold")
        self.over_combo = None      # a device that reports only a level: one sample clips
        if self.dev.meter_overs:
            self.over_combo = self._meter_combo(
                dl, row + 1, "Clip after", "Full-scale samples in a row that light a meter's "
                "clip light", range(1, 11), prefs["over_samples"],
                lambda v: "1 sample" if v == 1 else f"{v} samples", "over_samples")
        lay.addWidget(disp)

    def _meter_combo(self, grid, row, label, tip, values, current, text, key):
        grid.addWidget(key_label(label), row, 0)
        combo = ClickOnlyComboBox()
        for v in values if current in values else sorted((*values, current)):
            combo.addItem(text(v), v)
        combo.setCurrentIndex(combo.findData(current))
        combo.setToolTip(tip)
        combo.activated.connect(lambda i: self._set_meters(**{key: combo.itemData(i)}))
        grid.addWidget(combo, row, 1)
        return combo

    def _set_meters(self, **change):
        self.meter_prefs.update(change)
        try:
            save_ui(**change)
        except OSError:
            pass                    # applies all the same, until the window closes
        self.meters_changed.emit()

    def _layout_clicked(self, i):
        if self.layout_store.isChecked() or not self.st["layouts"][i]:
            self.layout_store.setChecked(False)
            self.layout_stored.emit(i)
        else:
            self.layout_recalled.emit(i)

    def refresh_layouts(self):
        for i, b in enumerate(self.layout_btns):
            slot = self.st["layouts"][i]
            b.setProperty("filled", slot is not None)
            b.setToolTip(f"{i + 1}: {slot['name']}\nClick to show the channels as stored" if slot
                         else f"{i + 1}: empty, click to store the channels shown now")
            b.style().unpolish(b)
            b.style().polish(b)

    def show_view(self):
        """Show the SHOW options and custom names as st has them (after a layout recall)."""
        for box, on in [(self.names_box, self.st["custom_names"])] + [
                (cb, g not in self.st["hidden"]) for g, cb in self.show_boxes.items()]:
            box.blockSignals(True)
            box.setChecked(on)
            box.blockSignals(False)

    def _build_mix(self, lay):
        """Export / import a mix as a file, save / load the workspace, or start over (the
        buttons are wired by the main window)."""
        box = Section("MIX")
        ml = QVBoxLayout(box)
        self.export_btn = QPushButton("Export mix…")
        self.export_btn.setToolTip("Save the routing, levels and groups to a file")
        self.import_btn = QPushButton("Import mix…")
        # TotalMix's workspace: everything for this interface in one file, to back up or move
        self.save_ws_btn = QPushButton("Save workspace…")
        self.save_ws_btn.setToolTip("Save the mix, names, colours, presets, layouts and settings "
                                    "for this interface to one file")
        self.load_ws_btn = QPushButton("Load workspace…")
        self.load_ws_btn.setToolTip("Replace all of them with a saved workspace")
        self.reset_btn = QPushButton("Reset mix to default…")
        self.reset_btn.setToolTip("Playback n → output n, no input monitoring, no groups")
        for b in (self.export_btn, self.import_btn, self.save_ws_btn, self.load_ws_btn,
                  self.reset_btn):
            ml.addWidget(b)
        lay.addWidget(box)

    def _show_toggled(self, group, on):
        hidden = [g for g in self.st["hidden"] if g != group]
        self.st["hidden"] = hidden if on else hidden + [group]
        if group == CONTROL_ROOM_VIEW:
            self.control_mixer_shown_changed.emit()
        else:
            self.shown_changed.emit()

    def _scale_index(self, scale):
        for i in range(self.scale_combo.count()):
            if abs(float(self.scale_combo.itemData(i)) - scale) < 1e-6:
                return i
        return 0

    def _scale_activated(self, i):
        scale = float(self.scale_combo.itemData(i))
        if abs(scale - self._scale_at_start) > 1e-6:
            self.ui_scale_changed.emit(scale)

    def _build_updates(self, lay):
        box = Section("UPDATES")
        ul = QGridLayout(box)
        self._updates_box = box
        self._source = updater.install_source()
        # (release or None, its changes, branch it switches to or None) the last check found
        self._pending = None, [], None
        self.version_label = QLabel(updater.version_text(self._source))
        self.version_label.setObjectName("head")
        self.version_label.setTextInteractionFlags(Qt.TextSelectableByMouse)  # for a bug report
        ul.addWidget(self.version_label, 0, 0, 1, 2)
        self.update_label = QLabel(self.UPDATE_PROMPT)
        self.update_label.setWordWrap(True)
        ul.addWidget(self.update_label, 1, 0, 1, 2)
        at_start, chosen = load_update_prefs()
        channel_key = key_label("Update to")
        ul.addWidget(channel_key, 2, 0)
        self.channel = ChannelBox()
        for key, name, _branch, _releases in updater.CHANNELS:
            self.channel.addItem(name, key)
        self.channel.setCurrentIndex(max(0, self.channel.findData(chosen)))
        self.channel.setToolTip("Releases are versions that have been tried. Latest changes "
                                "brings every change as soon as it is made, for testers. A "
                                "preview is work in progress on its own branch, to try out "
                                "before it is part of Openface Mixer; choose Releases or "
                                "Latest changes to go back.")
        self.channel.activated.connect(self._channel_chosen)
        ul.addWidget(self.channel, 2, 1)
        self.auto_check = QCheckBox("Check when the app starts")
        self.auto_check.setChecked(at_start)
        self.auto_check.toggled.connect(lambda on: save_ui(update_check=on))
        ul.addWidget(self.auto_check, 3, 0, 1, 2)
        self.update_btn = QPushButton("Check for updates")
        self.update_btn.clicked.connect(self._update_clicked)
        ul.addWidget(self.update_btn, 4, 0, 1, 2)
        ul.setColumnStretch(1, 1)
        lay.addWidget(box)
        self._update_result.connect(self._update_finished)
        if self._source is None:
            self.update_label.setText(updater.manual_hint())
            for w in (channel_key, self.channel, self.auto_check, self.update_btn):
                w.setVisible(False)
        else:
            QTimer(self, singleShot=True, interval=self.STARTUP_CHECK_MS,
                   timeout=self._startup_check).start()

    def _startup_check(self):
        """Look for an update once, saying nothing unless there is one."""
        if (self.auto_check.isChecked() and self.update_btn.isEnabled()
                and not self._waiting()):
            self._run_update_step("quiet")

    def _channel_chosen(self, i):
        save_ui(update_channel=self.channel.itemData(i))
        self._show_pending(None, [], None, quiet=True)
        self._run_update_step("check")      # what this channel has

    def _build_shortcuts(self, lay):
        """The keyboard shortcuts in one place. The list is long, so the section starts
        folded."""
        box = self.keys_box = Section("KEYBOARD SHORTCUTS", folded=True)
        bl = QVBoxLayout(box)
        rows = ""
        for where, keys in SHORTCUTS:
            if (where.startswith("Effects") and self.dev.fx is None
                    and self.dev.key not in UFX_INPUT_DEVICES):
                continue
            rows += (f"<tr><td colspan='2' style='padding-top:{px(6)}px;"
                     f"color:{theme.DIM.name()}'>{where}</td></tr>")
            for key, what in keys:
                rows += (f"<tr><td style='padding-right:{px(8)}px;white-space:nowrap'>"
                         f"{html.escape(key)}</td>"
                         f"<td style='color:{theme.MUTED}'>{html.escape(what)}</td></tr>")
        self.keys_list = QLabel(f"<table cellspacing='0' cellpadding='{px(1)}'>{rows}</table>")
        self.keys_list.setWordWrap(True)
        bl.addWidget(self.keys_list)
        lay.addWidget(box)

    def _waiting(self):
        """An update the last check found: new changes, or another branch to switch to."""
        _release, changes, switch = self._pending
        return bool(changes or switch)

    def _update_clicked(self):
        release, changes, switch = self._pending
        what = f"version {release}" if release else f"{len(changes)} update(s)"
        if not self._waiting():
            self._run_update_step("check")
        elif switch:
            name = updater.channel(self.channel.currentData())[0]
            if ask(self, "Update Openface Mixer",
                   f"Switch to {name} (the {switch} branch) and restart? "
                   + ("It is work in progress, so things may change or break. "
                      if switch != updater.BRANCH else "")
                   + "Your mixes are backed up first, and the engines restart with the new "
                   "version. You can switch back here at any time.",
                   "Switch and restart"):
                self._run_update_step("update")
        elif ask(self, "Update Openface Mixer",
                 f"Install {what} and restart? Your mixes are backed up first, and the engines "
                 "restart with the new version.", "Update and restart"):
            self._run_update_step("update")

    def _run_update_step(self, step):
        """Check ("quiet": the one at startup, which keeps a failure to itself) or update, on
        a thread; _update_finished gets the result."""
        src, installed = self._source
        _name, branch, releases = updater.channel(self.channel.currentData())

        def check():
            release, changes = updater.check(src, installed, releases=releases,
                                             quiet=step == "quiet", branch=branch)
            return release, changes, (branch if updater.branch_of(src) != branch else None)
        job = ((lambda: updater.update(src, releases=releases, branch=branch))
               if step == "update" else check)
        self.update_btn.setEnabled(False)
        self.channel.setEnabled(False)
        self.update_label.setText("Updating…" if step == "update" else "Checking…")

        def run():
            try:
                result = job()
            except Exception as e:  # noqa: BLE001 - shown to the user
                result = e if isinstance(e, updater.UpdateError) else updater.UpdateError(str(e))
            try:
                self._update_result.emit(step, result)
            except RuntimeError:    # the panel went away (device switch) while this ran
                pass
        threading.Thread(target=run, daemon=True).start()

    def _update_finished(self, step, result):
        self.update_btn.setEnabled(True)
        self.channel.setEnabled(True)
        if isinstance(result, updater.UpdateError):
            if step == "quiet":
                self.update_label.setText(self.UPDATE_PROMPT)
                return
            self.update_label.setText(str(result).splitlines()[0])
            if step == "update":
                QMessageBox.warning(self, "Update Openface Mixer", str(result))
            return
        if step == "update":
            self.restart_requested.emit()
            return
        self.version_label.setText(updater.version_text(self._source))  # a new tag may name it
        self._show_pending(*result, quiet=step == "quiet")

    def _show_pending(self, release, changes, switch, quiet):
        """What a check found: the update's changes, a switch to another branch, or nothing
        (said only when asked)."""
        self._pending = release, changes, switch
        if switch and not changes:
            self.update_label.setText(f"Switches to the {html.escape(switch)} branch.")
        elif changes:
            head = (f"Switches to the {html.escape(switch)} branch, with:" if switch else
                    f"Version {release} is available:" if release else
                    f"{len(changes)} update(s) on GitHub:")
            latest = "<br>".join(f"• {html.escape(s)}" for s in changes[:5])
            more = f"<br>…and {len(changes) - 5} more" if len(changes) > 5 else ""
            self.update_label.setText(f"{head}<br>{latest}{more}")
        else:
            self.update_label.setText(self.UPDATE_PROMPT if quiet else
                                      "Openface Mixer is up to date.")
        self.update_btn.setText("Switch and restart…" if switch else
                                "Update and restart…" if changes else "Check for updates")
        self.update_waiting.emit(self._waiting())

    # ------------------------------------------------------------------ Digiface USB
    def _build_digiface(self, lay):
        clock = Section("CLOCK")
        cl = QGridLayout(clock)
        cl.addWidget(key_label("Clock source"), 0, 0)
        self.sync_src = ClickOnlyComboBox()
        self.sync_src.activated.connect(lambda i: self._write("Sync Source", i))
        cl.addWidget(self.sync_src, 0, 1)
        self.cur_src = SyncLight(self.sync_src)    # lit while the device runs from that source
        cl.addWidget(self.cur_src, 0, 2)
        cl.addWidget(key_label("Sample rate"), 1, 0)
        self.rate = QLabel("—")
        cl.addWidget(self.rate, 1, 1)
        cl.setColumnStretch(1, 1)
        self.clock_grid = cl
        lay.addWidget(clock)

        ports = Section("OPTICAL PORTS")
        ports.setObjectName("ports")      # 10 px grid: four rows in little height
        pl = QGridLayout(ports)
        for c, h in enumerate(["", "Input", "Status", "Rate", "Output"]):
            lbl = QLabel(h)
            lbl.setObjectName("hint")
            pl.addWidget(lbl, 0, c)
        self.port_widgets = []
        for i in range(4):
            fmt, led, rate, out = QLabel("—"), Led(), QLabel("—"), ClickOnlyComboBox()
            out.addItems(["ADAT", "S/PDIF"])
            out.setToolTip(f"Output {i + 1} format")
            out.activated.connect(lambda v, n=i + 1: self._write(f"Output {n} Format", v))
            for c, w in enumerate([key_label(f"{i + 1}"), fmt, led, rate, out]):
                pl.addWidget(w, i + 1, c)
            self.port_widgets.append((fmt, led, rate, out))
        pl.setColumnStretch(4, 1)
        lay.addWidget(ports)

    def _build_pw_clock(self, grid):
        """PipeWire's sample rate and buffer, at the end of the CLOCK box: clock.force-rate and
        clock.force-quantum in its settings metadata, so for every program and device. Auto
        is 0, PipeWire's own choice. The boxes show what PipeWire has, read when the window is
        shown (read_pw_clock). PipeWire forgets a forced value when it restarts and the app
        does not set it again: it is not the app's alone, and the app may not even run."""
        tip = ("PipeWire's setting, for every program and every device, until PipeWire restarts. "
               "Auto lets PipeWire choose.")
        rate_tip = (" The card runs at its Internal rate while nothing plays, and at this rate "
                    "while PipeWire plays." if self.dev.family == "hdspe" else
                    " The interface follows it.") + (
            " With an external clock, choose the rate the clock runs at.")
        self.pw_rate, self.pw_quantum = ClickOnlyComboBox(), ClickOnlyComboBox()
        self._pw_values = {}
        r = grid.rowCount()
        for i, (label, combo, key, text) in enumerate((
                ("PipeWire rate", self.pw_rate, FORCE_RATE, tip + rate_tip),
                ("Buffer", self.pw_quantum, FORCE_QUANTUM,
                 "Frames per cycle: fewer means less latency and more work. " + tip))):
            grid.addWidget(key_label(label), r + i, 0)
            grid.addWidget(combo, r + i, 1)
            combo.setToolTip(text)
            combo.setEnabled(False)          # until PipeWire's values are read
            combo.activated.connect(lambda _i, c=combo, k=key: self._set_pw_clock(k, c))
        hint = QLabel("PipeWire's rate and buffer apply to every program and device.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        grid.addWidget(hint, r + 2, 0, 1, -1)

    def read_pw_clock(self):
        """Show PipeWire's rate and buffer. pw-metadata answers at once, or within run()'s
        2 s limit, like the pactl the window polls."""
        self._show_pw_clock(pw_clock())

    def _show_pw_clock(self, values):
        """values: hardware.pw_clock(), or None if PipeWire's settings can't be read."""
        self._pw_values = values or {}
        lo = self._pw_values.get("clock.min-quantum", PW_QUANTA[0])
        hi = self._pw_values.get("clock.max-quantum", PW_QUANTA[-1])
        for combo, key, choices, text in (
                (self.pw_rate, FORCE_RATE, PW_RATES, lambda v: f"{v / 1000:g} kHz"),
                (self.pw_quantum, FORCE_QUANTUM, [q for q in PW_QUANTA if lo <= q <= hi], str)):
            if combo.view().isVisible():    # leave a list that is open alone
                continue
            value = self._pw_values.get(key, 0)
            combo.clear()
            combo.addItem("Auto", 0)
            for v in sorted(set(choices) | ({value} if value else set())):
                combo.addItem(text(v), v)
            combo.setCurrentIndex(combo.findData(value) if values is not None else -1)
            combo.setEnabled(values is not None)

    def _set_pw_clock(self, key, combo):
        value = combo.currentData()
        if value == self._pw_values.get(key, 0):
            return
        self._report(set_pw_clock(key, value), "pw-metadata")
        self.read_pw_clock()        # show what PipeWire has now

    @staticmethod
    def _status_row(grid, key):
        r = grid.rowCount()
        grid.addWidget(key_label(key), r, 0, Qt.AlignTop)
        value = QLabel("—")
        value.setWordWrap(True)
        grid.addWidget(value, r, 1)
        return value

    def show_status_note(self, *notes):
        """The STATUS section's note: what is wrong and how to fix it (empty: hidden)."""
        text = "<br><br>".join(n for n in notes if n)
        self.status_note.setText(text)
        self.status_note.setVisible(bool(text))

    def _build_card_profile(self, grid):
        """The Digiface's PipeWire profile, at the top of the STATUS section."""
        self.profile = self._status_row(grid, "Card profile")
        self.recording = self._status_row(grid, "Recording")
        self.pro_btn = QPushButton("Record all inputs (Pro Audio)…")
        self.pro_btn.clicked.connect(self._enable_pro)
        grid.addWidget(self.pro_btn, grid.rowCount(), 0, 1, 2)

    # ------------------------------------------------------- Fireface 802, UCX II and UFX FW
    def _build_latter(self, lay):
        """TotalMix's Settings dialog for latter-family devices: clock, sync inputs and
        AES/S/PDIF/optical options, from st["hw"]. Over FireWire the clock is the unit's own
        until a setting is changed here; the options can't be read from the unit."""
        hw, proto = self.st["hw"], self.dev.proto
        self.ff_clock = ClickOnlyComboBox()
        for key, label, _ in proto.CLOCK_SOURCES:
            self.ff_clock.addItem(label, key)
        self.ff_clock.activated.connect(
            lambda i: self._set_hw("clock", self.ff_clock.itemData(i)))
        # over USB the DSP reports its clock setting and rate, not the inputs' lock state
        self._build_fw_clock(lay, self.ff_clock,
                             () if self.dev.bus == "USB" else proto.STATUS_INPUTS)

        opts = Section("OPTIONS")
        ol = QGridLayout(opts)
        rows = (getattr(proto, "FIREWIRE_OPTION_ROWS", proto.OPTION_ROWS)
                if self.dev.bus == "FireWire" else proto.OPTION_ROWS)
        for r, (label, key, items) in enumerate(rows):
            combo = ClickOnlyComboBox()
            for text, value in items:
                combo.addItem(text, value)
            combo.setCurrentIndex(max(0, combo.findData(hw[key])))
            combo.activated.connect(lambda i, c=combo, k=key: self._set_hw(k, c.itemData(i)))
            ol.addWidget(key_label(label), r, 0)
            ol.addWidget(combo, r, 1)
        single = QCheckBox("Word clock out: single speed")
        single.setChecked(hw["word_single"])
        single.toggled.connect(lambda on: self._set_hw("word_single", on))
        ol.addWidget(single, len(rows), 0, 1, 2)
        lay.addWidget(opts)
        self.refresh_fw_settings()

    def _build_fw_clock(self, lay, clock_combo, status_inputs, clock_label="Clock source"):
        """The CLOCK and INPUT STATUS boxes of a FireWire Fireface (and the RayDAT). Returns the
        CLOCK box's grid."""
        clock = Section("CLOCK")
        cl = QGridLayout(clock)
        cl.addWidget(key_label(clock_label), 0, 0)
        cl.addWidget(clock_combo, 0, 1)
        self.cur_src = SyncLight(clock_combo)      # lit while the device runs from that source
        cl.addWidget(self.cur_src, 0, 2)
        cl.addWidget(key_label("Sample rate"), 1, 0)
        self.rate = QLabel("—")
        cl.addWidget(self.rate, 1, 1)
        cl.setColumnStretch(1, 1)
        self.clock_grid = cl
        lay.addWidget(clock)

        sync = Section("INPUT STATUS")
        sl = QGridLayout(sync)
        self.sync_widgets = []
        self._sync_labels = {}
        for r, (label, *_unused) in enumerate(status_inputs):
            led, rate = Led(), QLabel("—")
            self._sync_labels[label] = key_label(label)
            sl.addWidget(self._sync_labels[label], r, 0)
            sl.addWidget(led, r, 1)
            sl.addWidget(rate, r, 2)
            led.set_state(None)
            self.sync_widgets.append((led, rate))
        if status_inputs:
            lay.addWidget(sync)
        return cl

    def _show_fw_status(self, st, why=None):
        """st: the device's decode_status() dict, or None while it is not connected (why:
        another reason it can't be shown, as read_failure())."""
        if st is None:
            text, tip = why or (f"{self.dev.name.replace('RME ', '')} not connected", "")
            self.cur_src.set_current(None)
            self.rate.setText(f"<span style='color:#ff2a4f'>{text}</span>")
            self.rate.setToolTip(tip)
            for led, rate in self.sync_widgets:
                led.set_state(None)
                rate.setText("—")
            return
        self.cur_src.set_current(st["source"])
        self.rate.setText(f"{st['rate'] / 1000:g} kHz" if st["rate"] else "—")
        self.rate.setToolTip("")
        for (led, rate), (_, state, r) in zip(self.sync_widgets, st["inputs"]):
            led.set_state(state)
            rate.setText(f"{r / 1000:g}k" if r else "—")

    def _set_hw(self, key, value):
        hw = self.st["hw"]
        hw[key] = value
        if "edited" in hw:     # FireWire: from now on the configuration is the user's
            hw["edited"] = True
        self.hw_changed.emit()

    def update_latter_status(self, word):
        """word: the 802/UFX sync status register, or the USB engine's clock report
        (Engine.status()["dev_status"]), or None."""
        proto = self.dev.proto
        decode = proto.decode_usb_status if self.dev.bus == "USB" else proto.decode_status
        self._show_fw_status(None if word is None else decode(word))

    # ------------------------------------------------------------------ Fireface 800, 400
    def _build_former(self, lay):
        """TotalMix's Settings dialog for the 800 and 400: clock, sync inputs, levels and S/PDIF
        options. The clock and S/PDIF options are the unit's own until a setting is changed
        here."""
        proto = self.dev.proto
        self.ff800_combos = {}
        self._build_fw_clock(lay, self._ff800_combo("clock", [(label, key) for key, label, _ in
                                                               proto.CLOCK_SOURCES]),
                             proto.STATUS_INPUTS)

        levels = Section("LEVELS")
        ll = QGridLayout(levels)
        for r, (label, key, table) in enumerate(
                (("Line inputs", "in_level", proto.IN_LEVELS),
                 ("Line outputs", "out_level", proto.OUT_LEVELS),
                 ("Phones", "phones_level", getattr(proto, "PHONES_LEVELS", None)))):
            if table:
                ll.addWidget(key_label(label), r, 0)
                ll.addWidget(self._ff800_combo(key, [(l, k) for k, l, *_ in table]), r, 1)
        lay.addWidget(levels)

        opts = Section("OPTIONS")
        ol = QGridLayout(opts)
        rows = (("S/PDIF in", "spdif_in", (("Coaxial", "coax"), ("Optical", "optical"))),
                ("Optical out", "opt_out", (("ADAT", "adat"), ("S/PDIF", "spdif"))),
                ("S/PDIF out", "spdif_pro", (("Consumer", False), ("Professional", True))))
        for r, (label, key, items) in enumerate(rows):
            ol.addWidget(key_label(label), r, 0)
            ol.addWidget(self._ff800_combo(key, items), r, 1)
        r = len(rows)
        for key, label in (("emphasis", "S/PDIF out emphasis"),
                           ("non_audio", "S/PDIF out non-audio"),
                           ("word_single", "Word clock out: single speed")):
            box = QCheckBox(label)
            box.toggled.connect(lambda on, k=key: self._set_hw(k, on))
            ol.addWidget(box, r, 0, 1, 2)
            self.ff800_combos[key] = box
            r += 1
        lay.addWidget(opts)
        self.refresh_fw_settings()

    def _ff800_combo(self, key, items):
        combo = ClickOnlyComboBox()
        for text, value in items:
            combo.addItem(text, value)
        combo.activated.connect(lambda i: self._set_hw(key, combo.itemData(i)))
        self.ff800_combos[key] = combo
        return combo

    def refresh_fw_settings(self):
        """Show st["hw"] (after it was filled in from the unit's status). The clock stays empty
        while the unit runs from a source we don't know."""
        hw = self.st["hw"]
        if self.dev.family == "latter":
            self.ff_clock.setCurrentIndex(self.ff_clock.findData(hw["clock"]) if hw["clock"]
                                          else -1)
            return
        for key, w in self.ff800_combos.items():
            w.blockSignals(True)
            if isinstance(w, QCheckBox):
                w.setChecked(hw[key])
            elif key == "clock" and not hw[key]:
                w.setCurrentIndex(-1)
            else:
                w.setCurrentIndex(max(0, w.findData(hw[key])))
            w.blockSignals(False)

    def update_former_status(self, words):
        """words: the two status quadlets (Engine.status() dev_status, dev_status2), or None."""
        self._show_fw_status(None if words is None else self.dev.proto.decode_status(*words))

    # ------------------------------------------------------------------ HDSPe cards
    def _build_hdspe(self, lay):
        """TotalMix's Settings dialog for an HDSPe card, from the driver's ALSA controls: clock
        mode, preferred sync reference, internal rate, levels and S/PDIF/AES/word clock options,
        input status. The drivers and cards name the controls differently (hdspe.DRIVERS);
        options a card lacks are hidden."""
        model = self.dev.model
        combos = {}
        for role in hdspe.COMBOS:
            combo = ClickOnlyComboBox()
            combo.activated.connect(lambda i, r=role: self._write_role(r, i))
            combos[role] = combo
        self.rd_combos = combos
        clock = self._build_fw_clock(lay, combos["clock"], model.status_inputs, "Clock mode")
        clock.addWidget(key_label("Prefer"), 2, 0)
        clock.addWidget(combos["pref"], 2, 1)
        clock.addWidget(key_label("Internal rate"), 3, 0)
        clock.addWidget(combos["internal"], 3, 1)

        opts = Section("OPTIONS")
        ol = QGridLayout(opts)
        self.rd_combo_labels = {}
        for r, (role, label) in enumerate(hdspe.OPTION_COMBOS):
            self.rd_combo_labels[role] = key_label(label)
            ol.addWidget(self.rd_combo_labels[role], r, 0)
            ol.addWidget(combos[role], r, 1)
        r = len(hdspe.OPTION_COMBOS)
        self.rd_toggles = {}
        for name, label in hdspe.TOGGLES:
            box = QCheckBox(label)
            box.toggled.connect(lambda on, n=name: self._write(n, "on" if on else "off"))
            ol.addWidget(box, r, 0, 1, 2)
            self.rd_toggles[name] = box
            r += 1
        self.rd_info = QLabel()
        self.rd_info.setObjectName("hint")
        self.rd_info.setWordWrap(True)
        ol.addWidget(self.rd_info, r, 0, 1, 2)
        lay.addWidget(opts)
        self.rd_opts = opts             # hidden until the card is found: its options vary
        self._rd_ctrls = None
        self.update_hdspe(None)

    def _write_role(self, role, value):
        name, _c = hdspe.control(self._rd_ctrls, role)
        if name:
            self._write(name, value)

    def _card_chosen(self, i):
        self.hw.exact = self.st["hw"]["card"] = self.card_combo.itemText(i)
        self.hw_changed.emit()
        self.card_chosen.emit()

    def _show_cards(self):
        cards = Hardware.find_cards(self.dev.alsa_card)
        names = [name for _n, name in cards]
        if [self.card_combo.itemText(i) for i in range(self.card_combo.count())] != names:
            self.card_combo.clear()
            self.card_combo.addItems(names)
        self.card_combo.setVisible(len(names) > 1)
        if not self.card_combo.view().isVisible():
            self.card_combo.setCurrentIndex(next((i for i, (n, _name) in enumerate(cards)
                                                  if n == self.hw.card), -1))

    def update_hdspe(self, ctrls):
        """ctrls: the card's ALSA controls (Hardware.read()), or None if they can't be read."""
        self._show_cards()
        st = hdspe.decode_status(ctrls, self.dev.model)
        usable = True
        if st:
            drv = Hardware.card_driver(self.hw.card) or st["driver"]
            usable = (self.st["hw"]["use_anyway"]
                      or hdspe.driver_usable(drv, Hardware.pci_vendor(self.hw.card)))
        self._rd_ctrls = ctrls if st else None
        self._updating = True
        try:
            for role, combo in self.rd_combos.items():
                _name, c = hdspe.control(ctrls, role) if st else (None, None)
                # snd-hdspe can't change the internal rate while audio runs (as in hdspeconf)
                combo.setEnabled(bool(c) and usable and c["rw"]
                                 and not (role == "internal" and st["running"]
                                          and st["driver"] == hdspe.HDSPE))
                if role in self.rd_combo_labels:
                    combo.setVisible(bool(c))
                    self.rd_combo_labels[role].setVisible(bool(c))
                if not c:
                    continue
                texts = [hdspe.display_item(t) for t in c["items"]]
                if [combo.itemText(i) for i in range(combo.count())] != texts:
                    combo.clear()
                    combo.addItems(texts)
                if not combo.view().isVisible() and c["value"] is not None:
                    combo.setCurrentIndex(c["value"])
            for name, box in self.rd_toggles.items():
                c = ctrls.get(name) if st else None
                box.setVisible(bool(c))
                box.setEnabled(bool(c) and usable)
                if c and c["value"] is not None:
                    box.setChecked(bool(c["value"]))
        finally:
            self._updating = False
        self.rd_opts.setVisible(st is not None)
        if st is None:
            self.rd_info.setText("")
            self._show_fw_status(None, read_failure(self.hw, "Card"))
            return
        if not usable:
            self.rd_info.setText(f"<span style='color:{RED}'>Settings are off: see the driver "
                                 "note under Status.</span>")
        else:
            info = "snd-hdspe driver" if st["driver"] == hdspe.HDSPE else "snd-hdspm driver"
            if st["firmware"]:
                info += f", firmware {st['firmware']}"
            self.rd_info.setText(info)
        self.cur_src.set_current(st["source"], st["mode"])
        self.rate.setText(f"{st['rate'] / 1000:g} kHz" if st["rate"] else "—")
        self.rate.setToolTip("")
        shown = {label: (state, rate) for label, state, rate in st["inputs"]}
        for (led, rate), (label, *_unused) in zip(self.sync_widgets, self.dev.model.status_inputs):
            state, r = shown.get(label, (None, None))
            led.set_state(state)
            rate.setText(r.replace(" kHz", "k") if r else "—")
            # rows for the optional TCO module only show when the driver reports it
            for w in (led, rate, self._sync_labels[label]):
                w.setVisible(label in shown or label != "TCO")

    def _write(self, name, value):
        if not self._updating:
            self._report(self.hw.write(name, value))

    def _report(self, why, tool="amixer"):
        if why:
            self.notice.emit(write_failure(why, self.dev, tool))

    def _enable_pro(self):
        if not self._card_name:
            return
        if ask(self, "Switch profile",
               "Switch the Digiface to the Pro Audio profile?\n\n"
               "Apps can then record all of its hardware inputs. Its output device gets a new "
               "name ending in pro-output-0, so apps that play to it directly may need it "
               "chosen again. Audio may drop out for a moment.", "Switch profile"):
            self._report(set_card_profile(self._card_name, "pro-audio"), "pactl")

    def update_hw(self, ctrls):
        self._updating = True
        try:
            if ctrls is None:
                text, tip = read_failure(self.hw, "Digiface")
                self.rate.setText(f"<span style='color:#ff2a4f'>{text}</span>")
                self.rate.setToolTip(tip)
                return
            self.rate.setToolTip("")
            src = ctrls.get("Sync Source")
            if src:
                if self.sync_src.count() != len(src["items"]):
                    self.sync_src.clear()
                    self.sync_src.addItems(src["items"])
                if not self.sync_src.view().isVisible():
                    self.sync_src.setCurrentIndex(src["value"])
            cs = ctrls.get("Current Sync Source")
            if cs:
                self.cur_src.set_current(cs["items"][cs["value"]])
            r = ctrls.get("Current Rate")
            if r:
                self.rate.setText(f"{r['value'] / 1000:g} kHz")
            for i, (fmt, led, rate, out) in enumerate(self.port_widgets):
                n = i + 1
                sync = ctrls.get(f"Input {n} Sync")
                state = sync["items"][sync["value"]] if sync else None
                led.set_state(state)
                f = ctrls.get(f"Input {n} Format")
                locked = state in ("Lock", "Sync")
                fmt.setText(f["items"][f["value"]] if f and locked else "—")
                ir = ctrls.get(f"Input {n} Rate")
                rate.setText(f"{ir['value'] / 1000:g}k" if ir and locked and ir["value"] else "—")
                of = ctrls.get(f"Output {n} Format")
                if of and not out.view().isVisible():
                    out.setCurrentIndex(of["value"])
        finally:
            self._updating = False

    def update_hw_mixer(self, status, engine_error=None):
        """status: Engine.status() dict, or None if the engine is not running (engine_error:
        why it could not be started)."""
        value, tip = desktop_audio_status(self.dev, self.st, status)
        self.desktop_audio_label.setText(value)
        self.desktop_audio_label.setToolTip(tip)
        if status is None:
            self.hw_label.setText("—")
            self.routes_label.setText("—")
            self.eng_label.setText(light(RED, "Stopped"))
            self.show_status_note(html.escape(engine_error) if engine_error else
                                  "The hardware keeps its last mix. Start the engine to "
                                  "change it.")
            self.use_btn.hide()
            self.eng_btn.setText("Start engine")
            return
        value, note = hw_state(self.dev, status["hw"])
        self.hw_label.setText(value)
        self.use_btn.setVisible(status["hw"] == "wrong-driver")
        if status["hw"] in ("active", "no-nodes"):
            limit = f" of {self.dev.max_routes}" if self.dev.max_routes else ""
            self.routes_label.setText(f"{status['hw_nodes']}{limit}")
            self.hw_label.setToolTip("Meters come from the interface" if status["hw_levels"]
                                     else "")
        else:
            self.routes_label.setText("—")
        self.eng_label.setText(light(CYAN, "Running") if status["processing"] else
                               light(RED, "Not responding"))
        self.show_status_note(note)
        self.eng_btn.setText("Restart engine")

    def update_profile(self, name, profile, has_in):
        self._card_name = name
        if not name:
            self.profile.setText(light(OFF, "Not in PipeWire"))
            self.recording.setText("—")
            self.pro_btn.setVisible(False)
            return
        self.profile.setText(html.escape(profile or "—"))
        self.recording.setText(light(CYAN, "All inputs") if has_in else
                               light(OFF, "No inputs (monitoring still works)"))
        self.pro_btn.setVisible(not has_in)
