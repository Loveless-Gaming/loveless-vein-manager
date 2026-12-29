# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""The manager's own updates: off unless a key is built in, only what we signed, and the old version whenever something goes wrong.
The signatures come from the real signing tool, with a key that is made here and thrown away; its make-key is never used.
That tool is not in the public source: there, the tests that need a signature are skipped."""
import base64, hashlib, http.client, importlib.util, io, json, os, urllib.error, zipfile
import pytest
from vmm import update

NEW = '9.1.0'


def signing_tool():
    try:
        with open(os.path.join(os.path.dirname(__file__), '..', 'console-path.txt'), encoding='utf-8') as fh:
            return os.path.normpath(os.path.join(os.path.dirname(fh.read().strip()), 'releases', 'sign-update.py'))
    except OSError:
        return ''


@pytest.fixture(scope='session')
def signer():
    tool = signing_tool()
    if not os.path.isfile(tool):
        pytest.skip('the signing tool is not part of the public source')
    spec = importlib.util.spec_from_file_location('sign_update', tool)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.key = m.new_key()
    m.public = m.key[:64].hex()
    return m


def pack(files, version=NEW, top='LovelessVein/', listed=None):
    """A release zip like tools/build_release.py makes it."""
    files = {n: b if isinstance(b, bytes) else b.encode() for n, b in files.items()}
    lst = {n: [len(b), hashlib.sha256(b).hexdigest()] for n, b in files.items()} if listed is None else listed
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for n, b in files.items():
            z.writestr(top + n, b)
        z.writestr('%s_internal-%s/files.json' % (top, version), json.dumps({'version': version, 'files': lst}))
    return buf.getvalue()


def release(version=NEW, **more):
    c = '_internal-%s/' % version
    return pack(dict({'LovelessVein.exe': 'exe ' + version, 'README.txt': 'read ' + version, 'licences/Qt.txt': 'qt', c + 'base.dll': 'dll ' + version * 50,
                      c + 'assets/a.png': 'png'}, **more), version)


def signed(signer, blob, key=None, **more):
    body = dict({'format': 1, 'program': update.PROGRAM, 'version': NEW, 'file': 'LovelessVein-%s.zip' % NEW, 'size': len(blob),
                 'sha256': hashlib.sha256(blob).hexdigest(), 'released': '2026-12-26', 'notes': ['Faster']}, **more)
    text = json.dumps(body)
    sig = signer.sign_bytes(key or signer.key, signer.signing.PREFIX + text.encode())
    return json.dumps({'signed': text, 'signature': base64.b64encode(sig).decode()}).encode()


class Answer(io.BytesIO):
    def __init__(self, b, status=200, headers=None):
        super().__init__(b)
        self.status, self.headers = status, headers or {}


class Web:
    """Stands in for GitHub: whole answers and pieces, and it can break off."""
    def __init__(self, blob, ranges=True):
        self.blob, self.ranges, self.asked, self.breaks = blob, ranges, [], []

    def __call__(self, url, start=0, timeout=0):
        self.asked.append((url, start))
        cut = self.breaks.pop(0) if self.breaks else None
        if isinstance(cut, Exception):
            raise cut
        if start and self.ranges:
            return Answer(self.blob[start:cut], 206, {'Content-Range': 'bytes %d-%d/%d' % (start, len(self.blob) - 1, len(self.blob))})
        return Answer(self.blob[:cut])


@pytest.fixture
def info(signer):
    def make(blob):
        return update.read_info(signed(signer, blob), [signer.public])
    return make


@pytest.fixture
def program(tmp_path):
    """A program folder as this version has it, with files of the user's own in it."""
    t = tmp_path / 'R&D 100% caf\u00e9 !x^' / 'LovelessVein'
    with zipfile.ZipFile(io.BytesIO(release(update.VERSION, **{'old-help.txt': 'gone in the new one'}))) as z:
        z.extractall(t.parent)
    (t / 'data-root.txt').write_text('D:\\x')
    (t / 'nexus-testing.txt').write_text('')
    (t / 'my notes.txt').write_text('mine')
    extra = t / ('_internal-' + update.VERSION) / 'manifests' / 'curated.json'
    extra.parent.mkdir()
    extra.write_text('by hand')
    return str(t)


def tree(folder):
    return {os.path.relpath(os.path.join(d, f), folder).replace('\\', '/'): open(os.path.join(d, f), 'rb').read() for d, _, fs in os.walk(folder) for f in fs}


