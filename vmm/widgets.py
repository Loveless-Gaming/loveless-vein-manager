# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared pieces of the window: painted switches, pills and cards, the page banner, the left menu's page stack.
Everything painted also carries its text on the item, so screen readers and tests see the same words."""
import os

from PySide6.QtCore import QPoint, QEvent, QRect, QRectF, QSize, QSizeF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QImageReader, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QLabel, QLayout, QPushButton, QSizePolicy, QStackedWidget, QStyle, QStyledItemDelegate, QTreeWidget, QVBoxLayout, QWidget

from . import icons, theme

ROLE_ID, ROLE_SUB, ROLE_TONE = Qt.UserRole, Qt.UserRole + 1, Qt.UserRole + 2
TONE = {'good': ('GOOD', '\u2713'), 'warn': ('WARN', '!'), 'bad': ('BAD', '\u2715'), 'none': ('ASH', '?'), 'info': ('INFO', 'i')}     # colour + sign, never colour alone
_art, _fit = {}, {}


def art(name):
    """A bundled picture, or a null pixmap (pictures are decoration: everything works without them)."""
    if name not in _art:
        p = theme.resource('assets', 'art', '%s.jpg' % name)
        _art[name] = QPixmap(p) if os.path.isfile(p) else QPixmap()
    return _art[name]


KINDS = ((b'\x89PNG\r\n\x1a\n', b'png'), (b'\xff\xd8\xff', b'jpeg'), (b'RIFF', b'webp'))


def load_picture(path, width=640):
    """A picture out of a mod's archive, or a null pixmap. Nobody has checked these files, so: only three kinds, told by their first
    bytes, and nothing huge."""
    try:
        if os.path.getsize(path) > 12 << 20:
            return QPixmap()
        with open(path, 'rb') as fh:
            head = fh.read(12)
    except OSError:
        return QPixmap()
    kind = next((k for sign, k in KINDS if head.startswith(sign)), None)
    if not kind or kind == b'webp' and head[8:] != b'WEBP':
        return QPixmap()
    r = QImageReader(path, kind)
    r.setAutoDetectImageFormat(False)
    size = r.size()
    if not size.isValid() or max(size.width(), size.height()) > 8192:
        return QPixmap()
    if size.width() > width:
        r.setScaledSize(QSize(width, max(1, round(size.height() * width / size.width()))))
    return QPixmap.fromImage(r.read())


def cover(pm, w, h, dpr=1.0, down=.5):
    """The picture scaled and cropped to fill w x h; down: which part of a picture that is too tall is kept (0 top, 1 bottom)."""
    if pm.isNull() or w < 1 or h < 1:
        return QPixmap()
    key = (pm.cacheKey(), w, h, dpr, down)
    if key in _fit:
        return _fit[key]
    out = pm.scaled(QSize(round(w * dpr), round(h * dpr)), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    out = out.copy((out.width() - round(w * dpr)) // 2, round((out.height() - round(h * dpr)) * down), round(w * dpr), round(h * dpr))
    out.setDevicePixelRatio(dpr)
    if len(_fit) > 150:
        _fit.clear()
    _fit[key] = out
    return out


BAYER = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))


def pixels(pm, w, h, dpr=1.0, down=.5, dissolve=0):
    """One of our own pictures as the site shows them: big square dots and few colours, at any size.
    dissolve: how much of the width, from the left, breaks up into single dots."""
    if pm.isNull() or w < 1 or h < 1:
        return QPixmap()
    key = ('dots', pm.cacheKey(), w, h, dpr, down, dissolve)
    if key in _fit:
        return _fit[key]
    dot, W, H = max(1, round(2 * dpr)), round(w * dpr), round(h * dpr)
    lw, lh = -(-W // dot), -(-H // dot)
    im = pm.toImage().scaled(QSize(lw, lh), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    im = im.copy((im.width() - lw) // 2, round((im.height() - lh) * down), lw, lh).convertToFormat(QImage.Format_RGB32)
    p = QPainter(im)
    p.setCompositionMode(QPainter.CompositionMode_Plus)
    p.drawTiledPixmap(im.rect(), _dither())
    p.end()
    im = im.convertToFormat(QImage.Format_RGB444, Qt.ThresholdDither).convertToFormat(QImage.Format_ARGB32_Premultiplied)      # 16 steps per colour
    edge = round(lw * dissolve)
    if edge:
        mask = QImage(edge, 4, QImage.Format_ARGB32_Premultiplied)
        mask.fill(Qt.transparent)
        for y in range(4):
            for x in range(edge):
                if x / edge * 16 > BAYER[y][x % 4]:
                    mask.setPixel(x, y, 0xffffffff)
        p = QPainter(im)
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        p.drawTiledPixmap(QRect(0, 0, edge, lh), QPixmap.fromImage(mask))
        p.end()
    out = QPixmap.fromImage(im.scaled(lw * dot, lh * dot).copy(0, 0, W, H))
    out.setDevicePixelRatio(dpr)
    if len(_fit) > 150:
        _fit.clear()
    _fit[key] = out
    return out


def _dither():
    im = QImage(4, 4, QImage.Format_RGB32)
    for y in range(4):
        for x in range(4):
            v = BAYER[y][x]
            im.setPixel(x, y, 0xff000000 | v << 16 | v << 8 | v)
    return QPixmap.fromImage(im)


def box(p, rect, fill=None, line=None, width=1):
    """A square box, its line just inside rect."""
    if fill:
        p.fillRect(rect, QColor(fill))
    if line:
        p.setPen(QPen(QColor(line), width, Qt.SolidLine, Qt.SquareCap, Qt.MiterJoin))
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRectF(rect).adjusted(width / 2, width / 2, -width / 2, -width / 2))


def raised(p, rect, fill, light, dark, width=2):
    """A button as the style sheet draws them: light above and left, dark below and right."""
    p.fillRect(rect, QColor(dark))
    p.fillRect(rect.adjusted(0, 0, -width, -width), QColor(light))
    p.fillRect(rect.adjusted(width, width, -width, -width), QColor(fill))


def pill(p, x, cy, text, tone, font, right=None):
    """A square label with a sign in front. -> its width"""
    colour, sign = TONE[tone]
    c = getattr(theme, colour)
    f = QFont(font)
    f.setPointSizeF(font.pointSizeF() * .92)
    fm = QFontMetrics(f)
    h, pad = fm.height() + theme.px(5), theme.px(9)
    room = (right - x - 2 * pad) if right else 10000
    t = fm.elidedText('%s  %s' % (sign, text), Qt.ElideRight, room)
    w = fm.horizontalAdvance(t) + 2 * pad
    r = QRect(x, cy - h // 2, w, h)
    box(p, r, theme.NIGHT, c, 2 if theme.SCALE > 1.2 else 1)
    p.setFont(f)
    p.setPen(QColor(c))
    p.drawText(r, Qt.AlignCenter, t)
    return w


# ------------------------------------------------------------------ left menu + pages
class Pages(QStackedWidget):
    """The pages behind the left menu. title() may carry a count, such as 'Health (2)'."""
    def __init__(self, side):
        super().__init__()
        self.side, self.buttons, self.names = side, [], []

    def add(self, page, name, icon, tip=''):
        b = QPushButton(name)
        b.setObjectName('nav')
        b.setCheckable(True)
        b.setAutoExclusive(True)
        b.setProperty('icon_name', icon)
        b.setAccessibleName(name)
        n = self.addWidget(page)
        b.setToolTip('%s  (Ctrl+%d)' % (tip or name, n + 1) if n < 9 else tip or name)
        b.clicked.connect(lambda *_: self.setCurrentWidget(page))
        self.side.addWidget(b)
        self.buttons.append(b)
        self.names.append(name)
        if n == 0:
            b.setChecked(True)
        return b

    def setCurrentWidget(self, w):
        super().setCurrentWidget(w)
        self.buttons[self.indexOf(w)].setChecked(True)

    def open(self, name):
        self.setCurrentWidget(self.page(name))

    def page(self, name):
        return self.widget(self.names.index(name))

    def note(self, page, text=''):
        i = self.indexOf(page)
        self.buttons[i].setText(self.names[i] + ('  (%s)' % text if text else ''))
        self.buttons[i].setAccessibleName(self.names[i] + (', ' + text if text else ''))

    def restyle(self):
        f = QFont(self.font())
        f.setBold(True)
        w = max(QFontMetrics(f).horizontalAdvance(n + '  (00)') for n in self.names) + theme.px(20 + 8 + 10 + 10 + 14)
        for b in self.buttons:
            b.setMinimumWidth(w)
            b.setIcon(icons.icon(b.property('icon_name'), theme.BONE, theme.px(20)))
            b.setIconSize(QSize(theme.px(20), theme.px(20)))


class Banner(QWidget):
    """Page title in a window frame like the site's, with a strip of artwork. The text side is always solid, so it stays readable; without art it is plain."""
    def __init__(self, title, line, picture):
        super().__init__()
        self.title, self.line, self.picture = title, line, picture
        self.setAccessibleName(title)
        self.setAccessibleDescription(line)
        self.restyle()

    def restyle(self):
        big = QFontMetrics(self._big())
        self.setFixedHeight(big.height() + (theme.px(10) if self.small() else QFontMetrics(self.font()).height() + theme.px(22)))
        self.update()

    def small(self):
        """Big text in a low window: one line, so the page itself keeps its room."""
        return self.window().height() / theme.SCALE < 560

    def _big(self):
        return theme.head(17)

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.FontChange:
            self.restyle()

    def paintEvent(self, _):
        p = QPainter(self)
        r = self.rect()
        p.fillRect(r, QColor(theme.SLATE))
        pic, taken = art(self.picture) if theme.ART else QPixmap(), 0
        if not pic.isNull():
            wide = min(r.width() * 62 // 100, r.height() * 7)
            taken = wide * 80 // 100
            p.drawPixmap(r.width() - wide, 0, pixels(pic, wide, r.height(), self.devicePixelRatioF(), .8, .25 if theme.NAME == 'day' else .6))
        box(p, r, None, theme.BONE, 2)                        # paper, a gap, then the thin line, like a window of the site
        box(p, r.adjusted(2, 2, -2, -2), None, theme.SLATE, 2)
        box(p, r.adjusted(4, 4, -4, -4), None, theme.FRAME, 1)
        x, fm = theme.px(16), QFontMetrics(self._big())
        p.setFont(self._big())
        p.setPen(QColor(theme.BONE))
        p.drawText(x, theme.px(5 if self.small() else 9) + fm.ascent(), self.title)
        p.setFont(self.font())
        p.setPen(QColor(theme.ASH))
        fs = QFontMetrics(self.font())
        # the line sits on the solid part: cut it there rather than run over the picture
        room = r.width() - 2 * x - taken
        y = theme.px(12) + fm.height() + fs.ascent()
        if self.small():
            t = fm.horizontalAdvance(self.title) + theme.px(18)
            x, room, y = x + t, room - t, theme.px(5) + fm.ascent()
        p.drawText(x, y, fs.elidedText(self.line, Qt.ElideRight, room))
        p.end()


class Flow(QLayout):
    """Buttons in a row that go on in a new row when the window is narrow or the text is big."""
    def __init__(self, gap=8):
        super().__init__()
        self.items, self.gap = [], gap
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, it):
        self.items.append(it)

    def count(self):
        return len(self.items)

    def itemAt(self, i):
        return self.items[i] if 0 <= i < len(self.items) else None

    def takeAt(self, i):
        return self.items.pop(i) if 0 <= i < len(self.items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self._place(QRect(0, 0, w, 0), False)

    def setGeometry(self, r):
        super().setGeometry(r)
        self._place(r, True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        s = QSize()
        for it in self.items:
            s = s.expandedTo(it.minimumSize())
        return s

    def _place(self, r, move):
        x, y, tall = r.x(), r.y(), 0
        for it in self.items:
            if it.isEmpty():                                  # hidden
                continue
            s = it.sizeHint()
            if x > r.x() and x + s.width() > r.x() + r.width():
                x, y, tall = r.x(), y + tall + self.gap, 0
            if move:
                it.setGeometry(QRect(QPoint(x, y), s))
            x, tall = x + s.width() + self.gap, max(tall, s.height())
        return y + tall - r.y()


def page(title, line, picture):
    """-> (widget, layout) with the banner on top."""
    w = QWidget()
    v = QVBoxLayout(w)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(10)
    w.banner = Banner(title, line, picture)
    v.addWidget(w.banner)
    return w, v


def label(text='', name='', wrap=True):
    """Always plain text: names and descriptions come from other people."""
    lab = QLabel(text)
    lab.setTextFormat(Qt.PlainText)
    lab.setWordWrap(wrap)
    if name:
        lab.setObjectName(name)
    return lab


def button(text, fn, primary=False, tip=''):
    b = QPushButton(text)
    b.clicked.connect(lambda *_: fn())
    if primary:
        b.setObjectName('primary')
    if tip:
        b.setToolTip(tip)
    return b


def calm(table):
    """The same quiet table everywhere: no grid, headings on the left, Tab leaves the table."""
    table.setShowGrid(False)
    table.setTabKeyNavigation(False)
    table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    table.horizontalHeader().setHighlightSections(False)
    table.verticalHeader().setVisible(False)


def clear(layout):
    while layout.count():
        it = layout.takeAt(0)
        if it.widget():
            it.widget().hide()
            it.widget().deleteLater()
        elif it.layout():
            clear(it.layout())


# ------------------------------------------------------------------ the mod list
C_ON, C_MOD, C_FITS, C_KEYS, C_NOTE, C_VER = range(6)


class ModDelegate(QStyledItemDelegate):
    """Paints switch, two-line name, pill, key caps and notice; the check state itself stays Qt's, so Space works."""
    def sizeHint(self, opt, ix):
        fm = QFontMetrics(opt.font)
        return QSize(60, (fm.height() + theme.px(12)) if not ix.parent().isValid() else fm.height() * 2 + theme.px(13))

    def paint(self, p, opt, ix):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r, tree = opt.rect, opt.widget
        if not ix.parent().isValid():
            self.group(p, opt, ix, tree)
            p.restore()
            return
        cur = tree.currentIndex().siblingAtColumn(0) == ix.siblingAtColumn(0)
        p.fillRect(r, QColor(theme.PICK if opt.state & QStyle.State_Selected else theme.BAND if opt.state & QStyle.State_MouseOver else theme.SLATE))
        p.setPen(QColor(theme.LINE))
        p.drawLine(r.bottomLeft(), r.bottomRight())
        col, pad = ix.column(), theme.px(8)
        enabled = bool(ix.siblingAtColumn(0).flags() & Qt.ItemIsEnabled)
        text = ix.data(Qt.DisplayRole) or ''
        if col == C_ON:
            if opt.state & QStyle.State_Selected:
                p.fillRect(QRect(r.left(), r.top(), theme.px(4), r.height() - 1), QColor(theme.AMBER))
            self.switch(p, self.switch_rect(r), Qt.CheckState(ix.data(Qt.CheckStateRole)) == Qt.Checked, enabled, cur and tree.hasFocus())
        elif col == C_MOD:
            f = QFont(opt.font)
            f.setBold(True)
            fm, fs = QFontMetrics(f), QFontMetrics(opt.font)
            y = r.top() + (r.height() - fm.height() - fs.height()) // 2
            p.setFont(f)
            p.setPen(QColor(theme.BONE if enabled else theme.ASH))
            p.drawText(r.left() + pad, y + fm.ascent(), fm.elidedText(text, Qt.ElideRight, r.width() - 2 * pad))
            p.setFont(opt.font)
            p.setPen(QColor(theme.ASH))
            p.drawText(r.left() + pad, y + fm.height() + fs.ascent(), fs.elidedText(ix.data(ROLE_SUB) or '', Qt.ElideRight, r.width() - 2 * pad))
        elif col == C_FITS:
            pill(p, r.left() + pad, r.center().y(), text, ix.data(ROLE_TONE) or 'none', opt.font, r.right() - pad // 2)
        elif col == C_KEYS:
            fm, x = QFontMetrics(opt.font), r.left() + pad
            p.setFont(opt.font)
            for k in [k for k in text.split(', ') if k]:
                w, h = fm.horizontalAdvance(k) + theme.px(12), fm.height() + theme.px(4)
                if x + w > r.right():
                    if x == r.left() + pad:                   # one long key: show what fits
                        w = r.right() - x
                    else:
                        p.setPen(QColor(theme.ASH))
                        p.drawText(QRect(x, r.top(), r.right() - x, r.height()), Qt.AlignVCenter, '+')
                        break
                cap = QRect(x, r.center().y() - h // 2, w, h)
                box(p, cap, theme.RAISED, theme.EDGE)
                p.setPen(QColor(theme.BONE))
                p.drawText(cap, Qt.AlignCenter, fm.elidedText(k, Qt.ElideRight, w - 4))
                x += w + theme.px(4)
        else:
            tone = ix.data(ROLE_TONE)
            p.setFont(opt.font)
            p.setPen(QColor(getattr(theme, TONE[tone][0]) if tone else theme.ASH))
            fm = QFontMetrics(opt.font)
            t = (TONE[tone][1] + '  ' if tone and text else '') + text
            p.drawText(r.adjusted(pad, 0, -2, 0), Qt.AlignVCenter, fm.elidedText(t, Qt.ElideRight, r.width() - pad - 2))
        p.restore()

    def group(self, p, opt, ix, tree):
        r = QRect(0, opt.rect.top(), tree.viewport().width(), opt.rect.height())
        if ix.column():
            return
        p.setClipping(False)
        p.fillRect(r, QColor(theme.BAND))
        f = QFont(opt.font)
        f.setBold(True)
        fm = QFontMetrics(f)
        x, y = theme.px(12), r.top() + (r.height() - fm.height()) // 2 + fm.ascent()
        p.setFont(f)
        p.setPen(QColor(theme.BONE))
        p.drawText(x, y, '\u25be' if tree.isExpanded(ix) else '\u25b8')
        t = ix.data(ROLE_ID)
        p.drawText(x + theme.px(18), y, t)
        p.setFont(opt.font)
        p.setPen(QColor(theme.ASH))
        p.drawText(x + theme.px(18) + fm.horizontalAdvance(t) + theme.px(12), y, ix.data(ROLE_SUB) or '')
        if tree.hasFocus() and tree.currentIndex().siblingAtColumn(0) == ix:
            p.setPen(QPen(QColor(theme.AMBER), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRect(r.adjusted(1, 1, -2, -2))

    @staticmethod
    def switch_rect(r):
        w, h = theme.px(36), theme.px(20)
        return QRect(r.left() + theme.px(12), r.center().y() - h // 2, w, h)

    @staticmethod
    def switch(p, r, on, enabled, focus):
        """A square slide switch. On is gold with a tick, off is empty: they differ in shape too, not only in colour."""
        line = (theme.AMBER if on else theme.EDGE) if enabled else theme.LINE
        box(p, r, theme.BAND if not enabled else theme.AMBER if on else theme.NIGHT, line, 2)
        d = r.height() - theme.px(8)
        x = r.right() + 1 - d - theme.px(4) if on else r.left() + theme.px(4)
        p.fillRect(QRect(x, r.top() + (r.height() - d) // 2, d, d), QColor((theme.NIGHT if on else theme.ASH) if enabled else theme.LINE))
        if on and enabled:
            s = max(1, theme.px(2))                           # the tick, in square dots
            cx, cy = r.left() + theme.px(6), r.top() + r.height() // 2
            for dx, dy in ((0, 0), (1, 1), (2, 0), (3, -1), (4, -2)):
                p.fillRect(QRect(cx + dx * s, cy + dy * s - s // 2, s, s + s // 2), QColor(theme.NIGHT))
        if focus:
            box(p, r.adjusted(-4, -4, 4, 4), None, theme.BONE if on else theme.AMBER, 2)

    def editorEvent(self, e, model, opt, ix):
        """One click anywhere in the switch column flips it."""
        if e.type() == QEvent.MouseButtonRelease and ix.column() == C_ON and ix.parent().isValid() and e.button() == Qt.LeftButton:
            opt.widget.flip(ix)
            return True
        return False


class ModList(QTreeWidget):
    toggled = Signal(object, bool)                            # the user flipped this mod

    def __init__(self):
        super().__init__()
        self.setColumnCount(6)
        self.setHeaderLabels(['On', 'Mod', 'Your VEIN', 'Key', 'Notice', 'Version'])
        self.setRootIsDecorated(False)
        self.setIndentation(0)
        self.setItemDelegate(ModDelegate(self))
        self.setMouseTracking(True)
        self.setAllColumnsShowFocus(True)
        self.setExpandsOnDoubleClick(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setAccessibleName('Your mods')
        self.setAccessibleDescription('Arrow keys move, Space turns a mod on or off, left and right close and open a group.')
        self.header().setSectionsMovable(False)
        self.header().setStretchLastSection(False)
        self.itemClicked.connect(lambda it, _c: it.setExpanded(not it.isExpanded()) if it.parent() is None else None)

    def flip(self, ix):
        it = self.itemFromIndex(ix.siblingAtColumn(0))
        if it is None or it.parent() is None or not it.flags() & Qt.ItemIsEnabled:
            return
        on = it.checkState(0) != Qt.Checked
        it.setCheckState(0, Qt.Checked if on else Qt.Unchecked)
        self.toggled.emit(it, on)

    def keyPressEvent(self, e):
        it = self.currentItem()
        if e.key() == Qt.Key_Space and it is not None:
            if it.parent() is None:
                it.setExpanded(not it.isExpanded())
            else:
                self.flip(self.currentIndex())
            return
        super().keyPressEvent(e)

    def drawBranches(self, *_):
        pass

    def fit(self):
        """Columns for the current text size; the least needed ones go first when the window is narrow."""
        fm, w = QFontMetrics(self.font()), self.viewport().width()
        def adv(t):
            return fm.horizontalAdvance(t) + theme.px(28)
        need = {C_ON: theme.px(60), C_FITS: adv('!  Not tested yet') + theme.px(4), C_KEYS: adv('Ctrl+Shift') + theme.px(12),
                C_NOTE: adv('!  Overlaps another'), C_VER: adv('1.10.10-f')}
        room = w - need[C_ON] - fm.averageCharWidth() * 24
        for c in (C_FITS, C_NOTE, C_KEYS, C_VER):             # most useful first
            show = room >= need[c]
            self.setColumnHidden(c, not show)
            room -= need[c] if show else 0
        for c, n in need.items():
            self.setColumnWidth(c, n)
        self.setColumnWidth(C_MOD, max(80, w - sum(n for c, n in need.items() if not self.isColumnHidden(c))))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fit()


# ------------------------------------------------------------------ Discover cards
class CardDelegate(QStyledItemDelegate):
    """One mod as a card. The item holds: DisplayRole = everything as text, ROLE_ID = dict for painting."""
    pressed = Signal(int)

    def paint(self, p, opt, ix):
        d = ix.data(ROLE_ID) or {}
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = opt.rect.adjusted(theme.px(5), theme.px(5), -theme.px(5), -theme.px(5))
        sel, view = opt.state & QStyle.State_Selected, opt.widget
        p.fillRect(r, QColor(theme.PICK if sel else theme.BAND if opt.state & QStyle.State_MouseOver else theme.SLATE))
        ph = self.picture_height(r.width())
        pic = d.get('image')
        ours = None if pic else art('group-' + d.get('picture', 'other')) if theme.ART else None
        if ours is not None and not ours.isNull():
            p.drawPixmap(r.left(), r.top(), pixels(ours, r.width(), ph, view.devicePixelRatioF()))
        elif pic is not None and not pic.isNull():
            p.drawPixmap(r.left(), r.top(), cover(pic, r.width(), ph, view.devicePixelRatioF(), 1 if d.get('own') else .5))      # a shipped cover has its title at the bottom
        else:
            p.fillRect(QRect(r.left(), r.top(), r.width(), ph), QColor(theme.BAND))
        p.fillRect(QRect(r.left(), r.top() + ph, r.width(), 2), QColor(theme.FRAME))
        pad = theme.px(12)
        x, w, y = r.left() + pad, r.width() - 2 * pad, r.top() + ph + theme.px(9)
        f = theme.head(12)
        fm, fs = QFontMetrics(f), QFontMetrics(opt.font)
        p.setFont(f)
        p.setPen(QColor(theme.BONE))
        p.drawText(x, y + fm.ascent(), fm.elidedText(d.get('name', ''), Qt.ElideRight, w))
        y += fm.height() + theme.px(2)
        p.setFont(opt.font)
        p.setPen(QColor(theme.ASH))
        for line in two_lines(fs, d.get('summary', ''), w):
            p.drawText(x, y + fs.ascent(), line)
            y += fs.height()
        by = self.button_rect(opt, ix)
        p.drawText(x, by.top() - theme.px(8) - fs.descent(), fs.elidedText(d.get('facts', ''), Qt.ElideRight, w))
        pill(p, x, by.center().y(), d.get('state', ''), d.get('tone', 'none'), opt.font, by.left() - theme.px(6))
        hot = d.get('button') in ('Get', 'Update')
        raised(p, by, *((theme.EMBER, theme.REDHI, theme.REDLO) if hot else (theme.RAISED, theme.HI, theme.LO)))
        fb = QFont(opt.font)
        fb.setBold(hot)
        p.setFont(fb)
        p.setPen(QColor(theme.INK if hot else theme.BONE))
        p.drawText(by, Qt.AlignCenter, d.get('button', ''))
        focus = view.hasFocus() and view.currentIndex() == ix
        box(p, r, None, theme.AMBER if focus else theme.BONE if sel else theme.FRAME, 3 if focus else 2)
        p.restore()

    @staticmethod
    def picture_height(w):
        return round(w * .42)

    @classmethod
    def size(cls, w, font):
        fs = QFontMetrics(font)
        return QSize(w, cls.picture_height(w - 2 * theme.px(5)) + round(fs.height() * 5.4) + theme.px(68))

    def sizeHint(self, opt, ix):
        return opt.widget.gridSize()

    def button_rect(self, opt, ix):
        r = opt.rect.adjusted(theme.px(5), theme.px(5), -theme.px(5), -theme.px(5))
        fm = QFontMetrics(opt.font)
        w, h = fm.horizontalAdvance((ix.data(ROLE_ID) or {}).get('button', '')) + theme.px(30), fm.height() + theme.px(12)
        return QRect(r.right() - theme.px(11) - w, r.bottom() - theme.px(11) - h, w, h)

    def editorEvent(self, e, model, opt, ix):
        if e.type() == QEvent.MouseButtonRelease and e.button() == Qt.LeftButton and self.button_rect(opt, ix).contains(e.position().toPoint()):
            self.pressed.emit(ix.row())
            return True
        return False


def two_lines(fm, text, w):
    words, line = text.split(), ''
    for i, word in enumerate(words):
        t = (line + ' ' + word).strip()
        if fm.horizontalAdvance(t) > w and line:
            return [line, fm.elidedText(' '.join(words[i:]), Qt.ElideRight, w)]
        line = t
    return [fm.elidedText(line, Qt.ElideRight, w)]


class Picture(QWidget):
    """A picture that fills its box, in a thin frame. Our own are shown in pixels, those of mods stay as they are."""
    def __init__(self, ratio=.45):
        super().__init__()
        self.pm, self.ratio, self.usual, self.whole, self.ours = QPixmap(), ratio, ratio, False, False
        sp = QSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        sp.setHeightForWidth(True)                            # so the layout keeps room for it
        self.setSizePolicy(sp)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return round(w * self.ratio)

    def sizeHint(self):
        return QSize(200, round(200 * self.ratio))

    def show_picture(self, pm, whole=False):
        """whole: nothing may be cut off (a mod's own cover has its name on it); the box takes the picture's shape."""
        self.pm, self.whole = pm if pm is not None else QPixmap(), whole
        self.ours = self.pm.cacheKey() in [a.cacheKey() for a in _art.values()]
        self.ratio = min(.6, max(.3, self.pm.height() / self.pm.width())) if whole and not self.pm.isNull() else self.usual
        self.updateGeometry()
        self.setVisible(theme.ART and not self.pm.isNull())
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if self.whole:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.fillRect(self.rect(), QColor(theme.BAND))
            s = QSizeF(self.pm.size()).scaled(QSizeF(self.size()), Qt.KeepAspectRatio)
            p.drawPixmap(QRectF((self.width() - s.width()) / 2, (self.height() - s.height()) / 2, s.width(), s.height()), self.pm,
                         QRectF(self.pm.rect()))
        else:
            p.drawPixmap(0, 0, (pixels if self.ours else cover)(self.pm, self.width(), self.height(), self.devicePixelRatioF()))
        box(p, self.rect(), None, theme.FRAME, 2)
        p.end()
