# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Health, History, Options and Advanced."""
import os, re

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLineEdit, QPlainTextEdit, QScrollArea,
                               QSpinBox, QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import HOME, known, look, nexus, theme
from .widgets import Flow, TONE, button, calm, label, page

LEVEL = {'error': ('Problem', 'bad'), 'warn': ('Take a look', 'warn'), 'info': ('Good to know', 'info')}


class Page(QWidget):
    """A page with a banner; subclasses fill self.v."""
    def __init__(self, win, title, line, picture):
        super().__init__()
        self.win = win
        w, self.v = page(title, line, picture)
        self.banner = w.banner
        out = QVBoxLayout(self)
        out.setContentsMargins(0, 0, 0, 0)
        out.addWidget(w)


# ------------------------------------------------------------------ Health
class HealthPage(Page):
    def __init__(self, win):
        super().__init__(win, 'Health', 'Check yourself for bites before you head out.', 'health')
        row = QHBoxLayout()
        self.head = label('Not checked yet', 'name')
        row.addWidget(self.head, 1)
        row.addWidget(button('Check again', win.run_checks, True))
        self.v.addLayout(row)
        sp = QSplitter(Qt.Horizontal)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(['', 'What we found'])
        self.tree.setRootIsDecorated(False)
        self.tree.setWordWrap(True)
        self.tree.setAccessibleName('What the checks found')
        self.tree.currentItemChanged.connect(self.show_one)
        sp.addWidget(self.tree)
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(6, 0, 0, 0)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setAccessibleName('About this finding')
        rv.addWidget(self.text, 1)
        row = QHBoxLayout()
        self.choice = QComboBox()
        self.choice.setAccessibleName('Which fix to use')
        row.addWidget(self.choice, 1)
        self.fix = button('Fix it...', win.fix_finding, True, 'Shows what the fix changes before it does anything.')
        row.addWidget(self.fix)
        rv.addLayout(row)
        sp.addWidget(right)
        sp.setSizes([560, 560])
        self.v.addWidget(sp, 1)
        self.show_one(None)

    def fill(self, F):
        cur = self.tree.currentItem()
        keep = cur.text(1) if cur else None
        self.tree.clear()
        n = {l: sum(1 for f in F if f.level == l) for l in LEVEL}
        rank = {'error': 0, 'warn': 1}
        for i, f in sorted(enumerate(F), key=lambda x: rank.get(x[1].level, 2)):
            words, tone = LEVEL.get(f.level, LEVEL['info'])
            it = QTreeWidgetItem(['%s  %s' % (TONE[tone][1], words), f.title + ('   (can be fixed here)' if f.fix else '')])
            it.setForeground(0, QColor(getattr(theme, TONE[tone][0])))
            it.setData(0, Qt.UserRole, i)
            it.setToolTip(1, f.title.replace('<', '\u2039'))
            self.tree.addTopLevelItem(it)
        self.tree.resizeColumnToContents(0)
        bad, warn = n['error'], n['warn']
        self.head.setText(' and '.join(['%d problem%s to fix' % (bad, '' if bad == 1 else 's')] * bool(bad)
                                       + ['%d thing%s to look at' % (warn, '' if warn == 1 else 's')] * bool(warn)).capitalize()
                          if bad or warn else '\u2713  All clear. Safe travels out there.')
        again = next((self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount()) if self.tree.topLevelItem(i).text(1) == keep), None)
        self.tree.setCurrentItem(again or self.tree.topLevelItem(0))

    def select(self, index):
        for i in range(self.tree.topLevelItemCount()):
            if self.tree.topLevelItem(i).data(0, Qt.UserRole) == index:
                self.tree.setCurrentItem(self.tree.topLevelItem(i))

    def show_one(self, cur, _prev=None):
        self.choice.clear()
        f = self.win.findings[cur.data(0, Qt.UserRole)] if cur is not None else None
        self.fix.setVisible(bool(f and f.fix))
        self.choice.setVisible(bool(f and f.fix))
        if f is None:
            self.text.setPlainText('Pick a line to read what it means and what you can do.')
            return
        lines = [f.title, '', f.detail or '']
        if f.fix_text:
            lines += ['', 'What to do', f.fix_text]
        if f.items:
            lines += ['', 'Details'] + ['  - %s' % x for x in f.items]
        self.text.setPlainText('\n'.join(lines))
        if f.fix and f.fix['action'] == 'choose':
            for o in f.fix['options']:
                self.choice.addItem(o.get('label') or str(o))
        elif f.fix:
            self.choice.addItem(f.fix.get('label') or 'Use the suggested fix')


