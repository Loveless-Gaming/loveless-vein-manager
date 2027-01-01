# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""My mods: the grouped list with switches, the panel about the chosen mod, and the bar with waiting changes.
Flipping a switch changes nothing in the game: 'Review and apply' makes the plan and shows it first."""
import re

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from . import APP_NAME, checks, groups, known, settingsfiles, sources, theme
from .gui_extras import CodeDialog, FilesDialog
from .library import LibraryError
from .widgets import (C_FITS, C_KEYS, C_MOD, C_NOTE, C_ON, C_VER, ROLE_ID, ROLE_SUB, ROLE_TONE, TONE, ModList, Picture, art, button, clear, label, page)

STEPS = (('1', 'Get UE4SS for VEIN', 'The loader most mods need. You find it in Discover.'),
         ('2', 'Pick your mods', 'Get them in Discover, or drop .zip, .rar or .7z files on this window.'),
         ('3', 'Switch them on and apply', 'You see every file first, and History can undo it.'))
SHOW = (('Show all', ''), ('Switched on', 'on'), ('Switched off', 'off'), ('Needs a look', 'look'))
NOTE = {'keys': 'Shares a key', 'capacity': 'Overlaps another', 'pak-overlap': 'Overlaps another'}


class ModsPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.pending, self.closed, self.stamp, self.places = win, {}, {groups.ASIDE}, '', {}
        self.shown, self.applied, self.tuned, self.chose_side = None, set(), set(), False
        w, v = page('My mods', 'Your loadout. Nothing changes in the game until you apply.', 'mods')
        self.banner = w.banner
        out = QVBoxLayout(self)
        out.setContentsMargins(0, 0, 0, 0)
        out.addWidget(w)
        row = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText('Search your mods')
        self.search.setAccessibleName('Search your mods')
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter)
        row.addWidget(self.search, 1)
        self.show_box = QComboBox()
        self.show_box.setAccessibleName('Which mods to show')
        for t, k in SHOW:
            self.show_box.addItem(t, k)
        self.show_box.currentIndexChanged.connect(self.filter)
        row.addWidget(self.show_box)
        add = QPushButton('+ Add a mod')
        m = QMenu(add)
        m.addAction('Find one in Discover', lambda: win.open_page('Discover'))
        m.addAction('Add a file I downloaded...', lambda: win.nexus.add_files())
        m.addAction('Add by its Nexus link...', lambda: win.nexus.add_link())
        m.addAction('Use a code from a friend...', lambda: CodeDialog(win).open())
        add.setMenu(m)
        row.addWidget(add)
        self.side_btn = button('Hide details', self.toggle_side)
        row.addWidget(self.side_btn)
        v.addLayout(row)
        mid = QHBoxLayout()
        mid.setSpacing(10)
        self.list = ModList()
        self.list.toggled.connect(self.flipped)
        self.list.currentItemChanged.connect(lambda cur, _p: self.show_mod(cur))
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.menu)
        self.list.itemCollapsed.connect(lambda it: self.closed.add(it.data(0, ROLE_ID)) if not self.search.text() else None)
        self.list.itemExpanded.connect(lambda it: self.closed.discard(it.data(0, ROLE_ID)))
        mid.addWidget(self.list, 1)
        self.welcome = self._welcome()
        mid.addWidget(self.welcome, 1)
        self.side = QScrollArea()
        self.side.setObjectName('panel')
        self.side.setWidgetResizable(True)
        self.side.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.side.setAccessibleName('About the chosen mod')
        self.av = None
        mid.addWidget(self.side)
        v.addLayout(mid, 1)
        self.bar = QFrame()
        self.bar.setObjectName('bar')
        bv = QHBoxLayout(self.bar)
        self.count, self.what = label('', 'head', wrap=False), label('')
        self.what.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.cancel = button('Cancel', self.drop_changes, tip='Puts the switches back to how the game is now.')
        self.apply = button('Review and apply', lambda: win.review_profile(), True)
        self.apply.setToolTip('Shows every file change first (Ctrl+Enter).')
        bv.addWidget(self.count)
        bv.addWidget(self.what, 1)
        bv.addWidget(self.cancel)
        bv.addWidget(self.apply)
        v.addWidget(self.bar)

    def _welcome(self):
        f = QFrame()
        f.setObjectName('panel')
        v = QVBoxLayout(f)
        v.setContentsMargins(24, 24, 24, 24)
        self.hero = Picture(.28)
        v.addWidget(self.hero)
        v.addWidget(label('Day one. Your pack is empty.', 'title'))
        for n, head, text in STEPS:
            row = QHBoxLayout()
            num = label(n, 'key', wrap=False)
            row.addWidget(num, 0, Qt.AlignTop)
            col = QVBoxLayout()
            col.addWidget(label(head, 'name'))
            col.addWidget(label(text, 'sub'))
            row.addLayout(col, 1)
            v.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(button('Find mods', lambda: self.win.open_page('Discover'), True))
        row.addWidget(button('Bigger text and contrast', lambda: self.win.open_page('Options')))
        row.addStretch(1)
        v.addLayout(row)
        v.addStretch(1)
        return f

    # ------------------------------------------------------------ list
    def items(self):
        """The mod rows, in the order shown."""
        root = self.list.invisibleRootItem()
        return [root.child(g).child(i) for g in range(root.childCount()) for i in range(root.child(g).childCount())]

    def item(self, mod_id):
        return next((it for it in self.items() if it.data(0, ROLE_ID) == mod_id), None)

    def checked_ids(self):
        on = {it.data(0, ROLE_ID) for it in self.items() if it.checkState(0) == Qt.Checked}
        ms = self.win.session.modset
        return [m['id'] for m in (ms.mods if ms else []) if m['id'] in on]      # the set's order, which is the order files win in

    def mods(self):
        ses = self.win.session
        return ses.modset.mods if ses and ses.modset else []

    def fits(self, m):
        """-> (words, tone, why) for the 'Your VEIN' column."""
        if m['status'] == 'skip':
            return 'Not used', 'none', m.get('notes', '')
        if m['status'] == 'needs-fix':
            return 'Needs a fix', 'bad', m.get('notes', '')
        ms = self.win.session.modset
        state, why = ms.compat(m, self.stamp)
        if state == 'off':
            pin = ms.build_info(m.get('pinned_build'))
            return ('Made for ' + pin['name'] if pin else 'Made for older VEIN') if m.get('pinned_build') else 'Does not work', 'bad', why
        return {'tested': ('Works', 'good', 'Played on your VEIN version.'),
                'checked': ('Should work', 'info', 'Its files fit your VEIN version, but nobody has played it here yet.')}.get(
                    state, ('Not tested yet', 'warn', 'Try it on a test save first.'))

    def needs(self, m):
        """-> [(name, id in the list or None)] of what this mod cannot run without."""
        by = {x['id']: x for x in self.mods()}
        out = [(known.of(by[r])['name'], r) for r in m.get('requires') or [] if r in by]
        for kinds, loader, name in ((('lua', 'cpp'), 'ue4ss', 'UE4SS for VEIN'), (('asi',), 'asi-loader', 'an ASI loader')):
            if m.get('kind') in kinds and not any(by[i].get('kind') == loader for _, i in out):
                have = [x for x in self.mods() if x.get('kind') == loader and x['status'] in ('install', 'fix')]
                on = self.on_ids()
                have.sort(key=lambda x: x['id'] not in on)
                out.append((known.of(have[0])['name'], have[0]['id']) if have else (name, None))
        return out

    def on_ids(self):
        return {i for i in self.applied | set(self.pending) if self.pending.get(i, i in self.applied)}

    def fill(self):
        win, ses = self.win, self.win.session
        mods = self.mods()
        self.stamp = checks.fingerprint(win.game)['exe_stamp']
        self.applied = set(ses.profile_ids())
        self.pending = {i: on for i, on in self.pending.items() if on != (i in self.applied) and any(m['id'] == i for m in mods)}
        self.places, files = self._places(), ses.ledger().files
        self.tuned = {files[f.rel.lower()]['mod'] for f in settingsfiles.find_files(win.game) if f.rel.lower() in files}
        cur = self.list.currentItem()
        keep = cur.data(0, ROLE_ID) if cur else None
        scroll = self.list.verticalScrollBar().value()
        self.list.blockSignals(True)
        self.list.clear()
        by = {}
        for m in mods:
            by.setdefault(known.group(win.data, m), []).append(m)
        on = self.on_ids()
        for g in groups.ORDER:
            if g not in by:
                continue
            head = QTreeWidgetItem([g])
            head.setData(0, ROLE_ID, g)
            head.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.list.addTopLevelItem(head)
            for m in sorted(by[g], key=lambda x: known.of(x)['name'].lower()):
                it = QTreeWidgetItem(head)
                it.setData(0, ROLE_ID, m['id'])
                can = m['status'] in ('install', 'fix', 'needs-fix')
                it.setFlags(Qt.ItemIsSelectable | Qt.ItemIsUserCheckable | Qt.ItemNeverHasChildren | (Qt.ItemIsEnabled if can else Qt.NoItemFlags))
                it.setCheckState(0, Qt.Checked if m['id'] in on else Qt.Unchecked)
                k = known.of(m)
                it.setText(C_MOD, k['name'])
                it.setData(C_MOD, ROLE_SUB, k['about'] or ('Added by you, not checked by Nexus' if m.get('unchecked') else 'Added by you' if m.get('user') else ''))
                text, tone, why = self.fits(m)
                it.setText(C_FITS, text)
                it.setData(C_FITS, ROLE_TONE, tone)
                it.setToolTip(C_FITS, plain_tip(why))
                it.setToolTip(C_MOD, plain_tip(k['about']))
                it.setText(C_KEYS, ', '.join(groups.keys_text(m.get('keys'))))
                it.setText(C_VER, known.version(m))
            self.list.setFirstColumnSpanned(self.list.topLevelItemCount() - 1, self.list.rootIndex(), True)
            head.setExpanded(g not in self.closed)
        self.list.blockSignals(False)
        self.welcome.setVisible(not mods)
        self.hero.show_picture(art('hero'))
        self.list.setVisible(bool(mods))
        self.side.setVisible(bool(mods) and self.side_btn.text() == 'Hide details')
        self.list.fit()
        self.notices()
        self.filter()
        it = self.item(keep) or next((x for x in self.items() if x.parent().isExpanded()), None)
        if it:
            self.list.setCurrentItem(it, C_MOD)
            self.list.verticalScrollBar().setValue(scroll)
        self.show_mod(it)

    # ------------------------------------------------------------ what to say about each mod
    def _places(self):
        """{mod id: the folder and pak names it has in the game}, to match what the checks report."""
        out = {}
        for e in self.win.session.ledger().files.values():
            m = re.search(r'/ue4ss/mods/([^/]+)/', e['rel'], re.I) or re.search(r'/([^/]+)\.(?:pak|asi)$', e['rel'], re.I)
            if m and m.group(1).lower() != 'shared':
                out.setdefault(e['mod'], set()).add(m.group(1))
        return out

    def findings(self, mod_id):
        names = self.places.get(mod_id) or set()
        rx = re.compile(r'(?<![\w-])(?:%s)(?![\w-])' % '|'.join(map(re.escape, sorted(names, key=len, reverse=True))), re.I) if names else None
        return [f for f in self.win.findings if f.level in ('error', 'warn') and (
            f.mod == mod_id or f.mod in names or rx and rx.search(' | '.join([f.title] + [str(x) for x in f.items])))]

    def notice(self, m):
        """-> (words, tone) for the Notice column: the one thing worth knowing first."""
        i, on = m['id'], self.on_ids()
        if i in self.pending:
            return ('Turns on' if self.pending[i] else 'Turns off'), 'info'
        if i in on:
            lacks = [n for n, r in self.needs(m) if r not in on]
            if lacks:
                return 'Needs ' + lacks[0], 'bad'
            fs = self.findings(i)
            if fs:
                return NOTE.get(fs[0].id, 'Has a problem' if fs[0].level == 'error' else 'Take a look'), 'bad' if fs[0].level == 'error' else 'warn'
        if self.win.nexus.update_of(m):
            return 'Update ready', 'info'
        return '', None

    def notices(self):
        by = {m['id']: m for m in self.mods()}
        for it in self.items():
            text, tone = self.notice(by[it.data(0, ROLE_ID)])
            it.setText(C_NOTE, text)
            it.setData(C_NOTE, ROLE_TONE, tone)
            it.setToolTip(C_NOTE, text)
            on = it.checkState(0) == Qt.Checked
            it.setData(0, Qt.AccessibleTextRole, '%s, %s' % (it.text(C_MOD), 'on' if on else 'off'))
        root = self.list.invisibleRootItem()
        for g in range(root.childCount()):
            head = root.child(g)
            n = sum(1 for i in range(head.childCount()) if head.child(i).checkState(0) == Qt.Checked)
            off = head.childCount() - n
            head.setData(0, ROLE_SUB, ', '.join(['%d on' % n] * bool(n) + ['%d off' % off] * bool(off)))
        self.show_bar()

    def show_bar(self):
        names = {it.data(0, ROLE_ID): it.text(C_MOD) for it in self.items()}
        turn = [[names[i] for i, v in self.pending.items() if v is w and i in names] for w in (True, False)]
        n = len(turn[0]) + len(turn[1])
        self.count.setText('%d change%s waiting' % (n, '' if n == 1 else 's') if n else 'No changes waiting')
        self.what.setText('.  '.join(w + ': ' + some(t) for w, t in zip(('Turn on', 'Turn off'), turn) if t) if n else
                          'Flip a switch to change your loadout.')
        self.cancel.setVisible(bool(n))
        self.apply.setText('Review and apply' if n else 'Check the game folder')
        self.apply.setToolTip('Shows every file change first (Ctrl+Enter).' if n else 'Compares the game with your list and offers to put back what is missing.')
        self.apply.setObjectName('primary' if n else '')
        self.apply.style().unpolish(self.apply)
        self.apply.style().polish(self.apply)
        self.bar.setVisible(bool(names))

    # ------------------------------------------------------------ switches
    def flipped(self, it, on):
        i = it.data(0, ROLE_ID)
        by = {m['id']: m for m in self.mods()}
        said = ''
        self.mark(i, on)
        if on:                                                # bring along what it needs; every one shows up as waiting
            extra, todo = [], [i]
            while todo:
                for name, r in self.needs(by[todo.pop()]):
                    if r and r not in self.on_ids() and by[r]['status'] in ('install', 'fix'):
                        self.mark(r, True)
                        self.item(r).setCheckState(0, Qt.Checked)
                        extra.append(name)
                        todo.append(r)
            if extra:
                said = '%s needs %s, so that is switched on too.' % (it.text(C_MOD), ' and '.join(extra))
        else:
            left = [known.of(by[x])['name'] for x in self.on_ids() if x in by and i in [r for _, r in self.needs(by[x])]]
            if left:
                said = '%d of your mods need %s: %s' % (len(left), it.text(C_MOD), some(sorted(left)))
        self.win.statusBar().showMessage(said)
        self.notices()
        self.win.fill_profiles()
        self.show_mod(self.list.currentItem())

    def turn_on(self, ids):
        """Switches these on, one after the other, as if the user had clicked them."""
        self.search.clear()
        self.show_box.setCurrentIndex(0)
        last = None
        for i in ids:
            it = self.item(i)
            if it is not None and it.flags() & Qt.ItemIsEnabled:
                it.parent().setExpanded(True)
                it.setCheckState(0, Qt.Checked)
                self.flipped(it, True)
                last = it
        if last is not None:
            self.list.setCurrentItem(last, C_MOD)
            self.list.scrollToItem(last)
            self.apply.setFocus()

    def group_on(self, head, on):
        for it in [head.child(i) for i in range(head.childCount())]:
            if it.flags() & Qt.ItemIsEnabled and not it.isHidden() and (it.checkState(0) == Qt.Checked) != on:
                it.setCheckState(0, Qt.Checked if on else Qt.Unchecked)
                self.flipped(it, on)

    def mark(self, i, on):
        if on == (i in self.applied):
            self.pending.pop(i, None)
        else:
            self.pending[i] = on

    def set_checked(self, want):
        """Switches exactly these mods on (profiles, batches)."""
        for it in self.items():
            if it.flags() & Qt.ItemIsEnabled:
                on = it.data(0, ROLE_ID) in want
                it.setCheckState(0, Qt.Checked if on else Qt.Unchecked)
                self.mark(it.data(0, ROLE_ID), on)
        self.notices()
        self.win.fill_profiles()
        self.show_mod(self.list.currentItem())

    def drop_changes(self):
        self.pending = {}
        self.fill()

    # ------------------------------------------------------------ search
    def filter(self, *_):
        t, want = self.search.text().strip().lower(), self.show_box.currentData()
        root = self.list.invisibleRootItem()
        for g in range(root.childCount()):
            head, seen = root.child(g), 0
            for n in range(head.childCount()):
                it = head.child(n)
                row = ' '.join([head.data(0, ROLE_ID), it.data(C_MOD, ROLE_SUB) or ''] + [it.text(c) for c in range(1, 6)]).lower()
                on = it.checkState(0) == Qt.Checked
                ok = t in row and {'': True, None: True, 'on': on, 'off': not on,
                                   'look': bool(it.text(C_NOTE)) or it.data(C_FITS, ROLE_TONE) in ('bad', 'warn') and on}[want]
                it.setHidden(not ok)
                seen += ok
            head.setHidden(not seen)
            if t or want:
                self.list.blockSignals(True)
                head.setExpanded(True)
                self.list.blockSignals(False)
            else:
                head.setExpanded(head.data(0, ROLE_ID) not in self.closed)

    # ------------------------------------------------------------ the panel
    def toggle_side(self):
        self.chose_side = True
        show = self.side_btn.text() != 'Hide details'
        self.side_btn.setText('Hide details' if show else 'Show details')
        self.side.setVisible(show)
        QTimer.singleShot(0, self.list.fit)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if not self.chose_side:                               # no room for both: the list comes first, one click brings the details
            show = self.width() >= theme.px(540)
            self.side_btn.setText('Hide details' if show else 'Show details')
            self.side.setVisible(show and not self.list.isHidden())
        self.side.setFixedWidth(max(theme.px(250), min(theme.px(350), self.width() * 34 // 100)))

    def show_mod(self, it):
        about = QWidget()                                     # a fresh sheet each time; the old one may still be handling a click
        about.setObjectName('clear')
        self.av = QVBoxLayout(about)
        self._about(it, self.av)
        old = self.side.takeWidget()
        if old:
            old.hide()
            old.deleteLater()
        self.side.setWidget(about)
        about.show()

    def _about(self, it, v):
        self.shown = None
        v.setSpacing(theme.px(5))
        m = next((x for x in self.mods() if it is not None and it.parent() is not None and x['id'] == it.data(0, ROLE_ID)), None)
        if m is None:
            v.addWidget(label('Pick a mod to see what it does, what it needs and which keys it uses.', 'sub'))
            v.addStretch(1)
            return
        win, k, on = self.win, known.of(m), self.on_ids()
        self.shown = m['id']
        g = known.group(win.data, m)
        pic = Picture()
        if self.window().height() / theme.SCALE > 520:        # big text in a low window: words first
            v.addWidget(pic)
        nid = (m.get('nexus') or {}).get('mod_id')
        own = win.cover_of(m)                                 # the mod's own picture, else its Nexus one if already loaded, else ours
        pic.show_picture(own or win.browse.picture_of(nid) or art('group-' + groups.PICTURE.get(g, 'other')), whole=bool(own))
        v.addWidget(label(k['name'], 'title'))
        v.addWidget(label('  \u00b7  '.join(x for x in ('Version ' + known.version(m) if known.version(m) else '', g) if x), 'sub'))
        v.addWidget(label(k['about'] or ('You added this mod. Its own page says what it does.' if nid else 'You added this mod from a file.')))
        text, tone, why = self.fits(m)
        self.section('Works with your game', [(tone, text + ('. ' + why if why and m['status'] in ('install', 'fix') else ''))])
        rows = [(('good', n + ', switched on') if r in on else ('warn', n + ', switched off') if r else ('bad', n + ': not in your list yet'))
                for n, r in self.needs(m)]
        if rows:
            self.section('Needs', rows)
        keys = groups.keys_text(m.get('keys'))
        if keys:
            v.addWidget(label('Keys', 'head'))
            row = QHBoxLayout()
            for t in keys[:5]:
                row.addWidget(label(t, 'key', wrap=False))
            row.addStretch(1)
            v.addLayout(row)
        fs = self.findings(m['id']) if m['id'] in on else []
        self.section('Checks', [('bad' if f.level == 'error' else 'warn', f.title) for f in fs[:4]] or [
            ('good', 'Nothing clashes with it') if m['id'] in on and m['id'] not in self.pending else ('none', 'Checked once it is in the game')])
        if fs:
            v.addWidget(button('See it in Health', lambda: win.show_finding_for(fs[0])), 0, Qt.AlignLeft)
        v.addWidget(label('Group', 'head'))
        box = QComboBox()
        box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)     # never wider than the panel
        box.setAccessibleName('Group for ' + k['name'])
        own = known.mine(win.data, m['id']).get('group')
        box.addItem('Automatic' + ('' if own else ' (%s)' % g), '')
        for name in groups.GROUPS + (groups.LOADER, groups.OTHER):
            box.addItem(name, name)
        box.setCurrentIndex(max(0, box.findData(own or '')))
        box.setEnabled(g != groups.ASIDE)
        box.activated.connect(lambda _i, b=box, mid=m['id']: (known.set_mine(win.data, mid, group=b.currentData()), QTimer.singleShot(0, self.fill)))
        v.addWidget(box)
        v.addWidget(label('Your note', 'head'))
        note = QLineEdit(known.mine(win.data, m['id']).get('note', ''))
        note.setMaxLength(300)
        note.setPlaceholderText('Something to remember')
        note.setAccessibleName('Your note about ' + k['name'])
        note.editingFinished.connect(lambda n=note, mid=m['id']: known.set_mine(win.data, mid, note=n.text().strip()))
        v.addWidget(note)
        self.actions(m, nid)
        v.addStretch(1)

    def menu(self, pos):
        """The right mouse button, or the menu key: what can be done with this mod or this group."""
        it = self.list.itemAt(pos) or self.list.currentItem()
        if it is None:
            return
        m = self._menu = QMenu(self)
        if it.parent() is None:
            m.addAction('Switch all of these on', lambda: self.group_on(it, True))
            m.addAction('Switch all of these off', lambda: self.group_on(it, False))
            m.addSeparator()
            m.addAction('Close this group' if it.isExpanded() else 'Open this group', lambda: it.setExpanded(not it.isExpanded()))
        else:
            self.list.setCurrentItem(it, C_MOD)
            mod = self.win.session.modset.by_id[it.data(0, ROLE_ID)]
            if it.flags() & Qt.ItemIsEnabled:
                m.addAction('Switch off' if it.checkState(0) == Qt.Checked else 'Switch on', lambda: self.list.flip(self.list.indexFromItem(it)))
                m.addSeparator()
            for text, fn in self.choices(mod):
                m.addAction(text, fn)
        m.popup(self.list.viewport().mapToGlobal(pos))

    def section(self, head, rows):
        self.av.addWidget(label(head, 'head'))
        for tone, text in rows:
            colour, sign = TONE[tone]
            row = QHBoxLayout()
            s = QLabel(sign)
            s.setStyleSheet('color: %s; font-weight: bold;' % getattr(theme, colour))
            s.setFixedWidth(theme.px(14))
            row.addWidget(s, 0, Qt.AlignTop)
            row.addWidget(label(text), 1)
            self.av.addLayout(row)

    def choices(self, m):
        """Everything that can be done with a mod: [(words, function)], for the panel and the right-click menu."""
        win, out, nid = self.win, [], (m.get('nexus') or {}).get('mod_id')
        if win.nexus.update_of(m):
            out.append(('Get the update', lambda: win.nexus.get_update(m)))
        if m['id'] in self.tuned:
            out.append(('Settings', lambda: win.open_settings_of(m['id'])))
        if len(win.session.lib.versions(m['id'])) > 1:
            out.append(('Versions...', lambda: win.nexus.switch(m)))
        if win.session.lib.has(m['id'], m['version']):
            out.append(('Files...', lambda: FilesDialog(win, m).open()))
        if nid:
            out.append(('Mod page', lambda: win.open_mod_page(nid)))
        if m.get('user'):
            out.append(('Remove...', lambda: self.remove(m)))
        return out

    def actions(self, m, nid):
        acts = [button(text, fn, text == 'Get the update') for text, fn in self.choices(m)]
        for i in range(0, len(acts), 2):
            row = QHBoxLayout()
            for b in acts[i:i + 2]:
                row.addWidget(b, 1)
            self.av.addLayout(row)

    def remove(self, m):
        if QMessageBox.question(self, APP_NAME, 'Remove %s from the list? Its copy in the manager\'s library is deleted; you would have to '
                                'download it again.' % known.of(m)['name']) != QMessageBox.Yes:
            return
        try:
            self.win.change(lambda: sources.remove(self.win.session, m['id']))
        except (ValueError, OSError, LibraryError) as e:
            self.win.tell(str(e), 'warn')
        self.win.refresh()


def some(names, n=4):
    return ', '.join(names[:n]) + (' and %d more' % (len(names) - n) if len(names) > n else '')


def plain_tip(t):
    return (t or '').replace('<', '\u2039')                   # tooltips would read a tag as formatting
