# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
r"""Opens veindb.com with something from here: a list of mods, where things are in a save, or a save's world settings.

The manager itself sends nothing. It opens the browser with a link whose data stands behind the #, a part that browsers don't send to the site.
The codes (sign + zlib + base64url, JSON inside) are read by src/lib/manager.js of the site; change both together.
A save's names and IDs of players are stepped over and never put into a code. What a save looks like inside is in saves.py and, in full, in the
site's src/lib/save.js, whose steps `places` follows. Any step that doesn't fit ends the reading without a result.
"""
import base64, html, json, math, os, re, struct, zlib

from . import saves
from .core import atomic_write

SITE = 'https://veindb.com'
LONGEST_LINK = 1500                                           # Windows cuts or refuses links from about 2,000 letters on
PAGE = 'open-veindb.html'
HANGS, KNOWN = 0x2be, {0x12, 0x16, 0x1a, 0x1e, 0x2be}
OPENED, TRUNK, GLOVE, WIRED, BUILD, WHERE, PLACE = (s + b'\0' for s in (
    b'SearchedCharacters', b'bSpawnedTrunk', b'bSpawnedGlove', b'bHotwired', b'BuildObject', b'CharacterTransform', b'Translation'))
MARKS = (OPENED, TRUNK, BUILD)


class ReadError(ValueError):
    pass


def _odd():
    raise ReadError('This save can\'t be read to the end. It may be damaged, or hold something this manager doesn\'t know yet.')


class _Save:
    def __init__(self, b):
        self.b, self.o = b, 8

    def skip(self, n):
        if n < 0 or self.o + n > len(self.b):
            _odd()
        self.o += n

    def u8(self):
        self.skip(1)
        return self.b[self.o - 1]

    def num(self, how, n):
        self.skip(n)
        return struct.unpack_from(how, self.b, self.o - n)[0]

    def i32(self):
        return self.num('<i', 4)

    def raw(self):
        """A string as it stands in the file, with its closing 0; wide ones (two bytes a letter) as text."""
        n = self.i32()
        size = -2 * n if n < 0 else n
        if size > 2000:
            _odd()
        self.skip(size)
        s = self.b[self.o - size:self.o]
        if n > 0 and s[-1]:
            _odd()
        return s if n >= 0 else s[:-2].decode('utf-16-le', 'replace')

    def text(self):
        s = self.raw()
        return s if isinstance(s, str) else s[:-1].decode('utf-8', 'replace')

    def type(self, deep=0):
        self.raw()
        n = self.i32()
        if deep > 6 or not 0 <= n <= 4:
            _odd()
        for _ in range(n):
            self.type(deep + 1)

    def props(self, inside=False):
        """Steps over a list of properties; says what it saw of the few that matter."""
        saw = {}
        while True:
            name = self.raw()
            if not name or name == b'None\0':
                return saw
            self.type()
            size, f = self.i32(), self.u8()
            self.skip((4 if f & 1 else 0) + (16 if f & 2 else 0))
            at = self.o
            self.skip(size)
            after = self.o
            if name == OPENED and size >= 4:
                saw['open'] = struct.unpack_from('<i', self.b, at)[0] > 0
            elif name in (TRUNK, GLOVE, WIRED):
                saw[name] = bool(f & 16)
            elif name == BUILD and size > 5:
                self.o = at
                saw['build'] = self.text()
            elif name == WHERE:
                if inside:
                    _odd()
                self.o = at
                saw['at'] = self.props(True).get('at')
            elif name == PLACE and size == 24:
                saw['at'] = struct.unpack_from('<2d', self.b, at)
            if self.o > after:
                _odd()
            self.o = after

    def starts(self, at, classes):
        """Does a record start here?"""
        was, self.o = self.o, at
        try:
            if not 0 <= self.i32() <= 1000:
                return False
            self.skip(2)
            if self.u8() != 1:
                return False
            kind = self.u8()
            if kind not in (1, 2):
                return False
            if kind == 2:
                self.skip(16)
            for _ in range(4 - kind):
                self.raw()
            c = self.i32()
            self.skip(self.i32())
            return 0 <= c < classes
        except ReadError:
            return False
        finally:
            self.o = was

    def hang(self):
        self.raw()
        if self.u8() != 1 or self.u8() != 2:
            _odd()
        self.skip(96)


def _short(s):
    return re.sub(r'^B[PO]_|_C$', '', re.sub(r'^.*[./]', '', s))