# ------------------------------------------------------------------ off
def test_off_unless_switched_on_and_built_with_a_key(tmp_path, monkeypatch, signer):
    from vmm import SELF_UPDATE
    assert SELF_UPDATE is False                               # changes only with a release that is meant to update itself
    asked = []
    assert update.keys() == []
    with pytest.raises(update.UpdateError):
        update.check(lambda *a: asked.append(a))
    monkeypatch.setattr(update, 'own_folder', lambda: str(tmp_path))
    monkeypatch.setattr(update, 'SELF_UPDATE', True)
    assert update.keys() == []                                # switched on, but no key built in
    (tmp_path / 'update-keys.json').write_text(json.dumps({'keys': [signer.public, 'junk', None]}))
    assert update.keys() == [signer.public]
    monkeypatch.setattr(update, 'SELF_UPDATE', False)
    assert update.keys() == [] and not asked


# ------------------------------------------------------------------ whose is it
def test_a_known_signature_is_accepted():
    """Pinned: a change to the format on either side breaks copies that are out there."""
    from vmm.engine import signing
    key = ('60fed4ba255a9d31c961eb74c6356d68c049b8923b61fa6ce669622e60f29fb67903fe1008b8bc99a41ae9e95628bc64f2f1b20c2d7e9f5177a3c294d4462299')
    sig = bytes.fromhex('efd48b2aacb6a8fd1140dd9cd45e81d69d2c877b56aaf991c34d0ea84eaf3716f7cb1c942d657c41d436c7a1b6e29f65f3e900dbb9aff4064dc4ab2f843acda8')
    assert signing().check(key, b'sample', sig)               # RFC 6979, A.2.5: P-256 with SHA-256
    assert not signing().check(key, b'Sample', sig) and signing().PREFIX == b'loveless-update-1\n'


def test_only_our_signature_our_program_and_a_higher_version(signer):
    blob, ok = release(), [signer.public]
    d = update.read_info(signed(signer, blob), ok)
    assert d['version'] == NEW and d['size'] == len(blob) and d['notes'] == ['Faster']
    assert update.read_info(signed(signer, blob, version=update.VERSION), ok) is None
    assert update.read_info(signed(signer, blob, version='0.5.9'), ok) is None                  # an old one, signed by us, sent again
    other = signer.new_key()
    changed = json.loads(signed(signer, blob))
    changed['signed'] = changed['signed'].replace(NEW, '9.1.1')
    bad = [signed(signer, blob, key=other), json.dumps(changed).encode(), b'', b'<html>', b'[' * 60000, json.dumps({'signed': '{}'}).encode(), signed(signer, blob)[:-9],
           signed(signer, blob, program='loveless-mod-console'), signed(signer, blob, program=None), signed(signer, blob, format=2)]
    bad += [signed(signer, blob, version=v) for v in ('9.1', '9.1.0-beta', '../9.1.0', 9, None, '\u0669.1.0', '9.1.0\n')]
    bad += [signed(signer, blob, file=f) for f in ('LovelessVein-9.1.1.zip', '..\\x.zip', 'http://x/LovelessVein-9.1.0.zip', None)]
    bad += [signed(signer, blob, size=s) for s in (0, -1, 10 ** 12, '5', True, 1.5, None)] + [signed(signer, blob, sha256=h) for h in ('', 'A' * 64, None)]
    for n, raw in enumerate(bad):
        with pytest.raises(update.UpdateError):
            assert update.read_info(raw, ok) is None and n < 0
    with pytest.raises(update.UpdateError):
        update.read_info(signed(signer, blob), [])


def test_check_reads_a_small_file_from_our_page_only(signer, monkeypatch):
    monkeypatch.setattr(update, 'keys', lambda: [signer.public])
    web = Web(signed(signer, release()))
    assert update.check(web)['version'] == NEW
    assert web.asked == [('https://github.com/Loveless-Gaming/loveless-vein-manager/releases/latest/download/update.json', 0)]
    for w in (Web(b'x' * 200000), Web(b'')):
        with pytest.raises(update.UpdateError):
            update.check(w)
    w = Web(b'')
    w.breaks = [urllib.error.URLError('off')]
    with pytest.raises(update.UpdateError, match='no connection'):
        update.check(w)
    with pytest.raises(update.UpdateError):
        update._open('http://github.com/x')
    with pytest.raises(update.UpdateError):
        update._Redirect().redirect_request(None, None, 302, '', {}, 'http://elsewhere/x')


