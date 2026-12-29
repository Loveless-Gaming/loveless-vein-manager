# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
r"""Install, uninstall and nxm:// handling, all inside LovelessVein.exe (no scripts shipped).

  LovelessVein.exe --install      copy the program folder to %LOCALAPPDATA%\Programs\LovelessVein, Start-menu and desktop
                                  shortcuts, an Apps & features entry (per user, no admin)
  LovelessVein.exe --uninstall    undo all of that; mods in the game are removed only if asked (--remove-mods)
  LovelessVein.exe --nxm <url>    nxm://vein/... links are queued for the manager; any other game's link goes to the
                                  handler that was registered before (Vortex), unchanged
  LovelessVein.exe --register-nxm / --unregister-nxm

Every registry value replaced is saved in data/install.json first and put back on uninstall.
"""
import hashlib, os, re, shutil, struct, subprocess, sys, time, urllib.parse

from . import APP_ID, APP_NAME, HOME, PUBLISHER, VERSION, NEXUS_DOMAIN
from .core import load_json, save_json, now_stamp
from . import keystore

UNINSTALL_KEY = r'Software\Microsoft\Windows\CurrentVersion\Uninstall\%s' % APP_ID
NXM_KEY = r'Software\Classes\nxm'
NXM_CMD = NXM_KEY + r'\shell\open\command'
CREATE_NO_WINDOW = 0x08000000


def default_dest():
    return os.path.join(os.environ.get('LOCALAPPDATA', ''), 'Programs', APP_ID)


def program_dir():
    """Folder holding the running exe (frozen) or the source tree (dev)."""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def exe_path(folder=None):
    return os.path.join(folder or program_dir(), APP_ID + '.exe')


# ------------------------------------------------------------------ .lnk writer (MS-SHLLINK, minimal)
def write_lnk(lnk, target, args='', workdir='', icon='', description=''):
    """A shell link with the target's ID list (from the shell, via SHParseDisplayName), LinkInfo (local path) and
    Unicode string data. No COM objects needed."""
    flags = 0x02 | 0x80                      # HasLinkInfo | IsUnicode
    idlist = _pidl_bytes(target)
    if idlist:
        flags |= 0x01                        # HasLinkTargetIDList
    strings = b''
    def sd(s):
        return struct.pack('<H', len(s)) + s.encode('utf-16-le')
    if description:
        flags |= 0x04
        strings += sd(description)
    if workdir:
        flags |= 0x10
        strings += sd(workdir)
    if args:
        flags |= 0x20
        strings += sd(args)
    if icon:
        flags |= 0x40
        strings += sd(icon)
    clsid = bytes.fromhex('0114020000000000c000000000000046')
    header = struct.pack('<I16sII', 0x4C, clsid, flags, 0x20) + b'\0' * 24 + struct.pack('<IiIHH', 0, 0, 1, 0, 0) + b'\0' * 8
    if len(header) != 0x4C:
        raise ValueError('bad shortcut header')
    volume = struct.pack('<IIII', 0x11, 3, 0, 0x10) + b'\0'
    base = target.encode('mbcs', 'replace') + b'\0'
    hdr_size = 0x1C
    vol_off = hdr_size
    base_off = vol_off + len(volume)
    suffix_off = base_off + len(base)
    body = volume + base + b'\0'
    info = struct.pack('<IIIIIII', hdr_size + len(body), hdr_size, 1, vol_off, base_off, 0, suffix_off) + body
    os.makedirs(os.path.dirname(lnk), exist_ok=True)
    idblock = struct.pack('<H', len(idlist)) + idlist if idlist else b''
    with open(lnk, 'wb') as fh:
        fh.write(header + idblock + info + strings + b'\0\0\0\0')


