# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Notices: what the manager has to say, in a corner of the window in place of a message box. They go by themselves (the ones that need the
user stay), and the bell in the top bar keeps the last ones. Questions that decide something still ask in a box of their own."""
import time

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from PySide6.QtGui import QAccessible
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from . import theme
from .widgets import TONE, Flow, button, label

SHOWN, KEPT, LINES = 3, 60, 700


class Notice:
    def __init__(self, text, tone='info', actions=(), stay=False):
        self.text, self.tone, self.actions, self.stay, self.time = text, tone, list(actions), stay, time.time()


class Card(QFrame):
    """One notice. used: called after a button or the cross was clicked."""
    def __init__(self, notice, used, cross=True):
        super().__init__()
        self.notice = notice
        self.setObjectName('notice')
        self.setProperty('tone', notice.tone)
        self.setAttribute(Qt.WA_StyledBackground)
        v = QVBoxLayout(self)
        v.setContentsMargins(theme.px(12), theme.px(8), theme.px(8), theme.px(10))
        row = QHBoxLayout()
        colour, sign = TONE[notice.tone]
        s = QLabel(sign)
        s.setStyleSheet('color: %s; font-weight: bold;' % getattr(theme, colour))
        row.addWidget(s, 0, Qt.AlignTop)
        text = notice.text if len(notice.text) <= LINES else notice.text[:LINES].rsplit(' ', 1)[0] + ' ...'
        self.words = label(text)
        self.words.setTextInteractionFlags(Qt.TextSelectableByMouse)
        for w in (s, self.words) if cross else ():             # level with the cross, also when the words take two lines
            w.setContentsMargins(0, theme.px(5), 0, 0)
        row.addWidget(self.words, 1, Qt.AlignTop)
        if cross:
            x = button('\u2715', lambda: used(self))
            x.setObjectName('flat')
            x.setAccessibleName('Close this notice')
            row.addWidget(x, 0, Qt.AlignTop)
        v.addLayout(row)
        if notice.actions:
            row = Flow()
            for n, (words, fn) in enumerate(notice.actions):
                row.addWidget(button(words, lambda fn=fn: (used(self), fn()), n == 0))
            v.addLayout(row)


class Notices(QObject):
    """The stack in the corner and the list behind the bell."""
    def __init__(self, win, host):
        super().__init__(win)
        self.win, self.host, self.all, self.unread = win, host, [], 0
        self.box = QWidget(host)
        self.box.setObjectName('clear')
        self.lay = QVBoxLayout(self.box)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(8)
        self.box.hide()
        self.cards = []
        self.changed = lambda: None
        host.installEventFilter(self)

    def add(self, text, tone='info', actions=(), stay=False):
        n = Notice(text, tone, actions, stay)
        self.all = (self.all + [n])[-KEPT:]
        self.unread += 1
        while len(self.cards) >= SHOWN:                       # the oldest that may go makes room; it stays behind the bell
            self.drop(next((c for c in self.cards if not c.notice.stay), self.cards[0]))
        c = Card(n, self.used)
        c.setAccessibleName(text)
        self.cards.append(c)
        self.lay.addWidget(c)
        c.time_left = 0 if stay else 20 if actions else max(7, min(20, len(text) // 14))
        self.place()
        if not stay:
            c.timer = QTimer(c)
            c.timer.setInterval(1000)
            c.timer.timeout.connect(lambda: self.second(c))
            c.timer.start()
        self.speak(c, text)
        self.changed()
        return n

    def speak(self, card, text):
        """For screen readers."""
        try:
            from PySide6.QtGui import QAccessibleAnnouncementEvent
            QAccessible.updateAccessibility(QAccessibleAnnouncementEvent(self.win, text))
        except (ImportError, TypeError):
            pass

    def second(self, c):
        if c.underMouse() or c.isAncestorOf(self.win.focusWidget() or self.win):      # someone is reading it
            return
        c.time_left -= 1
        if c.time_left <= 0:
            self.drop(c)

    def used(self, card):
        if card in self.cards:
            self.drop(card)
        self.unread = max(0, self.unread - 1)
        self.changed()

    def drop(self, card):
        if card in self.cards:
            self.cards.remove(card)
        self.lay.removeWidget(card)
        card.hide()
        card.deleteLater()
        self.place()

    def eventFilter(self, o, e):
        if o is self.host and e.type() == QEvent.Resize:
            self.place()
        return False

    def place(self):
        """Bottom right, over the page, never wider than the page."""
        if not self.cards:
            self.box.hide()
            return
        w = min(theme.px(430), self.host.width() - 24)
        h = 0
        for c in self.cards:
            c.setFixedWidth(w)
            c.layout().activate()
            tall = max(c.layout().heightForWidth(w) if c.layout().hasHeightForWidth() else 0, c.layout().minimumSize().height())
            c.setFixedHeight(tall)
            h += tall + self.lay.spacing()
        self.box.setGeometry(self.host.width() - w - 14, max(0, self.host.height() - h - 6), w, h)
        self.box.show()
        self.box.raise_()

    def restyle(self):
        for c in self.cards:
            c.setMinimumHeight(0)
            c.setMaximumHeight(16777215)
        self.place()

    # ------------------------------------------------------------ the bell
    def open_list(self, anchor):
        """The last notices, newest first, with the buttons that still work."""
        self.unread = 0
        self.changed()
        p = QFrame(self.win, Qt.Popup)
        p.setObjectName('panel')
        p.setAttribute(Qt.WA_DeleteOnClose)
        v = QVBoxLayout(p)
        row = QHBoxLayout()
        row.addWidget(label('Notices', 'name'), 1)
        b = button('Clear', lambda: (self.clear(), p.close()))
        b.setEnabled(bool(self.all))
        row.addWidget(b)
        v.addLayout(row)
        area, inner = QScrollArea(), QWidget()
        area.setObjectName('clear')
        inner.setObjectName('clear')
        area.setFrameShape(QFrame.NoFrame)
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setAccessibleName('The last notices, newest first')
        iv = QVBoxLayout(inner)
        for n in reversed(self.all):
            iv.addWidget(label(time.strftime('%H:%M', time.localtime(n.time)), 'sub'))
            iv.addWidget(Card(n, lambda _c: p.close(), cross=False))
        if not self.all:
            iv.addWidget(label('Nothing yet. What the manager has to tell you shows up here.', 'sub'))
        iv.addStretch(1)
        area.setWidget(inner)
        v.addWidget(area, 1)
        p.resize(min(theme.px(470), self.win.width() - 20), min(theme.px(520), self.win.height() - 80))
        p.move(anchor.mapToGlobal(QPoint(anchor.width() - p.width(), anchor.height() + 4)))
        p.show()
        self.popup = p
        return p

    def clear(self):
        for c in list(self.cards):
            self.drop(c)
        self.all, self.unread = [], 0
        self.changed()
