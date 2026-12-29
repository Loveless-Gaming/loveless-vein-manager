# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
# PyInstaller one-folder build. Use tools/build_program.py: it finds the loveless-console folder (VMM_CONSOLE), where the check engine comes from. Of the manifests, public.json and known.json go in.
import os, re
from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct,
                                                 VSVersionInfo)
V = re.search(r'VERSION = "([\d.]+)"', open('vmm/__init__.py', encoding='utf-8').read()).group(1)
num = tuple(int(x) for x in V.split('.')) + (0,)
info = VSVersionInfo(ffi=FixedFileInfo(filevers=num, prodvers=num), kids=[
    StringFileInfo([StringTable('040904B0', [StringStruct(k, v) for k, v in (
        ('CompanyName', 'Loveless Gaming'), ('FileDescription', 'Loveless VEIN Manager'), ('FileVersion', V),
        ('InternalName', 'LovelessVein'), ('LegalCopyright', '(c) 2026 Loveless Gaming. GNU GPL, version 3 or later.'),
        ('OriginalFilename', 'LovelessVein.exe'), ('ProductName', 'Loveless VEIN Manager'), ('ProductVersion', V))])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])
TESTING = ['tools/testing_build.py'] if os.environ.get('VMM_TESTING') == '1' else []      # a private build that may use a Nexus key
KEYS = os.environ.get('VMM_UPDATE_KEYS')                    # a file with our public key: this build updates itself (see vmm/update.py)
UPDATER = ['vmm.update', 'vmm.gui_update', 'loveless_console.core.signing']
a = Analysis(['launcher.py'], pathex=['.', os.environ['VMM_CONSOLE']], optimize=2, runtime_hooks=TESTING,
             datas=[('manifests/public.json', 'manifests'), ('manifests/known.json', 'manifests'), ('assets', 'assets'), ('release/LICENSE.txt', 'release'),
                    ('release/THIRD-PARTY-NOTICES.txt', 'release')] + ([(KEYS, '.')] if KEYS else []),
             hiddenimports=['loveless_console.games.vein.mods', 'loveless_console.games.vein.analyzer',
                            'loveless_console.games.vein.rules', 'loveless_console.core.rules', 'loveless_console.core.scrub',
                            'loveless_console.core.tail', 'loveless_console.core.dumps', 'vmm.gui_settings', 'vmm.gui_saves', 'vmm.gui_nexus', 'vmm.gui_updateall',
                            'vmm.gui_browse', 'vmm.gui_mods', 'vmm.gui_pages', 'vmm.widgets', 'vmm.icons', 'vmm.look', 'vmm.known', 'vmm.groups', 'vmm.downloads', 'vmm.extras', 'vmm.gui_downloads',
                            'vmm.gui_extras', 'vmm.gui_home', 'vmm.gui_notices'] + (UPDATER if KEYS else []),
             excludes=['tkinter', 'pytest', 'colorama', 'PySide6.QtWebEngineCore', 'PySide6.QtQml', 'PySide6.QtQuick',
                       'PySide6.QtMultimedia', 'PySide6.Qt3DCore', 'PySide6.QtPdf'] + ([] if KEYS else UPDATER))
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='LovelessVein', console=False, upx=False,
          version=info, icon='assets/icon.ico', contents_directory='_internal-' + V if KEYS else '_internal')
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='LovelessVein')
