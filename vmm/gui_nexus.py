# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Updates page: the user's key, update check, adding mods and files, switching versions. It also owns the download queue
(downloads.py), which the Downloads page shows.

Nothing here talks to Nexus by itself: every call follows a click (a button here, or 'Mod Manager Download' on the site,
which arrives as a link)."""
import hashlib, os, shutil, time

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from . import APP_NAME, downloads, install, keystore, known, nexus, sources
from .core import now_stamp, sha256_file
from .library import LibraryError
from .gui_updateall import UpdateAll
from .widgets import Flow, calm, page

UNKNOWN = 'Nexus does not know this file for VEIN'
UNCHECKED = 'Nexus could not be asked about this file'
STATE_TEXT = {'current': 'up to date', 'kept': 'newer file reviewed: keep this one', 'unknown': 'cannot tell which file this is', 'gone': 'page removed from Nexus'}


def size_text(f):
    n = f.get('bytes') or (f.get('kb') or 0) * 1024
    return '%.1f MB' % (n / 1048576) if n >= 1048576 else '%d KB' % max(1, round(n / 1024))


def unchecked_question(names):
    """What to ask before files are added that Nexus could not be asked about."""
    listed = '\n'.join(names[:12]) + ('\nand %d more' % (len(names) - 12) if len(names) > 12 else '')
    if len(names) == 1:
        text = ('Nexus does not answer right now, so the manager cannot tell whether this file is what its name says, or whether Nexus has blocked it as '
                'unsafe:\n\n%s\n\nAdd it without the check? Only do this if you know where it comes from.\n\nIt gets an entry of its own in your list, '
                'switched off and marked "not checked by Nexus". To make up for the check, add the same file again when Nexus is back.')
    else:
        text = ('Nexus does not answer right now, so the manager cannot tell whether these files are what their names say, or whether Nexus has blocked '
                'one as unsafe:\n\n%s\n\nAdd them without the check? Only do this if you know where they come from.\n\nEach gets an entry of its own in '
                'your list, switched off and marked "not checked by Nexus". To make up for the check, add the same files again when Nexus is back.')
    return text % listed


def day(f):
    return time.strftime('%Y-%m-%d', time.localtime(f['date'])) if f.get('date') else '?'


class _News(QObject):
    """From the download threads to the window."""
    changed = Signal(str)


class NexusTab(QWidget):
    client_class = nexus.Client                               # tests put a fake here

    def __init__(self, win):
        super().__init__()
        self.win, self.account, self.result = win, None, {}
        self.ids, self.news, self.told, self.linked, self.noted = [], [], set(), set(), {}
        self.keyed = nexus.keyed_downloads()                  # else: files come from the user's own browser
        self._news = _News()
        self._news.changed.connect(self.heard)
        self.queue = downloads.Downloads(win.data, self._url_for, self._fetch, self._store, self._arrived, self._open_page,
                                         lambda item: self._news.changed.emit(item['id'] if item else ''))
        w, v = page('Updates', 'Fresh supplies for the mods you carry. Nexus is only asked when you click.', 'updates')
        self.banner = w.banner
        out = QVBoxLayout(self)
        out.setContentsMargins(0, 0, 0, 0)
        out.addWidget(w)
        row = QHBoxLayout()
        self.who = QLabel()
        self.who.setWordWrap(True)
        row.addWidget(self.who, 1)
        self.buttons = {}
        for text, fn in (('Enter API key...', self.enter_key), ('Forget key', self.forget_key),
                         ('Get my key (opens Nexus)', lambda: self.open_url(nexus.KEY_PAGE))):
            self._button(row, text, fn)
            self.buttons[text].setVisible(self.keyed)
        v.addLayout(row)
        row = Flow()
        self.batch = UpdateAll(self)
        for text, fn in (('Check for updates', self.check), ('Update all', self.batch.start), ('Get the update', self.get_update),
                         ('Switch version...', self.switch), ('Open mod page', self.open_page), ('Add a mod by link...', self.add_link),
                         ('Add a downloaded file...', self.add_files)):
            self._button(row, text, fn)
        v.addLayout(row)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(['Mod', 'On', 'Your version', 'Newest on Nexus', 'Released', 'What now'])
        self.table.verticalHeader().setVisible(False)
        calm(self.table)
        self.table.setAccessibleName('Your mods and their updates')
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        v.addWidget(self.table, 1)
        lab = QLabel('Checking for updates and adding files you downloaded yourself need no key. A new file only goes into the '
                     'manager\'s library: the game changes when you click Apply, and old versions are kept.'
                     + (' The key is encrypted for your Windows account and is only ever sent to api.nexusmods.com.' if self.keyed else ''))
        lab.setWordWrap(True)
        v.addWidget(lab)
        self.show_account()
        self.fill()

    def _button(self, row, text, fn):
        b = QPushButton(text)
        b.clicked.connect(lambda *_: fn())
        row.addWidget(b)
        self.buttons[text] = b

    # ------------------------------------------------------------ small helpers (also what the tests replace)
    def info(self, text, tone='info', actions=(), stay=False):
        self.win.tell(text, tone, actions, stay)

    def ask(self, text):
        return QMessageBox.question(self.win, APP_NAME, text) == QMessageBox.Yes

    def open_url(self, url):
        os.startfile(url)

    def client(self):
        return self.client_class(keystore.load() if self.keyed else None)

    # ------------------------------------------------------------ key
    def show_account(self):
        if not self.keyed:
            self.who.setText('Updates for your mods. Files download on nexusmods.com in your own browser; the manager then picks them up.')
        elif self.account:
            self.who.setText('Nexus: <b>%s</b> (%s account)' % (self.account['name'].replace('<', '&lt;'),
                                                              'premium' if self.account['premium'] else 'free'))
        else:
            self.who.setText('Nexus: API key saved' if keystore.exists() else 'Nexus: no API key (only needed for downloads)')
        self.buttons['Forget key'].setEnabled(keystore.exists())

    def enter_key(self):
        text, ok = QInputDialog.getText(self.win, 'Nexus API key', 'Paste your personal API key (Nexus > your account > API keys, '
                                        'at the bottom of the page):', QLineEdit.Password)
        if not ok or not text.strip():
            return
        key = text.strip()

        def job():                                            # only a key that Nexus accepts is kept
            acc = self.client_class(key).validate()
            keystore.save(key)
            return acc
        self.win.run_quiet(job, self._signed_in, busy='Asking Nexus...')

    def _signed_in(self, acc):
        self.account = acc
        self.show_account()
        if acc['premium'] or install.handler_is_ours():
            self.info('Signed in as %s.' % acc['name'], 'good')
        else:
            self.info('Signed in as %s (free account).\n\nFree accounts download through the site: turn on Options > Handle Nexus '
                      'links for VEIN, then click "Mod Manager Download" on a mod\'s page.' % acc['name'])

    def forget_key(self):
        if keystore.exists() and self.ask('Forget the Nexus API key on this PC? (To cancel the key itself, use the Nexus website.)'):
            keystore.delete()
            self.account = None
            self.show_account()

    # ------------------------------------------------------------ table
    def fill(self):
        ses = self.win.session
        mods = [m for m in (ses.modset.mods if ses and ses.modset else []) if (m.get('nexus') or {}).get('mod_id')]
        on = set(ses.profile_ids()) if mods else set()
        rank = {'unknown': 1, 'gone': 1}
        mods.sort(key=lambda m: (m['id'] not in on, 0 if self.update_of(m) else rank.get((self.result.get(m['id']) or {}).get('state'), 2),
                                 known.of(m)['name'].lower()))
        self.ids = [m['id'] for m in mods]
        self.table.setRowCount(len(mods))
        for i, m in enumerate(mods):
            r = self.result.get(m['id']) or {}
            new = r.get('new') if self.update_of(m) else None
            status = STATE_TEXT.get('current' if r.get('state') == 'update' else r.get('state'), '')
            if new:
                status = 'update saved: use Switch version' if r['saved'] else 'update available (%s)' % size_text(new)
                if sources.needs_review(m):
                    status += '; needs a review first'
            for j, text in enumerate((known.of(m)['name'], 'on' if m['id'] in on else '', known.version(m) or m['version'],
                                      '%s (%s)' % (new['name'], new['version']) if new else '', day(new) if new else '', status)):
                self.table.setItem(i, j, QTableWidgetItem(text))
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        total = sum(1 for m in mods if self.update_of(m))
        if self.win.pages.indexOf(self) >= 0:                 # not yet while the window is being built
            self.win.pages.note(self, str(total) if total else '')
        self.batch.show_state()

    def update_of(self, m):
        """What the last check said about this mod if a newer file is waiting, else None (also once that file is in use)."""
        r = self.result.get(m['id']) or {}
        return r if r.get('new') and nexus.version_label(r['new']) != m['version'] else None

    def selected(self):
        r = self.table.currentRow()
        if not 0 <= r < len(self.ids):
            self.info('Pick a mod in the list first.')
            return None
        return self.win.session.modset.by_id[self.ids[r]]

    def open_page(self):
        m = self.selected()
        if m:
            self.open_url(nexus.mod_page(m['nexus']['mod_id']))

    # ------------------------------------------------------------ updates
    def check(self, then=None):
        def done(res):
            self.result = res
            self.fill()
            self.win.mods_page.fill()
            on = set(self.win.session.profile_ids())
            n = sum(1 for i, r in res.items() if r['state'] == 'update' and i in on)
            off = sum(1 for r in res.values() if r['state'] == 'update') - n
            self.checked = time.strftime('%H:%M')
            self.win.statusBar().showMessage('Nexus: %d update(s) for mods that are on, %d for mods that are off' % (n, off))
            if then:
                then()
            elif n + off:
                self.info('%d update%s for your mods.' % (n + off, '' if n + off == 1 else 's'), 'info', [('Update all...', self.batch.start)])
            else:
                self.info('Your mods are up to date.', 'good')
        ses, cl = self.win.session, self.client()
        self.win.run_quiet(lambda: sources.check(ses, cl), done, busy='Asking Nexus about your mods...', failed=self.no_answer)

    def no_answer(self, msg):
        """A question to Nexus failed. What the manager does on this PC goes on; the rest is one click away in the browser."""
        self.info(msg + '\n\nEverything on this PC still works: your mods, Apply, undo and Play. You can also add files you already have.', 'warn',
                  [('Open Nexus in the browser', lambda: self.open_url(nexus.GAME_PAGE))])

    def get_update(self, m=None):
        m = m or self.selected()
        if not m:
            return
        r = self.result.get(m['id'])
        if not r:
            self.info('Click "Check for updates" first.')
        elif not self.update_of(m):
            self.info('%s: %s.' % (m['name'], STATE_TEXT['current'] if r['new'] else STATE_TEXT.get(r['state'], 'no update')))
        elif r['saved']:
            self.offer(m['id'], nexus.version_label(r['new']))
        else:
            self.get(r['new'], r['files'])

    # ------------------------------------------------------------ downloads: everything goes through the queue
    def kind(self):
        """fetch: the manager downloads with the user's own key. browser: the user's browser does, and we watch the Downloads folder."""
        free = self.account and not self.account['premium']
        return 'fetch' if self.keyed and keystore.exists() and (not free or install.handler_is_ours()) else 'browser'

    def get(self, info, files, group='', ids=(), kind=None):
        """Queue one file. A click on 'Get' is the go-ahead; only an unfinished virus scan is asked about."""
        if info.get('scan') == 'QUARANTINED':
            self.info('Nexus has quarantined this file, so the manager will not fetch it.', 'bad')
            return None
        if not group and info.get('scan') not in nexus.SCAN_OK and not self.ask(
                'Nexus has not finished its virus scan of "%s" (version %s).\n\nGet it anyway?' % (info['name'], info['version'])):
            return None
        kind = kind or self.kind()
        item = self.queue.add(dict(info, files=files), kind, group=group, ids=ids)
        if not group:
            self.win.statusBar().showMessage('%s: %s' % (info.get('mod_name') or info['name'], 'added to your downloads' if kind == 'fetch' else
                                                         'your browser opens its page. Click "Manual download" there.'))
        return item

    def by_hand(self):
        """The user has to click each download on the site (everyone without a Premium key; Nexus asks for this)."""
        return not (self.keyed and self.account and self.account['premium'])

    def get_many(self, want, why='set'):
        """Several mods in one go, as one group. want: [(page number, file number or 0)]; without a file number the page's main file is taken,
        and a page that offers a choice is left to the user."""
        def job():
            if self.keyed and self.account is None and keystore.exists():
                self.account = self.client().validate()
            pages, picks, choose, gone = self.client().mods([m for m, _ in want]), [], [], []
            for mod, fid in want:
                page = pages.get(mod)
                live = [f for f in (page or {}).get('files', []) if f['category'] not in nexus.GONE and f.get('scan') in nexus.SCAN_OK]
                main = [f for f in live if f['category'] == 'MAIN']
                pick = next((f for f in live if fid and f['file_id'] == fid), None)
                if not pick and len({f['group'] for f in main}) == 1:
                    pick = max(main, key=lambda f: f['file_id'])
                if pick:
                    picks.append((dict(pick, mod_name=page['name']), page['files']))
                elif live:
                    choose.append((mod, page['name']))
                else:
                    gone.append(page['name'] if page else 'mod %d' % mod)
            return picks, choose, gone

        def ready(r):
            picks, choose, gone = r
            self.show_account()
            if choose:
                self.info('More than one file to choose from: %s. Pick yours on the page.' % ', '.join(n for _, n in choose), 'warn',
                          [(n, lambda m=m: self.win.open_mod_page(m)) for m, n in choose[:3]], stay=True)
            if gone:
                self.info('Nexus has no safe file to download for: %s.' % ', '.join(gone), 'warn', stay=True)
            if picks:
                g, kind = '%s %s' % (why, now_stamp()), 'browser' if self.by_hand() else 'fetch'
                self.win.open_page('Downloads')
                self.queue.hold()
                for info, files in picks:
                    self.get(info, files, g, kind=kind)
                self.queue.release()
        self.win.run_quiet(job, ready, busy='Asking Nexus about %d mod%s...' % (len(want), '' if len(want) == 1 else 's'))

    def open_item(self, i):
        """The page of a download that waits for the user."""
        item = self.queue.get(i)
        if item and item.active:
            self.open_url(nexus.mod_page(item['mod_id'], item['file_id'], handler=item['state'] == 'link'))

    def again(self, item):
        """Get a file from the history once more. Nexus says whether it is still there."""
        self.win.run_quiet(lambda: self._lookup(item['mod_id'], item['file_id']), lambda r: self.get(*r), busy='Asking Nexus about the file...')

    # these five run on the queue's own threads
    def _url_for(self, item, link):
        if not self.keyed or not keystore.exists():
            raise nexus.NexusError('There is no Nexus API key any more. Enter it on the Updates page, or cancel this and get the mod with your browser.')
        cl = self.client()
        if link:
            return cl.download_url(item['mod_id'], item['file_id'], link.get('key'), link.get('expires'))
        if self.account is None:
            self.account = cl.validate()
        if not self.account['premium']:
            raise downloads.NeedsLink('')
        return cl.download_url(item['mod_id'], item['file_id'], None, None)

    def _fetch(self, url, info, progress, tag):
        return self.client().download(url, self.queue.inbox, info, progress, resume=True, tag=tag)

    def _store(self, item, path, md5, confirmed):
        info = item['info']
        with self.win.lock:                                   # one at a time changes the library and the list
            return sources.store(self.win.session, path, info, info.get('files') or [info], md5, confirmed)

    def _arrived(self, item, path):
        """A file with the right size is in the Downloads folder. Its content decides: Nexus names it, or it is not taken."""
        name = os.path.basename(path)
        try:
            info, files, md5 = self._identify(path)
        except nexus.NoAnswer as e:                           # never by its size alone: adding it unchecked is the user's own step
            raise nexus.NexusError('%s So %s was not checked and not added. It is still in your Downloads folder: "Add a downloaded file" on the '
                                   'Updates page adds it, now or later.' % (e, name)) from None
        if info is None:
            raise nexus.NotThatFile('%s has the right size, but Nexus does not know its content. Download it again, or add it yourself with '
                                    '"Add a downloaded file" on the Updates page.' % name)
        if info['mod_id'] != item['mod_id'] or item['group'] and info['file_id'] != item['file_id']:
            raise nexus.NotThatFile('%s is another file (%s).' % (name, info['name']))
        item['info'] = dict(info, files=files)                # another file of the same page is fine: the user chose it there
        item.update(file_id=info['file_id'], name=info['name'], version=info['version'])
        dest = self._to_inbox(path, info)
        item['file'] = os.path.basename(dest)
        return self._store(item, dest, md5, True)

    def _open_page(self, item):
        self.open_url(nexus.mod_page(item['mod_id'], item['file_id']))

    # and this one brings their news to the window
    def heard(self, i):
        item = self.queue.get(i)
        if item is not None:
            s = item['state']
            if s == 'link' and i not in self.queue.alive and i not in self.linked:
                self.linked.add(i)
                self.show_account()
                if install.handler_is_ours():
                    self.open_item(i)
                else:                                         # no way back for a link: the browser downloads the file itself
                    self.queue.add(item['info'], 'browser', group=item['group'], ids=item['ids'])
            elif s != 'link':
                self.linked.discard(i)
            if s not in downloads.ENDED:
                self.told.discard(i)
            elif i not in self.queue.alive and i not in self.told:
                self.told.add(i)
                self.news.append(item)
            if s == 'browser' and item['note'] and self.noted.get(i) != item['note']:
                self.noted[i] = item['note']
                self.info('%s: %s' % (item['mod'], item['note']), 'warn')
        note = self.win.paused_note
        if note and not any(x['state'] == 'paused' for x in self.queue.active()):
            self.win.paused_note = None                       # they all go on, or are gone: the notice of the start is no longer true
            for c in [c for c in self.win.notices.cards if c.notice is note]:
                self.win.notices.drop(c)
        self.settle()
        self.win.downloads.refresh()
        self.win.browse.show_progress()

    def settle(self):
        """What has ended is worked in: the lists, then a notice. Not in the middle of a change or while a question is open."""
        if not self.news or not self.win.free() or not self.win.session:
            return
        news, self.news = self.news, []
        got = [r for i in news for r in i['results'] if i['state'] == 'done']
        if got:
            self.mark_saved(got)
            self.win.refresh()
        for item in news:
            if item['group']:
                continue
            if item['state'] == 'done':
                self.stored(item['results'], item['confirmed'] is not False)
            elif item['state'] == 'failed':
                self.info('%s could not be downloaded. %s' % (item['mod'], item['note']), 'bad',
                          [('Try again', lambda i=item['id']: self.queue.retry(i)), ('Downloads', lambda: self.win.open_page('Downloads'))], stay=True)
        for g in dict.fromkeys(i['group'] for i in news if i['group']):
            if not any(i.active for i in self.queue.group(g)):
                self.group_done(g)

    def group_done(self, g):
        if g.startswith('update'):
            self.batch.finish(g)
            return
        items = self.queue.group(g)
        got = [r for i in items for r in i['results'] if i['state'] == 'done']
        bad = ['%s: %s' % (i['mod'], 'skipped' if i['state'] == 'cancelled' else i['note']) for i in items if i['state'] != 'done']
        ids = [r['id'] for r in got if r['id'] not in self.win.mods_page.on_ids() and self.win.session.lib.has(r['id'], r['version'])]
        names = [r['name'] for r in got]
        text = ('%d mod%s arrived: %s.' % (len(names), ' has' if len(names) == 1 else 's have', ', '.join(names)) if names else 'Nothing arrived.')
        self.info(text + ('\nNot there: ' + '; '.join(bad) if bad else ''), 'warn' if bad else 'good',
                  [('Switch %s on' % ('it' if len(ids) == 1 else 'them'), lambda: self.win.switch_on(ids))] if ids else [], stay=bool(ids))

    def check_downloads(self):
        """A look at names and sizes in the Downloads folder, only while a download waits for the browser."""
        self.queue.look(install.downloads_dir())
        self.settle()

    def link(self, link):
        """A 'Mod Manager Download' click on the site."""
        if not self.keyed:
            self.info('This version of the manager cannot download through Nexus links. Use "Manual download" on the page; '
                      'then use "Add a downloaded file...".', 'warn')
            return
        if not keystore.exists():
            self.info('A Nexus download link arrived, but there is no API key yet. Enter it on the Updates page, then click "Mod Manager '
                      'Download" again.', 'warn')
            return

        def ready(r):
            info, files = r
            if info.get('scan') == 'QUARANTINED':
                self.info('Nexus has quarantined this file, so the manager will not fetch it.', 'bad')
            elif info.get('scan') in nexus.SCAN_OK or self.ask('Nexus has not finished its virus scan of "%s".\n\nGet it anyway?' % info['name']):
                self.queue.add(dict(info, files=files), 'fetch', link=link)
        self.win.run_quiet(lambda: self._lookup(link['mod'], link['file']), ready, busy='Asking Nexus about the file...', many=True)

    def _lookup(self, mod_id, file_id):
        page = self.client().mods([mod_id])[mod_id]
        info = next((f for f in (page or {}).get('files', []) if f['file_id'] == file_id), None)
        if not info:
            raise nexus.NexusError('Nexus does not list that file any more.')
        return dict(info, mod_name=page['name']), page['files']

    # ------------------------------------------------------------ adding mods and files
    def add_link(self):
        text, ok = QInputDialog.getText(self.win, 'Add a mod', 'Address of the mod\'s Nexus page (or its number):')
        if not ok or not text.strip():
            return
        try:
            mid = sources.mod_id_from(text)
        except ValueError as e:
            self.info(str(e))
            return

        def ready(pages):
            page = pages[mid]
            live = [f for f in (page or {}).get('files', []) if f['category'] not in nexus.GONE]
            if not live:
                self.info('Nexus has no downloadable files for mod %d.' % mid)
                return
            live.sort(key=lambda f: (f['category'] != 'MAIN', -f['file_id']))
            names = ['%s  (%s, %s, %s) [%d]' % (f['name'], f['version'], f['category'].lower(), size_text(f), f['file_id']) for f in live]
            pick, ok = QInputDialog.getItem(self.win, page['name'], 'Which file?', names, 0, False)
            if ok:
                self.get(dict(live[names.index(pick)], mod_name=page['name']), page['files'])
        self.win.run_quiet(lambda: self.client().mods([mid]), ready, busy='Asking Nexus...')

    def add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self.win, 'Mod files you downloaded', install.downloads_dir(), 'Mod archives (*.zip *.rar *.7z)')
        self.add_paths(paths)

    def add_paths(self, paths):
        if paths:
            self.win.run_quiet(lambda: self._add_all(paths), self._added_files, busy='Looking at your files...', many=True)

    def _identify(self, path):
        """Nexus names the exact file by its content, so a renamed or damaged download cannot pass as something else.
        -> (info, the page's files, md5); info is None if Nexus does not know it."""
        if not nexus.archive_type(path):
            raise nexus.NexusError('empty or not a .zip, .rar or .7z file')
        with open(path, 'rb') as fh:
            md5 = hashlib.file_digest(fh, lambda: hashlib.md5(usedforsecurity=False)).hexdigest()
        hits = self.client().by_md5(md5)
        return self._lookup(*hits[-1]) + (md5,) if hits else (None, [], md5)

    def _to_inbox(self, path, info):
        """The user's file stays where it is; the manager keeps a copy."""
        os.makedirs(self.queue.inbox, exist_ok=True)
        dest = os.path.join(self.queue.inbox, nexus.archive_name(info) + nexus.archive_type(path))
        if not os.path.exists(dest) or sha256_file(dest) != sha256_file(path):
            shutil.copyfile(path, dest)
        return dest

    def _add_all(self, paths):
        rows = []
        for p in paths:                                       # one silence is enough: the next files don't wait for Nexus again
            rows.append(self._add_file(p, ask=not any(err == UNCHECKED for _, _, err in rows)))
        return rows

    def _add_file(self, path, ask=True):
        try:
            if not ask and nexus.archive_type(path):
                return path, [], UNCHECKED
            info, files, md5 = self._identify(path)
            if info is None:
                return path, [], UNKNOWN
            dest = self._to_inbox(path, info)
            with self.win.lock:
                res = sources.store(self.win.session, dest, info, files, md5, True)
            self.queue.record(info['name'], info['version'], res, mod=info['mod_name'], mod_id=info['mod_id'], file_id=info['file_id'],
                              size=os.path.getsize(dest), done=os.path.getsize(dest), file=os.path.basename(dest))
            return path, res, ''
        except nexus.NoAnswer:
            return path, [], UNCHECKED
        except Exception as e:                                # noqa: BLE001  one bad file must not stop the others
            return path, [], str(e)

    def _added_files(self, rows):
        bad = ['%s: %s' % (os.path.basename(p), err) for p, _, err in rows if err and err not in (UNKNOWN, UNCHECKED)]
        got = [x for _, res, _ in rows for x in res]

        def add(p, unchecked):
            def store():
                res = sources.store_local(self.win.session, p, unchecked)
                self.queue.record(os.path.basename(p), '', res, size=os.path.getsize(p), done=os.path.getsize(p))
                return res
            try:
                got.extend(self.win.change(store) or [])
            except (ValueError, OSError, LibraryError) as e:
                bad.append('%s: %s' % (os.path.basename(p), e))
        silent = [p for p, _, err in rows if err == UNCHECKED]
        if silent and self.ask(unchecked_question([os.path.basename(p) for p in silent])):
            for p in silent:
                add(p, True)
        for p in [p for p, _, err in rows if err == UNKNOWN]:
            if self.ask('Nexus does not know %s for VEIN, so nobody has scanned it there and it may be damaged or changed.\n\nAdd it anyway? '
                        'Only do this if you know where it comes from (for example the author\'s own GitHub page).' % os.path.basename(p)):
                add(p, False)
        if bad:
            self.info('Not added:\n' + '\n'.join(bad), 'warn', stay=True)
        self.queue.save()
        if got:
            self.mark_saved(got)
            self.win.refresh()
            self.stored(got, True)
        self.win.downloads.refresh()

    # ------------------------------------------------------------ after a file is in the library
    def mark_saved(self, res):
        for i in {x['id'] for x in res} & set(self.result):
            if self.result[i].get('new'):
                self.result[i]['saved'] = self.win.session.lib.has(i, nexus.version_label(self.result[i]['new']))

    def stored(self, res, confirmed):
        """One notice about what arrived, with the next step as its button."""
        ses, lines = self.win.session, []
        for x in res:
            lines.append({'same': '%s: you already use this file.', 'checked': '%s: Nexus knows this file now, the check is done.', 'ready': '%s: the new version is here.', 'added': '%s is in your list, switched off.',
                          'review': '%s: saved in the library, but not switched on: ' + x['why'] + '.'}[x['result']] % x['name'])
            code = sources.check_code(ses, x['id'], x['version'], ses.modset.by_id.get(x['id'])) if x['result'] in ('ready', 'added') else []
            if sources.unknown_code(code):
                lines.append('   It holds program code (.dll/.asi): only use it if you trust the author.')
            elif code:
                lines.append('   Its program code (.dll/.asi) is the same as you already accepted or have in the game.')
        if not confirmed:
            lines.append('Nexus could not confirm the file\'s fingerprint yet (normal for very new uploads); its size is right.')
        ready, new = ([x for x in res if x['result'] == k] for k in ('ready', 'added'))
        acts = []
        if len(ready) == 1:
            acts.append(('Use it now', lambda: self.offer(ready[0]['id'], ready[0]['version'])))
        if new:
            acts.append(('Switch it on' if len(new) == 1 else 'Switch them on', lambda: self.win.switch_on([x['id'] for x in new])))
        self.info('\n'.join(lines), 'good' if ready or new or all(x['result'] == 'checked' for x in res) else 'warn' if any(x['result'] == 'review' for x in res) else 'info', acts, stay=bool(acts))

    def offer(self, mod_id, version):
        """Straight to the plan, which shows every file change and asks."""
        m = self.win.session.modset.by_id[mod_id]
        why = sources.needs_review(m)
        if why:
            self.info('%s %s is in the library, but cannot be switched on here: %s.' % (m['name'], version, why), 'warn')
        else:
            self.use(mod_id, version)

    def use(self, mod_id, version):
        m = self.win.session.modset.by_id[mod_id]
        code = sources.unknown_code(sources.check_code(self.win.session, mod_id, version, m)) if version != m.get('set_version') else []
        if code:
            more = '\nand %d more' % (len(code) - 6) if len(code) > 6 else ''
            if not self.ask('%s %s contains program code you have not accepted before:\n%s\n\nIt runs inside the game with full access to '
                            'your PC, and code made for another game build can crash VEIN. Use it anyway?\n\n"Yes" is remembered for exactly '
                            'these files. If one of them changes, you are asked again.' % (
                                m['name'], version, '\n'.join(sources.code_words(code[:6])) + more)):
                return
            sources.accept_code(self.win.session.data, m['name'], code)

        def planned(plan):
            if plan is None:
                self.info('Saved. The mod is turned off, so nothing in the game changed.')
                self.win.refresh()
            elif plan.empty:
                if self.win.change(lambda: (self.win.session.apply_use(plan, plan.hash()), True)):
                    self.win.refresh()
            else:
                self.win._confirm_apply(plan, None, use=True)
        self.win.run_job(self.win.session.plan_use, planned, mod_id, version, busy='Planning...')

    def switch(self, m=None):
        m = m or self.selected()
        if not m:
            return
        vs = [r['version'] for r in self.win.session.lib.versions(m['id'])]
        others = [v for v in vs if v != m['version']]
        if not others:
            self.info('%s: the library holds only the version in use (%s).' % (m['name'], m['version']))
            return
        pick, ok = QInputDialog.getItem(self.win, m['name'], 'In use: %s. Switch to:' % m['version'], others, len(others) - 1, False)
        if ok:
            self.use(m['id'], pick)