def _pidl_bytes(path):
    """The shell's absolute item ID list for an existing path, as bytes (with the 2-byte terminator), or b''."""
    try:
        import ctypes
        from ctypes import wintypes
        shell32, ole32 = ctypes.windll.shell32, ctypes.windll.ole32
        pidl = ctypes.c_void_p()
        shell32.SHParseDisplayName.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
                                               wintypes.ULONG, ctypes.c_void_p]
        if shell32.SHParseDisplayName(path, None, ctypes.byref(pidl), 0, None) != 0 or not pidl.value:
            return b''
        try:
            shell32.ILGetSize.argtypes = [ctypes.c_void_p]
            shell32.ILGetSize.restype = wintypes.UINT
            n = shell32.ILGetSize(pidl)
            return ctypes.string_at(pidl.value, n)
        finally:
            ole32.CoTaskMemFree(pidl)
    except (OSError, AttributeError):
        return b''


def shortcut_paths():
    appdata = os.environ.get('APPDATA', '')
    start = os.path.join(appdata, 'Microsoft', 'Windows', 'Start Menu', 'Programs', APP_NAME + '.lnk')
    desktop = os.path.join(os.environ.get('USERPROFILE', ''), 'Desktop', APP_NAME + '.lnk')
    return start, desktop


# ------------------------------------------------------------------ registry helpers (HKCU only)
def _reg():
    import winreg
    return winreg


def reg_get(path, name=''):
    w = _reg()
    try:
        with w.OpenKey(w.HKEY_CURRENT_USER, path) as k:
            return w.QueryValueEx(k, name)[0]
    except OSError:
        return None


def reg_set(path, values):
    w = _reg()
    with w.CreateKey(w.HKEY_CURRENT_USER, path) as k:
        for name, v in values.items():
            w.SetValueEx(k, name, 0, w.REG_DWORD if isinstance(v, int) else w.REG_SZ, v)


def reg_delete_tree(path):
    w = _reg()
    try:
        with w.OpenKey(w.HKEY_CURRENT_USER, path, 0, w.KEY_ALL_ACCESS) as k:
            while True:
                try:
                    sub = w.EnumKey(k, 0)
                except OSError:
                    break
                reg_delete_tree(path + '\\' + sub)
        w.DeleteKey(w.HKEY_CURRENT_USER, path)
    except FileNotFoundError:
        pass


# ------------------------------------------------------------------ install / uninstall
def _record(data):
    return load_json(data.file('install.json'), {}) or {}


def install(data, dest=None, src=None, desktop=True, register_nxm=False, log=print):
    src = src or program_dir()
    if not os.path.isfile(exe_path(src)):
        raise RuntimeError('no %s.exe in %s: install from the built program folder, not the source tree' % (APP_ID, src))
    dest = os.path.abspath(dest or default_dest())
    if os.path.normcase(src) != os.path.normcase(dest):
        if os.path.isdir(dest):
            shutil.rmtree(dest + '.old', ignore_errors=True)
            os.replace(dest, dest + '.old')
        shutil.copytree(src, dest)
        shutil.rmtree(dest + '.old', ignore_errors=True)
    with open(os.path.join(dest, 'data-root.txt'), 'w', encoding='utf-8') as fh:
        fh.write(data.root)                          # shortcuts, Apps & features and nxm all open this data folder
    exe = exe_path(dest)
    start, desk = shortcut_paths()
    write_lnk(start, exe, workdir=dest, icon=exe, description=APP_NAME)
    made = [start]
    if desktop:
        write_lnk(desk, exe, workdir=dest, icon=exe, description=APP_NAME)
        made.append(desk)
    size_kb = sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(dest) for f in fs) // 1024
    reg_set(UNINSTALL_KEY, {'DisplayName': APP_NAME, 'DisplayVersion': VERSION, 'Publisher': PUBLISHER,
                            'InstallLocation': dest, 'DisplayIcon': exe, 'UninstallString': '"%s" --uninstall' % exe,
                            'NoModify': 1, 'NoRepair': 1, 'EstimatedSize': size_kb, 'URLInfoAbout': HOME})
    rec = _record(data)
    rec.update({'dest': dest, 'shortcuts': made, 'installed': now_stamp(), 'version': VERSION})
    save_json(data.file('install.json'), rec)
    from .nexus import keyed_downloads
    if register_nxm and keyed_downloads():
        register_nxm_handler(data, exe)
    log('Installed to %s' % dest)
    return dest


