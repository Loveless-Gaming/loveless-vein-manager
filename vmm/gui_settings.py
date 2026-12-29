# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Settings tab: pick a file, edit values in a table, Save shows the change and applies it with a backup."""
import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from . import APP_NAME, extedit, known, settingsfiles, theme
from .gui_extras import KeysPage
from .widgets import Flow, calm, page


class DiffDialog(QDialog):
    def __init__(self, parent, title, diff, note):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(800, 500)
        v = QVBoxLayout(self)
        t = QPlainTextEdit(diff or '(no change)')
        t.setReadOnly(True)
        t.setFont(theme.mono())
        v.addWidget(t)
        lab = QLabel(note)
        lab.setWordWrap(True)
        v.addWidget(lab)
        bb = QDialogButtonBox()
        bb.addButton('Save', QDialogButtonBox.AcceptRole)
        bb.addButton('Cancel', QDialogButtonBox.RejectRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)


class SettingsTab(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.files = []
        self.cur = None
        self.loading = False
        w, v = page('Mod settings', 'Tune your gear. Keys and values of each mod, kept when the mod updates.', 'tune')
        self.banner = w.banner
        out = QVBoxLayout(self)
        out.setContentsMargins(0, 0, 0, 0)
        out.addWidget(w)
        sp = QSplitter(Qt.Horizontal)
        left = QWidget()
        lv = QVBoxLayout(left)
        b = QPushButton('Look again')
        b.clicked.connect(self.reload)
        lv.addWidget(b)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setAccessibleName('Mods and files with settings')
        self.tree.currentItemChanged.connect(self.open_item)
        lv.addWidget(self.tree, 1)
        right = QWidget()
        rv = QVBoxLayout(right)
        self.head = QLabel('Pick a mod on the left')
        self.head.setWordWrap(True)
        rv.addWidget(self.head)
        self.filter = self.search = QLineEdit()
        self.filter.setAccessibleName('Search these settings')
        self.filter.setPlaceholderText('Search these settings')
        self.filter.textChanged.connect(self.apply_filter)
        rv.addWidget(self.filter)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(['Setting', 'Value', 'Notes'])
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        calm(self.table)
        self.table.setAccessibleName('Settings and their values')
        self.table.itemChanged.connect(self.mark)
        rv.addWidget(self.table, 1)
        row = Flow()
        self.btn_save = QPushButton('Save changes...')
        self.btn_save.setObjectName('primary')
        self.btn_save.clicked.connect(self.save)
        self.btn_revert = QPushButton('Discard edits')
        self.btn_revert.clicked.connect(lambda: self.load(self.cur))
        self.btn_undo = QPushButton('Undo the last game setting')
        self.btn_undo.clicked.connect(self.undo_external)
        for x in (self.btn_save, self.btn_revert, self.btn_undo):
            row.addWidget(x)
        rv.addLayout(row)
        sp.addWidget(left)
        sp.addWidget(right)
        sp.setSizes([330, 870])
        self.tabs, self.keys = QTabWidget(), KeysPage(win)
        self.tabs.addTab(sp, 'Settings')
        self.tabs.addTab(self.keys, 'Keys')
        v.addWidget(self.tabs, 1)
        self.reload()

    def reload(self):
        self.tree.clear()
        if not self.win.game:
            return
        self.files = settingsfiles.find_files(self.win.game)
        groups = {}
        for i, f in enumerate(self.files):
            g = groups.get(f.group)
            if g is None:
                g = groups[f.group] = QTreeWidgetItem([f.group])
                self.tree.addTopLevelItem(g)
                g.setExpanded(True)
            it = QTreeWidgetItem([self.words(f)])
            it.setToolTip(0, f.label)
            it.setData(0, Qt.UserRole, i)
            g.addChild(it)

    def words(self, f):
        """The mod's name as My mods shows it, with its folder; other files keep their file name."""
        ses, folder = self.win.session, f.label.split(':')[0]
        e = ses.ledger().files.get(f.rel.lower()) if ses else None
        m = ses.modset.by_id.get(e['mod']) if e and ses.modset else None
        if not m or f.group != 'Mods':
            return f.label.replace(': Scripts/config.lua', '')
        name = known.of(m)['name']
        plain = [re.sub(r'[^a-z0-9]', '', x.lower()) for x in (name, folder)]
        rest = f.label.split(':', 1)[-1].strip()
        return name + ('' if plain[0] == plain[1] else ' (%s)' % folder) + ('' if rest == 'Scripts/config.lua' else ', ' + rest)

    def open_mod(self, mod_id):
        """Shows the first settings file of this mod."""
        self.tabs.setCurrentIndex(0)
        self.reload()
        files = self.win.session.ledger().files
        for i, f in enumerate(self.files):
            if (files.get(f.rel.lower()) or {}).get('mod') == mod_id:
                for g in range(self.tree.topLevelItemCount()):
                    top = self.tree.topLevelItem(g)
                    for n in range(top.childCount()):
                        if top.child(n).data(0, Qt.UserRole) == i:
                            self.tree.setCurrentItem(top.child(n))
                            return

    def open_item(self, cur, _prev):
        if cur is None or cur.data(0, Qt.UserRole) is None:
            return
        self.load(self.files[cur.data(0, Qt.UserRole)])

    def load(self, sf):
        if sf is None:
            return
        self.cur = sf
        led = self.win.session.ledger() if self.win.session else None
        e = led.files.get(sf.rel.lower()) if led else None
        owner = e['mod'] if e else None
        how = ('Game config: VEIN rewrites this when it closes, so edit it with the game closed. Saved with a backup; '
               'undo below.' if sf.external else
               ('Installed by %s: your changes stay when the mod is updated.' % owner if owner and owner != 'fix'
                else 'Not installed by the manager: saved through the change history (backup + undo in History).'))
        self.head.setText('<b>%s</b><br>%s<br><i>%s</i>' % (sf.label, sf.rel, how))
        schema = settingsfiles.schema_for(self.win.game, sf)
        self.loading = True
        try:
            rows = sf.rows()
        except (OSError, ValueError) as ex:
            rows = []
            self.win.tell('Could not read %s: %s' % (sf.label, ex), 'warn')
        self.table.setRowCount(len(rows))
        for i, (k, val, kind, comment) in enumerate(rows):
            ki = QTableWidgetItem(k)
            ki.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            ki.setData(Qt.UserRole, val)
            vi = QTableWidgetItem(val)
            sch = schema.get(k.split('.')[-1]) or {}
            notes = comment
            if sch:
                notes = ('%s (default %r) ' % (sch.get('type', ''), sch.get('default'))) + notes
            if kind == 'expr':
                vi.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                vi.setForeground(QColor(theme.ASH))
                notes = 'computed in the file (read-only) ' + notes
            ni = QTableWidgetItem(notes.strip())
            ni.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            ni.setToolTip(notes)
            for j, it in enumerate((ki, vi, ni)):
                self.table.setItem(i, j, it)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.loading = False
        self.apply_filter(self.filter.text())

    def apply_filter(self, text):
        t = text.strip().lower()
        for i in range(self.table.rowCount()):
            k = self.table.item(i, 0).text().lower()
            n = self.table.item(i, 2).text().lower()
            self.table.setRowHidden(i, bool(t) and t not in k and t not in n)

    def mark(self, item):
        if self.loading or item.column() != 1:
            return
        orig = self.table.item(item.row(), 0).data(Qt.UserRole)
        item.setBackground(QColor(theme.PICK) if item.text() != orig else QColor(0, 0, 0, 0))
        f = item.font()
        f.setBold(item.text() != orig)
        item.setFont(f)

    def edits(self):
        out = {}
        for i in range(self.table.rowCount()):
            k = self.table.item(i, 0)
            v = self.table.item(i, 1)
            if v.text() != k.data(Qt.UserRole):
                out[k.text()] = v.text()
        return out

    def save(self):
        sf = self.cur
        if sf is None:
            return
        try:
            changes = settingsfiles.changes_from(sf, self.edits())
        except ValueError as ex:
            self.win.tell(str(ex), 'warn')
            return
        if not changes:
            self.win.tell('Nothing changed.')
            return
        if sf.external:
            new, diff = settingsfiles.preview(sf, changes)
            d = DiffDialog(self, 'Save %s' % sf.label, diff, 'A backup of the current file is kept; "Undo the last game '
                           'setting" puts it back.')
            if d.exec() != QDialog.Accepted:
                return
            try:
                extedit.save(self.win.data, sf.path, new, changes)
            except Exception as ex:                                # noqa: BLE001
                self.win.tell(str(ex), 'warn')
                return
            self.load(sf)
            return
        fix = {'action': 'ini' if sf.kind == 'ini' else 'config', 'rel': sf.rel, 'changes': changes}
        self.win.run_job(self.win.session.plan_fix, lambda r: self._confirm(r, sf), fix, busy='Planning...')

    def _confirm(self, r, sf):
        plan, ids, desc = r
        from .gui import PlanDialog
        d = PlanDialog(self, plan, 'Save %s' % sf.label, desc)
        if d.exec() != QDialog.Accepted:
            return
        self.win.run_job(lambda: self.win.session.apply_fix(plan, plan.hash(), ids),
                         lambda _t: (self.load(sf), self.win.refresh()), busy='Saving...')

    def undo_external(self):
        try:
            rid = extedit.undo(self.win.data)
        except Exception as ex:                                    # noqa: BLE001
            if 'changed since' in str(ex) and QMessageBox.question(self, APP_NAME, str(ex) + '\n\nRestore the backup anyway?') \
                    == QMessageBox.Yes:
                rid = extedit.undo(self.win.data, force=True)
            else:
                self.win.tell(str(ex), 'warn')
                return
        self.win.tell('Restored the backup from %s.' % rid, 'good')
        if self.cur:
            self.load(self.cur)
