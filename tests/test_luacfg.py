# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
import pytest
from vmm.luacfg import LuaConfig, set_values, to_lua

SAMPLE = '''-- header
local C = {}
C.STORAGE_MULTIPLIER  = 1.65   -- crates
C.WORKBENCH_SIZE      = 5000   -- lbs
C.QUICKSTACK_KEY      = "F7"
C.NEG = -2
C.EXPR = 3 * 2
C.KEYS = {
    ACTION = "F2",            -- the key
    CLOSE  = 'BACKSPACE',
}
C.LIST = { "a", "b" }
local function f() C.STORAGE_MULTIPLIER = 99 end
return C
'''


def test_reads_values_and_comments():
    c = LuaConfig(SAMPLE)
    assert c.get('STORAGE_MULTIPLIER') == 1.65
    assert c.get('WORKBENCH_SIZE') == 5000
    assert c.get('QUICKSTACK_KEY') == 'F7'
    assert c.get('NEG') == -2
    assert c.entries['EXPR'].kind == 'expr'
    assert c.get('KEYS.ACTION') == 'F2' and c.get('KEYS.CLOSE') == 'BACKSPACE'
    assert c.get('LIST.[2]') == 'b'
    assert c.entries['STORAGE_MULTIPLIER'].comment == 'crates'


def test_edit_keeps_everything_else():
    new, old = set_values(SAMPLE, {'STORAGE_MULTIPLIER': 1, 'WORKBENCH_SIZE': None, 'QUICKSTACK_KEY': None, 'KEYS.ACTION': 'ALT+F2'})
    assert old == {'STORAGE_MULTIPLIER': 1.65, 'WORKBENCH_SIZE': 5000, 'QUICKSTACK_KEY': 'F7', 'KEYS.ACTION': 'F2'}
    assert 'C.STORAGE_MULTIPLIER  = 1   -- crates' in new
    assert 'C.WORKBENCH_SIZE      = nil   -- lbs' in new
    assert 'ACTION = "ALT+F2",            -- the key' in new
    assert 'C.STORAGE_MULTIPLIER = 99' in new          # code inside the function untouched
    assert new.count('\n') == SAMPLE.count('\n')


def test_refuses_unknown_and_computed():
    c = LuaConfig(SAMPLE)
    with pytest.raises(KeyError):
        c.set('NOPE', 1)
    with pytest.raises(ValueError):
        c.set('EXPR', 1)


def test_return_table_and_local_table_forms():
    t = 'return {\n  REQUIRE_ITEM = true, -- x\n  COLOR = { R = 0.03 },\n}\n'
    assert set_values(t, {'REQUIRE_ITEM': False})[0] == t.replace('true', 'false')
    t2 = 'local Config = {\n  Multiplier = 10,\n  EnabledCategories = { vehicles = true, ["odd key"] = 1 },\n}\nreturn Config\n'
    c = LuaConfig(t2)
    assert c.get('EnabledCategories.vehicles') is True and c.get('EnabledCategories.odd key') == 1
    assert 'vehicles = false' in c.set('EnabledCategories.vehicles', False)


def test_to_lua():
    assert to_lua('a"b') == '"a\\"b"' and to_lua(2.5) == '2.5' and to_lua(None) == 'nil'
