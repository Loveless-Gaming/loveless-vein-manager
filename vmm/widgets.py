# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared pieces of the window: painted switches, pills and cards, the page banner, the left menu's page stack.
Everything painted also carries its text on the item, so screen readers and tests see the same words."""
import os

from PySide6.QtCore import QPoint, QEvent, QRect, QRectF, QSize, QSizeF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImageReader, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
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


def rounded(p, rect, r, fill=None, line=None, width=1):
    p.setPen(QPen(QColor(line), width) if line else Qt.NoPen)
    p.setBrush(QColor(fill) if fill else Qt.NoBrush)
    p.drawRoundedRect(QRectF(rect).adjusted(.5, .5, -.5, -.5), r, r)


def pill(p, x, cy, text, tone, font, right=None):
    """A rounded label with a sign in front. -> its width"""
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
    rounded(p, r, h / 2, None, c, 1.4)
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
    """Page title over a strip of artwork. The text side is always solid, so it stays readable; without art it is plain."""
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
        f = QFont(self.font())
        f.setPointSizeF(17 * theme.SCALE)
        f.setBold(True)
        return f

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.FontChange:
            self.restyle()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect()
        path = QPainterPath()
        path.addRoundedRect(QRectF(r), 6, 6)
        p.setClipPath(path)
        p.fillRect(r, QColor(theme.SLATE))
        pic = art(self.picture) if theme.ART else QPixmap()
        if not pic.isNull():
            w = min(r.width() * 62 // 100, r.height() * 7)
            p.drawPixmap(r.width() - w, 0, cover(pic, w, r.height(), self.devicePixelRatioF(), .8))
            g = QLinearGradient(r.width() - w, 0, r.width() - w * .35, 0)
            solid, clear = QColor(theme.SLATE), QColor(theme.SLATE)
            clear.setAlpha(0)
            g.setColorAt(0, solid)
            g.setColorAt(1, clear)
            p.fillRect(QRect(r.width() - w - 1, 0, w + 1, r.height()), g)
        x, fm = theme.px(16), QFontMetrics(self._big())
        p.setFont(self._big())
        p.setPen(QColor(theme.BONE))
        p.drawText(x, theme.px(5 if self.small() else 9) + fm.ascent(), self.title)
        p.setFont(self.font())
        p.setPen(QColor(theme.ASH))
        fs = QFontMetrics(self.font())
        # the line sits on the solid part: cut it there rather than run over the picture
        room = r.width() - 2 * x - (0 if pic.isNull() else w * 80 // 100)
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
                p.fillRect(QRect(r.left(), r.top(), theme.px(4), r.height() - 1), QColor(theme.EMBER))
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
                rounded(p, cap, 4, theme.RAISED, theme.EDGE)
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
        fill = theme.EMBER if on else theme.NIGHT
        rounded(p, r, r.height() / 2, fill if enabled else theme.BAND, (theme.EMBER if on else theme.EDGE) if enabled else theme.LINE, 1.5)
        d = r.height() - theme.px(7)
        x = r.right() - d - theme.px(3) if on else r.left() + theme.px(4)
        knob = QRect(x, r.center().y() - d // 2, d, d)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor((theme.INK if on else theme.ASH) if enabled else theme.LINE))
        p.drawEllipse(knob)
        if on and enabled:                                    # a tick beside the knob: on and off differ in shape, not only in colour
            p.setPen(QPen(QColor(theme.INK), max(1.6, theme.px(2)), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            cx, cy, s = r.left() + r.height() * .55, r.center().y() + .5, r.height() * .16
            path = QPainterPath()
            path.moveTo(cx - s, cy)
            path.lineTo(cx - s * .2, cy + s)
            path.lineTo(cx + s * 1.3, cy - s)
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
        if focus:
            p.setPen(QPen(QColor(theme.AMBER), 2))
            p.setBrush(Qt.NoBrush)
            f = r.adjusted(-3, -3, 3, 3)
            p.drawRoundedRect(f, f.height() / 2, f.height() / 2)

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
        path = QPainterPath()
        path.addRoundedRect(QRectF(r), 8, 8)
        p.fillPath(path, QColor(theme.PICK if sel else theme.BAND if opt.state & QStyle.State_MouseOver else theme.SLATE))
        ph = self.picture_height(r.width())
        pic = d.get('image') or (art('group-' + d.get('picture', 'other')) if theme.ART else None)
        p.setClipPath(path)
        if pic is not None and not pic.isNull():
            p.drawPixmap(r.left(), r.top(), cover(pic, r.width(), ph, view.devicePixelRatioF(), 1 if d.get('own') else .5))      # a shipped cover has its title at the bottom
        else:
            p.fillRect(QRect(r.left(), r.top(), r.width(), ph), QColor(theme.BAND))
        p.setClipping(False)
        pad = theme.px(12)
        x, w, y = r.left() + pad, r.width() - 2 * pad, r.top() + ph + theme.px(9)
        f = QFont(opt.font)
        f.setBold(True)
        f.setPointSizeF(opt.font.pointSizeF() * 1.1)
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
        rounded(p, by, 6, theme.EMBER if hot else theme.RAISED, theme.EMBER if hot else theme.EDGE)
        p.setFont(f if hot else opt.font)
        p.setPen(QColor(theme.INK if hot else theme.BONE))
        p.drawText(by, Qt.AlignCenter, d.get('button', ''))
        focus = view.hasFocus() and view.currentIndex() == ix
        rounded(p, r, 8, None, theme.AMBER if focus else theme.EMBER if sel else theme.LINE, 2.4 if focus or sel else 1)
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
    """A picture that fills its box, with rounded corners."""
    def __init__(self, ratio=.45):
        super().__init__()
        self.pm, self.ratio, self.usual, self.whole = QPixmap(), ratio, ratio, False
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
        self.ratio = min(.6, max(.3, self.pm.height() / self.pm.width())) if whole and not self.pm.isNull() else self.usual
        self.updateGeometry()
        self.setVisible(theme.ART and not self.pm.isNull())
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 6, 6)
        p.setClipPath(path)
        if self.whole:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.fillRect(self.rect(), QColor(theme.BAND))
            s = QSizeF(self.pm.size()).scaled(QSizeF(self.size()), Qt.KeepAspectRatio)
            p.drawPixmap(QRectF((self.width() - s.width()) / 2, (self.height() - s.height()) / 2, s.width(), s.height()), self.pm,
                         QRectF(self.pm.rect()))
        else:
            p.drawPixmap(0, 0, cover(self.pm, self.width(), self.height(), self.devicePixelRatioF()))
        p.end()