def places(b):
    """What stands where in a save: opened containers, characters, vehicles and built things. Positions in cm, no names or IDs of anybody."""
    if b[:8] != saves.MAGIC:
        raise ReadError('That is not a VEIN save.')
    r = _Save(b)
    form = r.i32()
    if form not in saves.KNOWN_VERSIONS:
        raise ReadError('This save has a format this manager doesn\'t know yet (%d).' % form)
    name = r.text()
    ticks = r.num('<q', 8)
    r.skip(1)
    world = r.text()
    if r.i32() != form:
        _odd()
    r.skip(16 if form >= 10 else 0)
    n = r.i32()
    if not 0 <= n <= 100000:
        _odd()
    classes = [r.text() for _ in range(n)]
    count, here = r.i32(), '.%s:' % world
    if count < 0:
        _odd()
    opened, cars, wired, built = {}, {}, set(), []
    for i in range(count):
        r.i32()
        flags = r.num('<H', 2)
        if r.u8() != 1:
            _odd()
        kind = r.u8()
        if kind not in (1, 2):
            _odd()
        r.skip(16 if kind == 2 else 0)
        names = [r.raw() for _ in range(4 - kind)]
        c, size = r.i32(), r.i32()
        if not 0 <= c < len(classes):
            _odd()
        start = r.o
        r.skip(size)
        after = r.o

        def look():
            r.o = start
            if r.u8():
                _odd()
            saw = r.props()
            if r.o > after:
                _odd()
            return saw

        plain = [x if isinstance(x, str) else x[:-1].decode('utf-8', 'replace') for x in (names[0], names[-1])]
        if flags & 4:
            r.skip(80)
            x, y = struct.unpack_from('<2d', b, r.o - 48)
            if kind == 2 and any(b.find(m, start, after) >= 0 for m in MARKS):
                go = r.o
                saw = look()
                r.o = go
                car = TRUNK in saw
                if saw.get('open') or car or saw.get('build'):
                    if not math.isfinite(x + y):
                        _odd()
                    if saw.get('open'):
                        opened[plain[0]] = (x, y)
                    if here in plain[1]:
                        if car:
                            cars[plain[1]] = (_short(classes[c]), x, y, saw[TRUNK] + 2 * saw.get(GLOVE, False))
                        elif saw.get('build') and '_UAID_' not in plain[0]:
                            built.append((_short(saw['build']), x, y))
        elif classes[c].endswith('.VehicleIgnitionComponent'):
            if look().get(WIRED):
                wired.add(plain[1].rpartition('.')[0])
            r.o = after
        if flags == HANGS:
            r.hang()
        elif flags not in KNOWN:                              # never seen: only one way to go on may lead to a record
            if i == count - 1:
                _odd()
            at, hung = r.o, False
            flat = r.starts(at, len(classes))
            try:
                r.hang()
                hung = r.starts(r.o, len(classes))
            except ReadError:
                pass
            if flat == hung:
                _odd()
            if flat:
                r.o = at
    for _ in range(_few(r)):
        r.raw()
        r.props()
    people = []
    for _ in range(_few(r)):
        r.skip(16)
        at = r.props().get('at')
        if at and math.isfinite(sum(at)):
            people.append(at)
    return {'name': name, 'time': ticks // 10000 - 62135596800000, 'map': world, 'people': people, 'built': built,
            'open': [v for k, v in opened.items() if '_UAID_' in k], 'own': sum('_UAID_' not in k for k in opened),
            'cars': [(k, x, y, s + 4 * (p in wired)) for p, (k, x, y, s) in cars.items()]}


def _few(r):
    n = r.i32()
    if not 0 <= n <= 10000:
        _odd()
    return n


# ------------------------------------------------------------------ codes and links
def code(sign, d):
    raw = json.dumps(d, ensure_ascii=False, separators=(',', ':')).encode('utf-8', 'replace')
    return sign + base64.urlsafe_b64encode(zlib.compress(raw, 9)).decode().rstrip('=')


def places_code(p):
    kinds = sorted({k for k, *_ in p['cars']} | {k for k, *_ in p['built']})
    at = {k: i for i, k in enumerate(kinds)}
    cm = lambda v: int(v) if v == int(v) else round(v, 3)     # a container's dot is found by its exact spot
    return code('LVS1.', {'n': p['name'], 't': p['time'], 'm': p['map'], 'k': kinds, 'o': [cm(v) for o in p['open'] for v in o], 'u': p['own'],
                          'p': [round(v) for o in p['people'] for v in o], 'c': [v for k, x, y, s in sorted(p['cars']) for v in (at[k], round(x), round(y), s)],
                          'b': [v for k, x, y in p['built'] for v in (at[k], round(x), round(y))]})


def save_link(path):
    with open(path, 'rb') as fh:
        p = places(fh.read())
    if p['map'] != 'ChamplainValley':
        raise ReadError('VeinDB has no map for this world (%s).' % p['map'])
    return SITE + '/map#save=' + places_code(p)


def settings_link(info):
    return SITE + '/server#world=' + code('LVW1.', {'n': info.name, 's': info.settings})


def mods_link(share_code):
    return SITE + '/mods#list=' + share_code


def open_link(url, folder, start):
    """start = os.startfile. A long link goes through a small page of our own that only sends the browser on. -> that page's path, or None."""
    if not re.fullmatch(re.escape(SITE) + r'/[a-z]+#[a-z]+=[\w.-]+', url, re.ASCII):
        raise ValueError('not a VeinDB link')
    if len(url) <= LONGEST_LINK:
        start(url)
        return None
    path = os.path.join(folder, PAGE)
    u = html.escape(url)
    atomic_write(path, ('<!doctype html><html lang="en"><meta charset="utf-8"><title>Opening VeinDB</title><p>Opening VeinDB. '
                       'If nothing happens, <a id="go" href="%s">open it here</a>.</p><script>location.replace(document.getElementById("go").href)</script></html>\n' % u).encode())
    start(path)
    return path


def clear(folder):
    """The page is only needed for a moment and holds what was handed over."""
    try:
        os.remove(os.path.join(folder, PAGE))
    except OSError:
        pass
