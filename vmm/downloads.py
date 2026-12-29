# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
r"""The download queue: runs beside the window, survives a restart, keeps a history. No Qt in here.

Two kinds of item:
  fetch    the manager downloads the file itself (needs the user's own key, see nexus.keyed_downloads). It can be paused, goes on where it
           stopped and may be cancelled.
  browser  the user's browser downloads it from the mod's page. We only look at names and sizes in the Downloads folder: that shows how far
           it is and when it is there. Only the browser can pause it, so nothing here pretends to.

Rules: an item starts only because the user asked for it, and after a restart nothing goes on by itself. The key, the short-lived link of a
'Mod Manager Download' click and the download address are never written to disk (they live in _links and _urls). A finished file goes into the
library; the game never changes here."""
import hashlib, os, shutil, threading, time

from . import nexus
from .core import load_json, now_stamp, save_json

ACTIVE = ('queued', 'running', 'paused', 'link', 'browser', 'checking')
ENDED = ('done', 'failed', 'cancelled')
AT_ONCE, KEEP, TRIES, WAITS = 2, 500, 4, (2, 6, 15)
BROWSER_DAY = 24 * 3600
PARTS = ('.crdownload', '.part', '.partial', '.opdownload', '.download')
ARCHIVES = ('.zip', '.rar', '.7z')
SAVED = ('id', 'kind', 'state', 'name', 'mod', 'version', 'mod_id', 'file_id', 'size', 'done', 'note', 'added', 'ended', 'since', 'file', 'results', 'group',
         'ids', 'info', 'tag', 'confirmed')


class NeedsLink(nexus.NexusError):
    """A free Nexus account: only a click on the mod's page gives a download link."""


