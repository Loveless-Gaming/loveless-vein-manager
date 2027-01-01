# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Nexus client, key store, library versions and links. Answers are real ones (public API, 2026-12-21) or built here; no network."""
import email.message, hashlib, io, json, os, urllib.error, zipfile
import pytest
from conftest import ROOT, make_zip
from test_session import MODS
from vmm import install, keystore, nexus, sources
from vmm.library import LibraryError
from vmm.session import Session, SessionError

REAL = json.load(open(os.path.join(ROOT, 'tests', 'fixtures', 'nexus-2026-12-21.json'), encoding='utf-8'))
KEY = 'FAKEkey0123456789abcdefFAKE=='
windows = pytest.mark.skipif(os.name != 'nt', reason='Windows only')


class Resp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): pass


def http_error(req, code, body=b'{}'):
    return urllib.error.HTTPError(req.full_url, code, 'x', email.message.Message(), io.BytesIO(body))


class Web:
    """Stands in for the two openers; remembers every request."""
    def __init__(self, *answers, blob=b''):
        self.answers, self.blob, self.api, self.files = list(answers), blob, [], []

    def api_open(self, req, timeout=0):
        self.api.append(req)
        a = self.answers.pop(0)
        if isinstance(a, tuple):
            raise http_error(req, *a)
        return Resp(json.dumps(a).encode())

    def file_open(self, req, timeout=0):
        self.files.append(req)
        return Resp(self.blob)

    def client(self, key=None, clock=lambda: 1000.0):
        return nexus.Client(key, self.api_open, self.file_open, clock)


@pytest.fixture(autouse=True)
def unblocked():
    nexus.Client.blocked_until = 0
    yield
    nexus.Client.blocked_until = 0


def page(mod_id):
    return Web(REAL['pages']).client().mods([mod_id])[mod_id]


def info_for(blob, **kw):
    return dict({'mod_id': 500, 'file_id': 9, 'group': 1, 'name': 'Alpha: "v2"', 'version': '2', 'category': 'MAIN', 'date': 1797803653,
                 'bytes': len(blob), 'kb': 1, 'primary': True, 'scan': 'VERIFIED', 'mod_name': 'Alpha'}, **kw)


