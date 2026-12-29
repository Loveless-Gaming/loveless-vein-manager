# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
r"""Read the file list of an Unreal .pak or .utoc without unpacking it (no Oodle, no repak).

Supported: pak versions 3-8 (legacy index: one FPakEntry per file) and 10-12 (full directory index), unencrypted index.
VEIN's own paks are v11 in 0.025 and v12 in 0.026; mod paks seen in 2026 are v3 (cooked for UE 5.2-5.4 era builds), v8 and v12.
Since VEIN 0.026 (UE 5.8) the assets are in .ucas containers. The .utoc beside each one has the names (IoStore, toc version 8 in the game and
in mods); the .pak of the same name then holds only loose files. `read` does one file, `read_mod` a mod's .pak with its .utoc.
-> PakInfo(version, mount, files=[game-relative paths like 'Vein/Content/Vein/Items/BP_X.uasset'], encrypted)
"""
import gzip, json, os, struct

MAGIC = 0x5A6F12E1
TOC_MAGIC = b'-==--==--==--==-'
NONE = 0xFFFFFFFF


class PakError(Exception):
    pass


class PakInfo:
    def __init__(self, path, version, mount, files, encrypted=False, nameless=False):
        self.path, self.version, self.mount, self.files, self.encrypted = path, version, mount, files, encrypted
        self.nameless = nameless                      # a .utoc with things in it, but without a list of their names

    def assets(self):
        """Package names (no extension): the unit two paks really fight over (.uasset + .uexp + .ubulk = one asset)."""
        return sorted({os.path.splitext(f)[0] for f in self.files})


class _R:
    def __init__(self, b, pos=0):
        self.b, self.p = b, pos

    def u8(self):
        v = self.b[self.p]
        self.p += 1
        return v

    def i32(self):
        v = struct.unpack_from('<i', self.b, self.p)[0]
        self.p += 4
        return v

    def u32(self):
        v = struct.unpack_from('<I', self.b, self.p)[0]
        self.p += 4
        return v

    def i64(self):
        v = struct.unpack_from('<q', self.b, self.p)[0]
        self.p += 8
        return v

    def skip(self, n):
        self.p += n

    def fstring(self):
        n = self.i32()
        if n == 0:
            return ''
        if n < 0:
            raw = self.b[self.p:self.p + (-n) * 2]
            self.p += (-n) * 2
            return raw.decode('utf-16-le', 'replace').rstrip('\0')
        if n > 1 << 20:
            raise PakError('bad string length %d' % n)
        raw = self.b[self.p:self.p + n]
        self.p += n
        return raw.decode('utf-8', 'replace').rstrip('\0')


def _footer(fh, size):
    fh.seek(max(0, size - 512))
    tail = fh.read()
    i = tail.rfind(struct.pack('<I', MAGIC))
    if i < 0:
        raise PakError('not a pak (no footer magic)')
    ver, off, isz = struct.unpack_from('<IQQ', tail, i + 4)
    enc = tail[i - 1] if ver >= 4 and i > 0 else 0
    return ver, off, isz, enc


def _norm(mount, rel):
    m = mount.replace('\\', '/')
    while m.startswith('../'):
        m = m[3:]
    p = (m + rel).replace('\\', '/').lstrip('/')
    return p


def _skip_entry(r, version):
    r.i64()          # offset
    r.i64()          # size
    r.i64()          # uncompressed size
    comp = r.u32() if version >= 8 else r.i32()
    if version <= 1:
        r.i64()
    r.skip(20)       # sha1
    if version >= 3:
        if comp != 0:
            n = r.i32()
            r.skip(16 * n)
        r.u8()       # flags (encrypted)
        r.u32()      # compression block size


def read(path):
    size = os.path.getsize(path)
    with open(path, 'rb') as fh:
        ver, off, isz, enc = _footer(fh, size)
        if enc:
            return PakInfo(path, ver, '', [], encrypted=True)
        if off + isz > size or isz > 256 << 20:
            raise PakError('index outside the file')
        fh.seek(off)
        idx = fh.read(isz)
        r = _R(idx)
        mount = r.fstring()
        count = r.i32()
        files = []
        if ver < 10:
            for _ in range(count):
                name = r.fstring()
                _skip_entry(r, ver)
                files.append(_norm(mount, name))
            return PakInfo(path, ver, mount, files)
        r.skip(8)                                     # path hash seed
        if r.u32():
            r.skip(8 + 8 + 20)                        # path hash index (offset, size, hash)
        if not r.u32():
            raise PakError('pak v%d without a full directory index' % ver)
        fdi_off, fdi_size = r.i64(), r.i64()
        if fdi_off + fdi_size > size:
            raise PakError('directory index outside the file')
        fh.seek(fdi_off)
        d = _R(fh.read(fdi_size))
        for _ in range(d.i32()):
            dname = d.fstring()
            for _ in range(d.i32()):
                fname = d.fstring()
                d.i32()
                files.append(_norm(mount, dname.lstrip('/') + fname))
        return PakInfo(path, ver, mount, files)


