# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Saves tab: read-only list and details (header, world settings, classes from mods), health, backups."""
import os, time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QHeaderView, QPlainTextEdit, QPushButton, QSplitter,
                               QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from . import saves, veindb
from .widgets import Flow, calm, label, page


def _ro(text):
    it = QTableWidgetItem(text)
    it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
    return it


class SavesTab(QWidget):
    KEPT = 'It stays in the browser and isn\'t sent to the site.'
    IN_ADDRESS = 'The page keeps the settings in its address, so the site sees them when that address is opened again.'

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.infos = []
        self.vanilla = None
        veindb.clear(win.data.root)                           # if the manager was closed right after the last time
        w, v = page('Saves', 'Your safehouse. The manager only reads it; backups are copies.', 'saves')
        self.banner = w.banner
        out = QVBoxLayout(self)
        self.current = max(saves.KNOWN_VERSIONS)             # the installed game's save format, once _vanilla has looked
        out.setContentsMargins(0, 0, 0, 0)
        out.addWidget(w)
        row = Flow()
        for text, fn in (('Back up all', self.backup_all), ('Back up the chosen one', self.backup_sel), ('Check my saves', self.run_health),
                         ('Look again', self.reload), ('Open the folder', lambda: os.startfile(saves.save_dir())),
                         ('Show on the VeinDB map', self.to_map), ('World settings on VeinDB', self.to_settings)):
            b = QPushButton(text)
            if fn == self.backup_all:
                b.setObjectName('primary')
            b.clicked.connect(lambda *_, f=fn: f())
            row.addWidget(b)
            if fn == self.to_map:
                b.setToolTip('Opens veindb.com in your browser. ' + self.KEPT)
            if fn == self.to_settings:
                b.setToolTip('Opens veindb.com in your browser. ' + self.IN_ADDRESS)
        v.addLayout(row)
        sp = QSplitter(Qt.Vertical)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(['Save', 'File', 'Saved', 'Map', 'Size', 'Things in it'])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        calm(self.table)
        self.table.setAccessibleName('Your saves')
        self.table.currentCellChanged.connect(lambda r, *_: self.show(r))
        sp.addWidget(self.table)
        self.detail = QTabWidget()
        self.settings = QTableWidget(0, 2)
        self.settings.setHorizontalHeaderLabels(['World setting', 'Value'])
        self.settings.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        calm(self.settings)
        self.settings.setAccessibleName('World settings')
        self.detail.addTab(self.settings, 'World settings')
        self.info = QPlainTextEdit()
        self.info.setReadOnly(True)
        self.info.setAccessibleName('Details')
        self.detail.addTab(self.info, 'Details')
        self.health = QPlainTextEdit()
        self.health.setReadOnly(True)
        self.health.setAccessibleName('Check result')
        self.detail.addTab(self.health, 'Check result')
        sp.addWidget(self.detail)
        sp.setSizes([300, 400])
        v.addWidget(sp, 1)
        v.addWidget(label('Backups go to the manager\'s data folder. The newest save is also copied before you play and before mods are taken out of the game.', 'sub'))
        self.reload()

    def reload(self):
        self.infos = []
        for p in saves.list_saves():
            try:
                self.infos.append(saves.read(p))
            except OSError:
                continue
        self.table.setRowCount(len(self.infos))
        for r, i in enumerate(self.infos):
            vals = (i.name or '?', os.path.basename(i.path), i.saved.strftime('%Y-%m-%d %H:%M') if i.saved else '?', i.map,
                    '%.1f MB' % (i.size / 1048576), str(i.records or '?'))
            for c, val in enumerate(vals):
                self.table.setItem(r, c, _ro(val))
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        if self.infos:
            self.table.selectRow(0)
            self.show(0)

    def _vanilla(self):
        if self.vanilla is None and self.win.game:
            from . import pakindex
            paks = os.path.join(self.win.game, 'Vein', 'Content', 'Paks')
            try:
                index, complete = pakindex.vanilla(paks, self.win.data.cache)
                if complete:
                    self.vanilla, self.current = set(index), saves.game_format(index)
            except OSError:
                pass                                          # None = we don't know the game's own list
        return self.vanilla

    def show(self, r):
        if r < 0 or r >= len(self.infos):
            return
        i = self.infos[r]
        self.settings.setRowCount(len(i.settings))
        for n, (k, val) in enumerate(sorted(i.settings.items())):
            self.settings.setItem(n, 0, _ro(k))
            self.settings.setItem(n, 1, _ro(str(val)))
        van = self._vanilla()
        mc, gone = saves.missing_classes(i, van, self.current)
        lines = ['%s (%s)' % (i.name, os.path.basename(i.path)), 'Format version: %s' % i.version, 'Map: %s' % i.map,
                 'Saved: %s (PC local time)' % (i.saved or '?'), 'Objects: %s; object classes: %d' % (i.records, len(i.classes)),
                 'File time: %s' % time.strftime('%Y-%m-%d %H:%M', time.localtime(i.mtime)), '']
        lines += ['Problems:'] + ['  ' + p for p in i.problems] if i.problems else ['No problems found in the header.']
        lines += ['', 'Classes from mods (lost if the mod is removed): %d' % len(mc)] + ['  ' + c for c in mc]
        if gone:
            lines += ['', saves.NOT_NOW + ': %d' % len(gone)] + ['  ' + c for c in gone]
        if van is None:
            lines += ['', saves.ONLY_OWN_FOLDER]
        self.info.setPlainText('\n'.join(lines))

    def run_health(self):
        van = self._vanilla()
        self.win.run_job(saves.health, lambda H: (self.health.setPlainText('\n\n'.join(
            '[%s] %s%s' % (l, t, ('\n' + d) if d else '') for l, t, d in H)), self.detail.setCurrentWidget(self.health)),
            None, van, None, self.current, busy='Checking saves...')

    def _backup(self, paths, label):
        if not paths:
            return
        self.win.run_job(saves.backup, lambda d: self.win.tell('Copied %d save%s.' % (len(paths), '' if len(paths) == 1 else 's'), 'good', [('Show the copies', lambda: self.win.show_file(d))]),
                         self.win.data, paths, label, busy='Backing up saves...')

    def backup_sel(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        self._backup([self.infos[r].path for r in rows], 'manual')

    # ------------------------------------------------------------ to veindb.com, in the browser
    def _chosen(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        if len(rows) == 1:
            return self.infos[rows[0]]
        self.win.tell('Choose one save first.', 'warn')

    def send(self, url, what, note=''):
        """Opens a VeinDB link; the page that a long one goes through is taken away again after a minute."""
        folder = self.win.data.root
        try:
            page = veindb.open_link(url, folder, os.startfile)
        except OSError as e:
            veindb.clear(folder)
            self.win.tell('Windows could not open your browser: %s' % (e.strerror or e), 'bad')
            return
        if page:
            QTimer.singleShot(60000, self.win, lambda: veindb.clear(folder))
        self.win.tell('Your browser opens VeinDB with %s. %s' % (what, note or self.KEPT), 'good')

    def to_map(self):
        i = self._chosen()
        if i:
            def read():
                try:
                    return veindb.save_link(i.path), ''
                except veindb.ReadError as e:
                    return None, str(e)
                except OSError:
                    return None, 'The save could not be opened. If the game is saving right now, try again in a moment.'
            self.win.run_quiet(read, lambda r: self.send(r[0], 'this save on the map') if r[0] else self.win.tell(r[1], 'warn'), busy='Reading the save for the map...')

    def to_settings(self):
        i = self._chosen()
        if i and not i.settings:
            self.win.tell('This save shows no world settings.', 'warn')
        elif i:
            self.send(veindb.settings_link(i), 'the settings of this world', self.IN_ADDRESS)

    def backup_all(self):
        self._backup([i.path for i in self.infos], 'all')