# ------------------------------------------------------------------ History
STATE = {'done': 'In the game', 'undone': 'Undone', 'partly undone': 'Partly undone', 'rolled back': 'Stopped, nothing kept'}


def change_words(label_, names=None):
    for i in sorted(names or {}, key=len, reverse=True):      # ids from the log, as the names in My mods
        label_ = re.sub(r'(?<![\w-])%s(?![\w-])' % re.escape(i), lambda _m, i=i: names[i], label_ or '')
    label_ = re.sub(r'-f\d+\b', '', label_ or '')
    m = re.fullmatch(r'profile \((\d+) mods?\)', label_ or '')
    if m:
        return 'Mods changed (%s switched on)' % m.group(1)
    if label_ == 'uninstall all':
        return 'All mods removed'
    return re.sub(r'^fix: ', 'Fix or setting: ', label_ or '')


class HistoryPage(Page):
    def __init__(self, win):
        super().__init__(win, 'History and undo', 'Took a wrong turn? Walk it back, one step at a time.', 'history')
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(['When', 'What changed', 'Files', 'Now'])
        calm(self.table)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setAccessibleName('Every change, newest first')
        self.v.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.undo = button('Undo the newest change', win.undo_newest, True)
        row.addWidget(self.undo)
        row.addWidget(label('Files come back from the backups made before that change.', 'sub'), 1)
        self.v.addLayout(row)

    def fill(self):
        txns = list(reversed(self.win.session.ledger().txns))
        self.table.setRowCount(len(txns))
        ms = self.win.session.modset
        names = {m['id']: known.of(m)['name'] for m in ms.mods} if ms else {}
        for i, t in enumerate(txns):
            for j, x in enumerate((t.get('time', ''), change_words(t.get('label', ''), names), str(t.get('ops', '')), STATE.get(t.get('state'), t.get('state', '')))):
                it = QTableWidgetItem(x)
                it.setToolTip('Number: %s' % t['id'])
                self.table.setItem(i, j, it)
        self.undo.setEnabled(any(t.get('state') == 'done' for t in txns))
        self.table.resizeColumnsToContents()
        self.table.resizeRowsToContents()
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)


# ------------------------------------------------------------------ Options
KEYS = (('Ctrl+1 to Ctrl+9', 'Open a page'), ('Ctrl+F', 'Search'), ('Space', 'Switch the chosen mod on or off'), ('Menu key', 'What else you can do with the chosen mod'), ('Ctrl+Enter', 'Review and apply'),
        ('F5', 'Check the game again'), ('Ctrl and + or -', 'Bigger or smaller text'), ('Ctrl+0', 'Normal text size'),
        ('Tab, Shift+Tab', 'Move between buttons; the yellow or blue ring shows where you are'))
CHECKS = (('bold', 'Bolder text', 'Thicker letters everywhere.'), ('clear_font', 'Wider letters', 'Verdana: wider, with more space between letters.'),
          ('roomy', 'More space', 'Taller rows and bigger buttons, easier to hit.'),
          ('safe_colours', 'Color-blind friendly colors', 'Blue, yellow and orange in place of green and red. Every color also has a sign and a word.'),
          ('art', 'Show pictures', 'Turn off for a plain, calm window.'))