class Item(dict):
    """One download. Plain values only, so it can be saved as it is; attribute access for reading."""
    def __getattr__(self, k):
        try:
            return self[k]
        except KeyError:
            raise AttributeError(k) from None

    @property
    def key(self):
        return self['mod_id'], self['file_id']

    @property
    def active(self):
        return self['state'] in ACTIVE

    def percent(self):
        return min(100, self['done'] * 100 // self['size']) if self['size'] else None


def _spawn(fn):
    threading.Thread(target=fn, daemon=True, name='download').start()


class Downloads:
    """url_for(item, link) -> address, may raise NeedsLink.  fetch(url, info, progress, tag) -> {'path', 'md5', 'confirmed'}.
    store(item, path, md5, confirmed) -> [result dicts of sources.store].  arrived(item, path) -> the same for a file out of the browser.
    open_page(item): shows the page of a browser item.  changed(item or None): something happened (called from any thread)."""
    def __init__(self, data, url_for=None, fetch=None, store=None, arrived=None, open_page=None, changed=None, spawn=_spawn, clock=time.time, sleep=time.sleep):
        self.data, self.url_for, self.fetch, self.store, self.arrived_file, self.open_page = data, url_for, fetch, store, arrived, open_page
        self.changed, self.spawn, self.clock, self.sleep = changed or (lambda _i: None), spawn, clock, sleep
        self.path, self.inbox = data.file('downloads.json'), data.file('inbox')
        self.lock, self.disk = threading.RLock(), threading.Lock()
        self.held = 0
        self.alive, self._links, self._urls, self._speed, self._seen, self._saved = set(), {}, {}, {}, {}, 0
        raw = load_json(self.path, None)
        raw = raw if isinstance(raw, dict) or raw is None else {}
        self.fresh = raw is None                              # no history file yet: the caller can fill it from the library
        self.items = [i for i in (self._read(d) for d in (raw or {}).get('items') or []) if i]

    @staticmethod
    def _read(d):
        """An item from disk. What was running when the program ended is paused; odd entries are dropped."""
        base = {'kind': 'fetch', 'state': 'done', 'name': '?', 'mod': '', 'version': '', 'mod_id': None, 'file_id': None, 'size': None, 'done': 0, 'note': '',
                'added': '', 'ended': '', 'since': 0, 'file': '', 'results': [], 'group': '', 'ids': [], 'info': None, 'tag': {}, 'confirmed': None}
        if not isinstance(d, dict) or not d.get('id'):
            return None
        i = Item(base, **{k: v for k, v in d.items() if k in SAVED})
        if i['state'] in ACTIVE and not i['info']:
            i['state'], i['note'] = 'failed', 'Its details are missing. Get it again.'
        elif i['kind'] == 'fetch' and i['state'] in ('queued', 'running', 'checking', 'link'):
            i['state'], i['note'] = 'paused', 'Paused when the manager was closed.'
        elif i['kind'] == 'browser' and i['state'] in ('queued', 'checking'):
            i['state'] = 'browser'
        return i if i['state'] in ACTIVE + ENDED else None

    # ------------------------------------------------------------ helpers
    def save(self):
        with self.lock:
            old = [i for i in self.items if not i.active]
            if len(old) > KEEP:                               # the oldest of the history go first
                drop = {i['id'] for i in old[:len(old) - KEEP]}
                self.items = [i for i in self.items if i['id'] not in drop]
            rows = [{k: i[k] for k in SAVED if k in i and (k != 'info' or i['state'] != 'done')} for i in self.items]
            self._saved = self.clock()
        with self.disk:
            save_json(self.path, {'version': 1, 'items': rows}, indent=None)

    def _set(self, item, save=True, **kw):
        with self.lock:
            item.update(kw)
            if kw.get('state') in ENDED:
                item['ended'] = now_stamp()
                self._links.pop(item['id'], None)
                self._urls.pop(item['id'], None)
        if save:
            self.save()
        self.changed(item)

    def get(self, i):
        return next((x for x in self.items if x['id'] == i), None)

    def active(self):
        return [i for i in self.items if i.active]

    def history(self):
        return [i for i in reversed(self.items) if not i.active]

    def of(self, mod_id, file_id=None):
        """The active item for this mod page (or this very file), or None."""
        return next((i for i in self.items if i.active and i['mod_id'] == mod_id and file_id in (None, i['file_id'])), None)

    def group(self, name):
        return [i for i in self.items if name and i['group'] == name]

    def speed(self, item):
        """Bytes a second over the last few seconds."""
        s = self._speed.get(item['id']) if item['state'] in ('running', 'browser') else None
        if not s or len(s) < 2 or s[-1][0] <= s[0][0] or self.clock() - s[-1][0] > 6:
            return 0
        return max(0, (s[-1][1] - s[0][1]) / (s[-1][0] - s[0][0]))

    def _measure(self, item, done):
        now, s = self.clock(), self._speed.setdefault(item['id'], [])
        if s and (done < s[-1][1] or now - s[-1][0] < .25):
            if done < s[-1][1]:
                s.clear()
            return
        s.append((now, done))
        while len(s) > 2 and now - s[0][0] > 5:
            s.pop(0)

    def totals(self):
        """-> (how many are moving, bytes done, bytes to get, bytes a second) for the small display in the menu."""
        # a page still waiting for a click in the browser has no end in sight: it stays out of the time left
        moving = [i for i in self.active() if i['state'] in ('running', 'checking', 'queued', 'browser') and (i['kind'] == 'fetch' or i['done'])]
        sized = [i for i in moving if i['size']]
        return len(moving), sum(min(i['done'], i['size']) for i in sized), sum(i['size'] for i in sized), sum(self.speed(i) for i in moving)

    # ------------------------------------------------------------ what the user can do
    def add(self, info, kind='fetch', link=None, group='', ids=()):
        """Queue one Nexus file. The same file twice is one item; a new link for it lets it go on. -> Item"""
        if info.get('scan') == 'QUARANTINED':
            raise nexus.NexusError('Nexus has quarantined this file, so the manager will not fetch it.')
        with self.lock:
            item = self.of(info['mod_id'], info['file_id'])
            if item is None:
                n = 1 + max([int(i['id']) for i in self.items if str(i['id']).isdigit()] or [0])
                item = self._read({'id': str(n), 'kind': kind, 'state': 'queued', 'name': info['name'], 'mod': info.get('mod_name') or info['name'],
                                   'version': info.get('version') or '', 'mod_id': info['mod_id'], 'file_id': info['file_id'],
                                   'size': info.get('bytes') or (info.get('kb') or 0) * 1024 or None, 'added': now_stamp(), 'info': dict(info),
                                   'group': group, 'ids': list(ids)})
                item.update(state='queued', note='')
                self.items.append(item)
            elif kind != item['kind'] and item['id'] not in self.alive:      # started in the browser, now with a link, or the other way round
                item.update(kind=kind, state='queued', note='', done=0)
            elif item['state'] in ('paused', 'link', 'browser'):
                item.update(state='queued', note='')
            if group:
                item.update(group=group, ids=list(ids))
            if link and link.get('key'):
                self._links[item['id']] = dict(link)
        self.save()
        self.changed(item)
        self.pump()
        return item

    def pause(self, i):
        item = self.get(i)
        if item and item['kind'] == 'fetch' and item['state'] in ('queued', 'running', 'link'):
            self._set(item, state='paused', note='')
            self.pump()

    def resume(self, i):
        item = self.get(i)
        if item and item['kind'] == 'fetch' and item['state'] in ('paused', 'link'):
            self._set(item, state='queued', note='')
            self.pump()

    def pause_all(self):
        for item in self.active():
            self.pause(item['id'])

    def resume_all(self):
        for item in self.active():
            if item['state'] == 'paused':
                self.resume(item['id'])

    def cancel(self, i):
        """Stops it for good. The partial file goes, now or as soon as the worker has let go of it."""
        item = self.get(i)
        if item and item.active and item['state'] != 'checking':
            self.cancel_one(item)
            self.pump()

    def cancel_all(self, group=None):
        """All of them, or a whole group. In one step, so that the next one in line does not start in between."""
        gone = [i for i in self.active() if i['state'] != 'checking' and group in (None, i['group'])]
        with self.lock:
            for item in gone:
                item['state'] = 'cancelled'
        for item in gone:
            self.cancel_one(item)
        self.pump()

    def cancel_one(self, item):
        self._set(item, state='cancelled', note='')
        if item['id'] not in self.alive:
            self._drop_part(item)

    def first(self, i):
        """To the front of the queue."""
        item = self.get(i)
        if item and item['state'] in ('queued', 'paused', 'link'):
            with self.lock:
                self.items.remove(item)
                n = next((k for k, x in enumerate(self.items) if x.active and x['state'] != 'running'), len(self.items))
                self.items.insert(n, item)
            self.save()
            self.changed(item)

    def forget(self, i):
        """Take an ended item out of the history. Its archive stays where it is."""
        item = self.get(i)
        if item and not item.active:
            with self.lock:
                self.items.remove(item)
            self.save()
            self.changed(None)

    def clear(self):
        with self.lock:
            self.items = [i for i in self.items if i.active]
        self.save()
        self.changed(None)

    def record(self, name, version='', results=(), **kw):
        """A line in the history for a file that came another way (added by hand, or from before there was a history)."""
        with self.lock:
            n = 1 + max([int(i['id']) for i in self.items if str(i['id']).isdigit()] or [0])
            item = self._read(dict({'id': str(n), 'kind': 'file', 'state': 'done', 'name': name, 'mod': name, 'version': version, 'results': list(results),
                                    'added': now_stamp(), 'ended': now_stamp()}, **kw))
            self.items.append(item)
        return item

    # ------------------------------------------------------------ the work
    def hold(self):
        """Nothing new starts until release(): for adding several at once."""
        self.held += 1

    def release(self):
        self.held -= 1
        self.pump()

    def close(self, wait=3):
        """The program ends: what is moving stops where it is, and is saved as paused."""
        self.held += 1
        for item in self.active():
            if item['kind'] == 'fetch' and item['state'] in ('queued', 'running', 'link'):
                self._set(item, save=False, state='paused', note='Paused when the manager was closed.')
        self.save()
        end = time.monotonic() + wait
        while self.alive and time.monotonic() < end:
            time.sleep(.05)

    def pump(self):
        """Start whatever may start now."""
        if self.held:
            return
        go, pages = [], []
        with self.lock:
            busy = sum(1 for i in self.items if i['id'] in self.alive and i['kind'] == 'fetch')
            for item in self.items:
                if item['state'] != 'queued' or item['id'] in self.alive:
                    continue
                if item['kind'] == 'browser':                 # a group opens page after page; single ones at once
                    if not item['group'] or not any(x['state'] in ('browser', 'checking') for x in self.group(item['group'])):
                        item.update(state='browser', since=self.clock() - 2, done=0)
                        pages.append(item)
                elif busy < AT_ONCE:
                    busy += 1
                    self.alive.add(item['id'])
                    item.update(state='running', note='')
                    go.append(item)
        for item in pages:
            self.save()
            self.changed(item)
            self.open_page(item)
        for item in go:
            self.changed(item)
            self.spawn(lambda i=item: self._run(i))

    def _run(self, item):
        try:
            self._fetch(item)
        except Exception as e:                                # noqa: BLE001  whatever goes wrong ends in the list, never in silence
            if item['state'] in ('running', 'checking'):
                self._set(item, state='failed', note=str(e) or type(e).__name__)
        finally:
            with self.lock:
                self.alive.discard(item['id'])
            if item['state'] == 'cancelled':
                self._drop_part(item)
            self._speed.pop(item['id'], None)
            self.save()
            self.changed(item)
            self.pump()

    def _fetch(self, item):
        info, tries = item['info'], 0

        def progress(done, _total):
            item['done'] = done
            self._measure(item, done)
            if self.clock() - self._saved > 20:
                self.save()
            return item['state'] == 'running'
        need = (item['size'] or 0) * 2 - self._part_size(item)      # the archive and its unpacked copy
        free = shutil.disk_usage(self.data.root).free
        if need > free:
            raise nexus.NexusError('Not enough room: this needs about %d MB on the drive of the data folder, %d MB are free.' % (need >> 20, free >> 20))
        got = self._here(item)
        while not got:
            try:
                url = self._urls.get(item['id'])
                if not url:
                    url = self._urls[item['id']] = self.url_for(item, self._links.pop(item['id'], None))
                if item['state'] != 'running':
                    return
                got = self.fetch(url, info, progress, item['tag'])
                break
            except nexus.Cancelled:
                return                                        # paused or cancelled: the state already says so
            except NeedsLink as e:
                if item['state'] == 'running':
                    self._set(item, state='link', note=str(e))
                return
            except nexus.LinkGone:
                self._urls.pop(item['id'], None)
                tries += 1
                if tries >= TRIES:
                    raise
            except nexus.BrokeOff as e:
                tries += 1
                if tries >= TRIES:
                    raise nexus.NexusError('%s Tried %d times. "Try again" goes on from here.' % (e, tries)) from None
                item['note'] = 'The connection broke off. Trying again...'
                self.changed(item)
                for _ in range(WAITS[min(tries, len(WAITS)) - 1] * 4):
                    if item['state'] != 'running':
                        return
                    self.sleep(.25)
                item['note'] = ''
        with self.lock:                                       # from here on it is finished, whatever was clicked in the last moment
            if item['state'] == 'cancelled':
                os.remove(got['path'])
                return
            item.update(state='checking', file=os.path.basename(got['path']), done=item['size'] or item['done'], confirmed=got['confirmed'], note='')
        self.changed(item)
        self._finish(item, lambda: self.store(item, got['path'], got['md5'], got['confirmed']))

    def _here(self, item):
        """The whole archive from an earlier try that could not be put into the library, or None."""
        p = os.path.join(self.inbox, item['file']) if item['file'] else ''
        if not p or not os.path.isfile(p) or not fits(os.path.getsize(p), item['info']):
            return None
        with open(p, 'rb') as fh:
            md5 = hashlib.file_digest(fh, lambda: hashlib.md5(usedforsecurity=False)).hexdigest()
        return {'path': p, 'md5': md5, 'confirmed': item['confirmed']}

    def _finish(self, item, fn):
        res = fn()
        self._set(item, state='done', note='', results=[{k: r[k] for k in ('id', 'name', 'version', 'result', 'why')} for r in res])

    def retry(self, i):
        """A failed or cancelled item goes back into the queue; a failed one goes on from its partial file."""
        item = self.get(i)
        if item and item['state'] in ('failed', 'cancelled') and item['info']:
            twin = self.of(*item.key)
            if twin:
                return twin
            with self.lock:                                   # it moves to the end, like a new one
                self.items.remove(item)
                self.items.append(item)
            self._set(item, state='queued', note='', ended='', group='')
            self.pump()
            return item
        return None

    def _part(self, item):
        return nexus.part_path(self.inbox, item) if item['mod_id'] and item['file_id'] else ''

    def _part_size(self, item):
        p = self._part(item)
        return os.path.getsize(p) if p and os.path.isfile(p) else 0

    def _drop_part(self, item):
        p = self._part(item)
        if item['kind'] == 'fetch' and p and os.path.isfile(p):
            try:
                os.remove(p)
            except OSError:
                pass
        item['done'] = 0

    # ------------------------------------------------------------ files that come out of the user's browser
    def look(self, folder):
        """One look at the names and sizes in the Downloads folder, only while a browser item is waiting. No network."""
        want = [i for i in self.active() if i['kind'] == 'browser' and i['state'] == 'browser']
        if not want:
            return
        try:
            seen = []
            for e in os.scandir(folder):
                low = e.name.lower()
                if low.endswith(ARCHIVES + PARTS) and e.is_file():
                    st = os.stat(e.path)                      # not e.stat(): Windows keeps the old size there while a file is being written
                    seen.append((e.path, low, st.st_size, max(st.st_mtime, st.st_ctime)))
        except OSError:
            return
        taken = set()
        for item in want:
            if self.clock() - item['since'] > BROWSER_DAY:
                self._set(item, state='failed', note='No file arrived within a day.')
                self.pump()
                continue
            wanted = [item['info']] + (item['info'].get('files') or [] if not item['group'] else [])      # any file of the page, or the one agreed to
            whole = [(p, n) for p, low, n, t in seen if low.endswith(ARCHIVES) and t >= item['since'] and n and p not in taken
                     and any(fits(n, f) for f in wanted) and self._seen.get((item['id'], 'no', p)) != n]
            ready = next((p for p, n in whole if self._seen.get((item['id'], p)) == n), None)      # the same size twice: the browser is done
            for p, n in whole:
                self._seen[item['id'], p] = n
            if ready:
                taken.add(ready)
                size = os.path.getsize(ready)
                self._set(item, state='checking', done=item['size'] or size, note='')
                self.spawn(lambda i=item, p=ready, n=size: self._take(i, p, n))
                continue
            part = self._browser_part(item, [x for x in seen if x[1].endswith(PARTS) and x[3] >= item['since']], len(want))
            if part is not None and part != item['done']:
                item['done'] = part
                self._measure(item, part)
                self.changed(item)

    @staticmethod
    def _browser_part(item, parts, waiting):
        """Size of the unfinished file that belongs to this item, if that is certain: its name holds the mod's number, or there is only one."""
        named = [n for _, low, n, _t in parts if '%s' % item['mod_id'] in ''.join(c if c.isdigit() else ' ' for c in low).split()]
        if len(named) == 1:
            return named[0]
        return parts[0][2] if len(parts) == 1 and waiting == 1 else None

    def _take(self, item, path, size):
        """The content decides: Nexus has to know this file as the one that was asked for."""
        try:
            self._finish(item, lambda: self.arrived_file(item, path))
        except nexus.NotThatFile as e:                        # keep waiting, but never look at this one again
            self._seen[item['id'], 'no', path] = size
            self._set(item, state='browser', note=str(e), done=0)
        except Exception as e:                                # noqa: BLE001
            self._set(item, state='failed', note=str(e) or type(e).__name__)
        self.pump()

    # ------------------------------------------------------------ saved archives
    def archives(self, library=()):
        """The files in the inbox. -> [{'path', 'name', 'size', 'time', 'spare'}]; spare = unpacked in the library, so only of use to unpack it again.
        library: the records of Library.all()."""
        have = {(r.get('archive'), r.get('size')) for r in library}
        busy = {os.path.normcase(self._part(i)) for i in self.items if i.active or i['state'] == 'failed'}
        out = []
        for e in os.scandir(self.inbox) if os.path.isdir(self.inbox) else []:
            if e.is_file() and os.path.normcase(e.path) not in busy:
                st = e.stat()
                out.append({'path': e.path, 'name': e.name, 'size': st.st_size, 'time': st.st_mtime,
                            'spare': (e.name, st.st_size) in have or e.name.lower().endswith('.part')})
        return sorted(out, key=lambda a: -a['size'])


def fits(size, f):
    """Can a file of this size be the Nexus file f?"""
    return size == f['bytes'] if f.get('bytes') else abs(size / 1024 - (f.get('kb') or 0)) <= 2


def from_library(records):
    """What the history can know about files from before there was one: [kwargs for record()], oldest first."""
    out = []
    for r in sorted(records, key=lambda r: r.get('imported') or ''):
        if not r.get('archive'):
            continue
        nx = (r.get('source') or {}).get('nexus') or {}
        out.append({'name': nx.get('name') or r['id'], 'version': str(nx.get('version') or r['version']), 'mod_id': nx.get('mod_id'), 'file_id': nx.get('file_id'),
                    'size': r.get('size'), 'done': r.get('size') or 0, 'file': r['archive'], 'added': r.get('imported') or '', 'ended': r.get('imported') or '',
                    'results': [{'id': r['id'], 'name': r['id'], 'version': r['version'], 'result': 'added', 'why': ''}]})
    return out
