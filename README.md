<h1 align="center"><a href="https://lovelessgaming.com/tools/loveless-vein-manager/"><img src=".github/readme/banner.gif" width="100%" alt="Loveless VEIN Manager"></a></h1>

<p align="center">
  <a href="https://github.com/Loveless-Gaming/loveless-vein-manager/releases/latest"><img src=".github/readme/btn-download.png" height="40" alt="Download"></a>
  <a href="https://lovelessgaming.com/tools/loveless-vein-manager/"><img src=".github/readme/btn-about.png" height="40" alt="About"></a>
  <a href="CHANGELOG.md"><img src=".github/readme/btn-changelog.png" height="40" alt="Changelog"></a>
  <a href="https://discord.gg/qcmgVa2Fx6"><img src=".github/readme/btn-discord.png" height="40" alt="Discord"></a>
</p>

A mod manager made only for **VEIN** (Windows, Steam version). Find mods, see every file change before it happens, and undo it afterwards.

This page holds the downloads, the release notes and the source.

![My mods: sample mods in groups, each with a switch and a mark that says if it works](screenshots/my-mods.png)

## <img src=".github/readme/ico-shield.png" width="28" alt=""> Before you download

- **It's a beta.** It runs well on our own PC, but it hasn't been tested on others yet. Back up your saves before you try new mods (Saves > "Back up all").
- **It isn't signed.** Windows may show a blue "Windows protected your PC" window the first time: click **More info**, then **Run anyway**. The SHA-256 of each zip is in its release notes, so you can check your download.
- **The program itself goes online only to Nexus Mods, and only when you ask:** when you search, open a mod, check for updates or add a file. Three buttons open our site veindb.com in your browser, and only when you press them. No account, no statistics, no automatic updates.

## <img src=".github/readme/ico-start.png" width="28" alt=""> Start

1. Download `LovelessVein-<version>.zip` and unzip the whole folder somewhere, for example `Documents\LovelessVein`. Not inside the game folder.
2. Run `LovelessVein.exe`.
3. If Vortex manages VEIN, purge VEIN in Vortex first.

Most mods need UE4SS for VEIN. You find it in the manager under Discover, and it comes from its own page on Nexus Mods. The README in the zip explains the rest.

## <img src=".github/readme/ico-tools.png" width="28" alt=""> What it does

