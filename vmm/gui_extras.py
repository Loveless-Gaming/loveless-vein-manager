# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Windows and pages around extras.py: whose file wins, the key map, sharing a list of mods as a code."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLineEdit, QPlainTextEdit, QScrollArea, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from . import extras, known, theme
from .widgets import TONE, button, calm, label


def table(heads, name):
    t = QTableWidget(0, len(heads))
    t.setHorizontalHeaderLabels(heads)
    calm(t)
    t.setEditTriggers(QTableWidget.NoEditTriggers)
    t.setSelectionBehavior(QTableWidget.SelectRows)
    t.setAccessibleName(name)
    return t


def put(t, row, texts, tone=None):
    for j, x in enumerate(texts):
        it = QTableWidgetItem(x)
        it.setToolTip(x.replace('<', '\u2039'))
        if tone and j == len(texts) - 1:
            it.setText('%s  %s' % (TONE[tone][1], x))
            it.setForeground(QColor(getattr(theme, TONE[tone][0])))
        t.setItem(row, j, it)


class Sheet(QDialog):
    """A window with a title, a line of text and room for more."""
    def __init__(self, win, title, line='', size=(760, 560)):
        super().__init__(win)
        self.win = win
        self.setWindowTitle(title)
        self.resize(min(980, theme.px(size[0])), min(720, theme.px(size[1])))
        self.v = QVBoxLayout(self)
        self.v.setSpacing(theme.px(8))
        self.v.addWidget(label(title, 'title'))
        if line:
            self.v.addWidget(label(line))

    def ends(self, *buttons):
        """buttons: (text, function or None to just close). The first one is the main one."""
        bb = QDialogButtonBox()
        for n, (text, fn) in enumerate(buttons):
            b = bb.addButton(text, QDialogButtonBox.ActionRole)
            b.setObjectName('primary' if n == 0 and fn else '')
            b.clicked.connect(lambda *_, fn=fn: (self.accept(), fn()) if fn else self.reject())
        self.v.addWidget(bb)
        return bb


class FilesDialog(Sheet):
    """Every file of one mod, and which mod wins where two bring the same one."""
    def __init__(self, win, m):
        on = win.checked_ids()
        rows = extras.files_of(win.session, m['id'], on)
        clash = sum(1 for r in rows if r[2])
        super().__init__(win, known.of(m)['name'], '%d file%s. %s' % (len(rows), '' if len(rows) == 1 else 's', (
            '%d of them also come%s from another mod: the mod further down in the set\'s order wins.' % (clash, 's' if clash == 1 else '')
            if clash else 'No other mod that is on brings the same files.') if m['id'] in on else 'This mod is off. This is what switching it on would do.'))
        t = self.table = table(['Where it goes in the game folder', 'Shared with'], 'Files of ' + known.of(m)['name'])
        t.setRowCount(len(rows))
        for i, (path, what, tone) in enumerate(rows):
            put(t, i, (path, what), tone)
        t.resizeColumnsToContents()
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        if not clash:
            t.setColumnHidden(1, True)
        self.v.addWidget(t, 1)
        self.v.addWidget(label('Paks that change the same game assets are listed on the Health page.', 'sub'))
        self.ends(('Open its folder', lambda: win.show_file(win.session.lib.files_dir(m['id'], m['version']))), ('Close', None))


class ShareDialog(Sheet):
    def __init__(self, win, name, code, n):
        super().__init__(win, 'Share your mod list', 'Copy this code and send it to a friend. They paste it under Profiles, "Use a code". It holds the names, '
                         'page numbers and versions of %d mod%s, and nothing about you or your PC.' % (n, '' if n == 1 else 's'), (640, 360))
        self.code = QPlainTextEdit(code)
        self.code.setReadOnly(True)
        self.code.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self.code.setWordWrapMode(self.code.wordWrapMode().WrapAnywhere)
        self.code.setAccessibleName('Code for ' + name)
        self.v.addWidget(self.code, 1)
        self.ends(('Copy the code', lambda: (QApplication.clipboard().setText(code), win.tell('The code is copied. Paste it wherever you like.', 'good'))),
                  ('Close', None))


