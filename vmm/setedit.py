# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
r"""Safe edits to a curated set file (manifests\\*.json), which is laid out by hand: CRLF, one mod per block, each block
starting with '  {"id": "'. Loading it as JSON and dumping it again keeps the data but throws that layout away, which
breaks diffs and every later line-based edit. So the set is only ever changed as text:

    from vmm.setedit import edit
    edit(path, [(old text, new text), ...], why='cfs122')     # each old text must be there exactly once

edit() checks the result (valid set, layout kept) before writing, and first copies the old file to ..\\archive\\.
core.save_json refuses to write a set at all.
"""
import json, os

from .core import atomic_copy, atomic_write, file_stamp
from .manifest import ManifestError, ModSet

BLOCK = '  {"id": "'


def layout_problems(raw):
    """-> [what is wrong with the layout of these set-file bytes] ([] = fine)."""
    out = []
    if raw.startswith(b'\xef\xbb\xbf'):
        out.append('starts with a BOM')
    if raw.count(b'\n') != raw.count(b'\r\n') or raw.count(b'\r') != raw.count(b'\r\n'):
        out.append('line endings are not all CRLF')
    if not raw.endswith(b'\n'):
        out.append('no line break at the end')
    try:
        text = raw.decode('utf-8-sig')
        ids = [m.get('id') for m in json.loads(text).get('mods', [])]
    except (ValueError, AttributeError) as e:
        return out + ['not valid JSON: %s' % e]
    starts = [l[len(BLOCK):].split('"', 1)[0] for l in text.splitlines() if l.startswith(BLOCK)]
    if starts != ids:
        out.append('%d of %d mods start their own block (was the file re-saved by a JSON tool?)'
                   % (len(set(starts) & set(ids)), len(ids)))
    return out


def edit(path, changes, why='edit'):
    """Replace each (old, new) text once, check the result, back up the old file, write. -> backup path.
    Texts may use plain \\n; the file keeps CRLF. Nothing is written if any check fails."""
    raw = open(path, 'rb').read()
    bad = layout_problems(raw)
    if bad:
        raise ManifestError('%s: layout already broken: %s' % (os.path.basename(path), '; '.join(bad)))
    text = raw.decode('utf-8').replace('\r\n', '\n')
    for old, new in changes:
        old, new = old.replace('\r\n', '\n'), new.replace('\r\n', '\n')
        n = text.count(old) if old else 0
        if n != 1:
            raise ManifestError('text matches %d times (expected 1): %r' % (n, old[:80]))
        text = text.replace(old, new)
    new_raw = text.replace('\n', '\r\n').encode('utf-8')
    bad = layout_problems(new_raw)
    if bad:
        raise ManifestError('edit would break the set file: %s' % '; '.join(bad))
    errs = ModSet(json.loads(text), path).validate()
    if errs:
        raise ManifestError('edit would break the set: %s' % '; '.join(errs))
    stem, ext = os.path.splitext(os.path.basename(path))
    folder = os.path.join(os.path.dirname(os.path.abspath(path)), '..', 'archive')
    base = os.path.normpath(os.path.join(folder, '%s.before-%s-%s' % (stem, why, file_stamp())))
    bak, i = base + ext, 2
    while os.path.exists(bak):
        bak, i = '%s-%d%s' % (base, i, ext), i + 1
    atomic_copy(path, bak)
    atomic_write(path, new_raw)
    return bak
