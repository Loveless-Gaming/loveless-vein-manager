# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Links to veindb.com: what is in them, and above all what is not. Saves are made up here; no real one is read and no browser opens."""
import base64, json, os, re, struct, zlib
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest
QtW = pytest.importorskip('PySide6.QtWidgets')
from conftest import write
from test_gui import win                                      # noqa: F401
from test_saves import fake_save, fstr
from vmm import extras, saves, veindb

i32 = lambda *v: struct.pack('<%di' % len(v), *v)
f64 = lambda *v: struct.pack('<%dd' % len(v), *v)
NONE, GUID = fstr('None'), b'\x01' * 16
MAP, MENU = '/Game/Maps/ChamplainValley.ChamplainValley:PersistentLevel.', '/Game/Maps/MainMenu.MainMenu:PersistentLevel.'
CLASSES = ('/Game/BP_Crate_C', '/Script/Vein.LockComponent', '/Game/Cars/BP_Pickup.BP_Pickup_C', '/Script/Vein.VehicleIgnitionComponent')


def kind(n, *inner):
    return fstr(n) + i32(len(inner)) + b''.join(inner)


def prop(n, t, data, f=0):
    return fstr(n) + t + i32(len(data)) + bytes([f]) + data


def yes(n, on=True):
    return prop(n, kind('BoolProperty'), b'', 0x10 if on else 0)


def record(who, props, x, y, cls=0, level=MAP, flags=0x16):
    body = b'\0' + props + NONE + i32(0)
    out = i32(7) + struct.pack('<H', flags) + b'\x01\x02' + GUID + fstr(who) + fstr(level + who) + i32(cls, len(body)) + body + f64(0, 0, 0, 1, x, y, 9, 1, 1, 1)
    return out + (fstr('Root') + b'\x01\x02' + GUID + b'\0' * 80 if flags == 0x2be else b'')


def crate(who, x, y, n=1):
    return record(who, prop('SearchedCharacters', kind('ArrayProperty', kind('StrProperty')), i32(n) + fstr('70000000000000001') * n), x, y)


def car(who, x, y, trunk=False, glove=False):
    return record(who, yes('bSpawnedTrunk', trunk) + yes('bSpawnedGlove', glove), x, y, 2)


def wires(who, on):
    body = b'\0' + yes('bHasKey') + yes('bHotwired', on) + NONE + i32(0)
    return i32(1) + struct.pack('<H', 0x12) + b'\x01\x01' + fstr('1.Ignition') + fstr('Ignition') + fstr(MAP + who + '.Ignition') + i32(3, len(body)) + body


def built(who, what, x, y, **kw):
    owner = prop('OriginalOwner', kind('StrProperty'), fstr('abcdef0123'))
    return record(who, owner + prop('BuildObject', kind('ObjectProperty'), fstr('/Game/Build/%s.%s' % (what, what))), x, y, **kw)


def person(x, y):
    where = prop('Rotation', kind('StructProperty', kind('Quat')), b'\0' * 32, 8) + prop('Translation', kind('StructProperty', kind('Vector')), f64(x, y, 9), 8) + NONE
    return GUID + prop('PlayerCharacterData', kind('StructProperty', kind('Data')), prop('Name', kind('StrProperty'), fstr('Jane Doe')) + NONE) + prop(
        'CharacterTransform', kind('StructProperty', kind('Transform')), where) + i32(0)


THINGS = [crate('Crate_UAID_1', -1000.25, 2000), crate('Crate_UAID_2', 1, 1, 0), crate('BP_Crate_5', 5, 5), car('T_UAID_1', 1, 2, True), wires('T_UAID_1', True), car('T_77', 3, 4),
          wires('T_77', False), built('BP_Crate_7', 'BO_Crate_Large', 5, 6), built('X_UAID_8', 'BO_Crate_Large', 7, 8), built('BP_Fence_9', 'BO_Fence', 9, 9, level=MENU),
          built('BP_Fence_10', 'BO_Fence', 11, 12, flags=0x2be)]


def save(path, records=THINGS, people=(person(100, 200), person(-5, 6)), version=10, world='ChamplainValley', count=None):
    b = b'VEINSAVE' + i32(version) + fstr('My world') + struct.pack('<q', 639278212610230000) + b'\0' + fstr(world) + i32(version) + (b'\x07' * 16 if version >= 10 else b'')
    b += i32(len(CLASSES)) + b''.join(map(fstr, CLASSES)) + i32(len(records) if count is None else count) + b''.join(records)
    b += i32(1) + fstr('70000000000000001') + yes('bUnconscious') + i32(0) + i32(len(people)) + b''.join(people)
    b += i32(1) + fstr('vein.PvP') + struct.pack('<f', 1) + b'\0' * 4
    write(str(path), b)
    return b


def unpack(url, sign):
    body = url.split('=' + sign, 1)[1]
    return json.loads(zlib.decompress(base64.urlsafe_b64decode(body + '=' * (-len(body) % 4))))


