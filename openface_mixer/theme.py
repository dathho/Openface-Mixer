"""Colours, fonts, the UI scale and the application stylesheet: the "Deep Ocean" look
(a deep ocean-blue field, near-black panels with hairline edges, cyan for signal, red for small
accents, Sora / JetBrains Mono / Michroma).

Scaling: every fixed size in the GUI goes through px(), which multiplies by the UI scale
chosen in the settings panel and rounds to whole pixels. The widgets are laid out larger or
smaller instead of being rasterised and stretched (what QT_SCALE_FACTOR does), so text and
lines stay sharp at every scale."""
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette

BG = QColor("#021d2e")       # the blue field
PANEL = QColor("#040e16")    # ink panels and strips
INK = "rgba(4,12,18,0.62)"
INK_DEEP = "rgba(4,12,18,0.93)"
HAIR = "rgba(255,255,255,0.07)"
HAIR_STRONG = "rgba(255,255,255,0.16)"
CYAN = QColor("#2ad4ff")
RED = QColor("#ff2a4f")
TEAL = QColor("#0090b0")
WARN = QColor("#ffb020")
ACCENT = CYAN                # selection / submix target
MUTE = QColor("#ffda45")
SOLO = RED
TEXT = QColor("#d9eef2")
SOFT = QColor("#9cc7cf")
DIM = QColor("#7d9299")
MUTED = "#6f8a94"            # hints and scale marks (4.7:1 on the blue field, readable text)
KIND_COLOR = {"in": QColor("#2ad4ff"), "play": QColor("#a77bff"), "out": QColor("#ff2a4f")}
GROUP_COLOR = {1: QColor("#ff2a4f"), 2: QColor("#ffb020"), 3: QColor("#2ad4ff"), 4: QColor("#ff7ad9")}
# the channel colour palette offered in the strip menu (TotalMix has a similar set)
CHANNEL_COLORS = (
    ("Red", "#ff2a4f"), ("Orange", "#ff7a2a"), ("Amber", "#ffb020"), ("Lime", "#b8e03a"),
    ("Green", "#56e39f"), ("Teal", "#2ad4ff"), ("Blue", "#4d8dff"), ("Violet", "#a77bff"),
    ("Pink", "#ff7ad9"), ("Grey", "#9cb0b8"),
)
# channel icons: (menu section, ((file name in icons/, menu label), ...)), in menu order
CHANNEL_ICONS = (
    ("Instruments", (
        ("guitar", "Guitar"), ("bass", "Bass"), ("upright-bass", "Upright bass"),
        ("ukulele", "Ukulele"), ("violin", "Violin"), ("harp", "Harp"), ("piano", "Keyboard"),
        ("keyboard-music", "Synth"), ("accordion", "Accordion"), ("drum", "Drums"),
        ("bongos", "Percussion"), ("trumpet", "Trumpet"), ("saxophone", "Sax"),
        ("flute", "Flute"), ("harmonica", "Harmonica"), ("mic-vocal", "Vocal"),
        ("mic", "Microphone"), ("music", "Music"),
    )),
    ("Studio", (
        ("circle-dot", "Record"), ("sliders-horizontal", "DAW"), ("amp", "Amp"),
        ("monitor-speaker", "Monitors"), ("headphones", "Headphones"),
        ("speaker", "Speakers"), ("volume-2", "Level"), ("megaphone", "Talkback"),
        ("metronome", "Click"), ("microphone-2", "Podcast"), ("broadcast", "Stream"),
        ("webcam", "Webcam"), ("vinyl", "Turntable"), ("cassette-tape", "Tape"),
        ("audio-waveform", "Waveform"), ("audio-lines", "Audio"), ("cable", "Line"),
        ("usb", "USB"), ("zap", "FX"),
    )),
    ("Devices", (
        ("laptop", "Computer"), ("monitor", "Desktop"), ("phone", "Phone"), ("tv", "TV"),
        ("radio", "Radio"), ("video", "Video"), ("film", "Film"), ("gamepad-2", "Game"),
        ("disc-3", "Disc"), ("star", "Star"),
    )),
)
ICON_DIR = Path(__file__).parent / "icons"
SANS = "Sora"
MONO = "JetBrains Mono"
MONO_STACK = "'JetBrains Mono', 'Noto Sans Mono', 'DejaVu Sans Mono', monospace"
DISPLAY = "Michroma"

SCALE = 1.0


def set_scale(scale):
    global SCALE
    SCALE = float(scale)