def note_version(data, folder):
    """After an update: Apps & features shows the new number, if this folder is the installed copy."""
    if os.path.normcase(reg_get(UNINSTALL_KEY, 'InstallLocation') or '') == os.path.normcase(folder):
        reg_set(UNINSTALL_KEY, {'DisplayVersion': VERSION})
        save_json(data.file('install.json'), dict(_record(data), version=VERSION))


def uninstall(data, remove_mods=False, game=None, log=print):
    rec = _record(data)
    if remove_mods and game:
        from .deploy import Ledger, make_plan, apply
        led = Ledger(data, game)
        plan = make_plan(game, [], led, label='uninstall all')
        if not plan.empty:
            apply(plan, data, plan.hash())
            log('Removed %d managed file(s) from the game' % len(plan.ops))
    unregister_nxm_handler(data)
    keystore.delete()                                  # the Nexus key goes with the program
    for p in rec.get('shortcuts', []):
        try:
            os.remove(p)
        except OSError:
            pass
    reg_delete_tree(UNINSTALL_KEY)
    dest = rec.get('dest')
    rec.update({'uninstalled': now_stamp(), 'shortcuts': []})
    save_json(data.file('install.json'), rec)
    log('Uninstalled. Your data folder (backups, settings) is kept: %s' % data.root)
    if dest and os.path.isdir(dest):
        if getattr(sys, 'frozen', False) and os.path.normcase(program_dir()) == os.path.normcase(dest):
            return dest                              # the caller removes it with after_exit() as its very last step
        shutil.rmtree(dest, ignore_errors=True)
    return None


def after_exit(then):
    """Run a cmd line once this process has exited (waits on our PID, not a fixed delay). cwd is %TEMP%, so the folder
    being removed or replaced is not held open."""
    pid = os.getpid()
    wait = ('(for /l %%n in (1,1,120) do @tasklist /nh /fi "PID eq %d" 2>nul | find " %d " >nul && ping -n 2 127.0.0.1 >nul)'
            % (pid, pid))
    subprocess.Popen('cmd /s /c "%s & %s"' % (wait, then), creationflags=CREATE_NO_WINDOW, close_fds=True,
                     cwd=os.environ.get('TEMP') or os.path.expanduser('~'))


# ------------------------------------------------------------------ nxm://
def register_nxm_handler(data, exe=None):
    from .nexus import keyed_downloads
    if not keyed_downloads():
        raise OSError('This version cannot download through Nexus links; the browser and Vortex keep them.')
    exe = exe or exe_path()
    rec = _record(data)
    cur = reg_get(NXM_CMD)
    if cur and APP_ID.lower() not in cur.lower():
        rec['prev_nxm'] = {'command': cur, 'default': reg_get(NXM_KEY), 'url_protocol': reg_get(NXM_KEY, 'URL Protocol')}
    elif cur and not rec.get('prev_nxm'):                     # ours already, but for another data folder: take over its note
        m = re.search(r'--data "([^"]+)"', cur)               # of who had the links before, or other games would lose them
        prev = (load_json(os.path.join(m.group(1), 'install.json'), {}) or {}).get('prev_nxm') if m else None
        if prev:
            rec['prev_nxm'] = prev
    reg_set(NXM_KEY, {'': 'URL:NXM Protocol', 'URL Protocol': ''})
    reg_set(NXM_CMD, {'': '"%s" --data "%s" --nxm "%%1"' % (exe, data.root)})      # same data folder as the window
    save_json(data.file('install.json'), rec)


