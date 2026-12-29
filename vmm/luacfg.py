# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
r"""Read and edit the values in a UE4SS mod's config.lua without touching anything else (comments, order, spacing).

Forms seen in VEIN mods (2026-12):
  C.STORAGE_MULTIPLIER = 1.65   -- help            (Homestead: local C = {} ... return C)
  return { REQUIRE_ITEM = true, FRAME_COLOR = { R = 0.03 } }   (GPSMinimap)
  local Config = { Multiplier = 10, EnabledCategories = { vehicles = true } }   (WeightX10, ItemAndContainerModifier)
Paths are dotted: "STORAGE_MULTIPLIER", "EnabledCategories.vehicles". Only plain literals (number, string, true, false,
nil, optionally negative) are editable; anything computed is listed as 'expr' and left alone. Code inside functions and
blocks is ignored.
"""
import re

KEYWORD_OPEN = {'function', 'if', 'do', 'repeat'}
KEYWORD_CLOSE = {'end', 'until'}
_TOKEN = re.compile(r'''
  (?P<ws>\s+)
| (?P<lcomment>--\[(?P<lceq>=*)\[.*?\](?P=lceq)\])
| (?P<comment>--[^\n]*)
| (?P<lstring>\[(?P<lseq>=*)\[.*?\](?P=lseq)\])
| (?P<string>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')
| (?P<number>0[xX][0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)
| (?P<name>[A-Za-z_]\w*)
| (?P<op>\.\.\.|\.\.|==|~=|<=|>=|::|[-+*/%^#&~|<>=(){}\[\];:,.])
''', re.S | re.X)

LITERAL_KW = {'true': True, 'false': False, 'nil': None}
_ESC = {'n': '\n', 't': '\t', 'r': '\r', '\\': '\\', '"': '"', "'": "'", '0': '\0'}


class Tok:
    __slots__ = ('kind', 'text', 'start', 'end', 'line')

    def __init__(self, kind, text, start, end, line):
        self.kind, self.text, self.start, self.end, self.line = kind, text, start, end, line

    def __repr__(self):
        return '%s:%r' % (self.kind, self.text)


def tokenize(text):
    out, pos, line = [], 0, 1
    n = len(text)
    while pos < n:
        m = _TOKEN.match(text, pos)
        if not m:
            raise ValueError('Lua tokenizer: unexpected %r at line %d' % (text[pos:pos + 10], line))
        kind = m.lastgroup
        if kind in ('lceq', 'lseq'):
            kind = 'lcomment' if m.group('lcomment') else 'lstring'
        t = m.group(0)
        if kind not in ('ws',):
            k = {'lcomment': 'comment', 'lstring': 'string'}.get(kind, kind)
            out.append(Tok(k, t, m.start(), m.end(), line))
        line += t.count('\n')
        pos = m.end()
    return out


def _decode_string(t):
    if t.startswith('['):
        body = t[t.index('[', 1) + 1:]
        eq = t[1:t.index('[', 1)]
        body = body[:-(len(eq) + 2)]
        return body[1:] if body.startswith('\n') else body
    body = t[1:-1]
    return re.sub(r'\\(.)', lambda m: _ESC.get(m.group(1), m.group(1)), body)


def _num(t):
    if t.lower().startswith('0x'):
        return int(t, 16)
    if re.fullmatch(r'\d+', t):
        return int(t)
    return float(t)


def to_lua(value):
    if value is True:
        return 'true'
    if value is False:
        return 'false'
    if value is None:
        return 'nil'
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        return '"%s"' % value.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n')
    raise TypeError('cannot write %r to Lua' % (value,))


class Entry:
    __slots__ = ('path', 'kind', 'value', 'start', 'end', 'line', 'comment')

    def __init__(self, path, kind, value, start, end, line, comment=''):
        self.path, self.kind, self.value, self.start, self.end, self.line, self.comment = path, kind, value, start, end, line, comment

    @property
    def editable(self):
        return self.kind in ('number', 'string', 'bool', 'nil')

    def __repr__(self):
        return 'Entry(%s=%r %s)' % (self.path, self.value, self.kind)


