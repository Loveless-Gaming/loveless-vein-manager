# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
r"""What happened on the last launch, and who to blame if it went wrong: the console's VeinAnalyzer over UE4SS.log and
Vein.log, pak blame over the kept Vein logs, plus a share-for-help export (scrubbed).
Vein.log stamps are UTC; UE4SS.log stamps are local time of the PC."""
import io, json, os, time, zipfile

from .core import WIN64, now_stamp, file_stamp
from . import engine


def _analyzer():
    engine._ensure_path()
    from loveless_console.core.rules import RuleSet
    from loveless_console.games.vein.analyzer import VeinAnalyzer
    from loveless_console.games.vein.rules import RULES
    return VeinAnalyzer(RuleSet(RULES))


def _read_lines(path, max_bytes=16 << 20):
    try:
        with open(path, 'rb') as fh:
            size = os.path.getsize(path)
            if size > max_bytes:
                fh.seek(size - max_bytes)
            b = fh.read()
    except OSError:
        return []
    for enc in ('utf-8-sig', 'latin-1'):
        try:
            return b.decode(enc).splitlines()
        except UnicodeDecodeError:
            continue
    return []


def last_run(game):
    """-> dict: ue4ss_version, ue4ss_up, ue4ss_fatal, started {mod: kind}, lua_errors {mod: n}, paks, outcome,
    reached (phases), crash, log times, suspects."""
    ue4ss_log = os.path.join(game, *WIN64, 'ue4ss', 'UE4SS.log')
    vein_log = os.path.join(game, 'Vein', 'Saved', 'Logs', 'Vein.log')
    a = _analyzer()
    for line in _read_lines(ue4ss_log):
        a.feed(line, 'ue4ss')
    for line in _read_lines(vein_log):
        a.feed(line, 'vein')
    a.finish()
    import re as _re
    for line in _read_lines(ue4ss_log):              # UE4SS 4 starts enabled.txt mods with a different line
        m = _re.search(r"Mod '(.+?)' has enabled\.txt, starting mod", line)
        if m:
            a.started.setdefault(m.group(1), 'Lua')
    M = engine.vein_mods()
    vtext = '\n'.join(_read_lines(vein_log)[-4000:])
    outcome = M._log_outcome(vtext) if vtext else 'no log'
    runs = M.run_outcomes(os.path.join(game, 'Vein', 'Saved', 'Logs'), [os.path.join(game, *WIN64, 'ue4ss')])
    table, suspects = M.pak_blame(runs)
    mt = lambda p: os.path.getmtime(p) if os.path.isfile(p) else None
    out = {
        'ue4ss_log_time': mt(ue4ss_log), 'vein_log_time': mt(vein_log),
        'ue4ss_version': a.ue4ss_ver, 'ue4ss_engine': a.ue4ss_engine, 'ue4ss_up': a.ue4ss_up, 'ue4ss_fatal': a.ue4ss_fatal,
        'started': dict(a.started), 'disabled': list(a.disabled), 'lua_errors': dict(a.lua_errors), 'paks': list(a.paks),
        'engine': a.engine, 'maps': list(a.maps), 'saves': a.saves, 'outcome': outcome,
        'reached': [p for p in ('loading', 'menu', 'worldload', 'ingame') if a.reached(p)],
        'crash': a.crash_info, 'runs': runs, 'pak_suspects': [(p, t, all_) for p, t, all_ in suspects],
    }
    out['suspects'] = suspects_from(out)
    return out


