# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
r"""The manager updates itself: look, download, get ready, swap, and back if the new version does not start.

Off unless SELF_UPDATE is True AND the build holds update-keys.json. Other builds, the one for Nexus Mods and any made
with tools/build_program.py among them, are made without this module.

Look      <releases>/latest/download/update.json, signed with our key (loveless_console.core.signing). Only a higher version counts, and
          every address is made here, never taken from the answer.
Download  the zip into <data>\update; it can stop and go on. Its size and SHA-256 come from the signed text.
Ready     each version keeps its files in its own folder, _internal-<version>, so the new ones are put beside the old ones while the old
          program runs. Its program file goes in as LovelessVein-update.exe.
Swap      LovelessVein-update.exe --finish-update proves that it runs here before the old window closes. Then it replaces LovelessVein.exe,
          the only step that changes anything, starts it, and waits for its word. No word: the old LovelessVein.exe comes back.

Only files named in a version's own files.json are ever removed. Everything else in the program folder is the user's.
"""
import ctypes, hashlib, http.client, io, json, os, re, shutil, subprocess, sys, time, urllib.error, urllib.request, zipfile

from . import APP_ID, REPO, SELF_UPDATE, VERSION
from .core import load_json, save_json, sha256_file

PROGRAM = 'loveless-vein-manager'
BASE = REPO + '/releases'
SCHEMES = ('https',)
KEYS, FILES = 'update-keys.json', 'files.json'
INFO_LIMIT, ZIP_LIMIT, OPEN_LIMIT = 64 << 10, 300 << 20, 2 << 30
TRIES, WAITS = 4, (2, 6, 15)
READY_WAIT, EXIT_WAIT, UP_WAIT, LOCK_WAIT = 60, 180, 60, 8
EXE, NEW_EXE, OLD_EXE = APP_ID + '.exe', APP_ID + '-update.exe', APP_ID + '-old.exe'
VERSION_RX = r'\d{1,4}\.\d{1,4}\.\d{1,4}'


class UpdateError(ValueError):
    """Something the user can read."""


class DoesNotRun(UpdateError):
    """The new version's program file does not work on this PC."""


class Stopped(UpdateError):
    """The user paused or cancelled."""