# ------------------------------------------------------------------ download
def test_download_pauses_goes_on_and_survives_a_broken_line(data, info):
    blob = release(**{'_internal-9.1.0/big.bin': os.urandom(900000)})
    d, web = info(blob), Web(blob)
    with pytest.raises(update.Stopped):
        update.download(data, d, lambda done, whole: done < 300000, web)
    have = update.part_size(data, d)
    assert 0 < have < len(blob)
    web.breaks = [5, ConnectionResetError('gone'), http.client.IncompleteRead(b'')]
    p = update.download(data, d, opener=web, sleep=lambda s: None)
    assert open(p, 'rb').read() == blob and web.asked[1][1] == have and web.asked[-1][1] >= have
    n = len(web.asked)
    assert update.download(data, d, opener=web) == p and len(web.asked) == n                    # there already
    open(p, 'ab').write(b'x')
    assert open(update.download(data, d, opener=web), 'rb').read() == blob                      # changed on disk: fetched again


def test_download_starts_over_when_it_must(data, info):
    blob = release(**{'_internal-9.1.0/big.bin': os.urandom(600000)})
    d = info(blob)
    os.makedirs(update.folder(data))
    part = update.zip_path(data, d) + '.part'
    for web in (Web(blob), Web(blob, ranges=False)):          # pieces of something else; a server that only sends the whole file
        open(part, 'wb').write(b'wrong' * 100)
        p = update.download(data, d, opener=web)
        assert open(p, 'rb').read() == blob
        os.remove(p)


@pytest.mark.parametrize('make', [lambda b: b[:-1] + b'?', lambda b: b + b'more', lambda b: b'<html>login</html>'])
def test_a_swapped_download_is_thrown_away(data, info, make):
    blob = release()
    d = info(blob)
    with pytest.raises(update.UpdateError):
        update.download(data, d, opener=Web(make(blob)), sleep=lambda s: None)
    assert not os.path.exists(update.zip_path(data, d))


def test_download_gives_up_at_once_when_the_file_is_not_there(data, info):
    web = Web(b'')
    web.breaks = [urllib.error.HTTPError('u', 404, 'no', {}, None)]
    with pytest.raises(update.UpdateError, match='404'):
        update.download(data, info(release()), opener=web)
    assert len(web.asked) == 1


def test_old_downloads_go(data, info):
    os.makedirs(update.folder(data))
    for n in ('LovelessVein-9.0.0.zip', 'LovelessVein-9.0.0.zip.part', 'state.json', 'mine.zip'):
        open(data.file('update', n), 'w').close()
    blob = release()
    update.download(data, info(blob), opener=Web(blob))
    assert sorted(os.listdir(update.folder(data))) == ['LovelessVein-9.1.0.zip', 'mine.zip', 'state.json']


# ------------------------------------------------------------------ ready
def got(data, info, blob):
    d = info(blob)
    update.download(data, d, opener=Web(blob))
    return d


def test_prepare_changes_nothing_that_is_there(data, info, program):
    before, d = tree(program), got(data, info, release())
    assert not update.is_ready(program, d)
    update.prepare(data, d, program)
    after = tree(program)
    assert {k: after[k] for k in before} == before and update.is_ready(program, d)
    assert set(after) - set(before) == {'LovelessVein-update.exe', '_internal-9.1.0/base.dll', '_internal-9.1.0/assets/a.png', '_internal-9.1.0/files.json'}
    open(os.path.join(program, '_internal-9.1.0', 'base.dll'), 'ab').write(b'x')
    assert not update.is_ready(program, d)                    # damaged since: made again
    update.prepare(data, d, program)
    assert tree(program) == after


def test_a_half_made_folder_is_not_ready(data, info, program):
    d = got(data, info, release())
    with pytest.raises(update.Stopped):
        update.prepare(data, d, program, lambda done, whole: done < 20)
    assert not update.is_ready(program, d)
    update.prepare(data, d, program)
    assert update.is_ready(program, d)


