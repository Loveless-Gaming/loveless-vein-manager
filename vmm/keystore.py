# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
r"""The Nexus API key: encrypted with Windows DPAPI for this Windows account, in %LOCALAPPDATA%\LovelessVein\nexus.key.

Always that folder, whatever data root is in use (that one can be anywhere, e.g. in a synced or committed folder). The key is
never put in settings, logs, exports or error texts, and there is no command-line option for it.
"""
import ctypes, os

from . import APP_ID
from .core import IS_WIN, atomic_write

ENTROPY = b'LovelessVein nexus key v1'


def key_path():
    base = os.environ.get('LOCALAPPDATA')
    if not base:
        raise OSError('no %LOCALAPPDATA% folder to keep the key in')
    return os.path.join(base, APP_ID, 'nexus.key')


class _Blob(ctypes.Structure):
    _fields_ = [('n', ctypes.c_uint32), ('p', ctypes.c_void_p)]


def _dpapi(name, data):
    if not IS_WIN:
        raise OSError('the key store needs Windows')
    fn = getattr(ctypes.WinDLL('crypt32', use_last_error=True), name)
    fn.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.c_void_p,
                   ctypes.c_uint32, ctypes.POINTER(_Blob)]
    fn.restype = ctypes.c_int
    free = ctypes.WinDLL('kernel32').LocalFree
    free.argtypes = [ctypes.c_void_p]
    bufs = [ctypes.create_string_buffer(x, len(x)) for x in (data, ENTROPY)]
    src, ent = [_Blob(len(b), ctypes.cast(b, ctypes.c_void_p)) for b in bufs]
    out = _Blob()
    if not fn(ctypes.byref(src), None, ctypes.byref(ent), None, None, 0x1, ctypes.byref(out)):     # no UI, this user only
        raise OSError('Windows could not %s the Nexus key' % ('store' if name == 'CryptProtectData' else 'read'))
    try:
        return ctypes.string_at(out.p, out.n)
    finally:
        free(out.p)


def save(key):
    key = (key or '').strip()
    if len(key) < 20 or not key.isascii() or not key.isprintable() or ' ' in key:
        raise ValueError('that does not look like a Nexus API key')
    p = key_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    atomic_write(p, _dpapi('CryptProtectData', key.encode('ascii')))


def load():
    """-> the key, or None if there is none (or it belongs to another Windows account)."""
    try:
        with open(key_path(), 'rb') as fh:
            return _dpapi('CryptUnprotectData', fh.read()).decode('ascii')
    except (OSError, ValueError):
        return None


def exists():
    try:
        return os.path.isfile(key_path())
    except OSError:
        return False


def delete():
    try:
        os.remove(key_path())
        return True
    except OSError:
        return False
