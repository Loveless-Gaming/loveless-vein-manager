# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
import os, struct
from conftest import write


def fake_pe(stamp=0x6AD0F986, size_of_image=0xBD5D000, strings=()):
    """A minimal PE header (enough for pe_stamp) followed by UTF-16 strings the exe 'knows'."""
    h = bytearray(4096)
    h[0:2] = b'MZ'
    struct.pack_into('<I', h, 0x3C, 0x80)
    h[0x80:0x84] = b'PE\0\0'
    struct.pack_into('<I', h, 0x80 + 8, stamp)
    struct.pack_into('<I', h, 0x80 + 24 + 56, size_of_image)
    return bytes(h) + b''.join(s.encode('utf-16-le') + b'\0\0' for s in strings)


def fstring(s):
    b = s.encode() + b'\0'
    return struct.pack('<i', len(b)) + b


def fake_utoc(path, files, mount='../../../', version=8, flags=9, names=True, sig=0):
    """A .utoc that lists these files, with the tables before the list filled with junk of the right size."""
    none = 0xFFFFFFFF
    dirs, entries, strings = [[none, none, none, none]], [], []
    def name(s):
        if s not in strings:
            strings.append(s)
        return strings.index(s)
    at = {'': 0}
    for n, f in enumerate(files):
        *folders, leaf = f.split('/')
        here = ''
        for d in folders:
            up, here = here, here + d + '/'
            if here not in at:
                at[here] = len(dirs)
                dirs.append([name(d), none, dirs[at[up]][1], none])
                dirs[at[up]][1] = at[here]
        entries.append([name(leaf), dirs[at[here]][3], n])
        dirs[at[here]][3] = n
    listed = fstring(mount) + struct.pack('<I', len(dirs)) + b''.join(struct.pack('<4I', *d) for d in dirs) + struct.pack('<I', len(entries)) + \
        b''.join(struct.pack('<3I', *e) for e in entries) + struct.pack('<I', len(strings)) + b''.join(fstring(s) for s in strings) if names else b''
    n, seeds, blocks, no_hash = len(files) + 1, 3, 5, 2
    h = b'-==--==--==--==-' + bytes([version, 0, 0, 0]) + struct.pack('<9I', 144, n, blocks, 12, 1, 32, 65536, len(listed), 1)
    h += b'\1' * 8 + b'\0' * 16 + bytes([flags | (4 if sig else 0), 0, 0, 0]) + struct.pack('<IQI', seeds, 1 << 40, no_hash)
    b = h.ljust(144, b'\0') + b'\x55' * (n * 22 + (seeds + no_hash) * 4 + blocks * 12 + 32)
    if sig:
        b += struct.pack('<I', sig) + b'\x66' * (2 * sig + blocks * 20)
    write(path, b + listed + b'\x77' * (n * 33))
    return len(b), len(b) + len(listed)


def fake_pak(path, files, version=8, mount='../../../'):
    """A legacy-index pak (v3-v8) listing these files (contents not stored)."""
    idx = fstring(mount) + struct.pack('<i', len(files))
    for f in files:
        idx += fstring(f) + struct.pack('<qqqI', 0, 0, 0, 0) + b'\0' * 20 + b'\0' + struct.pack('<I', 0)
    body = b'\0' * 16
    footer = (b'\0' * 16 + b'\0' if version >= 4 else b'') + struct.pack('<IIQQ', 0x5A6F12E1, version, len(body), len(idx)) + b'\0' * 20
    if version >= 8:
        footer += b'\0' * 160
    write(path, body + idx + footer)