# ------------------------------------------------------------------ on or off
def own_folder():
    """Where this version's own files are (PyInstaller's folder; the source tree in a checkout)."""
    return getattr(sys, '_MEIPASS', os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def keys():
    """The public keys this copy trusts. Empty: it does not update itself, and nothing here may go online."""
    if not SELF_UPDATE:
        return []
    d = load_json(os.path.join(own_folder(), KEYS), None)
    return [k for k in (d.get('keys') if isinstance(d, dict) else None) or [] if re.fullmatch(r'[0-9a-f]{128}', str(k))]


def as_tuple(v):
    return tuple(int(x) for x in v.split('.'))


def contents(version):
    return '_internal-' + version


# ------------------------------------------------------------------ look
class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.request.urlsplit(newurl).scheme not in SCHEMES:
            raise UpdateError('The download was sent to an address that is not secure.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url, start=0, timeout=20):
    if urllib.request.urlsplit(url).scheme not in SCHEMES:
        raise UpdateError('That address is not secure.')
    h = {'User-Agent': '%s/%s' % (APP_ID, VERSION)}
    if start:
        h['Range'] = 'bytes=%d-' % start
    return urllib.request.build_opener(_Redirect).open(urllib.request.Request(url, headers=h), timeout=timeout)


def read_info(raw, trusted, have=VERSION):
    """The content of an update.json. -> dict, or None when it is not newer. UpdateError when it is not ours or makes no sense."""
    from .engine import signing
    try:
        d = signing().open_signed(raw, trusted)
    except (ValueError, RecursionError) as e:
        raise UpdateError('The update information cannot be trusted (%s). Nothing was changed.' % (e if isinstance(e, ValueError) else 'damaged')) from None
    if d.get('program') != PROGRAM:
        raise UpdateError('The update information is for another program. Nothing was changed.')
    v = d.get('version')
    if d.get('format') != 1 or type(v) is not str or not re.fullmatch(VERSION_RX, v, re.A):
        raise UpdateError('This version cannot read the update information. Get the newest version from the website.')
    if as_tuple(v) <= as_tuple(have):
        return None
    if (d.get('file') != '%s-%s.zip' % (APP_ID, v) or type(d.get('size')) is not int or not 0 < d['size'] <= ZIP_LIMIT
            or not re.fullmatch(r'[0-9a-f]{64}', str(d.get('sha256')))):
        raise UpdateError('The update information is incomplete. Nothing was changed.')
    notes = d['notes'] if isinstance(d.get('notes'), list) else []
    notes = [''.join(c for c in n if c.isprintable())[:160].strip() for n in notes[:5] if isinstance(n, str)]
    return {'version': v, 'file': d['file'], 'size': d['size'], 'sha256': d['sha256'], 'notes': [n for n in notes if n]}


def check(opener=_open):
    """Ask for the newest version. -> dict or None (this one is the newest)."""
    trusted = keys()
    if not trusted:
        raise UpdateError('This copy does not update itself.')
    try:
        with opener(BASE + '/latest/download/update.json') as r:
            raw = r.read(INFO_LIMIT + 1)
    except (OSError, http.client.HTTPException) as e:
        raise UpdateError('Could not ask for the newest version (%s).' % _why(e)) from None
    if len(raw) > INFO_LIMIT:
        raise UpdateError('The update information is too big to be ours. Nothing was changed.')
    return read_info(raw, trusted)


def _why(e):
    if isinstance(e, urllib.error.HTTPError):
        return 'GitHub answered %d' % e.code
    return 'no connection' if isinstance(e, urllib.error.URLError) else str(e) or type(e).__name__


# ------------------------------------------------------------------ download
def folder(data):
    return data.file('update')


def zip_path(data, info):
    return os.path.join(folder(data), info['file'])


def part_size(data, info):
    p = zip_path(data, info) + '.part'
    return os.path.getsize(p) if os.path.isfile(p) else 0


def forget(data, info=None):
    """Throw the downloads away; with info, only those of other versions."""
    d = folder(data)
    for n in os.listdir(d) if os.path.isdir(d) else []:
        if re.fullmatch(r'%s-%s\.zip(\.part)?' % (APP_ID, VERSION_RX), n) and not (info and n.startswith(info['file'])):
            _remove(os.path.join(d, n))


def download(data, info, progress=lambda done, total: True, opener=_open, sleep=time.sleep):
    """Fetch the zip, going on where an earlier try stopped. progress(done, total) returning False stops it and keeps what is there."""
    os.makedirs(folder(data), exist_ok=True)
    path, want = zip_path(data, info), info['size']
    part = path + '.part'
    if os.path.isfile(path) and os.path.getsize(path) == want and sha256_file(path) == info['sha256']:
        return path
    forget(data, info)
    if want > shutil.disk_usage(folder(data)).free:
        raise UpdateError('Not enough room for the update on the drive of the data folder.')
    tries, again = 0, True
    while True:
        try:
            joined = _fetch(info, part, progress, opener)
        except (OSError, http.client.HTTPException) as e:
            tries += 1
            if isinstance(e, urllib.error.HTTPError) and e.code < 500 or tries >= TRIES:
                raise UpdateError('The update could not be downloaded (%s). "Try again" goes on from here.' % _why(e)) from None
            for _ in range(WAITS[min(tries, len(WAITS)) - 1] * 4):
                if progress(part_size(data, info), want) is False:
                    raise Stopped('Download stopped.') from None
                sleep(.25)
            continue
        if sha256_file(part) == info['sha256']:
            os.replace(part, path)
            return path
        os.remove(part)                                       # the pieces do not belong together: once more from the start
        if not joined or not again:
            raise UpdateError('The download is not the file we signed: thrown away. Nothing was changed.')
        again = False


def _fetch(info, part, progress, opener):
    """One connection. -> True when it went on from an earlier piece."""
    want, done = info['size'], os.path.getsize(part) if os.path.isfile(part) else 0
    if done == want:
        return True
    if done > want:
        done = 0
    with opener('%s/download/v%s/%s' % (BASE, info['version'], info['file']), done) as r:
        m = re.match(r'bytes (\d+)-', r.headers.get('Content-Range') or '')
        if done and not (r.status == 206 and m and int(m[1]) == done):
            done = 0                                          # the server sends all of it
        joined = done > 0
        with open(part, 'ab' if joined else 'wb') as fh:
            while b := r.read(1 << 18):
                done += len(b)
                if done > want:
                    fh.close()
                    os.remove(part)
                    raise UpdateError('The download is bigger than it should be: thrown away. Nothing was changed.')
                fh.write(b)
                if progress(done, want) is False:
                    raise Stopped('Download stopped.')
    if done < want:
        raise http.client.IncompleteRead(b'', want - done)
    return joined


# ------------------------------------------------------------------ ready: the new files beside the old ones
def can_write(target):
    p = os.path.join(target, '.update-test-%d' % os.getpid())
    try:
        with open(p, 'xb'):
            pass
        os.remove(p)
        return True
    except OSError:
        return False


def _remove(p, wait=0):
    """-> True when the file is gone."""
    end = time.monotonic() + wait
    while True:
        try:
            os.remove(p)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            if time.monotonic() >= end:
                return False
            time.sleep(.5)


def _safe(name):
    """A relative path that stays where it is put, on Windows too."""
    return not re.search(r'[\\:*?"<>|\x00-\x1f]', name) and all(p and p.strip('. ') and p == p.rstrip('. ') for p in name.split('/'))


def _list(raw):
    """A files.json: {relative path: [size, sha256]}."""
    d = json.loads(raw)
    files = d['files']
    if not all(_safe(n) and type(s) is int and re.fullmatch(r'[0-9a-f]{64}', h) for n, (s, h) in files.items()):
        raise ValueError('bad list')
    return d['version'], files


def own_list(target, version):
    """The files of a version in this program folder. {} when it has no list."""
    try:
        with open(os.path.join(target, contents(version), FILES), encoding='utf-8') as fh:
            v, files = _list(fh.read())
        return files if v == version else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _write(path, stream, size=None, sha=None):
    """Copy to disk for good, and check what was written."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    h, n = hashlib.sha256(), 0
    with open(path, 'wb') as fh:
        while b := stream.read(1 << 20):
            h.update(b)
            n += len(b)
            fh.write(b)
        fh.flush()
        os.fsync(fh.fileno())
    if size is not None and (n != size or h.hexdigest() != sha):
        raise UpdateError('A file in the update is damaged (%s). Nothing was changed.' % os.path.basename(path))


def _where(target, version, name):
    """Where a file of the new version waits. None: beside the program, it is written once the new version runs."""
    if name == EXE:
        return os.path.join(target, NEW_EXE)
    return os.path.join(target, *name.split('/')) if name.startswith(contents(version) + '/') else None


def _opened(fh, info):
    """The checked zip. -> (ZipFile, {name in the program folder: ZipInfo}, files.json bytes, list)"""
    if hashlib.file_digest(fh, 'sha256').hexdigest() != info['sha256']:
        raise UpdateError('The downloaded update has changed since it was checked. Nothing was changed.')
    v, top = info['version'], APP_ID + '/'
    try:
        z = zipfile.ZipFile(fh)
        names = {i.filename[len(top):]: i for i in z.infolist() if not i.is_dir()}
        inside = contents(v) + '/' + FILES
        if any(not i.filename.startswith(top) for i in z.infolist()) or z.getinfo(top + inside).file_size > 4 << 20:
            raise ValueError
        raw = z.read(names.pop(inside))
        have, files = _list(raw.decode('utf-8'))
        if (have != v or set(names) != set(files) or EXE not in files or len({n.lower() for n in files}) != len(files)
                or sum(s for s, _ in files.values()) > OPEN_LIMIT or any(names[n].file_size != files[n][0] for n in files)):
            raise ValueError
        return z, names, raw, files
    except (ValueError, KeyError, TypeError, AttributeError, zipfile.BadZipFile):
        raise UpdateError('The update is not packed the way it should be. Nothing was changed.') from None


def prepare(data, info, target, progress=lambda done, total: True):
    """Put the new version's files beside the running ones. Changes nothing the running version uses."""
    if is_ready(target, info):
        return
    if not can_write(target):
        raise UpdateError('The manager may not write in its own folder (%s). Get the new version from the website instead.' % target)
    v = info['version']
    tidy(target)
    with open(zip_path(data, info), 'rb') as fh:
        z, names, raw, files = _opened(fh, info)
        whole = sum(s for s, _ in files.values())
        if whole + (64 << 20) > shutil.disk_usage(target).free:
            raise UpdateError('Not enough room: the update needs about %d MB on the drive of the program.' % ((whole >> 20) + 64))
        done = 0
        for n, (size, sha) in files.items():
            if p := _where(target, v, n):
                with z.open(names[n]) as src:
                    _write(p, src, size, sha)
            done += size
            if progress(done, whole) is False:
                raise Stopped('Stopped.')
        _write(os.path.join(target, contents(v), FILES), io.BytesIO(raw))      # last: a folder without it is not finished


def is_ready(target, info):
    """Is everything of this version in place and whole?"""
    files = own_list(target, info['version'])
    if not files:
        return False
    try:
        return all(os.path.getsize(p) == s and sha256_file(p) == h for n, (s, h) in files.items() if (p := _where(target, info['version'], n)))
    except OSError:
        return False


def tidy(target, wait=0):
    """Remove what was made ready but is not in use: the folders of higher versions. wait: the helper may still be ending."""
    if not _remove(os.path.join(target, NEW_EXE), wait):
        raise UpdateError('The files of an earlier try are still in use. Try again in a moment.')
    for n in os.listdir(target):
        if re.fullmatch(r'_internal-' + VERSION_RX, n) and as_tuple(n[10:]) > as_tuple(VERSION):
            shutil.rmtree(os.path.join(target, n), ignore_errors=True)


def carry_over(target, old, new):
    """Files in the old version's folder that did not come with it (put there by hand) go along."""
    src, dst = os.path.join(target, contents(old)), os.path.join(target, contents(new))
    ours, theirs = own_list(target, old), own_list(target, new)
    if not ours:
        raise UpdateError('The list of this version\'s own files is missing. Get the new version from the website instead.')
    for d, _, files in os.walk(src):
        for f in files:
            p = os.path.join(d, f)
            rel = os.path.relpath(p, src).replace('\\', '/')
            name = contents(old) + '/' + rel
            if rel != FILES and name not in ours and contents(new) + '/' + rel not in theirs:
                with open(p, 'rb') as fh:
                    _write(os.path.join(dst, *rel.split('/')), fh)


# ------------------------------------------------------------------ swap
def _state(data):
    d = load_json(os.path.join(folder(data), 'state.json'), None)
    return d if isinstance(d, dict) else {}


def _set_state(data, **kw):
    save_json(os.path.join(folder(data), 'state.json'), dict(_state(data), **kw))


def _mark(data, name):
    return os.path.join(folder(data), name + '.mark')


def _start(exe, *args):
    """Start a program of ours that owes nothing to this one (its folder, its DLL search path)."""
    if hasattr(ctypes, 'windll'):
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    return subprocess.Popen([exe, *args], cwd=os.path.dirname(exe), close_fds=True, env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT='1'))


def _end(proc):
    """Stop a program that we started ourselves."""
    try:
        proc.terminate()
        proc.wait(10)
    except (OSError, subprocess.TimeoutExpired):
        pass


def begin(data, info, target, args=(), start=_start, wait=READY_WAIT):
    """The old program's part: start the new one's helper and wait until it says that it runs here. After this the window has to close."""
    if not is_ready(target, info):
        raise UpdateError('The new files are not complete any more. Look for the update again.')
    carry_over(target, VERSION, info['version'])
    for n in ('ready', 'up'):
        if not _remove(_mark(data, n), 2):
            raise UpdateError('A file in the data folder is in use. Try again in a moment.')
    _set_state(data, **{'from': VERSION, 'to': info['version'], 'target': target, 'args': list(args), 'step': 'begin', 'why': ''})
    why = 'did not answer'
    try:
        proc = start(os.path.join(target, NEW_EXE), '--finish-update', '--data', data.root, '--pid', str(os.getpid()))
        end = time.monotonic() + wait
        while time.monotonic() < end:
            if os.path.isfile(_mark(data, 'ready')):
                return proc
            if proc.poll() is not None:
                why = 'ended at once'
                break
            time.sleep(.1)
        _end(proc)
    except OSError:
        why = 'Windows could not run it'
    _set_state(data, step='')
    raise DoesNotRun('Version %s does not start on this PC (%s), so nothing was changed. You keep version %s.' % (info['version'], why, VERSION))


def _wait_for(pid, seconds):
    """Wait until a process has ended. -> function() -> True when it has. Opened now, so the number cannot pass to another program."""
    from ctypes import wintypes
    k = ctypes.WinDLL('kernel32')
    k.OpenProcess.restype, k.OpenProcess.argtypes = wintypes.HANDLE, [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    h = k.OpenProcess(0x00100000, False, pid)
    return lambda: not h or k.WaitForSingleObject(h, int(seconds * 1000)) == 0


def _replace(new, exe):
    end = time.monotonic() + LOCK_WAIT
    while True:
        try:
            os.replace(new, exe)
            return
        except OSError:
            if time.monotonic() >= end:
                raise
            time.sleep(.25)


def _copy(src, dst):
    with open(src, 'rb') as fh:
        _write(dst, fh)


def finish(data, pid, target, start=_start, waiter=_wait_for, up_wait=UP_WAIT):
    """The helper's part, run by the new version's program file. -> 'done' | 'kept' (nothing changed) | 'back' (the old one is back)"""
    st = _state(data)
    exe, old = os.path.join(target, EXE), os.path.join(target, OLD_EXE)
    if st.get('step') != 'begin' or st.get('to') != VERSION or os.path.normcase(st.get('target') or '') != os.path.normcase(target):
        return 'kept'
    gone = waiter(pid, EXIT_WAIT)
    with open(_mark(data, 'ready'), 'w'):
        pass
    if not gone():
        _set_state(data, step='kept', why='the old window did not close')
        return 'kept'
    args, temp = st.get('args') or [], exe + '.tmp'
    try:
        _copy(exe, old)
        _copy(os.path.join(target, NEW_EXE), temp)
        _set_state(data, step='swap')
        _replace(temp, exe)
    except OSError:
        _remove(temp)
        _remove(old)
        _set_state(data, step='kept', why='another window of the manager or a virus scanner was using LovelessVein.exe')
        start(exe, *args)
        return 'kept'
    try:
        proc = start(exe, *args)
        end = time.monotonic() + up_wait
        while time.monotonic() < end:
            if os.path.isfile(_mark(data, 'up')):
                return 'done'
            code = proc.poll()
            if code == 0:                                     # closed again by the user before it could say so
                return 'done'
            if code is not None:
                break
            time.sleep(.1)
        else:
            _end(proc)
    except OSError:
        pass
    _replace(old, exe)
    _set_state(data, step='back', why='it did not start')
    start(exe, *args)
    return 'back'


def helper(data, pid):
    """LovelessVein-update.exe --finish-update. The window's modules are loaded first: if that fails, the old version stays and says so."""
    try:
        from . import gui                                     # noqa: F401
    except Exception:                                         # noqa: BLE001
        return 'kept'
    return finish(data, pid, os.path.dirname(sys.executable))


# ------------------------------------------------------------------ after the restart
def outcome(data, target):
    """What a window asks when it starts. -> None, or {'result': 'done' | 'clean' | 'kept' | 'back', 'from', 'to', 'why'}; clean: told before, but
    old files are left. Tells the helper that we are up."""
    st = _state(data)
    if not st.get('step') or os.path.normcase(st.get('target') or '') != os.path.normcase(target):
        return None
    if VERSION == st.get('to'):
        with open(_mark(data, 'up'), 'w'):
            pass
        res = 'clean' if st['step'] == 'clean' else 'done'
    elif VERSION == st.get('from') and st['step'] in ('kept', 'back'):
        res = st['step']
    else:                                                     # it never came to a swap
        res = None
    _set_state(data, step='clean' if VERSION == st.get('to') else '')
    return {'result': res, 'from': st.get('from'), 'to': st.get('to'), 'why': st.get('why') or ''} if res else None


def clean(data, target, wait=30):
    """After a good swap: the files beside the program, then the old version's own files. Can run again if it was cut short."""
    st = _state(data)
    old, new = st.get('from'), st.get('to')
    if new != VERSION or not re.fullmatch(VERSION_RX, str(old)):
        return False
    before, now = own_list(target, old), own_list(target, new)
    try:
        info = {'version': new, 'file': '%s-%s.zip' % (APP_ID, new)}
        with zipfile.ZipFile(zip_path(data, info)) as z:
            for n, (size, sha) in now.items():
                if n != EXE and not _where(target, new, n):
                    p = os.path.join(target, *n.split('/'))
                    with z.open('%s/%s' % (APP_ID, n)) as src:
                        _write(p + '.tmp', src, size, sha)
                    os.replace(p + '.tmp', p)
    except (OSError, KeyError, UpdateError, zipfile.BadZipFile):
        pass                                                  # read-me and licence texts: the ones from before stay
    clear = [_remove(os.path.join(target, n), wait) for n in (NEW_EXE, OLD_EXE)]
    for n, (_, sha) in before.items():
        p = os.path.join(target, *n.split('/'))
        if n in now or not os.path.isfile(p):
            continue
        if n.startswith(contents(old) + '/') or sha256_file(p) == sha:
            clear.append(_remove(p))
    src = os.path.join(target, contents(old))
    if all(clear) and os.path.isdir(src):
        for d, _, files in os.walk(src, topdown=False):       # what went along to the new folder; anything else stays
            for f in files:
                p = os.path.join(d, f)
                twin = os.path.join(target, contents(new), os.path.relpath(p, src))
                if p == os.path.join(src, FILES) or os.path.isfile(twin) and sha256_file(twin) == sha256_file(p):
                    _remove(p)
            try:
                os.rmdir(d)
            except OSError:
                pass
    from .install import note_version
    note_version(data, target)
    if not all(clear):
        return False                                          # something is still in use: next start
    forget(data)
    for n in ('ready', 'up'):
        _remove(_mark(data, n))
    _set_state(data, step='')
    return True
