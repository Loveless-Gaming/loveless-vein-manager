# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
r"""The mod library: every archive the manager installs from, unpacked once into
    <data>\library\<mod id>\<version>\files\...   + record.json (source archive, SHA-256, import time)
and the layout rules that map an archive's files to game paths.

Archives: .zip with the standard library; .rar / .7z with Windows' own tar.exe (libarchive), never a bundled unpacker.
"""
import fnmatch, os, re, shutil, subprocess, time, zipfile

from .core import IS_WIN, load_json, now_stamp, save_json, sha256_file, norm_rel

TAR = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'tar.exe')
DOC_EXT = {'.md', '.txt', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.pdf', '.url', '.html'}
PAK_EXT = {'.pak', '.utoc', '.ucas', '.sig'}
COVER_EXT = {'.png', '.jpg', '.jpeg', '.webp'}
COVER_NAMES = ('cover', 'icon', 'logo', 'thumbnail', 'thumb', 'preview', 'banner')


class LibraryError(Exception):
    pass


def slug(text):
    return re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-') or 'mod'


def _safe_member(name):
    n = name.replace('\\', '/')
    return not (n.startswith('/') or re.match(r'^[A-Za-z]:', n) or '..' in n.split('/'))


def extract(archive, dest):
    """Unpack an archive into an empty folder; refuses absolute paths and '..' (zip-slip)."""
    os.makedirs(dest, exist_ok=True)
    low = archive.lower()
    if low.endswith('.zip'):
        with zipfile.ZipFile(archive) as z:
            for m in z.infolist():
                if not _safe_member(m.filename):
                    raise LibraryError('unsafe path in archive: %s' % m.filename)
            z.extractall(dest)
        return
    if not (low.endswith('.rar') or low.endswith('.7z')):
        raise LibraryError('unsupported archive type: %s' % os.path.basename(archive))
    if not os.path.isfile(TAR):
        raise LibraryError('Windows tar.exe not found (needed for .rar / .7z)')
    flags = 0x08000000 if IS_WIN else 0          # CREATE_NO_WINDOW
    names = subprocess.run([TAR, '-tf', archive], capture_output=True, text=True, creationflags=flags)
    if names.returncode != 0:
        raise LibraryError('tar could not read %s: %s' % (os.path.basename(archive), names.stderr.strip()[:200]))
    for n in names.stdout.splitlines():
        if n and not _safe_member(n):
            raise LibraryError('unsafe path in archive: %s' % n)
    r = subprocess.run([TAR, '-xf', archive, '-C', dest], capture_output=True, text=True, creationflags=flags)
    if r.returncode != 0:
        raise LibraryError('tar could not unpack %s: %s' % (os.path.basename(archive), r.stderr.strip()[:200]))


def list_files(root):
    out = []
    for d, _, files in os.walk(root):
        for f in files:
            out.append(os.path.relpath(os.path.join(d, f), root).replace('\\', '/'))
    return sorted(out)


def match_any(rel, globs):
    r = rel.lower()
    return any(fnmatch.fnmatchcase(r, g.lower()) or fnmatch.fnmatchcase(r, g.lower().rstrip('/') + '/*') for g in globs)


# ------------------------------------------------------------------ layout
def put_in_place(tmp, dest, tries=12):
    """Rename the unpacked folder to its real name. Windows refuses for a moment while a virus scanner or the search index still has
    one of the new files open, so wait a little and try again (about 8 seconds in all); then say so and leave nothing behind."""
    for n in range(tries):
        try:
            return os.replace(tmp, dest)
        except PermissionError:
            if n + 1 == tries:
                shutil.rmtree(tmp, ignore_errors=True)
                raise LibraryError('Windows still had the unpacked files open, probably a virus scan. Try this one again in a minute.')
            time.sleep(0.12 * (n + 1))


def layout(files, include=None, exclude=None, name=None):
    """files: archive-relative paths. -> (mapping {src_rel: game_rel}, unmapped [src_rel]).

    Rules, first match wins per file:
      1. a path through Vein/Binaries or Vein/Content (or Binaries/Win64 without Vein): game-relative from 'Vein/'
      2. a 'ue4ss/' folder: Vein/Binaries/Win64/ue4ss/...; dwmapi.dll next to it goes to Win64
      3. a UE4SS mod folder (holds Scripts/main.lua or dlls/main.dll) or a 'shared' folder: ue4ss/Mods/<folder>/...
      4. a loose .pak/.utoc/.ucas: Vein/Content/Paks/~mods/<name>
      3b. Scripts/main.lua or dlls/main.dll at the top, so the folder's name is missing: ue4ss/Mods/<name>/... (only if name is given)
      5. a loose .asi (+ its .ini), or version.dll at the top (Ultimate ASI Loader): Vein/Binaries/Win64/<name>
    Anything else (readmes, images) is left in the library.
    """
    include, exclude = include or [], exclude or []
    sel = [f for f in files if (not include or match_any(f, include)) and not match_any(f, exclude)]
    lower = {f.lower(): f for f in sel}
    mod_dirs = set()
    for f in lower:
        m = re.match(r'^(?:(.*)/)?([^/]+)/(scripts/main\.lua|dlls/main\.dll)$', f)
        if m and not f.startswith('vein/') and 'ue4ss/' not in f and '/binaries/' not in '/' + f:
            mod_dirs.add(((m.group(1) + '/') if m.group(1) else '') + m.group(2))
    mod_dirs = {d for d in mod_dirs if not any(d.startswith(o + '/') for o in mod_dirs)}   # nested = part of the outer mod
    parents = {d.rsplit('/', 1)[0] if '/' in d else '' for d in mod_dirs}
    shared_dirs = set()
    for f in lower:
        parts = f.split('/')
        if 'shared' in parts[:-1] and not f.startswith('vein/') and 'ue4ss/' not in f:
            i = parts.index('shared')
            if '/'.join(parts[:i]) in parents:
                shared_dirs.add('/'.join(parts[:i + 1]))
    mapping, unmapped = {}, []
    if name and not mod_dirs and ('scripts/main.lua' in lower or 'dlls/main.dll' in lower) \
            and not any(f.startswith(('vein/', 'binaries/', 'ue4ss/')) or os.path.splitext(f)[1] in PAK_EXT for f in lower):
        return {f: 'Vein/Binaries/Win64/ue4ss/Mods/%s/%s' % (name, f) for f in sel}, []
    for low, f in sorted(lower.items()):
        parts = low.split('/')
        dst = None
        if 'vein' in parts and parts.index('vein') + 1 < len(parts) and parts[parts.index('vein') + 1] in ('binaries', 'content'):
            i = parts.index('vein')
            dst = '/'.join(f.split('/')[i:])
        elif 'binaries' in parts and parts.index('binaries') + 1 < len(parts) and parts[parts.index('binaries') + 1] == 'win64':
            i = parts.index('binaries')
            dst = 'Vein/' + '/'.join(f.split('/')[i:])
        elif 'ue4ss' in parts[:-1]:
            i = parts.index('ue4ss')
            dst = 'Vein/Binaries/Win64/' + '/'.join(f.split('/')[i:])
        elif parts[-1] == 'dwmapi.dll' and any(x.startswith('/'.join(parts[:-1] + ['ue4ss/']).lstrip('/')) for x in lower):
            dst = 'Vein/Binaries/Win64/dwmapi.dll'
        else:
            md = next((d for d in sorted(mod_dirs, key=len, reverse=True) if low.startswith(d + '/')), None)
            sd = next((d for d in shared_dirs if low.startswith(d + '/')), None)
            if md:
                name = f[len(md) - len(md.split('/')[-1]):].split('/')[0]
                dst = 'Vein/Binaries/Win64/ue4ss/Mods/' + name + f[len(md):]
            elif sd:
                dst = 'Vein/Binaries/Win64/ue4ss/Mods/shared' + f[len(sd):]
            elif os.path.splitext(low)[1] in PAK_EXT:
                dst = 'Vein/Content/Paks/~mods/' + f.split('/')[-1]
            elif low.endswith('.asi') or (low.endswith('.ini') and (low[:-4] + '.asi') in lower):
                dst = 'Vein/Binaries/Win64/' + f.split('/')[-1]
            elif low == 'version.dll':
                dst = 'Vein/Binaries/Win64/version.dll'
        if dst:
            mapping[f] = dst
        else:
            unmapped.append(f)
    return mapping, unmapped


def cover_file(mapping, unmapped=()):
    """The picture a mod ships of itself, or None: a file called cover, icon, logo and so on, or like its folder or pak. It has to lie
    beside or above files the game gets, so pictures the mod only uses inside the game (Mod/textures/icon.png) do not count."""
    real = [f.lower() for f in mapping if os.path.splitext(f)[1].lower() not in DOC_EXT]
    names = {os.path.splitext(f)[0].rsplit('/', 1)[-1] for f in real if os.path.splitext(f)[1] in PAK_EXT}
    best = []
    for f in list(mapping) + list(unmapped):
        path, ext = os.path.splitext(f.lower())
        folder, _, stem = path.rpartition('/')
        if ext not in COVER_EXT or not any(not folder or x.startswith(folder + '/') for x in real):
            continue
        if stem in COVER_NAMES:
            best.append((COVER_NAMES.index(stem), f.count('/'), f.lower(), f))
        elif stem in names or stem == folder.rsplit('/', 1)[-1]:
            best.append((len(COVER_NAMES), f.count('/'), f.lower(), f))
    return min(best)[-1] if best else None


# ------------------------------------------------------------------ store
class Library:
    def __init__(self, data):
        self.data = data
        self.root = data.library

    def path(self, mod_id, version):
        return os.path.join(self.root, slug(mod_id), slug(version))

    def files_dir(self, mod_id, version):
        return os.path.join(self.path(mod_id, version), 'files')

    def record(self, mod_id, version):
        return load_json(os.path.join(self.path(mod_id, version), 'record.json'))

    def has(self, mod_id, version):
        return self.record(mod_id, version) is not None

    def versions(self, mod_id):
        d = os.path.join(self.root, slug(mod_id))
        out = []
        for v in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            r = load_json(os.path.join(d, v, 'record.json'))
            if r:
                out.append(r)
        return out

    def all(self):
        out = []
        for m in sorted(os.listdir(self.root)) if os.path.isdir(self.root) else []:
            out += self.versions(m)
        return out

    def import_archive(self, archive, mod_id, version, source=None, replace=False):
        """Unpack into the library; -> record. Same id+version with the same archive hash is a no-op."""
        if not os.path.isfile(archive):
            raise LibraryError('archive not found: %s' % archive)
        digest = sha256_file(archive)
        dest = self.path(mod_id, version)
        old = self.record(mod_id, version)
        if old and old.get('sha256') == digest and not replace:
            return old
        if old and not replace:
            raise LibraryError('%s %s is already in the library from a different archive' % (mod_id, version))
        tmp = dest + '.importing'
        shutil.rmtree(tmp, ignore_errors=True)
        extract(archive, os.path.join(tmp, 'files'))
        rec = {'id': mod_id, 'version': version, 'archive': os.path.basename(archive), 'sha256': digest,
               'size': os.path.getsize(archive), 'imported': now_stamp(), 'source': source or {},
               'files': len(list_files(os.path.join(tmp, 'files')))}
        save_json(os.path.join(tmp, 'record.json'), rec)
        if os.path.isdir(dest):
            shutil.rmtree(dest)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        put_in_place(tmp, dest)
        return rec

    def import_folder(self, folder, mod_id, version, source=None):
        """For loose files (a patched copy, a dev build). Copies; records no archive hash."""
        dest = self.path(mod_id, version)
        tmp = dest + '.importing'
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.copytree(folder, os.path.join(tmp, 'files'))
        rec = {'id': mod_id, 'version': version, 'archive': None, 'sha256': None, 'imported': now_stamp(),
               'source': source or {'folder': folder}, 'files': len(list_files(os.path.join(tmp, 'files')))}
        save_json(os.path.join(tmp, 'record.json'), rec)
        if os.path.isdir(dest):
            shutil.rmtree(dest)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        put_in_place(tmp, dest)
        return rec

    def cover(self, m):
        """Path of the picture the version in use ships of itself, or None. Only the parts of the archive the set uses count."""
        try:
            mapping, unmapped = self.mapping(m['id'], m['version'], m.get('include'), m.get('exclude'), m.get('map'))
        except OSError:
            return None
        f = cover_file(mapping, unmapped)
        return os.path.join(self.files_dir(m['id'], m['version']), *f.split('/')) if f else None

    def mapping(self, mod_id, version, include=None, exclude=None, overrides=None):
        files = list_files(self.files_dir(mod_id, version))
        m, un = layout(files, include, exclude, name=mod_id)
        for src, dst in (overrides or {}).items():
            hit = [f for f in files if f.lower() == src.lower()]
            if hit:
                m[hit[0]] = norm_rel(dst)
                if hit[0] in un:
                    un.remove(hit[0])
        return m, un
