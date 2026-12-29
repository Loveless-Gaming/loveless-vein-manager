# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
r"""One game + one data root + one mod set: the state the GUI and CLI work against.

  profile  = the mod ids that should be deployed (state.json 'profile'); named profiles live in <data>\profiles\
  overlays = the user's own setting changes per mod file, re-applied on every deploy and after mod updates
             (settings.json 'overlays' = {mod id: {archive-relative file: {path: value}}})
Fixes on files a mod owns become overlays (so the next deploy keeps them); fixes on files nobody manages are direct
edits owned by 'fix'; disabling a managed mod removes it from the profile. All of them come back as a Plan to approve.
"""
import json, os

from .core import DataRoot, load_json, save_json, game_path, rel_key, norm_rel
from .deploy import Ledger, Target, apply, make_plan
from .library import Library
from .manifest import ManifestError, ModSet, build_targets
from . import inicfg, luacfg, sources


class SessionError(Exception):
    pass


class Session:
    def __init__(self, game, data, set_path=None):
        self.game = os.path.abspath(game)
        self.data = data if isinstance(data, DataRoot) else DataRoot(data)
        st = self.state()
        self.set_path = set_path or (st.get('profile') or {}).get('set')
        self.lib = Library(self.data)
        self.reload_set()

    def reload_set(self):
        self.modset = sources.merged(ModSet.load(self.set_path) if self.set_path else None, sources.load(self.data), self.lib)

    # ------------------------------------------------------------ state
    def state(self):
        return load_json(self.data.file('state.json'), {}) or {}

    def _save_state(self, st):
        save_json(self.data.file('state.json'), st)

    def ledger(self):
        return Ledger(self.data, self.game)

    def profile_ids(self):
        p = (self.state().get('profile') or {})
        if p.get('ids') is not None:
            return list(p['ids'])
        return sorted(m for m in self.ledger().mods() if m not in ('fix', 'retire'))

    def set_profile(self, ids):
        st = self.state()
        st['profile'] = {'set': self.set_path, 'ids': list(ids)}
        self._save_state(st)

    def overlays(self):
        return (self.data.settings().get('overlays') or {})

    def add_overlay(self, mod, src, changes):
        s = self.data.settings()
        ov = s.setdefault('overlays', {}).setdefault(mod, {}).setdefault(src, {})
        ov.update(changes)
        self.data.save_settings(s)

    # named profiles
    def profiles(self):
        return sorted(f[:-5] for f in os.listdir(self.data.profiles) if f.endswith('.json'))

    def save_named_profile(self, name, ids=None):
        save_json(os.path.join(self.data.profiles, name + '.json'), {'set': self.set_path, 'ids': ids or self.profile_ids()})

    def load_named_profile(self, name):
        d = load_json(os.path.join(self.data.profiles, name + '.json'))
        if not d:
            raise SessionError('no profile %s' % name)
        return d['ids']

    def rename_profile(self, old, new):
        os.replace(os.path.join(self.data.profiles, old + '.json'), os.path.join(self.data.profiles, new + '.json'))

    def delete_profile(self, name):
        if name in self.profiles():
            os.remove(os.path.join(self.data.profiles, name + '.json'))

    # ------------------------------------------------------------ planning
    def _require_set(self):
        if not self.modset:
            raise SessionError('no mod set loaded')

    def import_ids(self, ids):
        from .cli import import_set
        import_set(self.modset, self.lib, ids, out=lambda *_: None)

    def plan_profile(self, ids, label=None, extra_retire=()):
        """The game should hold exactly these mods (plus files owned by 'fix')."""
        self._require_set()
        self.import_ids(ids)
        targets, notes = build_targets(self.modset, ids, self.lib, overlays=self.overlays())
        led = self.ledger()
        scope = (set(led.mods()) - {'fix'}) | set(ids)
        top = max([self.modset.by_id[i].get('batch') or 0 for i in ids] or [0])
        retire = [r['path'] for r in self.modset.retire if r.get('batch', 1) <= top]
        p = make_plan(self.game, targets, led, scope=scope, label=label or 'profile (%d mods)' % len(ids),
                      retire=list(retire) + list(extra_retire))
        p.notes = notes
        return p

    def plan_batch(self, batch):
        self._require_set()
        return self.plan_profile(self.modset.ids_through(batch), label='%s batch<=%d' % (self.modset.name, batch))

    # ------------------------------------------------------------ snapshots (so undo also restores settings + profile)
    def _snap_path(self):
        return os.path.join(self.data.ledger, 'session-snapshots.json')

    def _snapshot(self):
        return {'overlays': json.loads(json.dumps(self.overlays())), 'profile': self.state().get('profile'),
                'use': sources.load(self.data)['use']}

    def _remember(self, tid, snap):
        snaps = load_json(self._snap_path(), {}) or {}
        snaps[tid] = snap
        save_json(self._snap_path(), snaps)

    def apply(self, plan, approve, ids=None, check_process=True):
        snap = self._snapshot()
        tid = apply(plan, self.data, approve, check_process=check_process)
        self._remember(tid, snap)
        if ids is not None:
            self.set_profile(ids)
        return tid

    def undo(self, txn_id=None, force=False, check_process=True):
        """Undo the newest (or given) change: files from its backups, plus the user settings (overlays) and the mod
        selection as they were before it. -> (txn id, files left alone because they changed since)."""
        from .deploy import undo as _undo
        tid, problems = _undo(self.data, self.game, txn_id, force=force, check_process=check_process)
        snap = (load_json(self._snap_path(), {}) or {}).get(tid)
        if snap is not None:
            s = self.data.settings()
            if snap['overlays']:
                s['overlays'] = snap['overlays']
            else:
                s.pop('overlays', None)
            self.data.save_settings(s)
            st = self.state()
            if snap['profile'] is None:
                st.pop('profile', None)
            else:
                st['profile'] = snap['profile']
            self._save_state(st)
            if 'use' in snap:
                sources.save(self.data, dict(sources.load(self.data), use=snap['use']))
                self.reload_set()
        return tid, problems

    # ------------------------------------------------------------ versions (updates and going back)
    def plan_use(self, mod_id, version):
        """Switch a mod to another version in the library. -> Plan (saved only by apply_use), or None if the mod is off:
        then only the choice is saved and the game is not touched."""
        plan, left = self.plan_uses({mod_id: version})
        if left:
            raise SessionError(left[mod_id])
        return plan

    def plan_uses(self, wanted):
        """The same for several mods in one plan, so one approval and one undo cover them all. wanted: {mod id: version}
        -> (Plan or None as above, {mod id: why it was left out}). One mod that cannot be switched never stops the others."""
        self._require_set()
        use, left, done = sources.load(self.data)['use'], {}, {}
        old, ids, base_set = self.modset, self.profile_ids(), ModSet.load(self.set_path) if self.set_path else None
        new = old
        for mod_id, version in wanted.items():
            m = old.by_id[mod_id]
            why, base = sources.needs_review(m), m.get('set_version') or m['version']
            if why and version != base:
                left[mod_id] = '%s %s stays in the library but cannot be switched on here: %s.' % (m['name'], version, why)
                continue
            if not self.lib.has(mod_id, version):
                left[mod_id] = '%s %s is not in the library' % (mod_id, version)
                continue
            trial = {k: v for k, v in use.items() if k != mod_id}
            if version != base:
                trial[mod_id] = {'version': version, 'base': base}
            ms = sources.merged(base_set, dict(sources.load(self.data), use=trial), self.lib)
            try:
                build_targets(ms, [mod_id], self.lib, overlays=self.overlays())     # fails here if the new files do not fit
            except (ManifestError, KeyError, ValueError, OSError) as e:
                left[mod_id] = str(e)
                continue
            use, new, done[mod_id] = trial, ms, '%s: %s -> %s' % (mod_id, m['version'], version)
        if not done:
            return None, left
        if not set(done) & set(ids):
            sources.save(self.data, dict(sources.load(self.data), use=use))
            self.modset = new
            return None, left
        try:
            self.modset = new
            plan = self.plan_profile(ids, label='; '.join(done.values()) if len(done) == 1 else 'update %d mods: %s' % (len(done), ', '.join(done)))
        finally:
            self.modset = old
        plan.pending_use = use
        return plan, left

    def apply_use(self, plan, approve, check_process=True):
        snap = self._snapshot()
        tid = None if plan.empty else apply(plan, self.data, approve, check_process=check_process)
        if tid:
            self._remember(tid, snap)
        sources.save(self.data, dict(sources.load(self.data), use=plan.pending_use))
        self.reload_set()
        return tid

    # ------------------------------------------------------------ fixes
    def plan_fix(self, fix, choice=None):
        """-> (Plan, ids after the fix, description). The overlay part of a fix is saved only when the plan is applied
        (apply_fix), so a cancelled fix changes nothing."""
        steps = self._flatten(fix, choice)
        ids = self.profile_ids()
        led = self.ledger()
        pending_overlays, direct, retire, desc = [], {}, [], []
        for s in steps:
            a = s['action']
            if a in ('config', 'ini'):
                rel = norm_rel(s['rel'])
                e = led.files.get(rel_key(rel))
                if e and e['mod'] not in ('fix', 'retire'):
                    src = e.get('src') or self._src_for(e['mod'], rel)
                    if not src:
                        raise SessionError('cannot find %s in %s\'s library files' % (rel, e['mod']))
                    pending_overlays.append((e['mod'], src, s['changes']))
                    desc.append('%s: %s (kept across updates)' % (e['mod'], ', '.join('%s=%r' % kv for kv in s['changes'].items())))
                else:
                    p = game_path(self.game, rel)
                    text = direct.get(rel) or open(p, 'rb').read().decode('utf-8-sig', 'replace')
                    mod = inicfg if (a == 'ini' or rel.lower().endswith('.ini')) else luacfg
                    text, _ = mod.set_values(text, s['changes'])
                    direct[rel] = text
                    desc.append('%s: %s' % (rel.rsplit('/', 3)[-3] if rel.count('/') > 3 else rel,
                                            ', '.join('%s=%r' % kv for kv in s['changes'].items())))
            elif a == 'retire':
                retire += s['paths']
                desc.append('remove (backed up): %s' % ', '.join(s['paths'][:3]))
            elif a in ('disable-file', 'disable-folder'):
                for path in s['paths']:
                    owners = {e['mod'] for k, e in led.files.items() if k == rel_key(path) or k.startswith(rel_key(path) + '/')}
                    owners -= {'fix', 'retire'}
                    if owners:
                        ids = [i for i in ids if i not in owners]
                        desc.append('turn off %s' % ', '.join(sorted(owners)))
                    else:
                        retire.append(path)
                        desc.append('remove (backed up): %s' % path)
            elif a == 'disable':
                ids = [i for i in ids if i not in s['mods']]
                desc.append('turn off %s' % ', '.join(s['mods']))
            else:
                raise SessionError('unknown fix action %s' % a)
        # build: profile targets (with the pending overlays) + direct edits
        saved = self.data.settings()
        if pending_overlays:
            s2 = load_json(self.data.file('settings.json'), {}) or {}
            for mod, src, ch in pending_overlays:
                s2.setdefault('overlays', {}).setdefault(mod, {}).setdefault(src, {}).update(ch)
            overlays = s2.get('overlays')
        else:
            overlays = saved.get('overlays')
        targets = []
        if self.modset and (pending_overlays or ids != self.profile_ids()):
            self.import_ids(ids)
            targets, _ = build_targets(self.modset, ids, self.lib, overlays=overlays)
            scope = (set(led.mods()) - {'fix'}) | set(ids)
        else:
            scope = set()
        for rel, text in direct.items():
            targets.append(Target(rel, 'fix', data=text.encode('utf-8'), note='fix'))
        plan = make_plan(self.game, targets, led, scope=scope, label='fix: ' + '; '.join(desc)[:120], retire=retire)
        plan.pending_overlays = pending_overlays
        return plan, ids, '; '.join(desc)

    def apply_fix(self, plan, approve, ids, check_process=True):
        snap = self._snapshot()
        tid = apply(plan, self.data, approve, check_process=check_process)
        self._remember(tid, snap)
        for mod, src, ch in getattr(plan, 'pending_overlays', []):
            self.add_overlay(mod, src, ch)
        if ids != self.profile_ids():
            self.set_profile(ids)
        return tid

    def _flatten(self, fix, choice):
        if fix['action'] == 'choose':
            if choice is None:
                raise SessionError('this fix has options: pick one')
            return self._flatten(fix['options'][choice], None)
        if fix['action'] == 'multi':
            out = []
            for s in fix['steps']:
                out += self._flatten(s, None)
            return out
        return [fix]

    def _src_for(self, mod, rel):
        if not self.modset or mod not in self.modset.by_id:
            return None
        m = self.modset.by_id[mod]
        mapping, _ = self.lib.mapping(m['id'], m['version'], m.get('include'), m.get('exclude'), m.get('map'))
        for src, dst in mapping.items():
            if rel_key(dst) == rel_key(rel):
                return src
        return None
