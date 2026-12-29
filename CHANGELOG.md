# Changelog

## Not released yet, only in the source

- **Open source:** the source is public, under the GNU General Public License, version 3 or later (`LICENSE`).
- A program you download can no longer be switched to a personal Nexus key with a file beside it. That works only in a build made for your own tests.

## 0.6.0 beta

- New: "Show on the VeinDB map" on the Saves page opens a map with what your save holds: containers you opened, where you left off, used vehicles and buildings.
- New: "World settings on VeinDB" fills in the server settings page from a save.
- New: "Check my mods on VeinDB" under Profiles shows what is known about each of your mods.
- These three open veindb.com in your browser, and only when you press them.
- Health reads the file lists VEIN and its mods use now (`.utoc`), so it sees which game files a mod replaces and which mods overlap.
- Fixed: the save check knows the game's own objects again, not only those of mods in a "Mods" folder.

## 0.5.1 beta

- Fixed: the Saves page called every save from VEIN 0.026 "header damaged". The message was wrong, and the manager never changes your saves.
- A save in a format the manager doesn't know yet is now called new and not checked, no longer damaged.
- Known limit: in VEIN 0.026 the list of objects from mods only shows mods that keep their objects in a "Mods" folder. The page says so.

## 0.5.0 beta

Tested on VEIN 0.026 Hotfix 4.

- New Downloads page: progress and speed, cancel, try again, and a searchable history. Your browser still does the downloading, so pausing happens there.
- New Home page: the one thing to do next, your last run, and what is new in your list.
- Notices in a corner in place of most pop-up windows, and a bell that keeps the ones you missed.
- "Get it and what it needs" lines up the pages of the mods a mod depends on.
- Keys: which key does what, which ones clash, and which are free.
- Share your mods as a code, and read one from a friend.
- Your newest saves are copied each time you press Play. The last three copies are kept; you can switch it off.
- Right-click a mod for its files, overlaps and more. Rename and delete profiles.
- Fixed: two save backups within one second ended up in the same folder.
- Fixed: a finished file is now matched by its mod page as well as its file number.

## 0.4.3 beta

The first public version, tested on VEIN 0.026 Hotfix 4.

- Discover: search and filter the VEIN mods on Nexus Mods, and add the files you download.
- My mods: switch mods on and off, read the exact list of files, apply.
- History and undo, with a backup of every file it replaces.
- Updates: see which mods have a newer version, and go through them in one run.
- Health: finds shared keys, mods that replace the same file, mods made for an older VEIN, and a missing UE4SS.
- Saves: back up all your saves. Mod settings: change a mod's settings without a text editor.
- Profiles, and "Play without mods".
- Bigger text, light, dark and high contrast colors, and colors for color-blind players.
