# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""The download queue: pause, resume from the partial file, cancel, retry, restart, browser downloads, history. No network, no Qt."""
import hashlib, json, os, threading, time, urllib.error
import pytest
from conftest import make_zip, write
from test_nexus import Resp, http_error, info_for, zip_bytes
from vmm import downloads, nexus
from vmm.downloads import Downloads, NeedsLink

BLOB = zip_bytes({'Alpha/Scripts/main.lua': os.urandom(1200000)})


class Part(Resp):
    def __init__(self, body, status, headers):
        super().__init__(body)
        self.status, self.headers = status, headers


class Server:
    """A download server with ranges. cut: the connection ends after so many bytes, once for each number in the list."""
    def __init__(self, blob=BLOB, ranges=True, etag='"one"', known=True):
        self.blob, self.ranges, self.etag, self.known, self.cut, self.asked, self.codes = blob, ranges, etag, known, [], [], []

    def open(self, req, timeout=0):
        rng, cond = req.get_header('Range'), req.get_header('If-range')
        self.asked.append(rng)
        assert not req.has_header('Apikey')
        if self.codes:
            c = self.codes.pop(0)
            if c:
                raise http_error(req, c)
        start = int(rng[6:-1]) if rng and self.ranges and (not cond or cond == self.etag) else 0
        body = self.blob[start:]
        if self.cut:
            body = body[:self.cut.pop(0)]
        h = {'ETag': self.etag} if self.etag else {}
        if start:
            h['Content-Range'] = 'bytes %d-%d/%d' % (start, len(self.blob) - 1, len(self.blob))
        return Part(body, 206 if start else 200, h)

    def client(self):
        md5 = hashlib.md5(self.blob).hexdigest()
        c = nexus.Client(None, None, self.open)
        c.by_md5 = lambda m: [(500, 9)] if self.known and m == md5 else []
        return c


def queue(data, srv, spawn=lambda fn: fn(), **kw):
    q = Downloads(data, spawn=spawn, sleep=lambda s: None, **kw)
    q.pages, q.stored, q.urls = [], [], 0

    def url_for(item, link):
        q.urls += 1
        return 'https://cdn/%d?secret=abc' % q.urls

    def store(item, path, md5, confirmed):
        q.stored.append((item['id'], open(path, 'rb').read() == srv.blob, confirmed))
        return [{'id': 'alpha', 'name': 'Alpha', 'version': '2-f9', 'result': 'added', 'why': '', 'extra': 1}]
    q.url_for = kw.get('url_for') or url_for
    q.fetch = lambda url, info, progress, tag: srv.client().download(url, q.inbox, info, progress, resume=True, tag=tag)
    q.store, q.open_page = store, q.pages.append
    return q


def part(q):
    return os.path.join(q.inbox, 'nexus-500-9.part')


# ------------------------------------------------------------------ the client's own part
def test_resume_asks_only_for_the_rest(tmp_path):
    s, tag, folder = Server(), {}, str(tmp_path)
    with pytest.raises(nexus.Cancelled):
        s.client().download('https://x/y', folder, info_for(BLOB), lambda d, t: d < 500000, resume=True, tag=tag)
    have = os.path.getsize(nexus.part_path(folder, info_for(BLOB)))
    assert 0 < have < len(BLOB)
    got = s.client().download('https://x/z', folder, info_for(BLOB), resume=True, tag=tag)
    assert s.asked == [None, 'bytes=%d-' % have] and got['confirmed'] and open(got['path'], 'rb').read() == BLOB
    assert got['md5'] == hashlib.md5(BLOB).hexdigest() and not os.path.exists(nexus.part_path(folder, info_for(BLOB)))


