# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""'Update all' on the Updates page: one list to tick, the downloads, then one plan with one approval and one undo.

It can do nothing 'Get the update' cannot: mods with hand-made fixes and the mod loader stay out, program code not accepted before
is asked about, and the game only changes after the usual plan window. The files go through the download queue as one group. With a Premium key
the manager downloads by itself. Without one, Nexus wants every download clicked on its site, so the pages open one after another."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from . import checks, keystore, known, nexus, sources, theme
from .core import now_stamp
from .widgets import label


class UpdateDialog(QDialog):
    """Which mods to update."""
    def __init__(self, parent, rows, how):
        super().__init__(parent)
        self.setWindowTitle('Update all')
        self.resize(min(760, theme.px(640)), min(680, theme.px(520)))
        v = QVBoxLayout(self)
        v.setSpacing(theme.px(8))
        v.addWidget(label('Update your mods', 'title'))
        v.addWidget(label(how))
        area, inner = QScrollArea(), QWidget()
        inner.setObjectName('clear')
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setAccessibleName('Mods with an update')
        iv = QVBoxLayout(inner)
        iv.setSpacing(theme.px(4))
        self.boxes = {}
        for r in rows:
            if r['block']:
                continue
            b = QCheckBox(r['name'].replace('&', '&&'))
            b.setChecked(r['tick'])
            b.setAccessibleDescription(r['line'])
            b.toggled.connect(self.count)
            iv.addWidget(b)
            row = QHBoxLayout()
            row.addSpacing(theme.px(26) + 6)
            row.addWidget(label(r['line'], 'sub'), 1)
            iv.addLayout(row)
            self.boxes[r['id']] = b
        out = [r for r in rows if r['block']]
        if out:
            iv.addWidget(label('Stays as it is', 'head'))
            for r in out:
                iv.addWidget(label('%s: %s.' % (r['name'], r['block']), 'sub'))
        iv.addStretch(1)
        area.setWidget(inner)
        v.addWidget(area, 1)
        v.addWidget(label('Nothing in the game changes until you have seen every file. Old versions are kept.', 'sub'))
        bb = QDialogButtonBox()
        self.ok = bb.addButton('Update', QDialogButtonBox.AcceptRole)
        self.ok.setObjectName('primary')
        bb.addButton('Cancel', QDialogButtonBox.RejectRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.count()

    def picks(self):
        return [i for i, b in self.boxes.items() if b.isChecked()]

    def count(self, *_):
        n = len(self.picks())
        self.ok.setText('Update %d mod%s' % (n, '' if n == 1 else 's') if n else 'Update')
        self.ok.setEnabled(bool(n))


class UpdateAll:
    def __init__(self, tab):
        self.tab, self.win = tab, tab.win
        self.want, self.group = {}, ''                        # {mod id: version} of the round that is running

    # ------------------------------------------------------------ what there is to update
    def rows(self):
        """Every mod with a newer file. block = why it stays out, tick = chosen to begin with."""
        ses, out = self.win.session, []
        if not ses or not ses.modset:
            return out
        on, stamp = set(ses.profile_ids()), None
        for m in ses.modset.mods:
            r = self.tab.update_of(m)
            if not r or m['status'] == 'skip':
                continue
            if stamp is None:
                stamp = checks.fingerprint(self.win.game)['exe_stamp'] or ''
            new = r['new']
            state, _why = ses.modset.file_compat(new['mod_id'], new['file_id'], stamp)
            block = 'Nexus has quarantined the new file' if new.get('scan') == 'QUARANTINED' else sources.needs_review(m)
            from .gui_nexus import day, size_text
            line = '%s to %s  \u00b7  %s, %s' % (known.version(m) or m['version'], new['version'],
                                                 'already downloaded' if r['saved'] else size_text(new), day(new))
            if state == 'off':
                line += '  \u00b7  the new version does not work on your VEIN'
            elif m['id'] not in on:
                line += '  \u00b7  switched off'
            if new.get('scan') not in nexus.SCAN_OK:
                line += '  \u00b7  Nexus has not finished its virus scan'
            out.append({'id': m['id'], 'name': known.of(m)['name'], 'new': new, 'files': r['files'], 'line': line, 'block': block,
                        'tick': not block and m['id'] in on and state != 'off'})
        return sorted(out, key=lambda r: (not r['tick'], r['name'].lower()))

    def show_state(self):
        """The button says how many mods it would offer, and is the main one once there are any."""
        n = sum(1 for r in self.rows() if not r['block'])
        for name, text, main in (('Update all', 'Update all (%d)' % n if n else 'Update all', bool(n)), ('Check for updates', None, not n)):
            b = self.tab.buttons[name]
            if text:
                b.setText(text)
            b.setObjectName('primary' if main else '')
            b.style().unpolish(b)
            b.style().polish(b)
        self.tab.buttons['Update all'].setToolTip('Shows which mods have an update and lets you choose. Nothing in the game changes yet.')

    # ------------------------------------------------------------ start
    def start(self):
        if self.running():
            self.tab.info('An update is already running.', actions=[('Show the downloads', lambda: self.win.open_page('Downloads'))])
        elif self.tab.result:
            self.choose()
        else:
            self.tab.check(then=self.choose)

    def running(self):
        return any(i.active for i in self.tab.queue.group(self.group))

    def choose(self):
        tab = self.tab
        if tab.keyed and tab.account is None and keystore.exists():      # free or Premium? decides how the files come
            def signed(acc):
                tab.account = acc
                tab.show_account()
                self.choose()
            self.win.run_quiet(lambda: tab.client().validate(), signed, busy='Asking Nexus...')
            return
        rows = self.rows()
        if not [r for r in rows if not r['block']]:
            tab.info('Nothing to update.' + ''.join('\n\n%s has a newer version, but stays as it is: %s.' % (r['name'], r['block']) for r in rows))
            return
        d = UpdateDialog(self.win, rows, 'Your browser opens the pages one after another. Click "Manual download" on each one; the manager picks '
                         'the file up and opens the next page. Nexus asks for this click.' if tab.by_hand() else
                         'The manager downloads the files one after another.')
        if d.exec() == QDialog.Accepted:
            self.run([r for r in rows if r['id'] in d.picks()])

    def run(self, rows):
        self.want, files = {r['id']: nexus.version_label(r['new']) for r in rows}, {}
        self.group = 'update ' + now_stamp()
        for r in rows:                                        # several mods in the list can come from one file
            if not self.has(r['id']):
                files.setdefault((r['new']['mod_id'], r['new']['file_id']), dict(r, ids=[]))['ids'].append(r['id'])
        if not files:
            self.review(self.want, [])
            return
        self.win.open_page('Downloads')
        self.tab.queue.hold()                                 # all of them in line first, so the group ends only once
        for r in files.values():
            self.tab.get(dict(r['new'], mod_name=r['name']), r['files'], self.group, r['ids'], 'browser' if self.tab.by_hand() else 'fetch')
        self.tab.queue.release()

    def has(self, i):
        return self.win.session.lib.has(i, self.want[i])

    def finish(self, group):
        """The last file of a round is in (or was skipped): say so. The game changes only after the plan."""
        items = self.tab.queue.group(group)
        if group != self.group:                               # begun before the last restart: the results know what came
            self.group, self.want = group, {r['id']: r['version'] for i in items for r in i['results']}
        failed = [(i['mod'], 'skipped' if i['state'] == 'cancelled' else i['note']) for i in items if i['state'] != 'done']
        want, n = dict(self.want), sum(1 for i in self.want if self.has(i))
        words = ''.join('\n%s: %s' % x for x in failed)
        if n:
            self.tab.info('%d update%s ready.%s' % (n, ' is' if n == 1 else 's are', words), 'warn' if words else 'good',
                          [('Review and apply', lambda: self.review(want, failed))], stay=True)
        else:
            self.tab.info('Nothing was updated.' + words, 'warn')

    # ------------------------------------------------------------ one plan for all of them
    def review(self, want, failed):
        tab, ses = self.tab, self.win.session
        by = ses.modset.by_id
        ready = {i: v for i, v in want.items() if i in by and ses.lib.has(i, v)}
        left = ['%s: %s' % x for x in failed]
        code = {i: c for i, v in ready.items() if v != by[i].get('set_version')
                for c in [sources.unknown_code(sources.check_code(ses, i, v, by[i]))] if c}
        if code:
            if tab.ask('These updates contain program code you have not accepted before:\n%s\n\nIt runs inside the game with full '
                       'access to your PC, and code made for another game build can crash VEIN. Use them anyway?\n\n"Yes" is remembered for '
                       'exactly these files. "No" leaves these mods out and updates the rest.' % '\n'.join('%s: %s' % (
                           known.of(by[i])['name'], ', '.join(sources.code_words(c[:4])) + (' and %d more' % (len(c) - 4) if len(c) > 4 else ''))
                           for i, c in code.items())):
                for i, c in code.items():
                    sources.accept_code(ses.data, by[i]['name'], c)
            else:
                for i in code:
                    left.append('%s: holds program code, left out' % known.of(by[i])['name'])
                    del ready[i]
        if not ready:
            if left:
                tab.info('Nothing was updated.\n\n' + '\n'.join(left))
            return

        def planned(r):
            plan, out = r
            notes = left + ['%s: %s' % (known.of(by[i])['name'], why) for i, why in out.items()]
            words = 'Not updated: ' + '; '.join(x.rstrip('.') for x in notes) + '.' if notes else ''
            if plan is None:
                tab.info('\n\n'.join(x for x in ('Saved. These mods are switched off, so nothing in the game changed.' if len(out) < len(ready)
                                                 else 'Nothing was updated.', words) if x))
                self.win.refresh()
            elif plan.empty:
                if not self.win.change(lambda: (ses.apply_use(plan, plan.hash()), True)):
                    return
                self.win.refresh()
                tab.info('\n\n'.join(x for x in ('The new versions are in use. Their files in the game are the same as before.', words) if x))
            else:
                self.win._confirm_apply(plan, None, use=True, intro=words)
        self.win.run_job(ses.plan_uses, planned, ready, busy='Planning...')