def px(n):
    """n logical pixels at 100%, scaled and rounded to whole pixels."""
    return max(1, int(round(n * SCALE))) if n else 0


def caption_html(text, color=None):
    """Wide-tracked small caps label, as the dashboard's panel titles."""
    return (f"<span style='color:{(color or DIM).name()};font-size:{px(9)}px;font-weight:600;"
            f"letter-spacing:{px(2.4)}px'>{text.upper()}</span>")


def font(family=SANS, size=12, weight=QFont.Normal):
    """A font in scaled pixels with light hinting: outlines stay true to the design instead of
    being snapped to the pixel grid, which made the small labels look jagged."""
    f = QFont(family)
    f.setPixelSize(px(size))
    f.setWeight(weight)
    f.setHintingPreference(QFont.PreferVerticalHinting)
    f.setStyleStrategy(QFont.PreferAntialias)
    return f


def key_label(text):
    """A dim 'key' label for a settings row, the value beside it in the normal text colour."""
    from PySide6.QtWidgets import QLabel
    lbl = QLabel(text)
    lbl.setObjectName("key")
    return lbl


from PySide6.QtCore import QPointF, QRectF, Qt, Signal  # noqa: E402
from PySide6.QtGui import QPainter, QPen  # noqa: E402
from PySide6.QtWidgets import QGroupBox, QWidget  # noqa: E402

QWIDGETSIZE_MAX = 16777215


def _saved_folds():
    from .config import load_ui
    raw = load_ui().get("section_folds")
    return {k: v for k, v in raw.items() if isinstance(v, bool)} if isinstance(raw, dict) else {}