def zip_bytes(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w') as z:
        for k, v in files.items():
            z.writestr(k, v)
    return b.getvalue()


# ------------------------------------------------------------------ key
@windows
def test_key_is_encrypted_and_never_in_the_data_root(data, monkeypatch, tmp_path):
    assert keystore.load() is None and not keystore.exists()
    keystore.save(' %s\n' % KEY)
    p = keystore.key_path()
    assert p.startswith(os.environ['LOCALAPPDATA']) and not p.startswith(data.root)
    assert keystore.load() == KEY and KEY.encode() not in open(p, 'rb').read()
    with open(p, 'r+b') as fh:                                # damaged, or another account's
        fh.seek(-4, 2)
        fh.write(b'\0\0\0\0')
    assert keystore.load() is None and keystore.delete() and not keystore.exists()
    for bad in ('', 'short', 'has a space in the middle of it', 'k\u00e9y' * 10):
        with pytest.raises(ValueError):
            keystore.save(bad)


def test_key_goes_only_to_the_api_and_never_into_errors():
    blob = zip_bytes({'A/Scripts/main.lua': 'x'})
    w = Web([{'name': 'CDN', 'URI': 'https://files.example/8175/500/a b.zip?md5=x&expires=1'}], {'data': {'fileHashes': []}}, blob=blob)
    c = w.client(KEY)
    url = c.download_url(500, 9)
    assert w.api[0].host == 'api.nexusmods.com' and w.api[0].get_header('Apikey') == KEY and '%20' in url
    c.download(url, os.path.join(os.environ['LOCALAPPDATA'], 'dl'), info_for(blob))
    assert not w.files[0].has_header('Apikey') and KEY not in str(w.files[0].header_items())
    assert not w.api[1].has_header('Apikey')                  # public lookup: no key needed, none sent
    for code in (401, 403, 500):
        with pytest.raises(nexus.NexusError) as e:
            Web((code, json.dumps({'message': 'bad key %s' % KEY}).encode())).client(KEY).validate()
        assert KEY not in str(e.value) and e.value.__cause__ is None
    with pytest.raises(nexus.NexusError, match='enter it on the Updates page'):
        Web().client().validate()


def test_api_calls_do_not_follow_redirects_and_downloads_stay_on_https():
    import urllib.request
    r = urllib.request.Request('https://api.nexusmods.com/x', headers={'apikey': KEY})
    assert nexus._NoRedirect().redirect_request(r, None, 302, '', {}, 'https://elsewhere.example/') is None
    h = nexus._HttpsRedirect()
    assert h.redirect_request(r, None, 302, '', {}, 'http://plain.example/') is None
    assert h.redirect_request(r, None, 302, '', {}, 'https://ok.example/').full_url == 'https://ok.example/'


def test_validate_keeps_only_name_and_premium():
    acc = Web({'user_id': 1, 'key': KEY, 'name': 'Someone', 'email': 'a@b.c', 'is_premium': False}).client(KEY).validate()
    assert acc == {'name': 'Someone', 'premium': False}


def test_rate_limit_stops_until_the_next_hour():
    w = Web((429,), REAL['pages'])
    with pytest.raises(nexus.NexusError, match='limit'):
        w.client(clock=lambda: 7300.0).mods([223])
    with pytest.raises(nexus.NexusError, match='limit'):
        w.client(clock=lambda: 10799.0).mods([223])
    assert len(w.api) == 1                                    # the second try never left the PC
    assert w.client(clock=lambda: 10801.0).mods([223])[223]['files']


# ------------------------------------------------------------------ file lists
def test_a_removed_page_does_not_hide_the_others():
    ids = [237] + [int(k[1:]) for k in REAL['pages']['data'] if k[0] == 'i']
    w = Web(REAL['gone'], REAL['pages'])
    got = w.client().mods(ids)
    assert got[237] is None and got[223]['name'] == 'Craft From Storage' and len(w.api) == 2
    assert b'i237' in w.api[0].data and b'i237' not in w.api[1].data


@pytest.mark.parametrize('mod, archive, size, have, new', [
    (223, 'craft from storage 1.2.2 223 8 2026-12-20T05-34Z pVHyuIBbB.zip', 46685, 726, None),
    (223, 'craft from storage 1.1 223 2 2026-10-30T10-47Z x.zip', 45991, 667, 726),              # through the page's own chain
    (236, 'VEINStable UE4SS 236 v4.0.0-30afe5ff 2026-12-12T01-19Z 83qxwDU0O.zip', 8774058, 694, 702),   # same version text
    (236, None, 8766439, 693, None),                          # Experimental is no update of Stable, nor the other way round
    (231, None, 118077677, 680, 682),                         # its chain was retired: newest main file
    (231, None, 118073401, 682, None),
    (211, 'VEIN Waypoints V1.0.0 ModsOnly 211 1 2026-10-06T00-16Z a.zip', 6014, 629, None),
    (215, None, 148191538, None, None),                       # two files of one size: say so instead of guessing
    (165, 'ItemAndContainerModifier 165 4 2026-07-05T11-28Z Ug6azCE6l.7z', 30000, 533, None),    # Nexus gives no byte size
])
def test_identify_and_newer(mod, archive, size, have, new):
    files = page(mod)['files']
    got = nexus.identify(files, {'archive': archive, 'size': size})
    assert (got or {}).get('file_id') == have
    if got:
        assert (nexus.newer_file(files, got) or {}).get('file_id') == new


# ------------------------------------------------------------------ download
def test_download_checks_size_type_and_fingerprint(tmp_path):
    blob, folder = zip_bytes({'Alpha/Scripts/main.lua': 'x' * 3000}), str(tmp_path / 'inbox')
    def run(body, info=None, hashes=(), progress=None):
        w = Web({'data': {'fileHashes': [{'gameId': g, 'modFileId': f, 'modFile': {'modId': m}} for g, m, f in hashes]}}, blob=body)
        return w.client().download('https://x/y', folder, info or info_for(blob), progress)
    got = run(blob, hashes=[(8175, 500, 9)])
    assert got['confirmed'] and got['md5'] == hashlib.md5(blob).hexdigest() and open(got['path'], 'rb').read() == blob
    assert os.path.basename(got['path']) == 'Alpha_ _v2_ [nexus 500-9].zip'
    assert not run(blob, hashes=[(1303, 500, 9)])['confirmed']                    # same ids in another game
    os.remove(got['path'])
    exe = b'MZ' + b'\0' * (len(blob) - 2)
    for body, why in ((blob[:-1], 'incomplete'), (blob + b'x', 'bigger'), (exe, 'not a .zip'), (b'', 'incomplete')):
        with pytest.raises(nexus.NexusError, match=why):
            run(body)
    with pytest.raises(nexus.Cancelled):
        run(blob, progress=lambda done, total: False)
    big = zip_bytes({'a.lua': b'x' * 5000})
    assert run(big, info_for(big, bytes=None, kb=5))['path']                       # only KB known: roughly right is accepted
    with pytest.raises(nexus.NexusError):
        run(big, info_for(big, bytes=None, kb=50))
    assert os.listdir(folder) == ['Alpha_ _v2_ [nexus 500-9].zip']                 # no leftovers


def test_expired_link_is_not_sent():
    w = Web()
    with pytest.raises(nexus.NexusError, match='expired'):
        w.client(KEY).download_url(1, 2, 'k', '999')
    assert not w.api
    w = Web([{'URI': 'https://x/y'}])
    w.client(KEY).download_url(1, 2, 'a/b&c', '2000')
    assert w.api[0].full_url.endswith('/mods/1/files/2/download_link.json?key=a%2Fb%26c&expires=2000')
    for bad in ([], [{'URI': 'http://x/y'}], {'message': 'no'}):
        with pytest.raises(nexus.NexusError):
            Web(bad).client(KEY).download_url(1, 2)


# ------------------------------------------------------------------ library versions
MOD_DIR = MODS + 'Alpha/Scripts/'


@pytest.fixture
def ses(tmp_path, game, data):
    arch = tmp_path / 'arch'
    make_zip(str(arch / 'a1.zip'), {'Alpha/Scripts/main.lua': 'one', 'Alpha/Scripts/config.lua': 'return { KEY = "F7" }\n'})
    make_zip(str(arch / 'f1.zip'), {'Fixed/Scripts/main.lua': 'one'})
    d = {'schema': 1, 'name': 's', 'archive_dirs': [str(arch)], 'mods': [
        {'id': 'alpha', 'name': 'Alpha', 'version': '1', 'status': 'install', 'batch': 1, 'archive': 'a1.zip', 'nexus': {'mod_id': 500},
         'pinned_build': '0x1'},
        {'id': 'fixed', 'name': 'Fixed', 'version': '1', 'status': 'install', 'batch': 1, 'archive': 'f1.zip', 'nexus': {'mod_id': 501},
         'patches': [{'file': 'Fixed/Scripts/main.lua', 'find': 'one', 'replace': 'uno'}]}]}
    p = tmp_path / 'set.json'
    p.write_text(json.dumps(d))
    s = Session(game, data, str(p))
    plan = s.plan_profile(['alpha', 'fixed'])
    s.apply(plan, plan.hash(), ids=['alpha', 'fixed'])
    s.tmp = tmp_path
    return s


def listing(ses, mod_id, new_id=9):
    old = ses.lib.record({500: 'alpha', 501: 'fixed'}.get(mod_id, 'alpha'), '1')
    base = {'mod_id': mod_id, 'group': 1, 'name': 'F', 'version': '1', 'date': 5, 'kb': 1, 'primary': False, 'scan': 'VERIFIED'}
    return [dict(base, file_id=5, category='OLD_VERSION', bytes=old['size']), dict(base, file_id=new_id, category='MAIN', bytes=1, version='2')]


def new_zip(ses, name, files):
    return make_zip(str(ses.tmp / 'new' / name), files)


def body(ses, name='main.lua'):
    return open(os.path.join(ses.game, *(MOD_DIR + name).split('/'))).read()


def test_update_switch_undo_and_back(ses, data):
    raw = open(ses.set_path).read()
    ses.add_overlay('alpha', 'Alpha/Scripts/config.lua', {'KEY': 'F9'})
    z = new_zip(ses, 'a2.zip', {'Alpha/Scripts/main.lua': 'two', 'Alpha/Scripts/config.lua': 'return { KEY = "F7", MORE = 1 }\n'})
    r, = sources.store(ses, z, info_for(b'', bytes=1), listing(ses, 500))
    assert r['result'] == 'ready' and r['version'] == '2-f9' and body(ses) == 'one'      # stored only
    plan = ses.plan_use('alpha', '2-f9')
    assert ses.modset.by_id['alpha']['version'] == '1' and sources.load(data)['use'] == {}      # nothing chosen before Apply
    ses.apply_use(plan, plan.hash())
    m = ses.modset.by_id['alpha']
    assert body(ses) == 'two' and '"F9"' in body(ses, 'config.lua') and m['version'] == '2-f9' and 'pinned_build' not in m
    again = Session(ses.game, data, ses.set_path)
    assert again.plan_profile(again.profile_ids()).empty and open(ses.set_path).read() == raw
    st = sources._status(again.lib, again.modset.by_id['alpha'], {'name': 'Alpha', 'files': listing(ses, 500)})
    assert st['state'] == 'current' and st['have']['file_id'] == 9
    again.undo()
    assert body(ses) == 'one' and again.modset.by_id['alpha']['version'] == '1' and sources.load(data)['use'] == {}
    plan = again.plan_use('alpha', '2-f9')
    again.apply_use(plan, plan.hash())
    plan = again.plan_use('alpha', '1')                       # going back by hand
    again.apply_use(plan, plan.hash())
    assert body(ses) == 'one' and sources.load(data)['use'] == {}


def test_choice_ends_when_the_curated_set_moves_on(ses, data):
    z = new_zip(ses, 'a2.zip', {'Alpha/Scripts/main.lua': 'two'})
    sources.store(ses, z, info_for(b'', bytes=1), listing(ses, 500))
    plan = ses.plan_use('alpha', '2-f9')
    ses.apply_use(plan, plan.hash())
    d = json.load(open(ses.set_path))
    d['mods'][0]['version'] = '3'
    open(ses.set_path, 'w').write(json.dumps(d))
    assert Session(ses.game, data, ses.set_path).modset.by_id['alpha']['version'] == '3'


def test_reviewed_upload_is_not_offered_again(ses):
    m, pg = dict(ses.modset.by_id['alpha'], nexus={'mod_id': 500, 'reviewed_file': 9}), {'name': 'A', 'files': listing(ses, 500)}
    assert sources._status(ses.lib, m, pg)['state'] == 'kept'
    pg['files'].append(dict(pg['files'][-1], file_id=10))
    assert sources._status(ses.lib, m, pg)['new']['file_id'] == 10


def test_patched_mod_is_kept_but_not_switched(ses):
    z = new_zip(ses, 'f2.zip', {'Fixed/Scripts/main.lua': 'one two'})
    r, = sources.store(ses, z, info_for(b'', mod_id=501, name='Fixed'), listing(ses, 501))
    assert r['result'] == 'review' and 'hand-made' in r['why'] and ses.lib.has('fixed', '2-f9')
    with pytest.raises(SessionError, match='hand-made'):
        ses.plan_use('fixed', '2-f9')


def test_update_that_drops_a_changed_setting_is_refused_before_anything_changes(ses, data):
    ses.add_overlay('alpha', 'Alpha/Scripts/config.lua', {'KEY': 'F9'})
    sources.store(ses, new_zip(ses, 'a2.zip', {'Alpha/Scripts/main.lua': 'two'}), info_for(b''), listing(ses, 500))
    with pytest.raises(Exception, match='not in the deployed files'):
        ses.plan_use('alpha', '2-f9')
    assert body(ses) == 'one' and sources.load(data)['use'] == {} and ses.modset.by_id['alpha']['version'] == '1'


def test_new_mod_is_added_off_and_never_auto_selected(ses, data):
    info = info_for(b'', mod_id=777, file_id=70, name='Beta main', mod_name='Alpha')      # its name clashes with a listed mod
    z = new_zip(ses, 'b.zip', {'Beta/Scripts/main.lua': 'b', 'Beta/dlls/main.dll': 'MZ', 'readme.txt': ''})
    r, = sources.store(ses, z, info, [dict(info)])
    assert r['result'] == 'added' and r['id'] == 'alpha-2' and ses.profile_ids() == ['alpha', 'fixed']
    m = Session(ses.game, data, ses.set_path).modset.by_id['alpha-2']
    assert m['user'] and m['kind'] == 'mixed' and 'alpha-2' not in ses.modset.ids_through(99)
    assert sources.code_words(sources.check_code(ses, 'alpha-2', '2-f70')) == ['main.dll (new)']
    assert sources.store(ses, z, info, [dict(info)])[0]['result'] == 'same'       # twice: still one
    p = ses.plan_profile(['alpha', 'fixed', 'alpha-2'])
    ses.apply(p, p.hash(), ids=['alpha', 'fixed', 'alpha-2'])
    assert os.path.isfile(os.path.join(ses.game, *(MODS + 'Beta/Scripts/main.lua').split('/')))


def test_program_code_is_known_by_its_content(ses, data):
    dll = 'Alpha/dlls/main.dll'
    def version(v, files):
        ses.lib.import_archive(new_zip(ses, v + '.zip', dict({'Alpha/Scripts/main.lua': v}, **files)), 'alpha', v)
        return [(c['file'], c['state']) for c in sources.check_code(ses, 'alpha', v)]
    assert version('2', {dll: 'MZ one'}) == [('main.dll', 'new')] and version('2b', {}) == []
    sources.accept_code(data, 'Alpha', sources.check_code(ses, 'alpha', '2'))
    # the same content is known under any name; other content under the same name is not
    assert version('3', {dll: 'MZ one', 'Alpha/other.dll': 'MZ one'}) == [('main.dll', 'known'), ('other.dll', 'known')]
    assert version('4', {dll: 'MZ two', 'Alpha/twin.dll': 'MZ two', 'Alpha/help.dll': 'MZ one'}) == [('main.dll', 'new'), ('help.dll', 'known'), ('twin.dll', 'new')]
    assert len(sources.unknown_code(sources.check_code(ses, 'alpha', '4'))) == 1                 # one file, asked about once
    assert [(x['file'], x['mod']) for x in sources.accepted(data).values()] == [('main.dll', 'Alpha')]
    # a damaged or missing list means: ask again
    for text in ('{', '[]'):
        open(data.file(sources.ACCEPTED), 'w').write(text)
        assert [c['state'] for c in sources.check_code(ses, 'alpha', '2')] == ['new']


def test_program_code_in_the_game_is_known_while_it_is_there(ses):
    dll = 'Alpha/dlls/main.dll'
    for v, body_ in (('2', 'MZ one'), ('3', 'MZ one'), ('4', 'MZ two')):
        ses.lib.import_archive(new_zip(ses, v + '.zip', {'Alpha/Scripts/main.lua': v, dll: body_}), 'alpha', v)
    state = lambda v: [c['state'] for c in sources.check_code(ses, 'alpha', v)]
    plan = ses.plan_use('alpha', '2')
    assert state('3') == ['new']                              # planned is not applied
    ses.apply_use(plan, plan.hash())
    assert state('3') == ['known'] and state('4') == ['changed']
    ses.undo()
    assert state('3') == ['new'] and state('4') == ['new']


def test_unusable_archive_leaves_nothing_behind(ses, data):
    info = info_for(b'', mod_id=777, file_id=71, mod_name='Pics')
    with pytest.raises(LibraryError, match='knows how to place'):
        sources.store(ses, new_zip(ses, 'p.zip', {'pic.png': 'x'}), info, [dict(info)])
    assert not os.path.isdir(os.path.join(ses.lib.root, 'pics')) and sources.load(data)['added'] == []
    with pytest.raises(nexus.NexusError, match='quarantined'):
        sources.store(ses, new_zip(ses, 'q.zip', {'A/Scripts/main.lua': 'x'}), dict(info, scan='QUARANTINED'), [])


def test_works_without_a_set(game, data, tmp_path):
    s = Session(game, data)
    assert s.modset is None and sources.check(s, None) == {}
    info = info_for(b'', mod_id=777)
    sources.store(s, make_zip(str(tmp_path / 'b.zip'), {'Beta/Scripts/main.lua': 'b'}), info, [dict(info)])
    assert [m['id'] for m in Session(game, data).modset.mods] == ['alpha']


def test_pasted_addresses():
    for t in ('https://www.nexusmods.com/vein/mods/223?tab=files', 'nexusmods.com/games/vein/mods/223', ' 223 '):
        assert sources.mod_id_from(t) == 223
    for t in ('https://www.nexusmods.com/skyrim/mods/5', 'https://evil.example/nexusmods.com/vein/mods/3', 'abc', ''):
        with pytest.raises(ValueError):
            sources.mod_id_from(t)


# ------------------------------------------------------------------ links
def test_link_with_smuggled_arguments_is_ignored(data):
    launched = []
    for url in ('nxm://skyrim/mods/1/files/2?key=a" --evil "', 'nxm://vein/mods/1/files/2?key=a b'):
        assert install.handle_nxm(data, url, launch=lambda c, **k: launched.append(c)) == 'ignored'
    assert not launched and install.take_links(data) == []


@windows
def test_link_starts_the_window_only_if_none_is_open(data, monkeypatch):
    import sys
    launched = []
    go = lambda: install.handle_nxm(data, 'nxm://vein/mods/1/files/2?key=a&expires=5', launch=lambda c, **k: launched.append(c))
    go()
    assert not launched                                       # running from source: never starts python.exe
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    assert not install.window_open(data)
    go()
    assert launched == [[sys.executable, '--data', data.root]]
    mark = install.hold_window_mark(data)
    assert mark and install.window_open(data)
    go()
    assert len(launched) == 1 and len(install.take_links(data)) == 3 and install.take_links(data) == []
    import ctypes
    ctypes.WinDLL('kernel32').CloseHandle(ctypes.c_void_p(mark))


@pytest.mark.parametrize('what', ['no net', 'cut off', 'web page', 429, 403, 503])
def test_silence_is_not_an_answer(what, monkeypatch):
    import http.client, io, urllib.error
    monkeypatch.setattr(nexus.Client, 'blocked_until', 0)

    def api(req, timeout=0):
        if what == 'no net':
            raise urllib.error.URLError(OSError('getaddrinfo failed'))
        if what == 'cut off':
            raise http.client.IncompleteRead(b'')
        if what == 'web page':                                 # a hotel network answers everything with its sign-in page
            return io.BytesIO(b'<html>')
        raise urllib.error.HTTPError(req.full_url, what, 'x', {}, io.BytesIO(b'{}'))
    with pytest.raises(nexus.NoAnswer):
        nexus.Client(None, api).by_md5('0' * 32)
    with pytest.raises(nexus.NexusError) as e:                 # a plain no is an answer
        nexus.Client(None, lambda req, timeout=0: (_ for _ in ()).throw(urllib.error.HTTPError(req.full_url, 404, 'x', {}, io.BytesIO(b'{}'))),
                     clock=lambda: 1e12).by_md5('0' * 32)
    assert not isinstance(e.value, nexus.NoAnswer)