# ------------------------------------------------------------------ .utoc
def _toc_names(b):
    """The directory index of a .utoc -> (mount, files). Three tables: folders (name, first child, next sibling, first file), files (name,
    next file, chunk) and names. It has to use up every byte, and every folder and file at most once: anything else is a format we don't know."""
    r = _R(b)
    mount = r.fstring()
    tables = []
    for width in (4, 3):
        n = r.u32()
        if n * 4 * width > len(b) - r.p:
            raise PakError('file list cut short')
        tables.append(list(struct.iter_unpack('<%dI' % width, b[r.p:r.p + n * 4 * width])))
        r.skip(n * 4 * width)
    n = r.u32()
    if n * 4 > len(b) - r.p:
        raise PakError('file list cut short')
    names = [r.fstring() for _ in range(n)]
    if r.p != len(b):
        raise PakError('file list of an unknown kind')
    dirs, entries = tables
    files, stack, steps = [], [(0, '')] if dirs else [], 0
    while stack:
        i, pre = stack.pop()
        name, child, sibling, f = dirs[i]
        steps += 1
        if steps > len(dirs):
            raise PakError('file list goes in circles')
        here = pre + names[name] + '/' if name != NONE else pre
        if sibling != NONE:
            stack.append((sibling, pre))
        if child != NONE:
            stack.append((child, here))
        while f != NONE:
            name, f, _ = entries[f]
            files.append(_norm(mount, here + names[name]))
            if len(files) > len(entries):
                raise PakError('file list goes in circles')
    if len(files) != len(entries):
        raise PakError('file list with loose ends')
    return mount, files


def read_utoc(path):
    size = os.path.getsize(path)
    with open(path, 'rb') as fh:
        h = fh.read(144)
        if len(h) < 144 or h[:16] != TOC_MAGIC:
            raise PakError('not a .utoc')
        ver = h[16]
        head, chunks, blocks, block_size, methods, method_len, _, names_size = struct.unpack_from('<8I', h, 20)
        flags = h[80]                                 # 1 compressed, 2 encrypted, 4 signed, 8 has a file list
        seeds, no_hash = struct.unpack_from('<I', h, 84)[0], struct.unpack_from('<I', h, 96)[0]
        if flags & 2:
            return PakInfo(path, ver, '', [], encrypted=True)
        if not names_size:
            return PakInfo(path, ver, '', [], nameless=True)
        at = head + chunks * (12 + 10) + (seeds + no_hash) * 4 + blocks * block_size + methods * method_len
        if flags & 4:
            fh.seek(at)
            sig = fh.read(4)
            if len(sig) < 4:
                raise PakError('file list outside the file')
            at += 4 + 2 * struct.unpack('<I', sig)[0] + blocks * 20
        if at + names_size > size or names_size > 256 << 20:
            raise PakError('file list outside the file')
        fh.seek(at)
        try:
            mount, files = _toc_names(fh.read(names_size))
        except (struct.error, IndexError) as e:
            raise PakError('file list damaged (%s)' % e)
    return PakInfo(path, ver, mount, files)


def read_mod(pak):
    """A mod's .pak together with the .utoc beside it: all it brings, as one PakInfo with the .pak's version."""
    info = read(pak)
    toc = os.path.splitext(pak)[0] + '.utoc'
    if os.path.isfile(toc):
        t = read_utoc(toc)
        info.files, info.encrypted, info.nameless = info.files + t.files, info.encrypted or t.encrypted, t.nameless
    return info


# ------------------------------------------------------------------ vanilla index cache
def vanilla(paks_dir, cache_dir=None):
    """-> ({asset path (lowercase, no extension): file it is in}, complete) over the game's own .pak and .utoc files (not ~mods / LogicMods),
    cached by their names + sizes + mtimes. Only if complete does a missing asset mean that the game doesn't have it."""
    paks = sorted(f for f in os.listdir(paks_dir) if f.lower().endswith(('.pak', '.utoc'))) if os.path.isdir(paks_dir) else []
    sig = json.dumps([(p, os.path.getsize(os.path.join(paks_dir, p)), int(os.path.getmtime(os.path.join(paks_dir, p))))
                      for p in paks])
    key = str(abs(hash(sig)) % (1 << 40))
    cf = os.path.join(cache_dir, 'vanilla-index.json.gz') if cache_dir else None
    if cf and os.path.isfile(cf):
        try:
            with gzip.open(cf, 'rt', encoding='utf-8') as fh:
                d = json.load(fh)
            if d.get('sig') == sig:
                return d['index'], d['complete']
        except (OSError, ValueError, KeyError):
            pass
    out, complete = {}, bool(paks)
    for p in paks:
        try:
            info = (read_utoc if p.lower().endswith('.utoc') else read)(os.path.join(paks_dir, p))
        except (PakError, OSError, struct.error, IndexError):
            complete = False
            continue
        if info.encrypted or info.nameless and p.lower() != 'global.utoc':      # global.utoc: the engine's own table, never a list
            complete = False
        for a in info.assets():
            out.setdefault(a.lower(), p)
    if cf:
        os.makedirs(cache_dir, exist_ok=True)
        with gzip.open(cf, 'wt', encoding='utf-8') as fh:
            json.dump({'sig': sig, 'key': key, 'index': out, 'complete': complete}, fh)
    return out, complete
