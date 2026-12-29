# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Home: is everything ready to play, what happened last time, what is new. Nothing here asks Nexus unless it is clicked."""
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLineEdit, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from . import extras, theme
from .gui_downloads import when
from .gui_pages import Page
from .widgets import TONE, Flow, Picture, art, button, clear, label


class HomePage(Page):
    def __init__(self, win):
        super().__init__(win, 'Home', 'Everything you need before you head out.', 'mods')
        area, inner = QScrollArea(), QWidget()
        self.area, self.drawn = area, {}
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setAccessibleName('Home')
        v = QVBoxLayout(inner)
        v.setContentsMargins(0, 0, 6, 0)
        v.setSpacing(theme.px(12))
        row = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText('Find a VEIN mod on Nexus Mods')
        self.search.setAccessibleName('Find a VEIN mod on Nexus Mods')
        self.search.returnPressed.connect(self.find_mod)
        row.addWidget(self.search, 1)
        row.addWidget(button('Search', self.find_mod))
        v.addLayout(row)
        self.state = QFrame()
        self.state.setObjectName('panel')
        sv = QHBoxLayout(self.state)
        sv.setContentsMargins(theme.px(18), theme.px(14), theme.px(18), theme.px(14))
        col = QVBoxLayout()
        self.head, self.line = label('', 'title'), label('', 'sub')
        col.addWidget(self.head)
        col.addWidget(self.line)
        self.acts = Flow()
        col.addLayout(self.acts)
        col.addStretch(1)
        col.insertStretch(0, 1)
        self.head.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        self.line.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        sv.addLayout(col, 3)
        self.pic = Picture(.36)
        sv.addWidget(self.pic, 2)
        v.addWidget(self.state)
        self.tiles, self.grid = {}, QGridLayout()
        self.grid.setSpacing(theme.px(10))
        for name in ('My mods', 'Updates', 'Health', 'Downloads'):
            b = self.tiles[name] = button(name, lambda name=name: win.open_page(name))
            b.setObjectName('tile')
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        v.addLayout(self.grid)
        self.last, self.fresh = self._panel('Last time you played'), self._panel('Newest in your list')
        v.addWidget(self.last)
        v.addWidget(self.fresh)
        v.addStretch(1)
        area.setWidget(inner)
        self.v.addWidget(area, 1)

    @staticmethod
    def _panel(title):
        f = QFrame()
        f.setObjectName('panel')
        f.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        v = QVBoxLayout(f)
        v.setContentsMargins(theme.px(18), theme.px(12), theme.px(18), theme.px(14))
        v.addWidget(label(title, 'name'))
        f.rows = QVBoxLayout()
        f.rows.setSpacing(theme.px(4))
        v.addLayout(f.rows)
        return f

    def find_mod(self):
        self.win.open_page('Discover')                        # the first visit asks for the newest mods, which the search then replaces
        self.win.browse.text.setText(self.search.text())
        self.win.browse.search()

    def fill(self):
        win, ses = self.win, self.win.session
        if not ses:
            return
        mods, on = win.mods_page.mods(), win.mods_page.on_ids()
        bad, warn = (sum(1 for f in win.findings if f.level == k) for k in ('error', 'warn'))
        updates = sum(1 for m in mods if win.nexus.update_of(m))
        waiting = len(win.mods_page.pending)
        act = win.nexus.queue.active()
        head, line, acts = self.verdict(mods, on, bad, warn, waiting)
        self.head.setText(head)
        self.line.setText(line)
        if self.new('acts', [t for t, _ in acts]):
            clear(self.acts)
            for n, (text, fn) in enumerate(acts):
                self.acts.addWidget(button(text, fn, n == 0))
        self.pic.show_picture(art('hero'))
        self.pic.setMinimumWidth(theme.px(180))
        if self.window().width() / theme.SCALE < 900:
            self.pic.hide()
        for name, text in (('My mods', '%d on, %d off' % (len(on), len(mods) - len(on)) if mods else 'None yet'),
                           ('Updates', '%d waiting' % updates if updates else 'Up to date' if win.nexus.result else 'Not checked yet'),
                           ('Health', '%d to fix' % bad if bad else '%d to look at' % warn if warn else 'All clear' if win.checked else 'Checking...'),
                           ('Downloads', '%d on the way' % len(act) if act else 'Nothing on the way')):
            self.tiles[name].setText('%s\n%s' % (name, text))
            self.tiles[name].setAccessibleName('%s: %s' % (name, text))
        self.fit_tiles()
        self.fill_last()
        self.fill_fresh()

    def new(self, part, what):
        """Has this part changed since it was drawn? If not it stays, and so does the keyboard focus in it."""
        what = (theme.SCALE, theme.NAME, [getattr(theme, t[0]) for t in TONE.values()], what)
        if self.drawn.get(part) == what:
            return False
        self.drawn[part] = what
        return True

    def verdict(self, mods, on, bad, warn, waiting):
        """-> (headline, line, buttons): the one thing to do next."""
        win = self.win
        play = ('Play', win.play)
        if win.was_running:
            return 'VEIN is running', 'Close it before you change your mods.', []
        if not mods:
            return ('Day one. Your pack is empty.', 'Get UE4SS for VEIN first (most mods need it), then pick your mods.',
                    [('Find mods', lambda: win.open_page('Discover')), ('Add files I downloaded...', win.nexus.add_files)])
        if waiting:
            return ('%d change%s waiting' % (waiting, '' if waiting == 1 else 's'), 'You flipped switches, but the game does not know yet.',
                    [('Review and apply', win.review_profile), ('Look at the list', lambda: win.open_page('My mods'))])
        if bad:
            return ('%d problem%s to fix' % (bad, '' if bad == 1 else 's'), 'VEIN may still start, but have a look first.',
                    [('See what is wrong', lambda: win.open_page('Health')), play])
        if not on:
            return 'Ready, without mods', 'All your mods are switched off.', [play, ('Switch some on', lambda: win.open_page('My mods'))]
        return ('Ready to play', '%d mod%s on%s.' % (len(on), '' if len(on) == 1 else 's', ', %d thing%s worth a look in Health' % (
            warn, '' if warn == 1 else 's') if warn else ', nothing in the way' if win.checked else ''), [play])

    def fit_tiles(self):
        """All four the same size, across the whole width: in one row, or two by two."""
        room = self.area.viewport().width() - 6
        need = max(b.sizeHint().width() for b in self.tiles.values())
        n = 4 if room >= 4 * need + 3 * self.grid.spacing() else 2
        for i, b in enumerate(self.tiles.values()):
            self.grid.addWidget(b, i // n, i % n)
        for i in range(4):
            self.grid.setColumnStretch(i, i < n)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(0, self.fit_tiles)

    def fill_last(self):
        rows, r = self.last.rows, self.win.last
        ran = bool(r and (r['vein_log_time'] or r['ue4ss_log_time']))
        if not self.new('last', (extras.run_words(r), r['vein_log_time'], r['ue4ss_log_time']) if ran else None):
            return
        clear(rows)
        if not ran:
            rows.addWidget(label('Nothing yet. After you have played, this tells you whether your mods started.', 'sub'))
            return
        words, tone = extras.run_words(r)
        colour, sign = TONE[tone]
        row = QHBoxLayout()
        s = label(sign, wrap=False)
        s.setStyleSheet('color: %s; font-weight: bold;' % getattr(theme, colour))
        row.addWidget(s, 0, Qt.AlignTop)
        row.addWidget(label(words), 1)
        rows.addLayout(row)
        t = max(x for x in (r['vein_log_time'], r['ue4ss_log_time']) if x)
        rows.addWidget(label(time.strftime('%Y-%m-%d %H:%M', time.localtime(t)), 'sub'))
        rows.addWidget(button('The whole report', self.win.show_report), 0, Qt.AlignLeft)

    def fill_fresh(self):
        rows = self.fresh.rows
        got = ['%s   %s' % (when(i['ended']), self.win.downloads.name_of(i)) for i in self.win.nexus.queue.history() if i['state'] == 'done' and i['results']][:5]
        if not self.new('fresh', got):
            return
        clear(rows)
        self.fresh.setVisible(bool(got))
        for text in got:
            rows.addWidget(label(text))
        if got:
            rows.addWidget(button('All downloads', lambda: self.win.open_page('Downloads')), 0, Qt.AlignLeft)

    def showEvent(self, e):
        super().showEvent(e)
        self.fill()
