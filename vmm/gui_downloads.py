# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Downloads page: what is moving now, with its own buttons, and everything that ever arrived. The work itself is in downloads.py.
SideCard is the small display in the left menu while something is moving."""
import os

from PySide6.QtCore import QFile, Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFrame, QHBoxLayout, QHeaderView, QLineEdit, QMenu, QProgressBar, QScrollArea, QSizePolicy,
                               QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from . import known, theme
from .gui_pages import Page
from .widgets import Flow, button, calm, label

SHOW = (('Show all', ''), ('In the game', 'game'), ('In your list, off', 'off'), ('Not finished', 'bad'))
WORDS = {'queued': 'Next in line', 'paused': 'Paused', 'checking': 'Checking the file and unpacking it...'}
BROWSER = 'Waiting for your browser: click "Manual download" on the page. The file is picked up from your Downloads folder.'
LINK = 'Free Nexus accounts: click "Slow download" on the page in your browser. It goes on here.'


def size(n):
    return '%.2f GB' % (n / (1 << 30)) if n >= 1 << 30 else '%.1f MB' % (n / (1 << 20)) if n >= 1 << 20 else '%d KB' % max(1, round(n / 1024))


def left(seconds):
    s = int(seconds)
    return '%d s left' % max(1, s) if s < 60 else '%d min left' % round(s / 60) if s < 3600 else '%d h %d min left' % (s // 3600, s % 3600 // 60)


def when(stamp):
    """'2026-12-26 14:03:11' -> without the seconds"""
    return (stamp or '').replace('T', ' ')[:16]


def progress_words(item, speed=0):
    """How far it is, in one line."""
    s, n = item['state'], item['size']
    if s in ('running', 'browser') and item['done'] and n:
        parts = ['%d%%' % item.percent(), '%s of %s' % (size(item['done']), size(n))]
        if speed > 1:
            parts += ['%s/s' % size(speed), left((n - item['done']) / speed)]
        return '  \u00b7  '.join(parts)
    if s == 'running':
        return item['note'] or 'Starting...'
    if s == 'browser':
        return BROWSER
    if s == 'link':
        return LINK
    return WORDS.get(s, s) + ('  \u00b7  %d%%' % item.percent() if s == 'paused' and item['done'] and n else '')


class Row(QFrame):
    """One download that is not finished."""
    def __init__(self, page, item):
        super().__init__()
        self.setObjectName('card')
        self.setAttribute(Qt.WA_StyledBackground)
        self.page, self.i = page, item['id']
        q, n = page.queue, page.win.nexus
        v = QVBoxLayout(self)
        v.setContentsMargins(theme.px(14), theme.px(10), theme.px(14), theme.px(10))
        v.setSpacing(theme.px(5))
        self.name, self.sub, self.words, self.note = label('', 'name'), label('', 'sub'), label(''), label('', 'sub')
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        v.addWidget(self.name)
        v.addWidget(self.sub)
        v.addWidget(self.bar)
        v.addWidget(self.words)
        v.addWidget(self.note)
        row = Flow()
        self.buttons = {}
        for k, text, fn in (('resume', 'Resume', lambda: q.resume(self.i)), ('pause', 'Pause', lambda: q.pause(self.i)),
                            ('page', 'Open the page again', lambda: n.open_item(self.i)), ('first', 'To the front', lambda: q.first(self.i)),
                            ('cancel', 'Cancel', lambda: q.cancel(self.i))):
            b = self.buttons[k] = button(text, fn, k in ('resume', 'page'))
            row.addWidget(b)
        v.addLayout(row)

    def show_item(self, item):
        s, name = item['state'], item['mod'] or item['name']
        speed = self.page.queue.speed(item)
        self.name.setText(name)
        self.sub.setText('  \u00b7  '.join(x for x in (item['name'] if item['name'] != name else '', 'Version ' + item['version'] if item['version'] else '',
                                                   size(item['size']) if item['size'] else '', 'with your browser' if item['kind'] == 'browser' else '') if x))
        words = progress_words(item, speed)
        self.words.setText(words)
        self.note.setText(item['note'] if s != 'running' else '')
        self.note.setVisible(bool(self.note.text()))
        moving = s in ('running', 'checking', 'paused') or s == 'browser' and item['done']
        self.bar.setVisible(bool(moving))
        if s == 'checking' or moving and not item['size']:
            self.bar.setRange(0, 0)                           # no numbers for this part: the bar just moves
        else:
            self.bar.setRange(0, 100)
            self.bar.setValue(item.percent() or 0)
        if self.bar.property('calm') != (s == 'paused'):
            self.bar.setProperty('calm', s == 'paused')
            self.bar.style().unpolish(self.bar)
            self.bar.style().polish(self.bar)
        self.bar.setAccessibleName('%s: %s' % (name, words))
        own, group = item['kind'] == 'fetch', item['kind'] == 'browser' and item['group']
        for k, on in (('resume', own and s == 'paused'), ('pause', own and s in ('running', 'queued', 'link')), ('page', s in ('browser', 'link')),
                      ('first', own and s in ('queued', 'paused') and self.page.can_jump(item)), ('cancel', s != 'checking')):
            self.buttons[k].setVisible(bool(on))
        self.buttons['cancel'].setText('Skip this one' if group else 'Cancel')
        for k, b in self.buttons.items():
            b.setAccessibleName('%s: %s' % (b.text(), name))


class DownloadsPage(Page):
    def __init__(self, win):
        super().__init__(win, 'Downloads', 'Supplies on their way in, and everything you ever hauled home.', 'updates')
        self.queue, self.rows, self.ids, self.states, self.stale = win.nexus.queue, {}, [], {}, True
        self.tabs, self.quiet = QTabWidget(), True            # quiet: nothing was on the way when we last looked
        self.v.addWidget(self.tabs, 1)
        w = QWidget()
        v = QVBoxLayout(w)
        self.tabs.addTab(w, 'On the way')
        self.head = label('', 'name')
        v.addWidget(self.head)
        self.tools = QWidget()
        self.tools.setObjectName('clear')
        row = Flow()
        self.tools.setLayout(row)
        self.b_pause = button('Pause all', lambda: self.queue.pause_all())
        self.b_resume = button('Resume all', lambda: self.queue.resume_all(), True)
        self.b_cancel = button('Cancel all', self.cancel_all)
        for b in (self.b_resume, self.b_pause, self.b_cancel):
            row.addWidget(b)
        v.addWidget(self.tools)
        self.area, inner = QScrollArea(), QWidget()
        self.area.setObjectName('clear')
        inner.setObjectName('clear')
        self.area.setFrameShape(QFrame.NoFrame)
        self.area.setWidgetResizable(True)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.area.setAccessibleName('Downloads that are not finished')
        self.now = QVBoxLayout(inner)
        self.now.setContentsMargins(0, 0, 4, 0)
        self.now.setSpacing(theme.px(8))
        self.now.addStretch(1)
        self.area.setWidget(inner)
        v.addWidget(self.area, 1)
        self.empty = QFrame()
        self.empty.setObjectName('panel')
        ev = QHBoxLayout(self.empty)
        ev.setContentsMargins(16, 10, 16, 10)
        ev.addWidget(label('Get a mod in Discover, or drop .zip, .rar or .7z files on this window.', 'sub'), 1)
        ev.addWidget(button('Find mods', lambda: win.open_page('Discover'), True))
        v.addWidget(self.empty)
        self.rest = QWidget()
        v.addWidget(self.rest, 1)
        w = QWidget()
        v = QVBoxLayout(w)
        self.tabs.addTab(w, 'History')
        row = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText('Search your downloads')
        self.search.setAccessibleName('Search your downloads')
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda *_: self.fill_history())
        row.addWidget(self.search, 1)
        self.which = QComboBox()
        self.which.setAccessibleName('Which downloads to show')
        for t, k in SHOW:
            self.which.addItem(t, k)
        self.which.activated.connect(lambda *_: self.fill_history())
        row.addWidget(self.which)
        v.addLayout(row)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(['Mod', 'Version', 'Size', 'When', 'Now'])
        calm(self.table)
        self.table.setAccessibleName('Every download, newest first')
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.menu)
        self.table.currentCellChanged.connect(lambda *_: self.show_actions())
        self.table.cellDoubleClicked.connect(lambda *_: self.main_action())
        v.addWidget(self.table, 1)
        row = Flow()
        self.b_main = button('Switch it on', self.main_action, True)
        self.b_again = button('Get it again', lambda: self.act('again'))
        self.b_file = button('Show the file', lambda: self.act('file'))
        self.b_page = button('Mod page', lambda: self.act('page'))
        self.b_forget = button('Remove from the history', lambda: self.act('forget'), tip='Only this line. The mod and its files stay.')
        self.b_clear = button('Clear the history...', self.clear_history)
        for b in (self.b_main, self.b_again, self.b_file, self.b_page, self.b_forget, self.b_clear):
            row.addWidget(b)
        v.addLayout(row)
        row = QHBoxLayout()
        self.saved = label('', 'sub')
        self.saved.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        row.addWidget(self.saved, 1)
        self.b_clean = button('Clean up...', self.clean_up)
        row.addWidget(self.b_clean)
        v.addLayout(row)
        self.timer = QTimer(self)
        self.timer.setInterval(300)
        self.timer.timeout.connect(self.move)

    # ------------------------------------------------------------ what is moving
    def can_jump(self, item):
        line = [i for i in self.queue.active() if i['kind'] == 'fetch' and i['state'] != 'running']
        return len(line) > 1 and line[0] is not item

    def refresh(self):
        """Something was added, changed state or ended. The long list is only filled while someone can see it."""
        self.fill_now()
        self.stale = True
        if self.isVisible():
            self.fill_history()

    def showEvent(self, e):
        super().showEvent(e)
        if not self.queue.active():
            self.tabs.setCurrentIndex(1 if self.queue.items else 0)
        if self.stale:
            self.fill_history()

    def fill_now(self):
        items = sorted(self.queue.active(), key=lambda i: i['state'] not in ('running', 'checking', 'browser', 'link'))
        ids = [i['id'] for i in items]
        for i in [i for i in self.rows if i not in ids]:
            w = self.rows.pop(i)
            self.now.removeWidget(w)
            w.hide()
            w.deleteLater()
        for n, item in enumerate(items):
            if item['id'] not in self.rows:
                self.rows[item['id']] = Row(self, item)
            w = self.rows[item['id']]
            if self.now.indexOf(w) != n:
                self.now.removeWidget(w)
                self.now.insertWidget(n, w)
            w.show_item(item)
        self.area.setVisible(bool(items))
        self.empty.setVisible(not items)
        self.rest.setVisible(not items)
        self.tabs.setTabText(0, 'On the way (%d)' % len(items) if items else 'On the way')
        if self.quiet != (not items):                         # something begins, or the last one is in: show the tab that has the news
            self.quiet = not items
            self.tabs.setCurrentIndex(1 if self.quiet else 0)
        own = [i for i in items if i['kind'] == 'fetch']
        self.b_pause.setVisible(any(i['state'] in ('running', 'queued', 'link') for i in own))
        self.b_resume.setVisible(any(i['state'] == 'paused' for i in own))
        self.b_cancel.setVisible(len(items) > 1)
        self.tools.setVisible(bool(items) and any(not b.isHidden() for b in (self.b_pause, self.b_resume, self.b_cancel)))
        moving = any(i['state'] in ('running', 'browser', 'checking') for i in items)
        if moving != self.timer.isActive():
            self.timer.start() if moving else self.timer.stop()
        self.headline()

    def headline(self):
        items = self.queue.active()
        n, done, whole, speed = self.queue.totals()
        parts = []
        for states, words in ((('running', 'checking'), 'downloading'), (('browser', 'link'), 'waiting for your browser'), (('queued',), 'in line'),
                              (('paused',), 'paused')):
            k = sum(1 for i in items if ('running' if i['state'] == 'browser' and i['done'] else i['state']) in states)
            if k:
                parts.append('%d %s' % (k, words))
        if speed > 1:
            parts += ['%s/s' % size(speed), left((whole - done) / speed)]
        self.head.setText('  \u00b7  '.join(parts) or 'Nothing is downloading')
        self.win.side_card.show_state(items, done, whole, speed)
        self.win.pages.note(self, str(len(items)) if items else '')

    def move(self):
        """Only the numbers, while something is moving."""
        for item in self.queue.active():
            if item['id'] in self.rows:
                self.rows[item['id']].show_item(item)
        self.headline()
        self.win.browse.show_progress()

    def restyle(self):
        for w in self.rows.values():
            w.deleteLater()
            self.now.removeWidget(w)
        self.rows = {}
        if self.win.session:
            self.refresh()

    def cancel_all(self):
        n = len(self.queue.active())
        if self.win.nexus.ask('Cancel all %d downloads? What has already arrived stays in the library.' % n):
            self.queue.cancel_all()

    # ------------------------------------------------------------ history
    def now_of(self, item, mods, there, on):
        """What became of it -> (words, kind) with kind: game, off, old, gone, look, bad."""
        if item['state'] != 'done':
            return ('Cancelled' if item['state'] == 'cancelled' else 'Failed: ' + (item['note'] or 'unknown reason')), 'bad'
        lib, best = self.win.session.lib, ('No longer in the library', 'gone')
        for r in item['results']:
            m = mods.get(r['id'])
            if m is None or not lib.has(r['id'], r['version']):
                continue
            if m['version'] != r['version']:
                best = ('Needs a review first: ' + r['why'], 'look') if r['result'] == 'review' else ('Another version is in use', 'old')
            elif r['id'] in there:
                return 'In the game', 'game'
            else:
                best = ('In your list, on after "Review and apply"' if r['id'] in on else 'In your list, switched off'), 'off'
        return best

    def name_of(self, item):
        """The mod's name as My mods shows it, if it is still in the list."""
        ms = self.win.session.modset
        m = next((ms.by_id[r['id']] for r in item['results'] if r['id'] in ms.by_id), None) if ms else None
        return known.of(m)['name'] if m else item['mod'] or item['name']

    def fill_history(self):
        ses = self.win.session
        if not ses:
            return
        self.stale = False
        mods = {m['id']: m for m in ses.modset.mods} if ses.modset else {}
        there, on = ses.ledger().mods(), self.win.mods_page.on_ids()
        t, want, keep = self.search.text().strip().lower(), self.which.currentData(), self.chosen()
        rows, self.states = [], {}
        for item in self.queue.history():
            words, kind = self.now_of(item, mods, there, on)
            name = self.name_of(item)
            if want and kind != want or t and t not in ' '.join((name, item['name'], item['version'], words)).lower():
                continue
            self.states[item['id']] = kind
            rows.append((item, (name, item['version'], size(item['size']) if item['size'] else '', when(item['ended'] or item['added']), words)))
        self.table.blockSignals(True)
        self.table.setRowCount(len(rows))
        self.ids = [item['id'] for item, _ in rows]
        for i, (item, texts) in enumerate(rows):
            for j, text in enumerate(texts):
                it = QTableWidgetItem(text)
                it.setToolTip((item['name'] if j == 0 else text).replace('<', '\u2039'))
                self.table.setItem(i, j, it)
        self.table.resizeColumnsToContents()
        h = self.table.horizontalHeader()
        for j in range(5):
            h.setSectionResizeMode(j, QHeaderView.Interactive)
        self.table.setColumnWidth(0, min(self.table.columnWidth(0), theme.px(320)))
        h.setSectionResizeMode(4, QHeaderView.Stretch)
        if self.ids:
            self.table.selectRow(self.ids.index(keep['id']) if keep and keep['id'] in self.ids else 0)
        self.table.blockSignals(False)
        self.b_clear.setEnabled(bool(self.queue.history()))
        self.show_actions()
        self.show_saved()

    def chosen(self):
        r = self.table.currentRow()
        return self.queue.get(self.ids[r]) if 0 <= r < len(self.ids) else None

    def can(self, item):
        """-> what the buttons may do with this line: {name: text or True}"""
        if item is None:
            return {}
        kind = self.states.get(item['id'])
        main = {'off': 'Switch it on', 'old': 'Use this version', 'bad': 'Try again' if item['info'] else ''}.get(kind, '')
        if kind == 'off' and any(r['id'] in self.win.mods_page.on_ids() for r in item['results']):
            main = 'Review and apply'
        return {'main': main, 'again': bool(item['mod_id'] and item['file_id'] and kind in ('gone', 'bad') and not main), 'page': bool(item['mod_id']),
                'file': bool(item['file'] and os.path.isfile(os.path.join(self.queue.inbox, item['file']))), 'forget': True}

    def show_actions(self):
        c = self.can(self.chosen())
        self.b_main.setText(c.get('main') or 'Switch it on')
        self.b_main.setEnabled(bool(c.get('main')))
        for k, b in (('again', self.b_again), ('file', self.b_file), ('page', self.b_page), ('forget', self.b_forget)):
            b.setEnabled(bool(c.get(k)))

    def main_action(self):
        item = self.chosen()
        what, n = self.can(item).get('main'), self.win.nexus
        ids = [r['id'] for r in item['results']] if item else []
        if what == 'Try again':
            self.queue.retry(item['id'])
        elif what == 'Review and apply':
            self.win.review_profile()
        elif what == 'Switch it on':
            self.win.switch_on(ids)
        elif what == 'Use this version':
            for r in item['results']:
                if self.win.session.lib.has(r['id'], r['version']):
                    n.use(r['id'], r['version'])
                    break

    def act(self, what):
        item = self.chosen()
        if not item or not self.can(item).get(what):
            return
        if what == 'again':
            self.win.nexus.again(item)
        elif what == 'file':
            self.win.show_file(os.path.join(self.queue.inbox, item['file']))
        elif what == 'page':
            self.win.open_mod_page(item['mod_id'])
        elif what == 'forget':
            self.queue.forget(item['id'])

    def menu(self, pos):
        r = self.table.rowAt(pos.y())
        if r < 0:
            return
        self.table.selectRow(r)
        c, m = self.can(self.chosen()), QMenu(self)
        if c.get('main'):
            m.addAction(c['main'], self.main_action)
        for k, text in (('again', 'Get it again'), ('file', 'Show the file'), ('page', 'Mod page'), ('forget', 'Remove from the history')):
            if c.get(k):
                m.addAction(text, lambda k=k: self.act(k))
        m.popup(self.table.viewport().mapToGlobal(pos))
        self._menu = m

    def clear_history(self):
        if self.win.nexus.ask('Clear the history? Your mods and their files stay; only the list of past downloads goes.'):
            self.queue.clear()

    # ------------------------------------------------------------ saved archives
    def show_saved(self):
        self.kept = self.queue.archives(self.win.session.lib.all())
        spare = [a for a in self.kept if a['spare']]
        self.saved.setText('Saved archives: %d file%s, %s.%s' % (len(self.kept), '' if len(self.kept) == 1 else 's', size(sum(a['size'] for a in self.kept)),
                           ' %s of that is already unpacked in the library.' % size(sum(a['size'] for a in spare)) if spare else '') if self.kept
                           else 'No saved archives.')
        self.b_clean.setEnabled(bool(spare))

    def clean_up(self):
        spare = [a for a in self.kept if a['spare']]
        if not spare or not self.win.nexus.ask(
                'Move %d saved archive%s (%s) to the Recycle Bin?\n\nThe mods are unpacked in the library and keep working, with all their versions. You would '
                'only need these files to unpack a mod again. The space is free once you empty the Recycle Bin.' % (
                    len(spare), '' if len(spare) == 1 else 's', size(sum(a['size'] for a in spare)))):
            return

        def job():
            return [a for a in spare if not to_bin(a['path'])]

        def done(stuck):
            self.show_saved()
            self.win.tell('Moved %d archive%s to the Recycle Bin.' % (len(spare) - len(stuck), '' if len(spare) - len(stuck) == 1 else 's')
                          + (' %d could not be moved and stay where they are.' % len(stuck) if stuck else ''), 'warn' if stuck else 'good')
        self.win.run_quiet(job, done, busy='Moving the archives...')