def unregister_nxm_handler(data):
    rec = _record(data)
    cur = reg_get(NXM_CMD) or ''
    if APP_ID.lower() not in cur.lower():
        return False                                   # someone else owns it now: leave it alone
    prev = rec.get('prev_nxm')
    if prev and prev.get('command'):
        reg_set(NXM_CMD, {'': prev['command']})
    else:
        reg_delete_tree(NXM_KEY)
    return True


NXM_RX = re.compile(r'^nxm://(?P<game>[\w-]+)/mods/(?P<mod>\d+)/files/(?P<file>\d+)\?(?P<q>.*)$', re.I)


def parse_nxm(url):
    m = NXM_RX.match(url.strip())
    if not m:
        return None
    q = dict(urllib.parse.parse_qsl(m.group('q')))
    return {'game': m.group('game').lower(), 'mod': int(m.group('mod')), 'file': int(m.group('file')), 'key': q.get('key'),
            'expires': q.get('expires')}


def downloads_dir():
    """The user's Downloads folder, also when it was moved."""
    p = reg_get(r'Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders', '{374DE290-123F-4565-9164-39C4925E467B}')
    p = os.path.expandvars(p) if p else ''
    return p if os.path.isdir(p) else os.path.join(os.path.expanduser('~'), 'Downloads')


def handler_is_ours():
    return APP_ID.lower() in (reg_get(NXM_CMD) or '').lower()


def _links_dir(data):
    return os.path.join(data.cache, 'nxm')


def take_links(data):
    """The waiting VEIN links, oldest first. They hold a short-lived download key, so taking them deletes them."""
    d, out = _links_dir(data), []
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if f.endswith('.json'):
            p = os.path.join(d, f)
            link = load_json(p)
            os.remove(p)
            if link:
                out.append(link)
    return out


def _mutex_name(data):
    return 'Local\\%s-%s' % (APP_ID, hashlib.sha256(os.path.normcase(data.root).encode()).hexdigest()[:16])


def hold_window_mark(data):
    """Kept for as long as the window's process lives: tells the link handler that a window on this data folder is open."""
    import ctypes
    k = ctypes.WinDLL('kernel32')
    k.CreateMutexW.restype, k.CreateMutexW.argtypes = ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    return k.CreateMutexW(None, 0, _mutex_name(data))


def window_open(data):
    import ctypes
    k = ctypes.WinDLL('kernel32')
    k.OpenMutexW.restype, k.OpenMutexW.argtypes = ctypes.c_void_p, [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k.OpenMutexW(0x00100000, 0, _mutex_name(data))
    if h:
        k.CloseHandle(h)
    return bool(h)


def handle_nxm(data, url, launch=subprocess.Popen):
    """-> 'queued' | 'forwarded' | 'ignored'. A VEIN link is left in <data>\\cache\\nxm for the window, which asks before
    downloading (and is started if it is not open); everything else goes to the previous handler exactly as it came."""
    if re.search(r'["\s\x00-\x1f]', url):                    # never in a real link; could smuggle in extra arguments
        return 'ignored'
    link = parse_nxm(url)
    if link and link['game'] == NEXUS_DOMAIN:
        os.makedirs(_links_dir(data), exist_ok=True)
        name = os.path.join(_links_dir(data), '%d-%d' % (time.time_ns(), os.getpid()))
        save_json(name + '.tmp', link)
        os.replace(name + '.tmp', name + '.json')
        if getattr(sys, 'frozen', False) and not window_open(data):
            launch([sys.executable, '--data', data.root], close_fds=True)
        return 'queued'
    prev = (_record(data).get('prev_nxm') or {}).get('command')
    if prev:
        cmd = prev.replace('%1', url) if '%1' in prev else '%s "%s"' % (prev, url)
        launch(cmd, close_fds=True)
        return 'forwarded'
    return 'ignored'
