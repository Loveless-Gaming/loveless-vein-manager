# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Loveless VEIN Manager: deploy, check, fix and launch VEIN mods with an exact undo.

Packages: core (paths, data root, fs helpers, guards), library (mod store), manifest (curated sets), deploy (plan / apply /
ledger / undo), luacfg (config.lua editor), engine (the VEIN Console check engine, imported), checks, fixes, saves, gui.
Everything that writes takes a game root and a data root, so tests run on fake trees.
"""
# Making your own version? Change the names, HOME and REPO here and in LovelessVein.spec: APP_ID is also what Nexus Mods and Windows see.
VERSION = "0.6.1"
APP_NAME = "Loveless VEIN Manager"
APP_ID = "LovelessVein"
PUBLISHER = "Loveless Gaming"
HOME = "https://lovelessgaming.com"
REPO = "https://github.com/Loveless-Gaming/loveless-vein-manager"   # source and releases
SELF_UPDATE = False       # off. On also needs a build made with --updater; the one for Nexus Mods never has the updater in it
NEXUS_REGISTERED = False  # Nexus must register a public program before it may use its users' API keys
STEAM_APPID = "1857950"
NEXUS_DOMAIN = "vein"
NEXUS_GAME_ID = 8175