class OptionsPage(Page):
    def __init__(self, win):
        super().__init__(win, 'Options', 'Make it easy on your eyes, then get back out there.', 'options')
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        v = QVBoxLayout(inner)
        v.setSpacing(12)
        g = self.box(v, 'Reading and looks')
        self.size, self.theme = QComboBox(), QComboBox()
        for n in look.SIZES:
            self.size.addItem('%d%%%s' % (n, ' (normal)' if n == 100 else ''), n)
        for k, t in look.THEMES:
            self.theme.addItem(t, k)
        self.size.activated.connect(lambda _i: self.change(size=self.size.currentData()))
        self.theme.activated.connect(lambda _i: self.change(theme=self.theme.currentData()))
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        for i, (text, w, why) in enumerate((('Text size', self.size, 'Makes everything bigger. Also Ctrl and + or -.'),
                             ('Colors', self.theme, 'High contrast uses pure black with white and yellow.'))):
            t = label(text, wrap=False)
            t.setBuddy(w)
            w.setAccessibleName(text)
            w.setMinimumWidth(200)
            grid.addWidget(t, i, 0)
            grid.addWidget(w, i, 1)
            grid.addWidget(label(why, 'sub'), i, 2)
        self.checks = {}
        for n, (k, text, why) in enumerate(CHECKS, 2):
            c = QCheckBox(text)
            c.setAccessibleDescription(why)
            c.clicked.connect(lambda on, k=k: self.change(**{k: on}))
            grid.addWidget(c, n, 0, 1, 2)
            grid.addWidget(label(why, 'sub'), n, 2)
            self.checks[k] = c
        grid.setColumnStretch(2, 1)
        g.addLayout(grid)
        g.addWidget(button('Back to the normal look', lambda: self.change(**look.DEFAULT)), 0, Qt.AlignLeft)
        g.addWidget(label('Switches, buttons and cards carry names for screen readers such as Windows Narrator.', 'sub'))
        g = self.box(v, 'Keyboard')
        grid = QGridLayout()
        for i, (k, t) in enumerate(KEYS):
            grid.addWidget(label(k, 'key', wrap=False), i, 0, Qt.AlignLeft)
            grid.addWidget(label(t), i, 1)
        grid.setColumnStretch(1, 1)
        g.addLayout(grid)
        g = self.box(v, 'Playing')
        self.copy = QCheckBox('Copy my newest save before I play')
        self.copy.setAccessibleDescription('The newest slot and the newest autosave, each time you start VEIN from here. The last three copies are kept.')
        self.copy.clicked.connect(self.set_copy)
        g.addWidget(self.copy)
        g.addWidget(label('The newest slot and the newest autosave, each time you start VEIN from here. The last three copies are kept.', 'sub'))
        g = self.box(v, 'Game folder')
        self.game = QLineEdit()                               # a long path scrolls instead of stretching the page
        self.game.setReadOnly(True)
        self.game.setAccessibleName('Game folder')
        g.addWidget(self.game)
        self.row(g, ('Choose another folder...', win.choose_game), ('Open the manager\'s data folder', lambda: os.startfile(win.data.root)))
        g = self.box(v, 'This program')
        self.auto, bar = None, win.update_bar
        if bar and bar.on():
            self.auto = QCheckBox('Look for newer versions of the manager when I start it')
            self.auto.setAccessibleDescription('At most once a day. It asks GitHub for one small file and sends only its own version number.')
            self.auto.clicked.connect(bar.set_auto)
            g.addWidget(self.auto)
            g.addWidget(label('At most once a day. It asks GitHub for one small file and sends only its own version number. You always decide whether to get it.', 'sub'))
        items = [('Check for updates', lambda: bar.look(True)) if self.auto else ('Newer versions (opens lovelessgaming.com)', lambda: os.startfile(HOME)),
                 ('Install to this PC...', win.do_install)]
        if nexus.keyed_downloads():
            items.append(('Handle Nexus links for VEIN...', win.do_nxm))
        self.row(g, *items)
        self.row(g, ('About', win.about), ('Licenses', win.show_licences))
        v.addStretch(1)
        area.setWidget(inner)
        self.v.addWidget(area, 1)

    @staticmethod
    def box(v, title):
        f = QFrame()
        f.setObjectName('panel')
        g = QVBoxLayout(f)
        g.setContentsMargins(16, 12, 16, 14)
        g.setSpacing(8)
        g.addWidget(label(title, 'name'))
        v.addWidget(f)
        return g

    @staticmethod
    def row(g, *items):
        row = Flow()
        for text, fn in items:
            row.addWidget(button(text, fn))
        g.addLayout(row)

    def change(self, **kw):
        self.win.set_look(**kw)

    def set_copy(self, on):
        st = self.win.data.settings()
        st['copy_saves'] = bool(on)
        self.win.data.save_settings(st)

    def show_look(self):
        lk = self.win.look
        self.copy.setChecked(self.win.data.settings().get('copy_saves', True))
        if self.auto:
            self.auto.setChecked(bool(self.win.update_bar.setting().get('auto')))
        self.size.setCurrentIndex(self.size.findData(lk['size']))
        self.theme.setCurrentIndex(self.theme.findData(lk['theme']))
        for k, c in self.checks.items():
            c.setChecked(lk[k])
        self.checks['art'].setEnabled(lk['theme'] != 'contrast')
        self.game.setText(self.win.game or 'Not found yet')