def suspects_from(r):
    """Ranked guesses for a bad run: [(who, why)]."""
    s = []
    if r['ue4ss_fatal'] and not r['ue4ss_up']:
        s.append(('UE4SS', 'stopped at start-up: %s (check UE4SS-settings.ini against the engine)' % r['ue4ss_fatal']))
    for p, t, in_all in r['pak_suspects']:
        s.append((p, 'mounted in %d crash(es), never a clean exit%s' % (t['crash'], ', in every crash' if in_all else '')))
    if r['crash'] and r['paks'] and 'serialize' in json.dumps(r['crash']).lower():
        s.append((', '.join(x.rsplit('/', 1)[-1] for x in r['paks']), 'crash while reading assets with these mod paks mounted'))
    for mod, n in sorted(r['lua_errors'].items(), key=lambda kv: -kv[1]):
        s.append((mod, '%d Lua error(s) this run' % n))
    if r['outcome'] == 'cut-off' and r['reached'] and r['reached'][-1] == 'menu' and not r['crash']:
        s.append(('UI mods', 'the log stops at the main menu with no crash: the game was closed there (hung or not '
                             'responding to input); suspect mods that hook or restyle menu widgets first'))
    elif r['outcome'] in ('crash', 'cut-off') and r['started'] and not r['crash']:
        last = list(r['started'])[-1]
        s.append((last, 'last mod UE4SS started before the log stopped (weak hint)'))
    return s


def summary_lines(r):
    when = time.strftime('%Y-%m-%d %H:%M', time.localtime(r['ue4ss_log_time'])) if r['ue4ss_log_time'] else '?'
    L = ['Last run (UE4SS.log %s): outcome %s; reached %s' % (when, r['outcome'], ' > '.join(r['reached']) or 'nothing')]
    L.append('UE4SS %s: %s' % (r['ue4ss_version'] or '?', 'up (event loop started)' if r['ue4ss_up'] else
                              ('STOPPED: %s' % r['ue4ss_fatal'] if r['ue4ss_fatal'] else 'did not report')))
    if r['started']:
        L.append('Mods started (%d): %s' % (len(r['started']), ', '.join('%s (%s)' % kv for kv in r['started'].items())))
    if r['lua_errors']:
        L.append('Lua errors: %s' % ', '.join('%s %d' % kv for kv in r['lua_errors'].items()))
    if r['paks']:
        L.append('Mod paks mounted: %s' % ', '.join(r['paks']))
    if r['crash']:
        L.append('Crash: %s' % (r['crash'].get('exception') or r['crash'].get('msg')))
    for who, why in r['suspects']:
        L.append('Suspect: %s: %s' % (who, why))
    return L


def export_help(game, data, findings=(), extra=None):
    """A zip for asking for help: logs, settings, mod list, findings, ledger summary. Names, Steam ids and paths are
    scrubbed with the console's Scrubber. -> zip path."""
    engine._ensure_path()
    from loveless_console.core.scrub import Scrubber
    sc = Scrubber()
    M = engine.vein_mods()
    scan = M.scan(game)
    files = {
        'UE4SS.log': os.path.join(game, *WIN64, 'ue4ss', 'UE4SS.log'),
        'UE4SS-settings.ini': os.path.join(game, *WIN64, 'ue4ss', 'UE4SS-settings.ini'),
        'mods.txt': os.path.join(game, *WIN64, 'ue4ss', 'Mods', 'mods.txt'),
        'Vein.log': os.path.join(game, 'Vein', 'Saved', 'Logs', 'Vein.log'),
    }
    out = os.path.join(data.exports, 'vein-help-%s.zip' % file_stamp())
    os.makedirs(data.exports, exist_ok=True)
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, p in files.items():
            lines = _read_lines(p, 4 << 20)
            if lines:
                z.writestr(name, sc.scrub('\n'.join(lines)))
        mods = [{k: m[k] for k in ('name', 'kind', 'on', 'keys')} for m in scan.get('mods') or []]
        z.writestr('mods.json', json.dumps(sc.scrub_obj({'mods': mods, 'paks': scan.get('paks'), 'proxy': scan.get('proxy'),
                                                         'exe_stamp': scan.get('exe_stamp')}), indent=1))
        z.writestr('findings.json', json.dumps(sc.scrub_obj([f.as_dict() if hasattr(f, 'as_dict') else f for f in findings]), indent=1))
        try:
            r = last_run(game)
            z.writestr('last-run.txt', sc.scrub('\n'.join(summary_lines(r))))
        except Exception as e:                       # noqa: BLE001
            z.writestr('last-run.txt', 'could not read: %s' % e)
        z.writestr('README.txt', 'VEIN help export from Loveless VEIN Manager, %s. Personal names, ids and paths are replaced.\n'
                   % now_stamp())
        if extra:
            z.writestr('notes.txt', sc.scrub(extra))
    return out