C = '_internal-9.1.0/'
GOOD = {'LovelessVein.exe': b'x', C + 'a': b'a'}
ODD = [pack(dict(GOOD, **{n: b'x'})) for n in ('../evil.exe', C + '../../evil', 'C:/evil', '/evil', C + 'a:stream', C + 'x. ', C + 'A', C + 'b//c', C + 'q\x01')]
ODD += [pack({C + 'a': b'a'}), pack(GOOD, top='Other/'), pack(GOOD, version='9.2.0'), pack(GOOD, listed={'LovelessVein.exe': [1, 'a' * 64]}), pack(GOOD, listed=[]), b'no zip']


@pytest.mark.parametrize('n', range(len(ODD)))
def test_odd_zips_change_nothing(data, info, program, tmp_path, n):
    d, before = got(data, info, ODD[n]), tree(tmp_path / program)
    with pytest.raises(update.UpdateError):
        update.prepare(data, d, program)
    assert tree(program) == before and not [f for f in tree(tmp_path) if 'evil' in f]


def test_no_room_and_no_rights(data, info, program, monkeypatch):
    d, before = got(data, info, release()), tree(program)
    with monkeypatch.context() as m:
        m.setattr(update, 'can_write', lambda t: False)
        with pytest.raises(update.UpdateError, match='may not write'):
            update.prepare(data, d, program)
    monkeypatch.setattr(update.shutil, 'disk_usage', lambda p: type('U', (), {'free': 1000})())
    with pytest.raises(update.UpdateError, match='room'):
        update.prepare(data, d, program)
    assert tree(program) == before


# ------------------------------------------------------------------ swap
class Prog:
    """A started program: code None = runs on."""
    def __init__(self, code=None):
        self.code, self.ended = code, False

    def poll(self):
        return self.code

    def terminate(self):
        self.ended, self.code = True, 1

    def wait(self, _t):
        return self.code


@pytest.fixture
def ready(data, info, program):
    d = got(data, info, release())
    update.prepare(data, d, program)
    return d


def helper_says_ready(data, log):
    def start(exe, *args):
        log.append((os.path.basename(exe),) + args)
        open(update._mark(data, 'ready'), 'w').close()
        return Prog()
    return start


def swap(data, program, d, monkeypatch, second, gone=True, up_wait=.5):
    """The whole way: the old window's part, then the helper's. second: what starting the new version does."""
    log = []
    update.begin(data, d, program, ['--data', data.root], start=helper_says_ready(data, log))
    old = update.VERSION
    monkeypatch.setattr(update, 'VERSION', NEW)

    def start(exe, *args):
        log.append((os.path.basename(exe), open(exe, 'rb').read().decode()) + args)
        return second() if len(log) == 2 else Prog()
    res = update.finish(data, 1, program, start=start, waiter=lambda pid, s: lambda: gone, up_wait=up_wait)
    return res, log, old


def test_the_whole_way(data, program, ready, monkeypatch):
    before = tree(program)
    def comes_up():
        assert update.outcome(data, program)['result'] == 'done'
        return Prog()
    res, log, old = swap(data, program, ready, monkeypatch, comes_up)
    assert res == 'done' and log[0][:2] == ('LovelessVein-update.exe', '--finish-update')
    assert log[1] == ('LovelessVein.exe', 'exe 9.1.0', '--data', data.root)
    monkeypatch.setattr('vmm.install.reg_get', lambda *a: None)
    assert update.clean(data, program)
    after, keep = tree(program), ('data-root.txt', 'nexus-testing.txt', 'my notes.txt')
    assert {k: after[k] for k in keep} == {k: before[k] for k in keep}
    assert set(after) == set(keep) | {'LovelessVein.exe', 'README.txt', 'licences/Qt.txt', '_internal-9.1.0/base.dll', '_internal-9.1.0/assets/a.png',
                                     '_internal-9.1.0/files.json', '_internal-9.1.0/manifests/curated.json'}
    assert after['README.txt'] == b'read 9.1.0' and after['_internal-9.1.0/manifests/curated.json'] == b'by hand'
    assert os.listdir(update.folder(data)) == ['state.json'] and update.outcome(data, program) is None