- Searches and filters the VEIN mods on Nexus Mods, and can line up the pages of the mods a mod needs.
- Has a Downloads page with progress, cancel, try again and a searchable history. Your browser does the downloading, so pausing happens there; the manager picks the file up from your Downloads folder.
- Shows every file before it changes anything, backs up what it replaces, and keeps a history you can undo.
- Knows your VEIN version, and marks which mod files we've played with, which are untested and which are known not to work.
- Finds common problems: two mods on one key, two mods replacing the same file, or a missing UE4SS. A key list shows what is taken and what is free.
- Profiles, a settings editor for mods, and "Play without mods". Share your list of mods as a code.
- Copies your newest saves each time you press Play, and backs up all of them when you ask.
- Opens a save on the map of [VeinDB](https://veindb.com), its world settings there, or a check of your mods.
- Text up to 175%, light, dark and high contrast colors, and colors for color-blind players.

| Downloads | Home | Discover |
|---|---|---|
| ![The Downloads page with one file at 64 percent and one waiting for the browser](screenshots/downloads.png) | ![The Home page with the next thing to do, and tiles for mods, updates, health and downloads](screenshots/home.png) | ![The Discover page with cards of sample mods](screenshots/discover.png) |

| Review before anything changes | Health | Keys |
|---|---|---|
| ![The review window with the list of files that will be added](screenshots/review.png) | ![The Health page, which found two mods on one key](screenshots/health.png) | ![The key list, with one key shared by two mods](screenshots/keys.png) |

The mods in these pictures are made-up samples.

## <img src=".github/readme/ico-folder.png" width="28" alt=""> Remove it

Untick all mods and apply, then delete the folder. Settings, backups and the mod library are in `%LOCALAPPDATA%\LovelessVein`.

## <img src=".github/readme/ico-start.png" width="28" alt=""> Run it from the source

You need Windows, [Python 3.15](https://www.python.org/downloads/) and Git. The checks come from the [Loveless Mod Console](https://github.com/Loveless-Gaming/loveless-console), so clone both, side by side:

```
git clone https://github.com/Loveless-Gaming/loveless-console
git clone https://github.com/Loveless-Gaming/loveless-vein-manager
cd loveless-vein-manager
py -3.15 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m vmm --data ..\vein-manager-test
```

- `--data` names the folder for its library, settings and backups. Without it, the source uses the same folder as an installed copy.
- It works with your real game, so review each change as usual. `--game <folder>` picks another one.
- Is the console somewhere else? Name its folder first: `set VMM_CONSOLE=D:\code\loveless-console` (PowerShell: `$env:VMM_CONSOLE = "D:\code\loveless-console"`).
- The tests use made-up game folders: `.venv\Scripts\python tools\run_tests.py`. Without the signing tool, which isn't public, 40 of the 42 tests in `tests/test_update.py` are skipped: every test of the updater, the zip-safety, rollback, swap and full-disk cases included, because each starts from a signed update.

## <img src=".github/readme/ico-tools.png" width="28" alt=""> Compile it yourself

```
.venv\Scripts\python tools\build_program.py
```

The program is then in `build\program\LovelessVein`. Keep the whole folder together. Your own build never updates itself.

If you share your own version, change the name, `APP_ID` and links in `vmm\__init__.py` and `LovelessVein.spec`, and use your own pictures. Nexus Mods sees `APP_ID` with every request, so a changed version must not call itself ours.

## <img src=".github/readme/ico-folder.png" width="28" alt=""> Where to look

| Files | What they do |
|---|---|
| `vmm\deploy.py`, `session.py` | The list of changes, applying it, backups and undo |
| `vmm\library.py`, `sources.py`, `manifest.py` | Added mods, their versions, and what goes where in the game |
| `vmm\checks.py`, `pakindex.py`, `engine.py` | Health checks, the reader for `.pak` and `.utoc` file lists, the link to the console |
| `vmm\nexus.py`, `downloads.py`, `keystore.py` | Nexus Mods and the downloads. Personal API keys stay off until Nexus Mods has registered the program: please leave that off in copies you share |
| `vmm\saves.py`, `veindb.py` | Reading saves (never writing them) and the VeinDB buttons |
| `vmm\update.py`, `gui_update.py` | Updates of the program itself. Switched off |
| `vmm\gui*.py`, `widgets.py`, `theme.py` | The window and its pages |
| `manifests\` | Which mod files we played with on which VEIN version, and our short words about mods. No mods |
| `release\` | The texts and licenses that go into the zip |
| `tests\`, `tools\` | The tests, and the scripts that run them and build the program |

## <img src=".github/readme/ico-talk.png" width="28" alt=""> Questions and bugs

Ask in the [Loveless Gaming Discord](https://discord.gg/qcmgVa2Fx6). What changed in each version: [CHANGELOG.md](CHANGELOG.md). Security: [SECURITY.md](SECURITY.md). Changes: [CONTRIBUTING.md](CONTRIBUTING.md).

## License

© 2026 Loveless Gaming. Free software under the [GNU General Public License](LICENSE), version 3 or later, without any warranty. You may use, study, change and share it; a changed version you share has to stay under the GPL, with its source.

The license covers the code. The Loveless Gaming name, logo and artwork, and the pictures on this page, are not part of it: please give your own version its own name and look.

The window is made with Qt and PySide6, which are under the LGPL; see [THIRD-PARTY-NOTICES.txt](release/THIRD-PARTY-NOTICES.txt). No mods and no mod loaders are included.

---

Made with AI assistance (Claude), with artwork made in Google Gemini. This is a fan-made tool: it isn't made or endorsed by the developers of VEIN or by Nexus Mods.

<p align="center"><a href="https://lovelessgaming.com"><img src=".github/readme/footer.png" width="100%" alt="lovelessgaming.com"></a></p>
