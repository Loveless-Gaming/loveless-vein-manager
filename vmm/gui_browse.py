# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Discover: VEIN mods on Nexus as cards, with our own filters; one mod's page and files on the right. No key needed.

Asks Nexus only when the page is first opened and when the user searches, filters, turns a page or picks a mod. Pictures and texts
are kept in memory only. Texts from Nexus are always shown as plain text."""
from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLineEdit, QListView, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from . import checks, groups, known, nexus, theme
from .widgets import ROLE_ID, CardDelegate, Picture, art, button, label, page

SORT_TEXT = (('Recently updated', 'updated'), ('Newest', 'new'), ('Most downloaded', 'downloads'), ('Most endorsed', 'endorsed'),
             ('Name', 'name'))
COMPAT_TEXT = {'tested': 'Tested on your VEIN version by Loveless Gaming.', 'checked': 'Files checked against your VEIN version, not played.',
               'off': 'Known not to work on your VEIN version.'}
SHOW = (('works', 'Works on my VEIN'), ('untested', 'Not tested yet'), ('new', 'Hide what I have'))
HOW = 'Get opens the mod\'s own Nexus page. Download it there; the manager notices the file, checks it and puts it in your list, switched off.'
HOW_KEY = 'The manager downloads it and puts it in your list, switched off.'


def short(text, n=110):
    t = ' '.join(text.split())
    return t if len(t) <= n else t[:n].rsplit(' ', 1)[0] + '...'


class BrowseTab(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.hits, self.total, self.offset = win, [], 0, 0
        self.asked, self.query, self.mod_pages, self.images, self.page = False, None, {}, {}, None
        self.jobs, self.ticket, self.stamp, self.found, self.thumbs, self.get_now = set(), 0, None, None, {}, None
        self.was_moving = set()
        w, v = page('Discover', 'Scavenge for new gear. Pick a card to see its page.', 'discover')
        self.banner = w.banner
        out = QVBoxLayout(self)
        out.setContentsMargins(0, 0, 0, 0)
        out.addWidget(w)
        row = QHBoxLayout()
        self.text = self.search_box = QLineEdit()
        self.text.setPlaceholderText('Search VEIN mods (name or description)')
        self.text.setAccessibleName('Search VEIN mods')
        self.text.setClearButtonEnabled(True)
        self.text.returnPressed.connect(self.search)
        row.addWidget(self.text, 1)
        self.sort = QComboBox()
        self.sort.setAccessibleName('Sort by')
        for t, k in SORT_TEXT:
            self.sort.addItem(t, k)
        self.sort.activated.connect(lambda *_: self.search())
        row.addWidget(self.sort)
        row.addWidget(button('Search', self.search, True))
        self.filter_btn = button('Filters', self.toggle_filters)
        row.addWidget(self.filter_btn)
        v.addLayout(row)
        mid = QHBoxLayout()
        mid.setSpacing(10)
        self.want_filters = None                              # None: shown when there is room for two cards beside them
        self.filters = self._filters()
        mid.addWidget(self.filters)
        col = QVBoxLayout()
        self.list = QListWidget()
        self.list.setViewMode(QListView.IconMode)
        self.list.setMovement(QListView.Static)
        self.list.setResizeMode(QListView.Adjust)
        self.list.setUniformItemSizes(True)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.verticalScrollBar().setSingleStep(40)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)   # so the width of the cards never jumps
        self.list.setMouseTracking(True)
        self.list.setAccessibleName('VEIN mods')
        self.list.setAccessibleDescription('Arrow keys move between mods; the page of the chosen mod opens on the right.')
        self.list.viewport().installEventFilter(self)
        self.cards = CardDelegate(self.list)
        self.cards.pressed.connect(self.card_button)
        self.list.setItemDelegate(self.cards)
        self.list.currentRowChanged.connect(self.pick)
        col.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.prev, self.next = QPushButton('< Previous'), QPushButton('Next >')
        self.prev.clicked.connect(lambda *_: self.turn(-1))
        self.next.clicked.connect(lambda *_: self.turn(1))
        self.count = label('', 'sub')
        self.count.setAlignment(Qt.AlignCenter)
        row.addWidget(self.prev)
        row.addWidget(self.count, 1)
        row.addWidget(self.next)
        col.addLayout(row)
        mid.addLayout(col, 1)
        self.side = self._side()
        mid.addWidget(self.side)
        v.addLayout(mid, 1)
        v.addWidget(label('Mods, pictures and pages come from Nexus Mods. This program is not made or endorsed by them.', 'sub'))
        self.clear_page()
        self.side.hide()
        self.buttons()

    def _filters(self):
        area = QScrollArea()
        area.setObjectName('panel')
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName('clear')
        v = QVBoxLayout(inner)
        v.setSpacing(3)
        self.show_boxes, self.type_boxes = {}, {}
        v.addWidget(label('Show', 'head'))
        for k, t in SHOW:
            self.show_boxes[k] = c = QCheckBox(t)
            c.clicked.connect(lambda *_: self.filtered())
            v.addWidget(c)
        self.adult = QCheckBox('Adult mods too')
        self.adult.clicked.connect(lambda *_: self.search())
        v.addWidget(self.adult)
        v.addSpacing(10)
        v.addWidget(label('What it is for', 'head'))
        for g in groups.GROUPS + (groups.LOADER, groups.OTHER):
            self.type_boxes[g] = c = QCheckBox('Loaders and tools' if g == groups.LOADER else g)
            c.clicked.connect(lambda *_: self.filtered())
            v.addWidget(c)
        v.addSpacing(6)
        v.addWidget(button('Clear filters', self.clear_filters), 0, Qt.AlignLeft)
        v.addStretch(1)
        area.setWidget(inner)
        return area

    def _side(self):
        f = QFrame()
        f.setObjectName('panel')
        rv = QVBoxLayout(f)
        row = QHBoxLayout()
        self.title = label('', 'title')
        row.addWidget(self.title, 1)
        close = button('\u2715', self.close_side, tip='Close this page')
        close.setAccessibleName('Close this page')
        row.addWidget(close, 0, Qt.AlignTop)
        rv.addLayout(row)
        self.picture = Picture(.4)
        sheet = QWidget()
        sheet.setObjectName('clear')
        sv = QVBoxLayout(sheet)
        sv.setContentsMargins(0, 0, 4, 0)
        sv.addWidget(self.picture)
        self.facts, self.needs, self.note = label('', 'sub'), label(), label()
        self.body = QPlainTextEdit()
        self.body.setReadOnly(True)
        self.body.setAccessibleName('What the author says')
        self.body.setMinimumHeight(170)
        sv.addWidget(self.facts)
        sv.addWidget(self.needs)
        sv.addWidget(label('File', 'head'))
        self.files = QComboBox()
        self.files.setAccessibleName('Which file to get')
        self.files.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.files.currentIndexChanged.connect(self.show_file)
        sv.addWidget(self.files)
        sv.addWidget(self.note)
        sv.addWidget(self.body, 1)
        area = QScrollArea()
        area.setObjectName('clear')
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setWidget(sheet)
        area.setAccessibleName('About this mod')
        rv.addWidget(area, 1)
        self.get_btn = button('Get this mod', self.get, True, HOW_KEY if self.win.nexus.keyed else HOW)
        self.all_btn = button('Get it with what it needs', self.get_all, tip='Its own file and the mods it needs that you do not have.')
        self.need_btn = button('What it needs', self.show_needed)
        self.open_btn = button('Open on Nexus', self.open)
        rv.addWidget(self.get_btn)
        rv.addWidget(self.all_btn)
        row = QHBoxLayout()
        row.addWidget(self.need_btn, 1)
        row.addWidget(self.open_btn, 1)
        rv.addLayout(row)
        return f

    # ------------------------------------------------------------ sizes
    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.regrid()

    def regrid(self):
        """As many cards side by side as fit, all the same size."""
        wide = self.filters.widget().sizeHint().width() + self.filters.verticalScrollBar().sizeHint().width() + theme.px(10)
        self.filters.setFixedWidth(max(theme.px(215), wide))        # no filter name is cut off
        side = not self.side.isHidden()
        room = self.width() >= theme.px(1180 if side else 760)
        self.filters.setVisible(room if self.want_filters is None else self.want_filters and (room or not side))
        self.side.setFixedWidth(max(theme.px(270), min(theme.px(400), self.width() * 36 // 100)))
        self.cards_fit()

    def cards_fit(self):
        w = self.list.viewport().width() - 4
        n = max(1, w // theme.px(245))
        grid = CardDelegate.size(max(100, w // n), self.list.font())
        if grid != self.list.gridSize():
            self.list.setGridSize(grid)
            if self.list.currentItem():                       # the picked card stays in view
                QTimer.singleShot(0, lambda: self.list.currentItem() and self.list.scrollToItem(self.list.currentItem()))

    def eventFilter(self, o, e):
        if e.type() == QEvent.Resize and o is self.list.viewport():      # its real width, after the layout has settled
            self.cards_fit()
        return super().eventFilter(o, e)

    def showEvent(self, e):
        super().showEvent(e)
        self.regrid()

    def toggle_filters(self):
        self.want_filters = self.filters.isHidden()
        if self.want_filters and self.width() < theme.px(1180) and not self.side.isHidden():
            self.close_side()                                 # no room for both
        self.regrid()

    def close_side(self):
        self.side.hide()
        self.list.blockSignals(True)
        self.list.setCurrentRow(-1)
        self.list.clearSelection()
        self.list.blockSignals(False)
        self.wanted = None
        self.regrid()
        self.list.setFocus()

    # ------------------------------------------------------------ work without locking the window (tests replace this)
    def work(self, fn, done, failed=None):
        from .gui import Job
        j = Job(fn)
        self.jobs.add(j)
        j.sig.done.connect(lambda r: (self.jobs.discard(j), done(r)))
        j.sig.failed.connect(lambda msg: (self.jobs.discard(j), failed(msg) if failed else None))
        self.win.pool.start(j)

    def client(self):
        return self.win.nexus.client_class(None)               # never with the key: these are public pages

    # ------------------------------------------------------------ list
    def opened(self):
        """First time the tab is shown: the newest mods."""
        if not self.asked:
            self.search()

    def search(self):
        self.query = (self.text.text(), self.sort.currentData(), self.adult.isChecked())
        self.found = None
        self.load(0)

    def turn(self, step):
        if self.query:
            self.load(max(0, self.offset + step * nexus.PAGE))

    def picked(self):
        return {k for k, c in self.show_boxes.items() if c.isChecked()}, {g for g, c in self.type_boxes.items() if c.isChecked()}

    def filtered(self):
        """A filter box changed: with filters, all results of the search are looked through here."""
        n = sum(len(x) for x in self.picked())
        self.filter_btn.setText('Filters (%d)' % n if n else 'Filters')
        if self.query:
            self.load(0)
        else:
            self.search()

    def clear_filters(self):
        for c in list(self.show_boxes.values()) + list(self.type_boxes.values()):
            c.setChecked(False)
        self.filtered()

    def fits(self, h):
        show, types = self.picked()
        tone = self.verdict(h['mod_id'])[1]
        return ((not types or self.group(h) in types) and ('new' not in show or not self.mine(h['mod_id']))
                and (not show & {'works', 'untested'} or 'works' in show and tone in ('good', 'info') or 'untested' in show and tone == 'none'))

    def load(self, offset):
        self.asked, self.ticket = True, self.ticket + 1
        mine, (text, sort, adult) = self.ticket, self.query
        everything = any(self.picked())
        cl = self.client()

        def show(mods, total):
            self.hits, self.total, self.offset = mods, total, offset
            self.fill()
            self.load_images(mine)

        def done(r):
            if mine != self.ticket:                           # a newer search has overtaken this one
                return
            if everything:
                self.found = r['mods']
                hits = [h for h in self.found if self.fits(h)]
                show(hits[offset:offset + nexus.PAGE], len(hits))
            else:
                show(r['mods'], r['total'])

        def failed(msg):
            if mine == self.ticket:
                self.count.setText(msg)
                self.asked = bool(self.hits)
                self.win.nexus.no_answer(msg)

        def job():
            if not everything:
                return cl.search(text, sort, offset, adult)
            mods = []
            while len(mods) < 1600:
                r = cl.search(text, sort, len(mods), adult, count=nexus.MOST)
                mods += r['mods']
                if not r['mods'] or len(mods) >= r['total']:
                    break
            return {'mods': mods, 'total': len(mods)}
        if everything and self.found is not None:             # already here: no need to ask again
            done({'mods': self.found})
            return
        self.count.setText('Asking Nexus...')
        self.work(job, done, failed)

    def mine(self, mod_id):
        """'' | 'In your list' | 'Installed'"""
        ses = self.win.session
        ids = {m['id'] for m in (ses.modset.mods if ses and ses.modset else []) if (m.get('nexus') or {}).get('mod_id') == mod_id
               and (m.get('user') or ses.lib.has(m['id'], m['version']))}
        return 'Installed' if ids & set(ses.ledger().mods()) else 'In your list' if ids else ''

    def group(self, h):
        return known.by_page(h['mod_id']).get('group') or groups.guess(h['name'], h['summary'])

    def verdict(self, mod_id):
        """What we know about any file of this page on the user's VEIN -> (words, tone)."""
        ms = self.win.session.modset if self.win.session else None
        if self.stamp is None:
            self.stamp = checks.fingerprint(self.win.game)['exe_stamp'] or ''
        states = set()
        if ms:
            files = (ms.compat_data.get(self.stamp.upper()) or {}).get('files') or {}
            states = {r if isinstance(r, str) else r[0] for k, r in files.items() if k.startswith('%d-' % mod_id)}
            states |= {ms.compat(m, self.stamp)[0] for m in ms.mods if (m.get('nexus') or {}).get('mod_id') == mod_id and m['status'] in ('install', 'fix')}
        return (('Works', 'good') if 'tested' in states else ('Should work', 'info') if 'checked' in states
                else ('Made for older VEIN', 'bad') if 'off' in states else ('Not tested yet', 'none'))

    def card(self, h):
        have, (state, tone), g = self.mine(h['mod_id']), self.verdict(h['mod_id']), self.group(h)
        new = have and any(self.win.nexus.update_of(m) for m in self.win.session.modset.mods if (m.get('nexus') or {}).get('mod_id') == h['mod_id'])
        pic = self.picture_of(h['mod_id'], h['thumb'])
        return {'name': h['name'], 'summary': h['summary'], 'state': state, 'tone': tone, 'image': pic, 'own': pic is not None and h['thumb'] not in self.images,
                'picture': groups.PICTURE.get(g, 'other'), 'facts': '%s  \u00b7  %s downloads' % (h['author'], format(h['downloads'], ',')),
                'button': self.moving(h['mod_id']) or ('Update' if new else have or ('Details' if tone == 'bad' else 'Get'))}

    def moving(self, mod_id):
        """What the button says while a file of this page is on its way, else ''."""
        i = self.win.nexus.queue.of(mod_id)
        if not i:
            return ''
        if i['state'] in ('running', 'browser') and i['done'] and i['size']:
            return '%d%%' % i.percent()
        return {'paused': 'Paused', 'queued': 'In line', 'checking': 'Unpacking', 'running': 'Starting'}.get(i['state'], 'Waiting')

    def show_progress(self):
        """The buttons of what is on its way, and of what has just ended."""
        now = {i['mod_id'] for i in self.win.nexus.queue.active()}
        for row, h in enumerate(self.hits):
            if h['mod_id'] in now | self.was_moving and self.list.item(row):
                self.list.item(row).setData(ROLE_ID, self.card(h))
        self.was_moving = now
        if self.page:
            self.get_button()

    def _text(self, h):
        """The whole card in words, for screen readers and tests."""
        d, have = self.card(h), self.mine(h['mod_id'])
        return '%s%s. %s. %s. By %s, updated %s, %s downloads' % (h['name'], ' [%s]' % have if have else '', d['state'], short(h['summary']).rstrip('.'),
                                                                 h['author'], h['updated'], format(h['downloads'], ','))

    def fill(self):
        self.list.blockSignals(True)
        self.list.clear()
        for h in self.hits:
            self.thumbs[h['mod_id']] = h['thumb']
            it = QListWidgetItem(self._text(h))
            it.setData(ROLE_ID, self.card(h))
            it.setToolTip(h['summary'].replace('<', '\u2039'))   # tooltips would read a tag as formatting
            self.list.addItem(it)
        self.list.blockSignals(False)
        self.list.scrollToTop()
        a = self.offset + 1 if self.hits else 0
        self.count.setText('%d-%d of %d' % (a, self.offset + len(self.hits), self.total) if self.hits else 'Nothing here. Try other words or fewer filters.')
        self.buttons()

    def refresh(self):
        """After a mod was added or installed: the marks change, the page stays."""
        self.stamp = None
        for i, h in enumerate(self.hits):
            if self.list.item(i):
                self.list.item(i).setText(self._text(h))
                self.list.item(i).setData(ROLE_ID, self.card(h))

    def picture_of(self, mod_id, thumb=None):
        """The mod's Nexus picture if this session has already fetched it, else the one it ships (for a mod in the list), else None."""
        got = self.images.get(thumb or self.thumbs.get(mod_id))
        if got is not None or mod_id is None or not self.win.session:
            return got
        ms = self.win.session.modset
        mine = [m for m in (ms.mods if ms else []) if (m.get('nexus') or {}).get('mod_id') == mod_id]
        return next((c for c in map(self.win.cover_of, mine) if c is not None), None)

    def card_button(self, row):
        """Get and Update act at once if the page has one main file; everything else opens the page."""
        d, mod_id = self.list.item(row).data(ROLE_ID), self.hits[row]['mod_id']
        if self.moving(mod_id):
            self.win.open_page('Downloads')
            return
        if d['button'] == 'Update':
            m = next(m for m in self.win.session.modset.mods if (m.get('nexus') or {}).get('mod_id') == mod_id
                     and self.win.nexus.update_of(m))
            self.win.nexus.get_update(m)
            return
        self.get_now = mod_id if d['button'] == 'Get' else None
        if self.list.currentRow() == row and self.side.isVisible():
            self.show_mod(mod_id)
        else:
            self.list.setCurrentRow(row)

    def buttons(self):
        self.prev.setEnabled(self.offset > 0)
        self.next.setEnabled(self.offset + len(self.hits) < self.total)

    def load_images(self, mine):
        want = [h['thumb'] for h in self.hits if h['thumb'] and h['thumb'] not in self.images]
        cl = self.client()

        def step():
            if not want or mine != self.ticket:
                return
            url = want.pop(0)

            def done(b):
                pm = QPixmap()
                if b and pm.loadFromData(b):
                    if pm.width() > 640:
                        pm = pm.scaledToWidth(640, Qt.SmoothTransformation)
                    self.images[url] = pm
                    for i, h in enumerate(self.hits):
                        if h['thumb'] == url and self.list.item(i):
                            self.list.item(i).setData(ROLE_ID, self.card(h))
                step()
            self.work(lambda: cl.image(url), done, lambda _msg: step())
        step()

    # ------------------------------------------------------------ one mod
    def clear_page(self, text='Pick a mod to read about it'):
        self.page = None
        self.title.setText(text)
        self.picture.show_picture(None)
        for x in (self.facts, self.needs, self.note):
            x.setText('')
        self.body.setPlainText('')
        self.files.clear()
        for b in (self.get_btn, self.need_btn, self.open_btn):
            b.setEnabled(False)
        self.get_btn.setText('Get this mod')
        self.all_btn.hide()

    def pick(self, row):
        if 0 <= row < len(self.hits):
            self.show_mod(self.hits[row]['mod_id'])

    def show_mod(self, mod_id):
        self.clear_page('Loading...')
        if self.side.isHidden():
            self.side.show()
            self.regrid()
            if self.list.currentItem():
                self.list.scrollToItem(self.list.currentItem())
        self.wanted = mod_id
        if mod_id in self.mod_pages:
            self.show_page(self.mod_pages[mod_id])
            return
        cl = self.client()

        def done(p):
            self.mod_pages[mod_id] = p
            if self.wanted == mod_id:
                self.show_page(p)
        self.work(lambda: cl.details(mod_id), done, lambda msg: self.no_page(mod_id, msg))

    def no_page(self, mod_id, msg):
        """Its text could not be fetched. The browser may still get there."""
        if self.wanted == mod_id:
            self.clear_page(msg)
            self.open_btn.setEnabled(True)

    def show_page(self, p):
        self.clear_page(p['name'])
        self.page = p
        low = self.window().height() / theme.SCALE < 560       # big text in a low window: words first
        pic = self.picture_of(p['mod_id'])
        self.picture.show_picture(None if low else pic or art('group-other'), whole=pic is not None and self.thumbs.get(p['mod_id']) not in self.images)
        h = next((h for h in self.hits if h['mod_id'] == p['mod_id']), None)
        self.facts.setText('By %s  \u00b7  %s downloads  \u00b7  %s endorsements  \u00b7  updated %s%s' % (
            h['author'], format(h['downloads'], ','), format(h['endorsed'], ','), h['updated'], '  \u00b7  adult' if h['adult'] else '') if h else '')
        if p['needs']:
            self.needs.setText('Needs: ' + ', '.join(n['name'] + (' (you have it)' if n['mod_id'] and self.mine(n['mod_id']) else '')
                                                     for n in p['needs'][:12]))
        self.body.setPlainText(p['text'] or '(no description)')
        from .gui_nexus import day, size_text
        for f in p['files']:
            self.files.addItem('%s  %s  (%s, %s, %s)' % (f['name'], f['version'], f['category'].lower(), size_text(f), day(f)))
        self.open_btn.setEnabled(True)
        self.need_btn.setEnabled(bool(self.lacks()))
        if not p['files']:
            self.note.setText('This page has no files to download.')
        now, self.get_now = self.get_now == p['mod_id'], None
        if now:
            if sum(1 for f in p['files'] if f['category'] == 'MAIN') == 1 or len(p['files']) == 1:
                self.get()
            elif p['files']:
                self.win.statusBar().showMessage('This mod has more than one file: pick yours on the right, then click "Get this mod".')
                self.files.setFocus()

    def file_state(self, f):
        ms = self.win.session.modset if self.win.session else None
        if self.stamp is None:
            self.stamp = checks.fingerprint(self.win.game)['exe_stamp'] or ''
        return ms.file_compat(f['mod_id'], f['file_id'], self.stamp) if ms else ('', '')

    def show_file(self, i):
        if not self.page or not 0 <= i < len(self.page['files']):
            return
        f = self.page['files'][i]
        state, why = self.file_state(f)
        text = COMPAT_TEXT.get(state, 'Not tested on your VEIN version yet: read the page, and try it on a test save first.')
        if why:
            text += ' ' + why
        if f['scan'] == 'QUARANTINED':
            text = 'Nexus has quarantined this file.'
        self.note.setText(text)
        self.get_button()

    def lacks(self):
        """The Nexus mods this one needs that are neither in the list nor on their way."""
        return [n for n in (self.page or {}).get('needs', []) if n['mod_id'] and not self.mine(n['mod_id']) and not self.win.nexus.queue.of(n['mod_id'])]

    def get_button(self):
        i, going, n = self.files.currentIndex(), self.moving(self.page['mod_id']), len(self.lacks())
        ok = 0 <= i < len(self.page['files']) and self.page['files'][i]['scan'] != 'QUARANTINED'
        self.get_btn.setText('On its way (%s)' % going if going else 'Get this mod')
        self.get_btn.setEnabled(ok or bool(going))
        self.all_btn.setText('Get it and the %d it needs' % n if n > 1 else 'Get it and what it needs')
        self.all_btn.setVisible(bool(n and ok and not going))

    def show_needed(self):
        n = next(iter(self.lacks()), None)
        if n:
            self.list.clearSelection()
            self.show_mod(n['mod_id'])

    def get_all(self):
        i = self.files.currentIndex()
        if self.page and 0 <= i < len(self.page['files']):
            self.win.nexus.get_many([(n['mod_id'], 0) for n in self.lacks()] + [(self.page['mod_id'], self.page['files'][i]['file_id'])])

    def open(self):
        if self.page or self.wanted:
            self.win.nexus.open_url(nexus.mod_page(self.page['mod_id'] if self.page else self.wanted))

    def get(self):
        i = self.files.currentIndex()
        if self.page and self.moving(self.page['mod_id']):
            self.win.open_page('Downloads')
        elif self.page and 0 <= i < len(self.page['files']):
            self.win.nexus.get(dict(self.page['files'][i], mod_name=self.page['name']), self.page['all_files'])