@pytest.mark.parametrize('why', ['no ranges', 'changed on the server', 'wrong range'])
def test_a_part_that_does_not_fit_is_fetched_again_whole(tmp_path, why):
    s, tag = Server(), {}
    s.cut = [400000]
    with pytest.raises(nexus.BrokeOff, match='incomplete'):
        s.client().download('https://x/y', str(tmp_path), info_for(BLOB), resume=True, tag=tag)
    if why == 'no ranges':
        s.ranges = False
    elif why == 'changed on the server':
        s.etag = '"two"'
    else:
        s.codes = [416]
        with pytest.raises(nexus.BrokeOff):
            s.client().download('https://x/y', str(tmp_path), info_for(BLOB), resume=True, tag=tag)
    got = s.client().download('https://x/y', str(tmp_path), info_for(BLOB), resume=True, tag=tag)
    assert open(got['path'], 'rb').read() == BLOB


def test_joined_parts_nobody_can_check_are_thrown_away(tmp_path):
    s, tag = Server(etag=None, known=False), {}
    s.cut = [400000]
    with pytest.raises(nexus.BrokeOff):
        s.client().download('https://x/y', str(tmp_path), info_for(BLOB), resume=True, tag=tag)
    with pytest.raises(nexus.NexusError, match='halves'):
        s.client().download('https://x/y', str(tmp_path), info_for(BLOB), resume=True, tag=tag)
    assert os.listdir(tmp_path) == []
    assert not s.client().download('https://x/y', str(tmp_path), info_for(BLOB), resume=True, tag=tag)['confirmed']      # in one go: allowed


# ------------------------------------------------------------------ the queue
def test_done_goes_to_the_library_and_the_history(data):
    s = Server()
    q = queue(data, s)
    i = q.add(info_for(BLOB))
    assert i['state'] == 'done' and q.stored == [(i['id'], True, True)] and not q.active() and q.history() == [i]
    text = open(q.path, encoding='utf-8').read()
    assert 'secret' not in text and 'cdn' not in text and '"extra"' not in text
    again = Downloads(data)
    assert again.history()[0]['results'][0]['id'] == 'alpha' and not again.fresh


def test_pause_resume_cancel_while_it_runs(data):
    s = Server()
    q = queue(data, s, spawn=downloads._spawn)
    gate, reached = threading.Event(), threading.Event()
    real = q.fetch

    def slow(url, info, progress, tag):
        def p(d, t):
            if d > 300000:
                reached.set()
                gate.wait(5)
            return progress(d, t)
        return real(url, info, p, tag)
    q.fetch = slow
    i = q.add(info_for(BLOB))
    assert reached.wait(5)
    q.pause(i['id'])
    assert i['state'] == 'paused'
    q.resume(i['id'])                                         # before the worker has noticed: one worker at a time, then it goes on
    q.pause(i['id'])
    gate.set()
    wait(lambda: not q.alive)
    assert i['state'] == 'paused' and os.path.getsize(part(q)) > 0
    q.fetch = real
    q.resume(i['id'])
    wait(lambda: i['state'] == 'done')
    assert s.asked[-1].startswith('bytes=') and q.stored[0][1] and q.urls == 1      # the same address still worked
    gate.clear(), reached.clear()
    q.fetch = slow
    j = q.add(info_for(BLOB))
    assert reached.wait(5) and j['id'] != i['id']
    q.cancel(j['id'])
    gate.set()
    wait(lambda: not q.alive)
    assert j['state'] == 'cancelled' and not os.path.exists(part(q)) and len(q.stored) == 1


def wait(ok, secs=8):
    t = time.time()
    while not ok():
        assert time.time() - t < secs, 'too slow'
        time.sleep(.01)


def test_a_broken_connection_is_tried_again_and_goes_on(data):
    s = Server()
    s.cut = [300000, 200000]
    q = queue(data, s)
    i = q.add(info_for(BLOB))
    assert i['state'] == 'done' and s.asked[1:] == ['bytes=300000-', 'bytes=500000-']
    s.cut = [100000] * 4
    j = q.add(info_for(BLOB))
    assert j['state'] == 'failed' and 'Try again' in j['note'] and os.path.getsize(part(q)) == 400000
    q.retry(j['id'])
    assert j['state'] == 'done' and s.asked[-1] == 'bytes=400000-'


