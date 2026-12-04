"""Asynchronous access to the desktop's per-sink volume and mute."""
import json
import math

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

from .model import NEG_INF


class DesktopVolume(QObject):
    changed = Signal()
    error = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.values = {}
        self.pending = {}
        self.current = None
        self.names = set()
        self._last_error = None
        self.process = QProcess(self)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._process_error)
        self.timeout = QTimer(self, singleShot=True, interval=5000, timeout=self._timed_out)
        self.timer = QTimer(self, interval=2000, timeout=self.poll)

    def stop(self):
        """Stop polling and end a running pactl, so the process is not destroyed while running."""
        self.names = set()
        self.pending.clear()
        self.timer.stop()
        self.timeout.stop()
        self.current = None
        if self.process.state() != QProcess.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)

    def watch(self, names):
        names = set(names)
        if names == self.names:
            return
        self.names = names
        self.pending = {key: value for key, value in self.pending.items() if key[0] in names}
        if names:
            self.timer.start()
            self.poll()
        else:
            self.timer.stop()
            self.values = {}

    def poll(self):
        if self.names and self.current is None and not self.pending:
            self._start(("list", None, None), ["-f", "json", "list", "sinks"])

    def set_volume(self, name, db):
        value = 0 if db == NEG_INF else round(65536 * 10 ** (db / 60))
        if name in self.values:
            self.values[name] = (db, self.values[name][1])
        self._queue(name, "volume", str(value))

    def set_mute(self, name, on):
        if name in self.values:
            self.values[name] = (self.values[name][0], on)
        self._queue(name, "mute", "1" if on else "0")

    def busy(self, name):
        return (any(node == name for node, _ in self.pending)
                or (self.current is not None and self.current[0] == "set"
                    and self.current[1] == name))

    def _queue(self, name, kind, value):
        self.pending[(name, kind)] = value
        if self.current is None:
            self._next()

    def _next(self):
        if self.pending:
            (name, kind), value = self.pending.popitem()
            self._start(("set", name, kind), [f"set-sink-{kind}", name, value])
        else:
            self.poll()

    def _start(self, current, args):
        self.current = current
        self.process.start("pactl", args)
        self.timeout.start()

    def _report(self, text):
        if text != self._last_error:
            self._last_error = text
            self.error.emit(text)

    def _process_error(self, error):
        if error == QProcess.FailedToStart:
            self.timeout.stop()
            self.current = None
            self.pending.clear()
            self.values = {}
            self.changed.emit()
            self._report(f"Desktop playback volume unavailable: {self.process.errorString()}")

    def _timed_out(self):
        self._report("Desktop playback volume command timed out")
        self.process.kill()

    def _finished(self, code, status):
        self.timeout.stop()
        current, self.current = self.current, None
        if current is None:
            return
        output = bytes(self.process.readAllStandardOutput()).decode("utf-8", errors="replace")
        error = bytes(self.process.readAllStandardError()).decode("utf-8", errors="replace").strip()
        if status != QProcess.NormalExit or code:
            self._report(f"Desktop playback volume failed: {error or self.process.errorString()}")
            if current[0] == "list":
                self.values = {}
                self.changed.emit()
        elif current[0] == "list":
            try:
                entries = json.loads(output)
                values = {}
                for entry in entries:
                    name = entry["name"]
                    if name not in self.names:
                        continue
                    volume = max(channel["value"] for channel in entry["volume"].values())
                    db = NEG_INF if volume == 0 else 60 * math.log10(volume / 65536)
                    values[name] = (db, entry["mute"])
            except (ValueError, KeyError, TypeError) as exc:
                self.values = {}
                self.changed.emit()
                self._report(f"Cannot read desktop playback volume: {exc}")
            else:
                for name, _ in self.pending:
                    if name in self.names and name in self.values:
                        values[name] = self.values[name]
                self.values = values
                self._last_error = None
                self.changed.emit()
        else:
            self._last_error = None
        if self.pending:
            self._next()
        elif current[0] == "set":
            self.poll()