class CodeDialog(Sheet):
    """Paste a code."""
    def __init__(self, win):
        super().__init__(win, 'Use a code', 'Paste the code someone gave you. You see what is in it before anything happens.', (640, 340))
        self.code = QPlainTextEdit()
        self.code.setAccessibleName('Mod list code')
        t = QApplication.clipboard().text()
        if extras.SIGN in t and len(t) < 2 * extras.MOST_CODE:
            self.code.setPlainText(t.strip())
        self.v.addWidget(self.code, 1)
        self.ends(('Show what is in it', lambda: win.open_code(self.code.toPlainText())), ('Cancel', None))


class ListDialog(Sheet):
    """What is in a code: what is here, what is missing."""
    def __init__(self, win, name, rows, have, missing):
        by = win.session.modset.by_id if win.session.modset else {}
        get = [r for r in missing if r['mod_id']]
        super().__init__(win, name or 'A mod list', '%d mod%s. You have %d; %s.' % (len(rows), '' if len(rows) == 1 else 's', len(have),
                         '%d missing' % len(missing) if missing else 'none missing'))
        area, inner = QScrollArea(), QWidget()
        inner.setObjectName('clear')
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setAccessibleName('Mods in this list')
        iv = QVBoxLayout(inner)
        for head, names in (('Missing, on Nexus', ['%s %s' % (r['name'], r['version']) for r in get]),
                            ('Missing, not from Nexus: ask your friend for the file', [r['name'] for r in missing if not r['mod_id']]),
                            ('You have', [known.of(by[i])['name'] for i in have])):
            if names:
                iv.addWidget(label('%s (%d)' % (head, len(names)), 'head'))
                for x in names:
                    iv.addWidget(label(x))
        iv.addStretch(1)
        area.setWidget(inner)
        self.v.addWidget(area, 1)
        self.v.addWidget(label('Only use lists from people you trust. New mods arrive switched off, and you see every file before the game changes.', 'sub'))
        acts = []
        if get:
            acts.append(('Get the %d missing mods' % len(get) if len(get) > 1 else 'Get the missing mod', lambda: win.nexus.get_many([(r['mod_id'], r['file_id']) for r in get], 'list')))
        if have:
            acts.append(('Switch on what I have', lambda: win.use_list(have)))
        self.ends(*acts, ('Close', None))


class KeysPage(QWidget):
    """Which key does what: your mods and VEIN itself."""
    def __init__(self, win):
        super().__init__()
        self.win = win
        v = QVBoxLayout(self)
        row = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText('A key or a mod')
        self.search.setAccessibleName('Search keys')
        self.search.textChanged.connect(self.fill)
        row.addWidget(self.search, 1)
        v.addLayout(row)
        self.free = label('', 'sub')
        v.addWidget(self.free)
        self.table = table(['Key', 'What reacts to it', ''], 'Keys')
        v.addWidget(self.table, 1)
        v.addWidget(label('Read from the mods in the game and from what is known about the others that are on. VEIN\'s own keys are its defaults; keys you '
                          'changed inside VEIN are not seen.', 'sub'))
        self.fix = button('See clashes in Health', lambda: win.open_page('Health'))
        v.addWidget(self.fix, 0, Qt.AlignLeft)

    def fill(self, *_):
        ses = self.win.session
        if not ses:
            return
        rows = extras.key_map(ses, self.win.checked_ids(), self.win.scan, self.win.mods_page.places)
        t = self.search.text().strip().lower()
        show = [r for r in rows if t in ' '.join([r[0]] + r[1]).lower()]
        self.table.setRowCount(len(show))
        for i, (key, who, clash) in enumerate(show):
            put(self.table, i, (key, ', '.join(who), 'Shared' if clash else ''), 'warn' if clash else None)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        n = sum(1 for r in rows if r[2])
        self.free.setText('%s   Free keys: %s' % ('%d key%s shared.' % (n, ' is' if n == 1 else 's are') if n else 'No key is shared.',
                                                  ', '.join(extras.free_keys(rows)[:8])))
        self.fix.setVisible(bool(n))

    def showEvent(self, e):
        super().showEvent(e)
        self.fill()