@pytest.mark.parametrize('version', [8, 10])
def test_what_is_read_from_a_save(tmp_path, version):
    p = veindb.places(save(tmp_path / '1.vns', version=version))
    assert (p['name'], p['map'], p['open'], p['own']) == ('My world', 'ChamplainValley', [(-1000.25, 2000)], 1)
    assert p['people'] == [(100, 200), (-5, 6)] and p['cars'] == [('Pickup', 1, 2, 5), ('Pickup', 3, 4, 0)]
    assert p['built'] == [('Crate_Large', 5, 6), ('Fence', 11, 12)]      # not what the map makers placed, not the main menu
    d = unpack(veindb.save_link(str(tmp_path / '1.vns')), 'LVS1.')
    assert d == {'n': 'My world', 't': p['time'], 'm': 'ChamplainValley', 'k': ['Crate_Large', 'Fence', 'Pickup'], 'o': [-1000.25, 2000], 'u': 1, 'p': [100, 200, -5, 6],
                 'c': [2, 1, 2, 5, 2, 3, 4, 0], 'b': [0, 5, 6, 1, 11, 12]}
    assert not re.search('7000000|Jane|abcdef|UAID|%s' % re.escape(str(tmp_path.name)), json.dumps(d))


def test_a_save_that_does_not_fit_gives_nothing(tmp_path):
    b = save(tmp_path / '1.vns')
    end = b.rindex(fstr('vein.PvP')) - 4
    for n in range(end):
        with pytest.raises(veindb.ReadError):
            veindb.places(b[:n])
    for i in range(8, end, 3):                                 # any byte wrong: a result or a clean refusal
        try:
            veindb.places(b[:i] + bytes([b[i] ^ 0xff]) + b[i + 1:])
        except veindb.ReadError:
            pass
    for kw, words in (({'version': 11}, 'format'), ({'count': 10}, 'end'), ({'count': 12}, 'end'), ({'world': 'Elsewhere'}, 'no map')):
        save(tmp_path / 'x.vns', **kw)
        with pytest.raises(veindb.ReadError, match=words):
            veindb.save_link(str(tmp_path / 'x.vns'))


def test_unknown_flags_need_one_clear_way_on(tmp_path):
    odd = [crate('A_UAID_1', 1, 2).replace(struct.pack('<H', 0x16), struct.pack('<H', 0x56), 1), crate('B_UAID_2', 3, 4)]
    assert veindb.places(save(tmp_path / '1.vns', odd))['open'] == [(1, 2), (3, 4)]
    with pytest.raises(veindb.ReadError):
        veindb.places(save(tmp_path / '1.vns', odd[::-1]))     # the last one: nothing after it can tell


def test_short_links_open_at_once_long_ones_through_a_page(tmp_path):
    seen = []
    assert veindb.open_link(veindb.SITE + '/mods#list=LVM1.abc', str(tmp_path), seen.append) is None and seen == ['https://veindb.com/mods#list=LVM1.abc'] and not os.listdir(tmp_path)
    url = veindb.SITE + '/map#save=LVS1.' + 'a' * 9000
    page = veindb.open_link(url, str(tmp_path), seen.append)
    text = open(page, encoding='utf-8').read()
    assert seen[1] == page and text.count(url) == 1 and 'http' not in text.replace(url, '')
    veindb.clear(str(tmp_path))
    veindb.clear(str(tmp_path))
    assert not os.listdir(tmp_path)
    for bad in ('https://evil.example/map#save=a', veindb.SITE + '/map#save="><script>', veindb.SITE + '/map?x=1', veindb.SITE + '/map#save=a\n'):
        with pytest.raises(ValueError):
            veindb.open_link(bad, str(tmp_path), seen.append)


def test_the_buttons(win, tmp_path):                           # noqa: F811
    tab, folder = win.saves_page, saves.save_dir()
    press = lambda words: next(b for b in tab.findChildren(QtW.QPushButton) if b.text() == words).click()
    press('Show on the VeinDB map')
    assert win.msgs[-1][:2] == ('warn', 'Choose one save first.')
    save(os.path.join(folder, '1.vns'))
    before = open(os.path.join(folder, '1.vns'), 'rb').read()
    tab.reload()
    press('Show on the VeinDB map')
    assert win.msgs[-2][:1] == ('start',) and unpack(win.msgs[-2][1], 'LVS1.')['n'] == 'My world' and 'isn\'t sent' in win.msgs[-1][1]
    press('World settings on VeinDB')
    assert unpack(win.msgs[-2][1], 'LVW1.') == {'n': 'My world', 's': {'vein.PvP': 1}}
    assert 'isn\'t sent' not in win.msgs[-1][1] and 'in its address' in win.msgs[-1][1]
    win.check_on_veindb()
    assert win.msgs[-1][:2] == ('warn', 'Switch on at least one mod first.')
    ids = [m['id'] for m in win.session.modset.mods if m['status'] == 'install'][:2]
    win.use_list(ids)
    win.check_on_veindb()
    url = win.msgs[-2][1]
    assert url.startswith(veindb.SITE + '/mods#list=LVM1.') and len(extras.read_code(url)[1]) == len(win.checked_ids()) >= 1
    assert open(os.path.join(folder, '1.vns'), 'rb').read() == before and os.listdir(folder) == ['1.vns']
    fake_save(os.path.join(folder, '2.vns'))
    tab.reload()
    row = next(r for r in range(tab.table.rowCount()) if tab.table.item(r, 1).text() == '2.vns')
    tab.table.selectRow(row)
    press('Show on the VeinDB map')
    assert win.msgs[-1][0] == 'warn' and 'can\'t be read to the end' in win.msgs[-1][1]