# ------------------------------------------------------------------ Advanced
class AdvancedPage(Page):
    def __init__(self, win):
        super().__init__(win, 'Advanced', 'The workbench: logs and tools for when something breaks.', 'advanced')
        self.tabs = QTabWidget()
        self.v.addWidget(self.tabs, 1)
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(label('What VEIN\'s mods did the last time you played: starts, errors and crashes.', 'sub'))
        self.lastrun = QPlainTextEdit()
        self.lastrun.setReadOnly(True)
        self.lastrun.setAccessibleName('The last run')
        v.addWidget(self.lastrun, 1)
        v.addWidget(button('Read the last run', win.load_lastrun), 0, Qt.AlignLeft)
        self.tabs.addTab(w, 'Last run')
        w = QWidget()
        v = QVBoxLayout(w)
        row = QHBoxLayout()
        self.log_filter = QLineEdit()
        self.log_filter.setPlaceholderText('Only lines with this text (a mod name, Error)')
        self.log_filter.setAccessibleName('Only log lines with this text')
        row.addWidget(self.log_filter, 1)
        self.log_ue4ss, self.log_vein = QCheckBox('UE4SS.log'), QCheckBox('Vein.log')
        self.log_ue4ss.setChecked(True)
        row.addWidget(self.log_ue4ss)
        row.addWidget(self.log_vein)
        v.addLayout(row)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(6000)
        self.log.setAccessibleName('Live log')
        v.addWidget(self.log, 1)
        self.tabs.addTab(w, 'Live log')
        w = QWidget()
        g = QGridLayout(w)
        g.setVerticalSpacing(10)
        self.set_name = label('', 'sub')
        rows = [('Check my installed files', win.verify, 'Compares every file the manager installed with its record.'),
                ('Export for help...', win.export_help, 'A zip with logs and settings to send to a mod author. Names, ids and paths are taken out.'),
                ('Load a mod set...', win.choose_set, None), ('Remove all mods...', win.uninstall_all, 'Takes every mod out and puts back what was there before.')]
        for i, (text, fn, why) in enumerate(rows):
            g.addWidget(button(text, fn), i, 0)
            g.addWidget(label(why, 'sub') if why else self.set_name, i, 1)
        self.batch = QWidget()
        row = QHBoxLayout(self.batch)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(label('Switch on up to batch', wrap=False))
        self.batch_spin = QSpinBox()
        self.batch_spin.setRange(0, 20)
        self.batch_spin.setAccessibleName('Batch')
        row.addWidget(self.batch_spin)
        row.addWidget(button('Switch', self.select_batch))
        g.addWidget(self.batch, len(rows), 0)
        self.batch_why = label('For sets that are tested in steps. Your own mods stay as they are.', 'sub')
        g.addWidget(self.batch_why, len(rows), 1)
        g.setColumnStretch(1, 1)
        g.setRowStretch(len(rows) + 1, 1)
        self.tabs.addTab(w, 'Tools')

    def fill(self):
        ms = self.win.session.modset
        self.set_name.setText('Now: %s' % ms.name if ms else 'A list of mods someone tested together.')
        for x in (self.batch, self.batch_why):
            x.setVisible(bool(ms and ms.batches()))

    def select_batch(self):
        ms = self.win.session.modset
        if ms:
            mine = {m['id'] for m in ms.mods if m.get('user')} & self.win.mods_page.on_ids()
            self.win.mods_page.set_checked(set(ms.ids_through(self.batch_spin.value())) | mine)
            QTimer.singleShot(0, lambda: self.win.open_page('My mods'))