@pytest.mark.parametrize('how', ['crash', 'hang', 'cannot start'])
def test_a_new_version_that_does_not_start_gives_the_old_one_back(data, program, ready, monkeypatch, how):
    p = Prog({'crash': 1}.get(how))
    def second():
        if how == 'cannot start':
            raise OSError('blocked')
        return p
    res, log, old = swap(data, program, ready, monkeypatch, second)
    assert res == 'back' and log[-1][:2] == ('LovelessVein.exe', 'exe ' + old) and p.ended == (how == 'hang')
    monkeypatch.setattr(update, 'VERSION', old)
    o = update.outcome(data, program)
    assert (o['result'], o['to']) == ('back', NEW) and update.outcome(data, program) is None
    update.tidy(program)
    assert not [n for n in tree(program) if '9.1.0' in n or 'update' in n or 'old.exe' in n]
    assert tree(program)['_internal-%s/manifests/curated.json' % old] == b'by hand'


def test_closed_again_at_once_is_not_a_failure(data, program, ready, monkeypatch):
    assert swap(data, program, ready, monkeypatch, lambda: Prog(0))[0] == 'done'


def test_a_file_in_use_leaves_the_old_version(data, program, ready, monkeypatch):
    monkeypatch.setattr(update, 'LOCK_WAIT', .5)
    before = open(os.path.join(program, 'LovelessVein.exe'), 'rb')                              # an open file cannot be replaced
    res, log, old = swap(data, program, ready, monkeypatch, Prog)
    before.close()
    assert res == 'kept' and log[-1][:2] == ('LovelessVein.exe', 'exe ' + old)
    monkeypatch.setattr(update, 'VERSION', old)
    assert 'another window' in update.outcome(data, program)['why']
    assert not os.path.exists(os.path.join(program, 'LovelessVein.exe.tmp')) and not os.path.exists(os.path.join(program, 'LovelessVein-old.exe'))


def test_an_old_window_that_stays_open_stops_the_swap(data, program, ready, monkeypatch):
    res, log, old = swap(data, program, ready, monkeypatch, Prog, gone=False)
    assert res == 'kept' and len(log) == 1 and open(os.path.join(program, 'LovelessVein.exe')).read() == 'exe ' + old


@pytest.mark.parametrize('proc', [Prog(1), Prog(), OSError('blocked by a virus scanner')])
def test_a_helper_that_does_not_run_here_changes_nothing(data, program, ready, proc):
    def start(*a):
        if isinstance(proc, OSError):
            raise proc
        return proc
    exe = open(os.path.join(program, 'LovelessVein.exe')).read()
    with pytest.raises(update.DoesNotRun, match='nothing was changed'):
        update.begin(data, ready, program, start=start, wait=.3)
    assert open(os.path.join(program, 'LovelessVein.exe')).read() == exe and update.outcome(data, program) is None
    assert proc.__class__ is OSError or proc.code == 1


def test_the_helper_only_acts_on_a_swap_that_was_begun(data, program, ready, monkeypatch):
    exe = open(os.path.join(program, 'LovelessVein.exe')).read()
    monkeypatch.setattr(update, 'VERSION', NEW)
    started = []
    assert update.finish(data, 1, program, start=lambda *a: started.append(a)) == 'kept'
    update._set_state(data, step='begin', to=NEW, target='C:\\elsewhere')
    assert update.finish(data, 1, program, start=lambda *a: started.append(a)) == 'kept'
    assert not started and open(os.path.join(program, 'LovelessVein.exe')).read() == exe


def test_clean_waits_for_files_in_use_and_can_go_on(data, program, ready, monkeypatch):
    swap(data, program, ready, monkeypatch, lambda: update.outcome(data, program) and Prog())
    monkeypatch.setattr('vmm.install.reg_get', lambda *a: None)
    with open(os.path.join(program, 'LovelessVein-old.exe'), 'rb'):
        assert not update.clean(data, program, wait=0)
    assert update.outcome(data, program)['result'] == 'clean'                                   # told once, tidied until it is done
    assert update.clean(data, program, wait=0) and update.outcome(data, program) is None


def test_the_installed_copy_shows_the_new_number(data, monkeypatch):
    from vmm import install
    reg = {'InstallLocation': 'C:\\P\\LovelessVein', 'DisplayVersion': '0.1.0'}
    monkeypatch.setattr(install, 'reg_get', lambda path, name='': reg.get(name))
    monkeypatch.setattr(install, 'reg_set', lambda path, values: reg.update(values))
    install.note_version(data, 'D:\\other')
    assert reg['DisplayVersion'] == '0.1.0'
    install.note_version(data, 'c:\\p\\lovelessvein')
    assert reg['DisplayVersion'] == install.VERSION and 'InstallLocation' in reg