class Section(QGroupBox):
    """A sidebar section: a box whose title is painted as a wide-tracked cyan caption, so it
    reads as a heading over the section's grey labels (QSS can't track letters). Unless
    collapsible is False, clicking the heading folds the section down to it, as a strip row
    folds; the mark at the right points down while it is open and right while it is folded.
    Which sections are folded is remembered by title in ui.json; folded=True is how a
    section starts until it has been opened."""

    fold_changed = Signal(bool)

    def __init__(self, title="", parent=None, collapsible=True, folded=False):
        super().__init__("", parent)
        self._title = title.upper()
        self._foldable = bool(title) and collapsible
        self._collapsed = self._foldable and _saved_folds().get(self._title, folded)
        self._applied = False        # a saved fold is applied at the first show, once filled
        self._hidden = []            # the widgets the fold hid, shown again when it opens
        self._over_head = False
        if self._foldable:
            self.setMouseTracking(True)

    def title_text(self):
        return self._title

    @property
    def collapsed(self):
        return self._collapsed

    def set_collapsed(self, on):
        on = bool(on) and self._foldable
        if self._applied and on == self._collapsed:
            return
        self._collapsed = on
        self._applied = True
        if on:
            self._hidden = [w for w in self.findChildren(
                QWidget, options=Qt.FindDirectChildrenOnly) if not w.isHidden()]
            for w in self._hidden:
                w.hide()
            self.setMaximumHeight(px(30))
        else:
            for w in self._hidden:
                w.show()
            self._hidden = []
            self.setMaximumHeight(QWIDGETSIZE_MAX)
        self.updateGeometry()
        self.update()

    def showEvent(self, e):
        super().showEvent(e)
        if self._collapsed and not self._applied:
            self.set_collapsed(True)

    def _in_head(self, pos):
        return self._foldable and pos.y() < px(30)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self._in_head(e.position()):
            self.set_collapsed(not self._collapsed)
            from .config import save_ui
            save_ui(section_folds={**_saved_folds(), self._title: self._collapsed})
            self.fold_changed.emit(self._collapsed)
        else:
            super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        over = self._in_head(e.position())
        if over != self._over_head:
            self._over_head = over
            self.setCursor(Qt.PointingHandCursor if over else Qt.ArrowCursor)
            self.update()
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        if self._over_head:
            self._over_head = False
            self.unsetCursor()
            self.update()
        super().leaveEvent(e)

    def paintEvent(self, e):
        super().paintEvent(e)
        if not self._title:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        f = font(SANS, 9, QFont.Bold)
        f.setLetterSpacing(QFont.AbsoluteSpacing, px(2.2))
        p.setFont(f)
        p.setPen(CYAN)
        p.drawText(QRectF(px(14), px(9), self.width() - px(48), px(14)),
                   Qt.AlignLeft | Qt.AlignVCenter, self._title)
        if not self._foldable:
            return
        # the fold mark, drawn as on a strip row's title
        p.setPen(QPen(QColor("white") if self._over_head else DIM, max(1.0, px(1.5)),
                      Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        x, y, a, b = self.width() - px(16), px(16), px(3), px(1.5)
        p.drawPolyline(
            [QPointF(x - b, y - a), QPointF(x + b, y), QPointF(x - b, y + a)] if self._collapsed
            else [QPointF(x - a, y - b), QPointF(x, y + b), QPointF(x + a, y - b)])


_icon_cache = {}


def icon_pixmap(name, color, size):
    """The channel icon `name` (see CHANNEL_ICONS) drawn in `color` at size x size pixels, or
    None if it is unknown or SVG support is missing (python3-pyside6.qtsvg on Debian)."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPainter, QPixmap
    try:
        from PySide6.QtSvg import QSvgRenderer
    except ImportError:
        return None
    color = QColor(color).name()
    key = (name, color, size)
    if key in _icon_cache:
        return _icon_cache[key]
    try:
        svg = (ICON_DIR / f"{name}.svg").read_text()
    except OSError:
        return None
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    QSvgRenderer(svg.replace("currentColor", color).encode()).render(p)
    p.end()
    _icon_cache[key] = pm
    return pm


FONT_DIR = Path(__file__).parent / "fonts"


def load_fonts():
    """Registers the bundled fonts (SIL Open Font License, see fonts/OFL-*.txt)."""
    for f in sorted(FONT_DIR.glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(f))


def compact_boxes(panel):
    """Tight margins in the settings panel's boxes (titles sit inside them, see QGroupBox)."""
    from PySide6.QtWidgets import QGridLayout, QGroupBox
    for box in panel.findChildren(QGroupBox):
        lay = box.layout()
        if lay is None:
            continue
        lay.setContentsMargins(px(14), px(2), px(14),
                               px(8) if box.objectName() == "desktopAudio" else px(14))
        if isinstance(lay, QGridLayout):
            lay.setHorizontalSpacing(px(6))
            if box.objectName() == "ports":
                lay.setVerticalSpacing(px(2))
            else:
                lay.setVerticalSpacing(px(2) if box.objectName() == "desktopAudio" else px(4))
                lay.setColumnMinimumWidth(0, px(96))   # values line up across the sections
        else:
            lay.setSpacing(px(4))


def apply_theme(app, scale=1.0):
    set_scale(scale)
    load_fonts()
    app.setStyle("Fusion")
    pal = QPalette()
    for role, col in [
        (QPalette.Window, BG), (QPalette.WindowText, TEXT),
        (QPalette.Base, QColor("#030a10")), (QPalette.AlternateBase, PANEL),
        (QPalette.Text, TEXT), (QPalette.Button, PANEL),
        (QPalette.ButtonText, TEXT), (QPalette.Highlight, CYAN),
        (QPalette.HighlightedText, QColor("#021012")), (QPalette.ToolTipBase, PANEL),
        (QPalette.ToolTipText, TEXT), (QPalette.PlaceholderText, DIM),
    ]:
        pal.setColor(role, col)
    app.setPalette(pal)
    app.setFont(font(SANS, 12))
    app.setStyleSheet(stylesheet())


def stylesheet():
    c, r, t, d, s = CYAN.name(), RED.name(), TEXT.name(), DIM.name(), SOFT.name()
    p = px
    return f"""
        QMainWindow, QStackedWidget > QWidget {{ background:{BG.name()}; }}
        QScrollArea, QScrollArea > QWidget > QWidget {{ background:transparent; }}
        QFrame#edge {{ background:qlineargradient(x1:0,x2:1,stop:0 transparent,stop:0.25 {c},
                      stop:0.75 {r},stop:1 transparent); max-height:1px; min-height:1px; }}
        QToolTip {{ background:#040e16; color:{t}; border:1px solid {HAIR_STRONG};
                   padding:{p(5)}px {p(8)}px; border-radius:{p(6)}px; }}
        QMenu {{ background:rgba(4,12,18,0.97); border:1px solid {HAIR_STRONG};
                border-radius:{p(8)}px; padding:{p(6)}px; }}
        QMenu::item {{ padding:{p(5)}px {p(18)}px; border-radius:{p(4)}px; color:{s}; }}
        QMenu::item:selected {{ background:rgba(42,212,255,0.12); color:white; }}
        QMenu::item:disabled {{ background:transparent; color:{MUTED}; }}
        QMenu::separator {{ height:1px; background:{HAIR}; margin:{p(4)}px {p(6)}px; }}
        QMenu::icon {{ margin-left:{p(6)}px; }}
        QPushButton {{ background:transparent; color:{t}; border:1px solid {HAIR_STRONG};
                      border-radius:{p(11)}px; padding:{p(3)}px {p(12)}px; }}
        QPushButton:hover {{ border-color:rgba(42,212,255,0.5); color:white; }}
        QPushButton:pressed {{ background:rgba(42,212,255,0.08); }}
        /* keyboard focus (buttons only take focus from Tab, see MainWindow.tab_focus_only) */
        QPushButton:focus, QToolButton:focus {{ border-color:rgba(42,212,255,0.8); }}
        QPushButton:disabled {{ color:{MUTED}; border-color:{HAIR}; }}
        QPushButton:checked {{ background:white; color:#0b0f1c; border-color:white; font-weight:600; }}
        QPushButton:checked:hover {{ background:{c}; border-color:{c}; color:#0b0f1c; }}
        QPushButton::menu-indicator {{ width:0; }}
        /* the top bar: every control 11 px and the same height, quiet selected states */
        QWidget#topbar QPushButton, QWidget#topbar QComboBox {{ font-size:{p(11)}px; }}
        QWidget#topbar QComboBox {{ padding:{p(3)}px {p(8)}px; border-radius:{p(11)}px;
                                   background:rgba(4,12,18,0.6); }}
        QWidget#topbar QComboBox::drop-down {{ width:{p(16)}px; }}
        QPushButton#gear {{ padding:{p(3)}px {p(6)}px; }}
        QPushButton#gear:checked {{ background:rgba(42,212,255,0.12); border-color:rgba(42,212,255,0.45); }}
        QPushButton#gear:checked:hover {{ background:rgba(42,212,255,0.2); }}
        QWidget#segment {{ background:rgba(4,12,18,0.6); border:1px solid {HAIR};
                          border-radius:{p(11)}px; }}
        QPushButton#segbtn {{ background:transparent; border:none; border-radius:{p(9)}px;
                             padding:{p(2)}px {p(14)}px; color:{d}; font-weight:500; }}
        QPushButton#segbtn:hover {{ color:white; }}
        QPushButton#segbtn:checked {{ background:rgba(255,255,255,0.09); color:white;
                                     font-weight:500; }}
        QPushButton#segbtn:checked:hover {{ background:rgba(255,255,255,0.12); color:white; }}
        QPushButton#segbtn:pressed {{ background:rgba(255,255,255,0.14); }}
        QPushButton#slot {{ background:transparent; border:1px solid {HAIR}; border-radius:{p(11)}px;
                           padding:0; color:{MUTED}; font-family:{MONO_STACK}; font-size:{p(9)}px;
                           min-width:{p(22)}px; max-width:{p(22)}px; min-height:{p(22)}px;
                           max-height:{p(22)}px; }}
        QPushButton#slot[filled="true"] {{ color:{t}; border-color:{HAIR_STRONG}; }}
        QPushButton#slot[active="true"] {{ color:{r}; border-color:{r}; font-weight:700; }}
        QPushButton#slot:hover {{ border-color:{c}; }}
        QPushButton#slot:pressed {{ background:rgba(42,212,255,0.16); }}
        QPushButton#store:checked {{ background:{r}; border-color:{r}; color:white; }}
        QLabel#lcd {{ background:rgba(4,12,18,0.6); color:{s}; border:1px solid {HAIR};
                     border-radius:{p(11)}px; padding:{p(4)}px {p(14)}px; font-family:{MONO_STACK};
                     font-size:{p(10)}px; }}
        QLabel#caption {{ color:{d}; font-size:{p(9)}px; font-weight:600; }}
        QLabel#toast {{ background:rgba(4,14,22,0.96); color:{t}; border:1px solid {HAIR_STRONG};
                       border-radius:{p(14)}px; padding:{p(6)}px {p(16)}px; font-size:{p(12)}px; }}
        QLabel#empty {{ color:{d}; font-size:{p(12)}px; }}
        QLabel#key {{ color:{d}; }}
        QLabel#hint {{ color:{MUTED}; font-size:{p(10)}px; }}
        QLabel#note {{ color:{s}; background:rgba(255,42,79,0.07); border-left:{p(2)}px solid {r};
                      border-radius:{p(3)}px; padding:{p(6)}px {p(8)}px; }}
        QComboBox {{ background:rgba(255,255,255,0.035); border:1px solid {HAIR};
                    border-radius:{p(6)}px; padding:{p(3)}px {p(8)}px; color:{t}; }}
        QComboBox:hover, QComboBox:focus {{ border-color:rgba(42,212,255,0.5); }}
        QComboBox:disabled {{ color:{MUTED}; }}
        QComboBox::drop-down {{ border:none; width:{p(18)}px; }}
        QComboBox QAbstractItemView {{ background:#040e16; border:1px solid {HAIR_STRONG};
                                      selection-background-color:rgba(42,212,255,0.15);
                                      selection-color:white; outline:0; padding:{p(4)}px; }}
        QFrame#sidebar {{ background:#040c13; border-left:1px solid {HAIR_STRONG}; }}
        QToolButton#sidebarclose {{ background:transparent; border:none; color:{d};
                                   font-size:{p(16)}px; padding:0; border-radius:{p(12)}px;
                                   min-width:{p(24)}px; min-height:{p(24)}px; }}
        QToolButton#sidebarclose:pressed {{ background:rgba(255,255,255,0.08); }}
        QToolButton#sidebarclose:hover {{ color:white; }}
        QGroupBox {{ background:transparent; border:none; border-top:1px solid {HAIR};
                    border-radius:0; margin-top:0; padding-top:{p(28)}px; }}
        QGroupBox::title {{ height:0; }}
        QFrame#sidebar QLabel {{ font-size:{p(11)}px; }}
        QFrame#sidebar QComboBox, QFrame#sidebar QCheckBox, QFrame#sidebar QPushButton,
        QFrame#sidebar QDoubleSpinBox {{ font-size:{p(11)}px; }}
        QFrame#sidebar QDoubleSpinBox {{ padding:{p(1)}px 0; }}
        QFrame#sidebar QDoubleSpinBox::up-button, QFrame#sidebar QDoubleSpinBox::down-button {{
            width:0; border:none; }}
        QFrame#sidebar QLabel#head {{ color:white; }}
        QGroupBox QPushButton {{ padding:{p(3)}px {p(10)}px; border-radius:{p(6)}px; }}
        QGroupBox QPushButton:checked {{ background:rgba(42,212,255,0.16); border-color:{c};
                                         color:{c}; font-weight:500; }}
        QGroupBox QPushButton:checked:hover {{ background:rgba(42,212,255,0.26); color:white; }}
        QGroupBox QComboBox {{ padding:{p(2)}px {p(2)}px {p(2)}px {p(7)}px; }}
        QGroupBox QComboBox::drop-down {{ width:{p(12)}px; }}
        QGroupBox#ports QLabel, QGroupBox#ports QComboBox {{ font-size:{p(10)}px; }}
        QGroupBox#ports QComboBox {{ padding:{p(1)}px {p(1)}px {p(1)}px {p(6)}px; }}
        QCheckBox {{ spacing:{p(6)}px; }}
        QCheckBox::indicator {{ width:{p(12)}px; height:{p(12)}px; border:1px solid {HAIR_STRONG};
                               border-radius:{p(3)}px; background:rgba(255,255,255,0.035); }}
        QCheckBox::indicator:hover {{ border-color:rgba(42,212,255,0.5); }}
        QCheckBox::indicator:checked {{ background:{c}; border-color:{c}; }}
        QCheckBox::indicator:disabled {{ border-color:{HAIR}; background:transparent; }}
        QDoubleSpinBox, QLineEdit {{ background:rgba(255,255,255,0.035); border:1px solid {HAIR};
                      border-radius:{p(6)}px; padding:{p(2)}px {p(6)}px; color:{t}; }}
        QDoubleSpinBox:focus, QLineEdit:focus {{ border-color:rgba(42,212,255,0.5); }}
        QScrollBar:horizontal {{ background:transparent; height:{p(6)}px; margin:{p(2)}px 0 0 0; }}
        QScrollBar::handle:horizontal {{ background:rgba(42,212,255,0.25); border-radius:{p(3)}px;
                                        min-width:{p(40)}px; }}
        QScrollBar::handle:horizontal:hover {{ background:{c}; }}
        QScrollBar:vertical {{ background:transparent; width:{p(6)}px; }}
        QScrollBar::handle:vertical {{ background:rgba(42,212,255,0.25); border-radius:{p(3)}px;
                                      min-height:{p(40)}px; }}
        QScrollBar::add-line, QScrollBar::sub-line {{ width:0; height:0; }}
        QScrollBar::add-page, QScrollBar::sub-page {{ background:none; }}
    """
