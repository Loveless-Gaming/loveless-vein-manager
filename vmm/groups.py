# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""What a mod is for, in words a player uses. Nexus files every VEIN mod under 'Miscellaneous', so the group comes from the
user's own choice, else the set's tags, else words in the name and summary."""
import re

LOADER, OTHER, ASIDE = 'Needed by other mods', 'Other', 'Set aside'
GROUPS = ('Building and storage', 'Crafting', 'Interface', 'Farming and home', 'Weapons and gear', 'Vehicles', 'World and zombies',
          'Character', 'Performance and graphics', 'Languages')
ORDER = (LOADER,) + GROUPS + (OTHER, ASIDE)
PICTURE = {LOADER: 'loader', 'Building and storage': 'storage', 'Crafting': 'crafting', 'Interface': 'interface', 'Farming and home': 'farming',
           'Weapons and gear': 'weapons', 'Vehicles': 'vehicles', 'World and zombies': 'world', 'Character': 'character',
           'Performance and graphics': 'graphics', 'Languages': 'interface'}
TAGS = {'loader': LOADER, 'capacity': 'Building and storage', 'storage': 'Building and storage', 'furniture': 'Building and storage',
        'crafting': 'Crafting', 'hud': 'Interface', 'menu': 'Interface', 'ui': 'Interface', 'map': 'Interface', 'minimap': 'Interface',
        'settings': 'Interface', 'farming': 'Farming and home', 'heating': 'Farming and home', 'weapons': 'Weapons and gear', 'items': 'Weapons and gear',
        'vehicles': 'Vehicles', 'spawns': 'World and zombies', 'quest': 'World and zombies', 'perks': 'Character', 'cheat': 'Character',
        'new-game': 'Character', 'loadout': 'Character', 'graphics': 'Performance and graphics'}
# first match wins, so the narrow words come before the wide ones
WORDS = (
    (LOADER, r'^ue4ss|^modkit|\basi loader|mod ?loader|\blibrary\b|mod manager|server manager'),
    ('Languages', r'translat|localiz|locali[sz]ation|traduc|tlumacz|t[u\u00fc]rk[c\u00e7]e|deutsch|\bkorean|\bjapanese|french|german|\b[a-z]{2}[ _](?:br|at)$'),
    ('Performance and graphics', r'\bfps\b|performance|graphics|shader|reshade|dlss|\bfsr\b|stutter|optimi[sz]|lighting|\bfog\b|texture|visuals?\b|\blod\b'),
    ('Vehicles', r'vehicles?\b|\bcars?\b|trucks?\b|helicopters?|blackhawk|uh-?60|driving|\bfuel\b|\btrunk\b|\bengines?\b|motorcycle|\bbikes?\b'),
    ('Farming and home', r'farm|sprinkler|\bcrops?\b|\bseeds?\b|garden|livestock|chickens?\b|heater|generator|electric|\bpower\b|\bsolar\b|cooking|homecook|\bfood\b|\bwater'),
    ('Building and storage', r'storage|stor(?:e|ing)\b|container|crates?\b|stash|backpack|carry|weight|stack|inventory|build(?:ing)?\b|furniture|\bbase\b|\bwalls?\b|\bdoors?\b|decor'),
    ('Crafting', r'craft|workbench|\bbench|salvag|scrap|repair|tools?\b'),
    ('Interface', r'\bhud\b|\bui\b|interface|\bmap\b|mini-?map|compass|waypoint|marker|\bmenu\b|wheel|crosshair|\bfonts?\b|counter|tooltip|widget|camera|\bfov\b|third.person|translation'),
    ('Weapons and gear', r'weapon|\bguns?\b|\bammo|rifle|pistol|\bmelee|armou?r|cloth|outfit|\bgear\b|suppressor|\bscope|sight|\bknife|\baxe\b|\bskins?\b'),
    ('World and zombies', r'zombie|infected|\bhorde|spawn|\bloot|npc|\bquest|weather|\bday\b|\bnight\b|\btime\b|difficulty|\bworld\b|\banimals?\b'),
    ('Character', r'perk|skills?\b|\bxp\b|experience|level|stamina|hunger|thirst|health|sleep|character|player|cheat|god ?mode|trainer|starter|occupation|speed'))
_RX = tuple((g, re.compile(rx, re.I)) for g, rx in WORDS)


def guess(name, summary=''):
    for text in (name, summary):
        for g, rx in _RX:
            if rx.search(text or '') and (text is name or g not in (LOADER, 'Languages')):     # a summary may only say 'needs UE4SS'
                return g
    return OTHER


def group_of(m, chosen=None, known=None):
    """The group a listed mod is shown in."""
    if m.get('status') in ('skip', 'needs-fix'):
        return ASIDE
    if chosen:
        return chosen
    if m.get('kind') in ('ue4ss', 'asi-loader'):
        return LOADER
    if (known or {}).get('group'):
        return known['group']
    hit = {TAGS[t] for t in m.get('tags') or [] if t in TAGS}
    return min(hit, key=ORDER.index) if hit else guess(m['name'], (known or {}).get('about', ''))


def keys_text(keys):
    """'Z (was L)' -> 'Z', 'Q (hold)' -> 'Hold Q', 'CTRL+F6' -> 'Ctrl+F6'."""
    out = []
    for k in keys or []:
        k = str(k)
        hold = '(hold)' in k.lower()
        k = re.sub(r'\s*\(.*', '', k).strip()
        k = re.sub(r'^((?:(?:CTRL|SHIFT|ALT)\+)*[\w/]+)\s.*', r'\1', k)
        k = re.sub(r'\b(CTRL|SHIFT|ALT)\b', lambda x: x.group(1).capitalize(), k)
        if k:
            out.append(('Hold ' if hold else '') + k)
    return out