def to_bin(path):
    """Into the Recycle Bin, never deleted for good. Tests replace this."""
    return QFile.moveToTrash(path)


class SideCard(QFrame):
    """In the left menu while there are downloads: how far they are, one click away from the page."""
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName('clear')
        v = QVBoxLayout(self)
        v.setContentsMargins(4, 4, 4, 4)
        v.setSpacing(4)
        self.go = button('Downloads', lambda: win.open_page('Downloads'))
        self.go.setObjectName('flat')
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setAccessibleName('All downloads')
        v.addWidget(self.go)
        v.addWidget(self.bar)
        self.hide()

    def show_state(self, items, done, whole, speed):
        self.setVisible(bool(items))
        if not items:
            return
        pct = done * 100 // whole if whole else 0
        paused = all(i['state'] == 'paused' for i in items)
        waits = all(i['state'] in ('browser', 'link', 'paused', 'queued') and not (i['state'] == 'browser' and i['done']) for i in items)
        self.go.setText('Paused' if paused else 'In your browser' if waits else '%d%%  %s' % (pct, '%s/s' % size(speed) if speed > 1 else ''))
        self.go.setAccessibleName('Downloads: ' + self.go.text())
        self.bar.setVisible(not paused and not waits)
        self.bar.setValue(pct)