def test_a_dead_address_is_replaced(data):
    s = Server()
    s.codes = [403]
    q = queue(data, s)
    assert q.add(info_for(BLOB))['state'] == 'done' and q.urls == 2


def test_free_accounts_need_a_new_click(data):
    s = Server()
    q = queue(data, s)

    def url_for(item, link):
        if not link:
            raise NeedsLink('Click "Mod Manager Download" on the page.')
        return 'https://cdn/' + link['key']
    q.url_for = url_for
    i = q.add(info_for(BLOB))
    assert i['state'] == 'link' and 'Mod Manager Download' in i['note']
    assert q.add(info_for(BLOB), link={'key': 'k', 'expires': '9'}) is i and i['state'] == 'done'


def test_two_at_a_time_and_order(data):
    s, jobs = Server(), []
    q = queue(data, s, spawn=jobs.append)
    a = [q.add(info_for(BLOB, file_id=n)) for n in range(1, 5)]
    assert [i['state'] for i in a] == ['running', 'running', 'queued', 'queued'] and len(jobs) == 2
    q.first(a[3]['id'])
    jobs[0]()
    assert a[3]['state'] == 'running' and a[2]['state'] == 'queued'


def test_after_a_restart_nothing_starts_by_itself(data):
    q = queue(data, Server(), spawn=lambda fn: None)
    i = q.add(info_for(BLOB), link={'key': 'topsecret', 'expires': '9'})
    write(part(q), BLOB[:1000])
    assert 'topsecret' not in open(q.path, encoding='utf-8').read()
    s = Server()
    r = queue(data, s)
    j = r.get(i['id'])
    assert j['state'] == 'paused' and s.asked == [] and 'closed' in j['note']
    r.resume(j['id'])
    assert j['state'] == 'done' and s.asked == ['bytes=1000-']


def test_odd_history_files_do_no_harm(data):
    for raw in ('{"items": [3, {"id": "1", "state": "weird"}, {"id": "2", "state": "running"}, {"id": "3", "results": []}]}', 'no json', '[]', '[1]', '{"items": null}'):
        with open(data.file('downloads.json'), 'w') as fh:
            fh.write(raw)
        states = [i['state'] for i in Downloads(data).items]
        assert states in (['failed', 'done'], [])


def test_quarantined_and_no_room(data, monkeypatch):
    q = queue(data, Server())
    with pytest.raises(nexus.NexusError, match='quarantined'):
        q.add(info_for(BLOB, scan='QUARANTINED'))
    monkeypatch.setattr(downloads.shutil, 'disk_usage', lambda p: type('U', (), {'free': 1000})())
    assert 'Not enough room' in q.add(info_for(BLOB))['note']


# ------------------------------------------------------------------ the browser
def test_browser_downloads_are_followed_and_told_apart(data, tmp_path):
    down, now = tmp_path / 'down', [time.time()]
    down.mkdir()
    q = queue(data, Server(), clock=lambda: now[0])
    a, b = q.add(info_for(BLOB, mod_id=501), 'browser'), q.add(info_for(b'x' * 5000, mod_id=502), 'browser')
    assert [i['state'] for i in (a, b)] == ['browser'] * 2 and q.pages == [a, b]
    write(str(down / 'Unconfirmed 1.crdownload'), b'y' * 700)
    q.look(str(down))
    assert a['done'] == b['done'] == 0                        # two are waiting and the name says nothing: no guess
    os.remove(down / 'Unconfirmed 1.crdownload')
    write(str(down / 'Alpha 501 2 x.zip.part'), b'y' * 600000)
    q.look(str(down))
    assert a['done'] == 600000 and b['done'] == 0 and a.percent() == 600000 * 100 // len(BLOB)
    os.remove(down / 'Alpha 501 2 x.zip.part')
    seen = []

    def arrived(item, path):
        seen.append((item['id'], os.path.basename(path)))
        if 'wrong' in path:
            raise nexus.NotThatFile('This is another file.')
        return [{'id': 'alpha', 'name': 'Alpha', 'version': '2', 'result': 'ready', 'why': ''}]
    q.arrived_file = arrived
    write(str(down / 'wrong.zip'), b'z' * len(BLOB))
    q.look(str(down))
    assert seen == []                                         # seen once: it may still be growing
    q.look(str(down))
    assert seen == [(a['id'], 'wrong.zip')] and a['state'] == 'browser' and 'another file' in a['note']
    write(str(down / 'right.zip'), BLOB)
    for _ in range(3):
        q.look(str(down))
    assert a['state'] == 'done' and seen[1:] == [(a['id'], 'right.zip')]
    now[0] += 25 * 3600
    q.look(str(down))
    assert b['state'] == 'failed'