class LuaConfig:
    def __init__(self, text):
        self.text = text
        self.toks = [t for t in tokenize(text)]
        self.entries = {}
        self._parse()

    # ------------------------------------------------------------ parse
    def _parse(self):
        toks = [t for t in self.toks if t.kind != 'comment']
        comments = [t for t in self.toks if t.kind == 'comment']
        self._comments_by_line = {}
        for c in comments:
            self._comments_by_line.setdefault(c.line, c.text[2:].strip() if not c.text.startswith('--[') else '')
        self._t = toks
        i, depth, tables = 0, 0, set()
        while i < len(toks):
            t = toks[i]
            if t.kind == 'name' and t.text in KEYWORD_OPEN:
                depth += 1
                i += 1
                continue
            if t.kind == 'name' and t.text in KEYWORD_CLOSE:
                depth = max(0, depth - 1)
                i += 1
                continue
            if depth:
                i += 1
                continue
            # return { ... }
            if t.kind == 'name' and t.text == 'return' and i + 1 < len(toks) and toks[i + 1].text == '{':
                i = self._table(i + 1, ())
                continue
            # [local] NAME = { ... }   (a config table: its keys are top level)
            j = i + 1 if (t.kind == 'name' and t.text == 'local') else i
            if (j + 2 < len(toks) and toks[j].kind == 'name' and toks[j + 1].text == '=' and toks[j + 2].text == '{'):
                tables.add(toks[j].text)
                i = self._table(j + 2, ())
                continue
            # T.A.B = value   or   NAME = value
            if t.kind == 'name' and t.text not in ('local', 'return'):
                path, k = [t.text], i + 1
                while k + 1 < len(toks) and toks[k].text == '.' and toks[k + 1].kind == 'name':
                    path.append(toks[k + 1].text)
                    k += 2
                if k < len(toks) and toks[k].text == '=':
                    if len(path) > 1 and path[0] in tables:
                        path = path[1:]
                    if k + 1 < len(toks) and toks[k + 1].text == '{':
                        i = self._table(k + 1, tuple(path))
                        continue
                    i = self._value(k + 1, tuple(path), statement=True)
                    continue
            i += 1

    def _table(self, i, prefix):
        """toks[i] is '{'; returns the index after the matching '}'."""
        toks = self._t
        if toks[i].text != '{':
            raise ValueError('expected a table')
        i += 1
        idx = 0
        while i < len(toks) and toks[i].text != '}':
            t = toks[i]
            key = None
            if t.kind == 'name' and i + 1 < len(toks) and toks[i + 1].text == '=' and (i + 2 >= len(toks) or toks[i + 2].text != '='):
                key, i = t.text, i + 2
            elif t.text == '[' and i + 3 < len(toks) and toks[i + 1].kind in ('string', 'number') and toks[i + 2].text == ']' \
                    and toks[i + 3].text == '=':
                k = toks[i + 1]
                key = _decode_string(k.text) if k.kind == 'string' else k.text
                i += 4
            else:
                idx += 1
                key = '[%d]' % idx
            path = prefix + (key,)
            if i < len(toks) and toks[i].text == '{':
                i = self._table(i, path)
            else:
                i = self._value(i, path, statement=False)
            if i < len(toks) and toks[i].text in (',', ';'):
                i += 1
        return i + 1

    def _value(self, i, path, statement):
        toks = self._t
        if i >= len(toks):
            return i
        start = i
        neg = toks[i].text == '-' and i + 1 < len(toks) and toks[i + 1].kind == 'number'
        if neg:
            i += 1
        t = toks[i]
        stop = {',', ';', '}'} if not statement else set()
        nxt = toks[i + 1] if i + 1 < len(toks) else None
        simple_next = nxt is None or nxt.text in stop or (statement and nxt.line > t.line and nxt.text not in
                                                           ('..', '+', '-', '*', '/', 'or', 'and', '(', '[', '.', ':', '%', '^'))
        if statement and nxt is not None and nxt.line == t.line and nxt.text not in ('..', '+', '-', '*', '/', 'or', 'and', '(',
                                                                                     '[', '.', ':', '%', '^', '=', ','):
            simple_next = True
        kind = value = None
        if simple_next:
            if t.kind == 'number':
                kind, value = 'number', (-_num(t.text) if neg else _num(t.text))
            elif t.kind == 'string' and not neg:
                kind, value = 'string', _decode_string(t.text)
            elif t.kind == 'name' and t.text in LITERAL_KW and not neg:
                kind = 'nil' if t.text == 'nil' else 'bool'
                value = LITERAL_KW[t.text]
        key = '.'.join(path)
        if kind:
            self.entries[key] = Entry(key, kind, value, toks[start].start, t.end, t.line, self._comments_by_line.get(t.line, ''))
            return i + 1
        # an expression: skip to the end of the field (table) or the line (statement)
        depth, j = 0, i
        while j < len(toks):
            x = toks[j]
            if x.text in ('(', '{', '['):
                depth += 1
            elif x.text in (')', '}', ']'):
                if depth == 0:
                    break
                depth -= 1
            elif depth == 0 and not statement and x.text in (',', ';'):
                break
            elif depth == 0 and statement and j > i and x.line > toks[j - 1].line and toks[j - 1].text not in ('..', '+', '-', '*', '/',
                                                                                                                  'or', 'and', '=', ','):
                break
            j += 1
        end_tok = toks[max(i, j - 1)]
        self.entries[key] = Entry(key, 'expr', self.text[toks[start].start:end_tok.end], toks[start].start, end_tok.end, t.line,
                                  self._comments_by_line.get(t.line, ''))
        return j

    # ------------------------------------------------------------ api
    def get(self, path, default=None):
        e = self.entries.get(path)
        return e.value if e and e.editable else default

    def values(self):
        return {k: e.value for k, e in self.entries.items() if e.editable}

    def set(self, path, value):
        """-> new text with that one literal replaced (the object is updated too)."""
        e = self.entries.get(path)
        if e is None:
            raise KeyError('%s is not set in this config' % path)
        if not e.editable:
            raise ValueError('%s is computed (%s), not a plain value' % (path, e.value))
        if type(e.value) is type(value) and e.value == value:
            return self.text                       # same value: keep the author's spelling (4.0, 0.10, 0x10)
        new = to_lua(value)
        self.text = self.text[:e.start] + new + self.text[e.end:]
        self.__init__(self.text)
        return self.text


def set_values(text, changes):
    """Apply {path: value}; -> (new_text, {path: old_value}). Raises KeyError/ValueError on the first bad path."""
    cfg = LuaConfig(text)
    old = {}
    for path, v in changes.items():
        old[path] = cfg.get(path)
        cfg.set(path, v)
    return cfg.text, old
