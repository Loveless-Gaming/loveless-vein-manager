# Changelog

## 0.7.2 beta

- In the window, program code (`.dll`, `.asi`) is asked about before it goes into the game, whatever the way: a newly added mod switched on, "Review and apply" or a fix. "Yes" is remembered for exactly those files. The command line still doesn't ask.
- A damaged record of the installed files is no longer replaced by an empty one: the manager keeps it, the window says so when it opens, and applying or undoing changes is refused until it is sorted out (other commands, such as `status` and `verify`, don't warn yet). A damaged state file is kept instead of being written over, no longer turns the safe-mode guard off, and stops applying and undoing changes the same way. On the command line, `vmm undo` says so instead of crashing, and an error a command doesn't expect is told and written to `logs\errors.txt` instead of opening a crash window.
- An error the window didn't expect outside its tasks, also while it opens, is written to `logs\errors.txt` in the data folder and shown, instead of vanishing. An error inside a task (plan, apply, undo, updates) is shown as before, not logged.
- After a crash, a change from the command line first rolls the interrupted one back and then stops, so it can be planned again, instead of losing what the roll-back did.
- Taking old files away no longer empties folders behind a junction or link.
- "Play without mods" ends in the game folder it started in. `vmm fix 0` is refused instead of acting on the last finding.
- Saved records are written to the disk before they replace the old ones.

## 0.7.1 beta

0.7.0 was never released; 0.7.1 holds all of it.

- **Safety fix:** a mod set file (Settings > "Load a mod set...") can no longer make the manager write, replace or delete files outside the game folder. Paths with `..`, a drive letter or a `:` are refused when the set is loaded, when the plan is made and again before anything is changed, and so are paths that a link or junction would lead out of the game folder. Versions up to 0.6.0 are affected: load only sets you trust with those.
- **New look**, the one of [lovelessgaming.com](https://lovelessgaming.com): teal windows with double frames, pixel letters for titles, pixel pictures, square switches and a new icon. Everything is where it was.
- The dark, light and high contrast colors, the colors for color-blind players and text up to 175% came along. "Wider letters" also changes the titles, and "Show pictures" still turns the pictures off.
- A program you download can no longer be switched to a personal Nexus key with a file beside it. That works only in a build made for your own tests.
- Program code (`.dll`, `.asi`) you said yes to is remembered when you switch a version or use "Update all": the same file isn't asked about again, a new or changed one is, by name. A newly added mod isn't asked about; its notice says it holds program code.
- Health warns about single `.pak` mods from before VEIN 0.026, which the game no longer loads.
- Fixed: mods whose files lie at the top of the archive, without a folder of their own, are unpacked now.
- **Works when Nexus doesn't answer:** you can still add files you already have. The manager asks first, because it can't check them then, and marks them "not checked by Nexus". Add the same file again later and the check is made up for.
- Discover and Updates offer to open Nexus in your browser when they can't reach it.
- **Open source:** the source is public, under the GNU General Public License, version 3 or later (`LICENSE`).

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