def test_a_group_opens_page_after_page(data):
    q = queue(data, Server())
    q.pause_all()
    a = [q.add(info_for(BLOB, mod_id=600 + n), 'browser', group='g') for n in range(3)]
    assert q.pages == a[:1] and [i['state'] for i in a] == ['browser', 'queued', 'queued']
    q.cancel(a[0]['id'])
    assert q.pages == a[:2]
    q.pause(a[1]['id'])
    assert a[1]['state'] == 'browser'                         # only the browser can pause it


# ------------------------------------------------------------------ history and archives
def test_history_from_the_library_and_spare_archives(data):
    from vmm.library import Library
    lib = Library(data)
    z = make_zip(os.path.join(data.file('inbox'), 'a.zip'), {'A/Scripts/main.lua': 'x'})
    lib.import_archive(z, 'a', '1', source={'nexus': {'mod_id': 5, 'file_id': 6, 'name': 'A file', 'version': '1.0'}})
    make_zip(os.path.join(data.file('inbox'), 'new.zip'), {'B/Scripts/main.lua': 'x'})
    q = Downloads(data)
    assert q.fresh
    for kw in downloads.from_library(lib.all()):
        q.record(**kw)
    q.save()
    h = Downloads(data).history()
    assert [(i['name'], i['version'], i['mod_id'], i['state']) for i in h] == [('A file', '1.0', 5, 'done')]
    assert {a['name']: a['spare'] for a in q.archives(lib.all())} == {'a.zip': True, 'new.zip': False}
    q.forget(h[0]['id'])
    assert not q.history() and os.path.isfile(z)


def test_a_whole_file_is_not_fetched_twice(data):
    s = Server()
    q = queue(data, s)
    real, q.store = q.store, lambda *a: (_ for _ in ()).throw(ValueError('The library is locked.'))
    i = q.add(info_for(BLOB))
    assert i['state'] == 'failed' and i['note'] == 'The library is locked.'
    q.store = real
    q.retry(i['id'])
    assert i['state'] == 'done' and len(s.asked) == 1 and q.stored == [(i['id'], True, True)]


def test_progress_of_a_file_the_browser_still_writes(data, tmp_path):
    """Windows shows the size of an open file late in a folder listing; the display has to follow all the same."""
    down = tmp_path / 'down'
    down.mkdir()
    q = queue(data, Server())
    i = q.add(info_for(BLOB, mod_id=500, file_id=9), 'browser')
    with open(down / 'Alpha-500-1.zip.crdownload', 'wb') as fh:
        seen = []
        for _ in range(4):
            fh.write(b'x' * 200000)
            fh.flush()
            q.look(str(down))
            seen.append(i['done'])
    assert seen == [200000, 400000, 600000, 800000]


def test_a_page_nobody_clicked_yet_is_not_in_the_time_left(data):
    q = queue(data, Server())
    a, b = (q.add(info_for(BLOB, mod_id=510 + n), 'browser') for n in range(2))
    assert q.totals() == (0, 0, 0, 0)
    a['done'] = 1000
    assert q.totals()[:3] == (1, 1000, a['size']) and not b['done']
