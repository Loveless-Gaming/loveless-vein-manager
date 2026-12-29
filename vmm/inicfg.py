# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
r"""INI read/edit that keeps everything else byte for byte (comments, blank lines, order, line endings).
Used for UE4SS-settings.ini and GameUserSettings.ini. Keys are 'Section.Key'; matching is case-insensitive."""
import re

_SEC = re.compile(r'^\s*\[([^\]]+)\]\s*$')
_KV = re.compile(r'^(\s*)([^;#=\s][^=]*?)(\s*=\s*)(.*?)(\s*)$')


class IniDoc:
    def __init__(self, text):
        self.text = text
        self.nl = '\r\n' if '\r\n' in text else '\n'
        self.lines = text.split(self.nl)

    def items(self):
        """-> [(section, key, value, line index)] in file order."""
        out, sec = [], ''
        for i, line in enumerate(self.lines):
            m = _SEC.match(line)
            if m:
                sec = m.group(1).strip()
                continue
            if line.lstrip().startswith((';', '#')):
                continue
            m = _KV.match(line)
            if m:
                out.append((sec, m.group(2).strip(), m.group(4), i))
        return out

    def get(self, key, default=None):
        sec, _, k = key.rpartition('.')
        for s, kk, v, _ in self.items():
            if s.lower() == sec.lower() and kk.lower() == k.lower():
                return v
        return default

    def as_dict(self):
        return {'%s.%s' % (s, k): v for s, k, v, _ in self.items()}

    def set(self, key, value, add=False):
        sec, _, k = key.rpartition('.')
        value = str(value).lower() if isinstance(value, bool) else str(value)
        for s, kk, v, i in self.items():
            if s.lower() == sec.lower() and kk.lower() == k.lower():
                m = _KV.match(self.lines[i])
                self.lines[i] = m.group(1) + m.group(2) + m.group(3) + value + m.group(5)
                self.text = self.nl.join(self.lines)
                return self.text
        if not add:
            raise KeyError('%s not in this ini' % key)
        # add under the section (create it at the end if missing)
        last, insec = None, False
        for i, line in enumerate(self.lines):
            m = _SEC.match(line)
            if m:
                insec = m.group(1).strip().lower() == sec.lower()
                if insec:
                    last = i
            elif insec and line.strip():
                last = i
        if last is None:
            if self.lines and self.lines[-1] == '':
                self.lines[-1:] = ['[%s]' % sec, '%s = %s' % (k, value), '']
            else:
                self.lines += ['', '[%s]' % sec, '%s = %s' % (k, value)]
        else:
            self.lines.insert(last + 1, '%s = %s' % (k, value))
        self.text = self.nl.join(self.lines)
        return self.text


def set_values(text, changes, add=False):
    d = IniDoc(text)
    old = {}
    for k, v in changes.items():
        old[k] = d.get(k)
        d.set(k, v, add=add)
    return d.text, old
