# SaveScript

Versioned snapshots of emulator saves for AYN Thor handhelds (Android 13, root through the
firmware's "Run script as Root"). SaveScript copies your emulators' save folders into dated
archives, so a corrupted or overwritten save can be brought back.

It is a plain shell script. It works on its own, and ThorSM can install, run and browse it.

## Snapshots vs save states

- A **snapshot** is a dated archive of the save files on disk: memory cards, SRAM, PSP
  SAVEDATA and similar. They are small and keep working across emulator updates. This is
  what SaveScript backs up by default.
- A **save state** is a freeze of the whole emulator. States are large and usually only load
  in the emulator version that made them. Set `STATES=1` to include state folders in
  snapshots.

## Install

1. Download `SaveScript.zip` from the latest release and extract it to `Download/` on the
   handheld. You get a `SAVESCRIPT` folder.
2. Optional: copy `savescript.conf.example` to `savescript.conf` in the same folder and
   change it there. Without it, the example's values are used.
3. Choose the games to back up for each emulator (ThorSM does this for you, or see
   [Choosing games](#choosing-games)). Until you do, nothing is backed up.
4. In the AYN settings, use **Run script as Root** on one of the launchers below.

**Upgrading from 0.1.2 or older:** SaveScript now backs up only the games you choose. An
emulator with no `GAMES_` line backs up nothing and logs `skip <emu> no games chosen` until
you choose its games. Your existing snapshots are kept and pruned as usual.

**New emulators in an update:** when you copy your `savescript.conf` into a newer version's
folder (ThorSM does this), `start` adds the `EMU_` lines of emulators that are new in that
version's `savescript.conf.example` (Peanuts Native and Banana Native in 0.1.4, GameHub Lite
and GameNative in 0.1.5, Asterwake in 0.1.10) at the end of
your `savescript.conf`, and their ids to `ENABLED` unless `ENABLED` is empty. An emulator
that is off by default (Asterwake, on a `# new emulators off in <version>:` line) is added
but left out of `ENABLED`; turn it on in ThorSM or add it to `ENABLED` yourself. They back up
nothing until you choose their games. The log says `config: added <ids>`. Every other line
stays as it was. A `# savescript added: <ids>` line records what was added, so an emulator
whose line you delete (or comment out) is never added again, and an emulator you deleted
before the update isn't either: only the ones the example lists as new (on a
`# new emulators in <version>:` line) are added.

Each launcher is a one-line file that finds `savescript_ctl.sh` in `Download/` (or up to
three folders deep in internal storage) and runs it, so the folder can be moved.

## Launchers

| File | What it does |
|---|---|
| `savescript_now.sh` | Back up every enabled emulator now |
| `savescript_report.sh` | Write `savescript_report.txt` (settings, tools, save folders, log) |
| `savescript_run.sh` | Start watching: back up each emulator after you close it |
| `savescript_stop.sh` | Stop watching |
| `savescript_autostart_on.sh` / `_off.sh` | Start watching at every boot and after the root service restarts, or stop that |
| `savescript_uninstall.sh` | Stop watching and remove everything outside the folder. Backups are kept |

After every run, `savescript_status.txt` in the folder says what happened and shows the last
lines of the log.

## Commands

`sh savescript_ctl.sh <command>`

| Command | What it does |
|---|---|
| `now [emu\|all] [reason]` | Snapshot the chosen games of the enabled emulators (or of one; see [Choosing games](#choosing-games)). Skips an emulator whose files did not change (a file with the same content counts as unchanged, even if its modified time differs; on a device without `md5sum` and `sha1sum`, a new size or modified time counts as a change, and the log says so once). If files change while they are being copied, it waits `SETTLE` seconds and tries once more, then keeps the previous snapshot. |
| `list [emu]` | Write `savescript_list.txt`, one line per snapshot: `SNAP <emu> <id> <unix-time> <bytes> <files> <emu-version> <has-states 0\|1>`. Without `emu`, also one line per app backup: `APP <package> <id> <unix-time> <bytes> <version> <flags>` (`version` is the app's version name with spaces as `_`; `flags` is `-` or `split`/`debuggable`, comma separated) |
| `report` | Write `savescript_report.txt` |
| `games [emu\|all]` | Write `savescript_games.txt`, the games each emulator has saves for. See [Games list](#games-list). |
| `restore <emu> <id>` | Put a snapshot back. See [Restore](#restore). |
| `move <src-emu> <id> <key> <dst-emu> <container> [plan] [profile=<a>:<b>]` | Copy one PC game's save from a snapshot into another app or container. See [Copy a PC save to another app](#copy-a-pc-save-to-another-app). |
| `export <emu> <id>` | Write one snapshot to a file you can move to another device. See [Move saves to another device](#move-saves-to-another-device). |
| `import <file> [plan] [as=<emu>] [profile=<id>]` | Add an exported snapshot to this device's backups. It never restores by itself. See [Move saves to another device](#move-saves-to-another-device). |
| `applist` | Write `savescript_apps.txt`, the apps you installed. See [App backups](#app-backups). |
| `appbackup request` | Back up the app named in `savescript_app_request.txt`. See [App backups](#app-backups). |
| `apprestore request` | Put an app backup back: the app, its data and its permissions. See [Restore an app](#restore-an-app). |
| `prune [emu\|all]` | Delete old snapshots by the retention rules below. `now` also prunes an emulator after each new snapshot. |
| `start` | Start the watcher. See [Watcher](#watcher). |
| `stop` | Stop the watcher |
| `autostart on\|off` | Add or remove the watcher's line in `/data/boot_start.sh` |
| `uninstall` | Stop the watcher, turn autostart off and delete `/data/local/tmp/savescript`. Your backups in `DEST` and this folder are never touched. |

`now`, `restore`, `move`, `export`, `import`, `appbackup` and `apprestore` write their progress to `savescript_progress.txt` as they run, ending with a `done` or `failed` line. See [docs/progress.md](docs/progress.md).

## Games list

`sh savescript_ctl.sh games [emu|all]` writes `savescript_games.txt` next to the script
(a new file each time, renamed over the old one). It only reads; nothing is backed up or
changed. `all` (the default) lists the enabled emulators. `games <emu>` (new in 0.1.7) lists
that one again and keeps the other emulators' lines from the last list, so one emulator's
list is quick to refresh; before 0.1.7 it wrote only that emulator. Every line is tab
separated:

    GAMES   <unix time>  <SaveScript version>
    EMU     <emu> <scanned|not_installed|no_folder|disabled> <unix time of its scan>
    GAME    <emu> <key> <kind> <bytes> <modified> <path> <name or ->

- One `EMU` line per `EMU_` line in the config, before that emulator's games. `disabled`
  means it isn't in `ENABLED` and wasn't scanned (`games <emu>` doesn't scan it either);
  `no_folder` means none of its folders exist yet. The last field is when that emulator was
  listed: after `games <emu>`, the others keep their own time. An `EMU` line from an older
  list, with no time, gets that list's `GAMES` time.
- `games <emu>` keeps the others only when the last list starts with a `GAMES` line; without
  one it lists just that emulator. An emulator taken out of `ENABLED` since then becomes a
  `disabled` line, and one taken out of the config is dropped.
- `key` names the game: a title id or game code (`0004000000055d00`, `SMNE`, `ULUS10041`),
  or a file name (`mGBA/Super Metroid (USA)`). It never has a tab, a `|` or both kinds of
  quote; a game whose key would is left out and logged.
- `kind` is `save`, `state` (save states, each game's on separate lines with the same key),
  `card` (a memory card file, which holds many games), `shared` (data no one game owns) or
  `pc` (one save folder of a PC game in GameHub Lite, GameNative or DroidDeck, see
  [PC games](#pc-games)).
  Shared data is one entry per emulator with the key `_shared`; shared states use
  `_shared` too.
- `bytes` is the total size of the game's files, `modified` the newest one's time, `path`
  its main save folder or file, `name` its title (UTF-8) where SaveScript can read one: the
  Wii save banner, the GameCube save comment, the 3DS extdata icon, PSP `PARAM.SFO`, the
  file name for RetroArch and melonDS, and for Switch games the name Peanuts Native, Banana
  Native or Asterwake has for that title id, or a game file named with `[<title id>]` in Eden's game
  folders (an update's file names its base game). Japanese GameCube saves, PS2 cards and
  Switch games found in neither show `-`.

Files left out by `EXCLUDE_` lines and Azahar's save-only rules are never listed, and neither
is installed Wii content. `docs/emulators.md` lists each emulator's keys.

## PC games

GameHub Lite (`gamehub_lite`) and GameNative (`gamenative`) run Windows games through Wine,
and DroidDeck (`droiddeck`, new in 0.1.6) runs them through Proton in a Linux system with
real Steam. Each keeps a fake Windows drive (a prefix) per container or per game in its
private folder. SaveScript reads only the save folders in them, one game each:

- `AppData/Roaming/<folder>`, `AppData/Local/<folder>`, `AppData/LocalLow/<folder>`
- `Documents/<folder>`, `Documents/My Games/<folder>`, `Saved Games/<folder>`,
  `users/Public/Documents/<folder>`
- the emulated Steam save folders (`GSE Saves/<appid>`, `Goldberg .../<folder>`) and Steam's
  `userdata/<id>/<appid>`
- in `Rockstar Games`, each game's own folder (`Rockstar Games/GTA IV`), not the launcher's
  or Social Club's

Windows, the games themselves, `Temp`, `Microsoft`, Steam's own folders, caches and crash
dumps are never read, nor folders that hold no saves: `EasyAntiCheat`, `UnrealEngine`,
`wine_gecko`, `wine_mono`, `GameAnalytics`, `nwjs`, `User Data`, `dxvk` and `fex-emu`. No link inside a prefix is
followed. A game chosen as the whole `Rockstar Games` folder (before this was split) still
backs up each game folder in it. A snapshot made before then still restores: files it has in
those folders are left out, and the log says `skip <emu> <n> files no longer backed up
(<folders>)`. Any other file outside the save folders still refuses the snapshot. Each game's key is
`<container>:<folder>`, for example `virtual_containers/7281:AppData/Roaming/Balatro` in
GameHub Lite or `xuser-STEAM_2379780:AppData/Roaming/Balatro` in GameNative, so the same
game in two containers is two entries.

In DroidDeck only the internal Steam library is read (its `compatdata/<id>` prefixes; `0`,
Proton's default, is skipped), not games on an SD card or from its Epic or GOG stores. A
Steam game's `<id>` is its app id; a game added to Steam by hand has a big number. Keys
look like `compatdata/4689340:AppData/Roaming/Godot`. Steam's own
`userdata/<id>/<appid>` folders are listed as `steam:userdata/<id>/<appid>`, only when they
hold a file. Most of DroidDeck's Steam games are in Steam Cloud already.

DroidDeck's native Linux games (new in 0.1.8) have no prefix: they keep their saves in the
Linux system's home folder. SaveScript reads these folders there, one game each, only when
they hold a file:

- `.local/share/<folder>` and `.config/<folder>`
- `.config/unity3d/<company>` (Unity games, one entry per company, like `LocalLow`)

Steam, DroidDeck's own folders (`droiddeck-...`), the desktop's (`applications`, `icons`,
`pulse`, `fontconfig`, `dconf`, `gtk-3.0`, ...), graphics and emulator folders (`vulkan`,
`mesa`, `dxvk`, `vkd3d`, `fex-emu`, `box64`, ...), hidden folders and anything with `cache`
or `crash` in its name are never read; the full list is `SBR_LINUX_DENY` in
`savescript_resolve.sh`. Keys look like `linux:.local/share/AntivirusSurvivors`. A game
with folders in both places is two entries with the same name. A Linux game's save can't
be copied to another container, only restored.

A PC game's name is its folder's name unless SaveScript finds a better one, from the app's
own files only (no network):

- Folders named by a Steam app id (`GSE Saves/<appid>`, `Goldberg.../<appid>`, Steam
  `userdata/<id>/<appid>`, and a folder named after the app id of its GameNative
  `xuser-STEAM_<appid>` container, and every folder of a DroidDeck Steam game) get the
  game's Steam name: from an
  `appmanifest_<appid>.acf` in the app's Steam library, from the prefix's
  `steam_settings/configs.app.ini`, from the folder GameNative's game drive points at
  (`Steam/steamapps/common/<name>`; the link is only read, never followed), or else from
  the container's one other save folder.
- `RenPy/<game>-<number>`, `Godot/app_userdata/<game>`, `LocalLow/<company>/<game>`,
  `PlatinumGames/<game>` and `Respawn/<game>` are named after the game when it is the only
  folder there (and, for the last three, its name isn't a generic one like `Saves` or
  `Data`). `com.mcleodgaming.ssf2` is Super Smash Flash 2. Unity's
  `.config/unity3d/<company>/<game>` on Linux is named the same way.
- A DroidDeck Linux game gets its Steam name when a game in DroidDeck's Steam library has
  the same install folder or name, in letters and digits and any case, or else when only
  one starts with it (`AntivirusSurvivors` is "Antivirus Survivors 2003 Professional").

A name that differs from the folder's own name is a real name. Names are cleaned (control
characters and tabs become spaces) and cut to 100 bytes.

Two settings apply to PC games only:

- `PC_MAX_MB` (default `50`): a chosen game whose save folder is bigger than this many
  megabytes is still listed but not backed up, and the log says
  `skip <emu> <key> over PC_MAX_MB=<n> (<size> MB)`. `0` means no limit.
- `PC_STEAM_CLOUD` (`backup`, the default, or `skip`): with `skip`, games Steam Cloud already
  keeps are not backed up (Steam's `userdata/<id>/<appid>` folders, every folder of a
  GameNative Steam game whose prefix has userdata for it, and every folder of a DroidDeck
  Steam game whose `userdata/<id>/<appid>` has a `remote` folder). The log says
  `skip <emu> <key> in Steam Cloud`.

A restore puts each game's save back into the same app and container it came from, and
only into that game's save folder (see [Restore](#restore) for the PC steps).

## Choosing games

Each emulator backs up only the games you choose, by their keys from `savescript_games.txt`:

    GAMES_dolphin="SMNE|GM4E01|_shared"

- Keys are exact text, separated by `|`. `_shared` is the data no one game owns (system
  saves, shared folders, `SRAM.raw`); a memory card is chosen by its file name
  (`Mcd001.ps2`), since one card holds many games.
- No `GAMES_` line (or an empty one): nothing is backed up for that emulator, and each
  `now` logs `skip <emu> no games chosen` once. The watcher still watches it; its close
  snapshot does nothing.
- A snapshot takes the chosen games' files and nothing else, with `EXCLUDE_` lines still
  applied: a game that isn't chosen is left out even when it sits inside a chosen folder,
  and changes to it never count as a change. With `STATES=1` a chosen game's states come
  along. The `.meta` file says which games it has (`games=SMNE|_shared`).
- The first backup after you choose (or change) an emulator's games remembers every game
  that is there, without a log line: you just picked from them. After that, a game that
  shows up and isn't chosen is logged once as `new <emu> <key>`, so ThorSM can show it as
  new. SaveScript keeps the games it has seen (and every game you ever chose) in
  `.games_seen` in the emulator's backup folder.
- If none of the chosen games is there, the log says `skip <emu> no chosen game found`.
- Games you untick keep their old snapshots; those are pruned as usual.
- An emulator without a games scanner (see `docs/emulators.md`) has a single `_shared` unit
  per folder: `GAMES_<id>="_shared"` backs all of it up, as before 0.1.3.

## Where snapshots go

`DEST` (default `/sdcard/SaveBackups`, an SD card path works too) gets one folder per
emulator. Each snapshot is `<YYYY-MM-DD_HHMMSS>.tar.gz` plus a `.meta` file with the time,
size, file count, emulator version, whether states are included, and the list of files.
Owners, permissions and SELinux labels are recorded in the archive, but a restore does not
use them (see below). When `tar` or `gzip` is missing, a snapshot is a plain folder instead.

## Restore

`sh savescript_ctl.sh restore <emu> <snapshot-id>` puts a snapshot's files back. Files that
were added after the snapshot, and games the snapshot doesn't have, are left alone. It needs `savescript_restore.sh` next to
`savescript_ctl.sh`. Step by step:

1. The snapshot is unpacked into a private folder and checked. A plain-folder snapshot is
   copied there, with links copied as links (never followed). Every file must sit under
   one of the emulator's save folders (and state folders, if the snapshot has states).
   Absolute paths, `..`, links and special files are refused. If anything fails, the log
   says `error <emu> unsafe snapshot (<why, with the first file or folder at fault>)` and
   nothing changes. Then the unpacked files are checked against the file list in the
   `.meta`: the same files, each with the same hash. A file missing, added or different
   logs `error <emu> snapshot damaged`, and nothing changes. A snapshot made without
   `md5sum` or `sha1sum` has no hashes; its files are checked by size, and the log says
   `warn <emu> snapshot <id> has no hashes to check, checked sizes`.
2. The emulator is force-stopped. If it is still running after 10 seconds, nothing changes.
3. A pre-restore snapshot (id ending in `-prerestore`) is taken of the current files, even
   if nothing changed since the last one. It covers every game, chosen or not
   (`games=*` in its `.meta`). If it fails, nothing changes.
4. The files are copied into place and keep their modified times from the snapshot, so
   the next backup sees nothing new. Each file is written to a temporary file in its folder
   and then renamed over the old one, and right before that SaveScript checks again that
   no folder on the way is a link; if one is, it stops there
   (`error <emu> unsafe target: ... is a link`), and the pre-restore snapshot has the files
   from before. New files and folders get the owner, permissions and
   SELinux label of the folder they go into (`chcon`, or `restorecon` when `chcon` is
   missing); replaced files keep their permissions. On an SD card (exFAT) there are no
   owners or labels, so this step is skipped.
5. Peanuts Native, Banana Native and Asterwake only: they write a game's save in a
   `<title id>.work` copy and swap it in on a commit. So that an old `.work` can't win over the restored
   save, each restored game's `.work` folder is replaced by a copy of the restored save
   (`work <emu> refreshed <n> .work folders`). The old one is in the pre-restore snapshot.

PC games (GameHub Lite, GameNative, DroidDeck) differ in these ways:

- Each file must be in one of the save folders a backup takes (see [PC games](#pc-games)),
  worked out from its path, so a game's save goes back into its own container even when
  that container has no save for it yet; the folders on the way are made. A file anywhere
  else in a prefix is `error <emu> unsafe snapshot`. Empty folders are skipped, so a
  pre-restore or pre-move snapshot of a save folder that holds only empty folders
  restores.
- A container is never made. If one in the snapshot is gone, the restore fails before
  anything changes: `restore failed: the container of <key> is gone (<container>), nothing
  changed`. A DroidDeck Linux game's container is the Linux system's home folder (`linux`).
- Wine, box64 and the game run as the app's user under other names. After the force-stop,
  every process of that user must end too, or nothing changes:
  `restore failed: <package> did not stop (still running: wineserver, ...), nothing
  changed`. Close the game and the app, then try again.
- The files get the app's own owner and its SELinux label (with its categories) from the
  folder they go into, as in step 4.
- A game Steam Cloud keeps (as for `PC_STEAM_CLOUD`) may get Steam's copy back the next time
  it starts. The log says `warn <emu> <key> in Steam Cloud, Steam may overwrite the restored
  save` for each one, the status line ends with `; Steam Cloud may overwrite <n> of these
  saves`, and the restore line has `warn=steam_cloud`.

The log line is `restore <emu> snap=<id> pre=<pre-restore id> warn=<none|version|steam_cloud>`.
`warn=version` means the snapshot has save states and the installed emulator version
differs from the one that made them, so the states may not load. The saves still restore.
While a restore runs, the file `restoring.<emu>` in `/data/local/tmp/savescript` tells the
watcher to leave that emulator alone. To undo a restore, restore the pre-restore snapshot.

## Copy a PC save to another app

`sh savescript_ctl.sh move <src-emu> <snapshot-id> <key> <dst-emu> <container>` copies one
PC game's save (its key from `savescript_games.txt`) out of a snapshot into another app or
another container of the same app, for example GTA IV from GameHub Lite to GameNative. The
source is the snapshot, never the live files, and it stays as it is.

- The save goes to the same folder in the target container, under that container's own
  Wine user (`steamuser` in GameHub Lite and DroidDeck, `xuser` in GameNative). A DroidDeck
  container is `compatdata/<id>`. `users/Public/...` stays
  as it is. If the container has more than one Wine user, nothing changes.
- Steam's `userdata` folders can't be copied (each app has its own Steam id), and neither
  can DroidDeck's native Linux games (`linux:...`, refused as `linux_game`): restore them.
- The container must exist; SaveScript never makes one. Folders below it are made.
- Files are merged: the save's files are written (a file with the same name is
  overwritten) and the target's other files are kept. Nothing is deleted.
- As in a restore: the snapshot is checked first, the target app is force-stopped and
  every process of its user must end, a pre-move snapshot of the target app (id ending in
  `-premove`) is taken, the files get the owner and label of the folder they go into, and
  links are refused.
- A game Steam Cloud keeps may get Steam's copy back (`warn=steam_cloud`). If the save has
  profile folders (Goldberg `0F74F4C4`, Social Club `638303EC`) and the target already has
  different ones, it is still copied as it is and the log says `warn=profile_mismatch`.
  `profile=<a>:<b>` writes the save's folder `<a>` into the target's existing folder `<b>`
  instead.

Add `plan` to see what a copy would do without changing anything, and `-` as the container
(with `plan`) to list the target app's containers. Both write `savescript_move.txt`; its
format is at the top of `savescript_move.sh`. `move request [plan]` reads the arguments from
`savescript_move_request.txt` next to the script instead (tab separated lines
`SRC <src-emu> <snapshot-id> <key>`, `DST <dst-emu> <container>` and an optional
`PROFILE <a> <b>`), for keys with spaces. The log line is
`move <src-emu> <key> -> <dst-emu> <container> files=<n> pre=<id> warn=<none|steam_cloud|profile_mismatch|steam_cloud,profile_mismatch>`.
To undo a copy, restore the pre-move snapshot.

## Move saves to another device

`sh savescript_ctl.sh export <emu> <snapshot-id>` writes
`Download/SaveScript-export/<emu>_<snapshot-id>.savescript.tar` in internal storage: the
snapshot, its manifest and a small header (emulator, app, app version, SaveScript version).
Exporting the same snapshot again replaces the file.

Copy the file to the other device (anywhere in its internal storage or on an SD card), then
run `sh savescript_ctl.sh import <path of the file>` there. The snapshot is added to that
device's backups as `<snapshot-id>-imported` (`-imported2`, `-imported3`, ... when that id is
taken) with `reason=imported` in its `.meta`. A snapshot that was itself imported keeps
one `-imported`, never `-imported-imported`. Nothing is restored: use `restore` on the new
snapshot when you want it, with all of restore's checks and its pre-restore snapshot.
Imported snapshots are never pruned.

- The file is checked like any snapshot: it may hold only the header, the archive and its
  manifest; the archive only plain files and folders, all inside the emulator's save
  folders on this device; and every file must match its manifest. Importing the same
  snapshot twice is refused.
- `as=<emu>` adds it to a related app: one whose `EMU_` line is the same but for its
  package (Eden to Eden Nightly, PPSSPP Gold to PPSSPP). The paths are changed to that
  app's folder. Banana Native and Asterwake also take each other's saves (both are Switch 2
  ports with the same files for a game); Peanuts Native and any other native Switch port
  only take their own. Any other app is refused, and so is an app Android doesn't list as
  installed (`pm path`), even the one the snapshot came from. PC saves are imported into
  the same app; copy a game to another app or container with `move` afterwards.
- Eden, Citron, Sudachi and yuzu keep saves under a profile id that differs per device.
  An import puts them under this device's profile. When the app has several profiles,
  pick one with `profile=<id>` (the ids and names are in the plan). An app with no profile
  yet is refused: start a game in it once first.
- Restoring an imported PC snapshot whose container is not on this device fails before
  anything changes with `restore failed: needs-move: the container of <key> is gone
  (<container>), nothing changed`. Copy the game into a container with `move`.

Add `plan` to see what an import would do without changing anything. Both commands write
`savescript_transfer.txt`; its format and error codes are at the top of
`savescript_transfer.sh`. `export request` and `import request [plan]` read their arguments
from `savescript_export_request.txt` (`SRC <emu> <snapshot-id>`) and
`savescript_import_request.txt` (`FILE <path>`, optional `AS <emu>` and `PROFILE <id>`)
next to the script. The log lines are `export <emu> <id> file=<name> bytes=<n>` and
`import <src-emu> <id> -> <emu> <new-id> as=<emu|-> profile=<id|-> rewrite=<0|1>`.

## App backups

SaveScript can back up a whole app you installed: its APK files, its private data, its
`Android/data` and `obb` folders and the permissions you granted it, and put it all back
later, even after the app was uninstalled.

**Your private data is in these backups.** Sign-ins, messages, keys and anything else the
app keeps for itself end up in `DEST/_apps` on shared storage, where any app with storage
access can read them. Back up only apps you're fine with that for, and keep the folder
somewhere safe.

`sh savescript_ctl.sh applist` writes `savescript_apps.txt` (a temp file, then a rename),
one tab separated record per line:

```
APPS  <unix-time> <savescript-version>
APP   <package> <uid> <versionCode> <versionName> <installer> <apk-bytes> <data-bytes> <cache-bytes> <flags>
```

- One `APP` line per app from `pm list packages -3`, sorted by package. A value SaveScript
  can't read is `-`. Labels aren't listed (Android's shell tools don't print them).
- `installer` is the app that installed it (`com.android.vending` for Play).
- `apk-bytes` is the size of the app's APK files. `data-bytes` (cache included) and
  `cache-bytes` are the system's last storage count, which can be a day old.
- `flags` is `-` or a comma separated list: `thorsm` (ThorSM itself, never backed up),
  `shared_uid` (the app shares its user id with other apps, so a restore can't safely
  give it back its own files), `split` (installed from more than one APK), `debuggable`.
- New fields may be added at the end of a line.

`appbackup request` and `apprestore request` read `savescript_app_request.txt` next to the
script (tab separated, unknown lines skipped, CR at line ends ignored, the first line of a
key wins):

```
APP       <package>
ID        <backup-id>          (apprestore: the backup to put back)
GAMEFILES <skip|keep>          (optional, default skip: appbackup, and the backup apprestore
                                takes first)
```

`Android/data` and `obb` are always backed up. `GAMEFILES` is about the games installed
inside an app's own data, such as Steam libraries and Wine game files in GameHub Lite or
GameNative: they are left out unless it is `keep`. It has no effect on other apps.

A bad request ends with `<command> failed: <reason>` and exit 2.

### Back up an app

`appbackup request` closes the app (and every process of its user, as before a restore),
then writes `DEST/_apps/<package>/<id>/` (id `YYYY-MM-DD_HHMMSS`):

| File | What's in it |
|---|---|
| `apk/` | the app's APK files: `base.apk` and every split |
| `data.tar.gz` | the app's private data (`/data/data/<package>` and `/data/user_de/0/<package>`) |
| `ext.tar.gz` | `Android/data/<package>` and `Android/obb/<package>`, when the app has them |
| `perms.txt` | the runtime permissions you granted: `<permission>` tab `<flags>` |
| `app.meta` | `KEY=value` lines: version code and name, installer, user id, signature, APK names, sizes, `GAMEFILES` choice and more (the full list is at the top of `savescript_appbackup.sh`); one `apk=<name>` tab `<bytes>` tab `<hash>` line per APK |

- Always left out: `cache`, `code_cache` and `lib` in the data folders, and sockets and
  fifos. Links are saved as links. Owners and modes are kept in the archives, so they
  survive storage that can't hold them (an exFAT SD card).
- `GAMEFILES skip` (the default) also leaves out the games installed inside GameHub Lite
  and GameNative: Steam game installs, games in a Wine prefix's `Program Files`, and
  GameNative's Linux runtime and Proton files. It leaves out the game packs of Peanuts
  Native, Banana Native and Asterwake too (`files/packs`, rebuilt by the app from the
  `.nup` game files). Saves, settings, Steam's `userdata`, each prefix's `users`,
  `ProgramData` and `windows` folders and Wine's own `Program Files` folders are kept.
  The full list is `APPEXCL` at the top of `savescript_appbackup.sh`.
  `GAMEFILES keep` backs up everything.
- Refused: ThorSM itself, system apps, apps that aren't installed and apps that share
  their user id with other apps (`shared_uid` in the app list).
- Before it writes anything, it checks that `DEST` has room for everything it will read
  plus 64 MB. It writes `<id>.part` first and renames it when everything is there, so a
  backup that fails or is stopped never looks finished. The next backup of that app
  deletes a leftover `.part`.
- It writes its progress to `savescript_progress.txt` ([docs/progress.md](docs/progress.md)).
- `APP_KEEP` (default 3) is how many backups are kept per app: older ones are deleted
  after each new one. `prune` doesn't touch `_apps`.
- When it's done, it writes `appbackup: <package> backed up (<id>, <bytes> bytes)` to the
  status file and exits 0. When it fails, it writes `appbackup failed: <reason>` and exits
  1. When it refuses the app, or a snapshot, restore or other backup is running, it writes
  the same failed line and exits 3.
- The log line is `appbackup <package> id=<id> bytes=<on disk> read=<bytes read>
  gamefiles=<skip|keep> ext=<0|1>`.

### Restore an app

`apprestore request` puts back the backup named by `APP` and `ID`: the backup's APKs, its
private data, `Android/data` and `obb`, and the permissions in `perms.txt`. It works for an
app that was uninstalled and for one that is installed now (its data is replaced, not
merged). In order:

1. **Check.** The backup must be finished (`app.meta` there) and name the same app and id.
   Refused: system apps, apps that share their user id, and an installed app that is signed
   with another key than the backup. A request that names ThorSM is a bad request (exit 2). `/data` must have room for the copies, the
   unpacked data and the install, plus 64 MB.
2. **Copy and check.** The APKs and archives are copied into SaveScript's private folder, so
   nothing on shared storage can change them after the checks. Each APK must match the size
   and checksum in `app.meta`. Each archive may only hold the app's own folders: no `..`, no
   file below a link, no hard links, devices or fifos. The private data archive may not hold
   `cache`, `code_cache` or `lib` either.
3. **Unpack** next to the app's folders (`/data/data/.<package>.restore-<id>` and so on), and
   check the result again.
4. **Back up first.** If the app is installed, it is backed up like `appbackup` would (with
   the request's `GAMEFILES`), so you can go back with that backup. A restore never deletes
   a backup until it has worked; then `APP_KEEP` is applied to the app's backups, but the
   backup it restored from and the one it just took are always kept, so for a while there
   can be one or two more than `APP_KEEP`.
5. **Install** the backup's APKs with `pm install -r -d` (split APKs in one session), with
   the app that installed it originally when that app is still on the device. The backup's
   version goes in even when it is older, if Android allows it: Android may refuse to
   downgrade an app that isn't debuggable. If Android refuses the APK (another signature or
   a downgrade), the restore stops there and the app's data is untouched. A failure after
   the install (the installed version isn't the backup's, the app won't stop, owners or
   labels can't be set, a swap that was rolled back) leaves the backup's APK installed with
   the app's old data; the pre-restore backup has the app as it was.
6. **Owners and labels.** The app is closed. The unpacked folders get the new install's user
   id (an app can get a new one after a reinstall), the fresh folders' modes and SELinux
   labels, and empty `cache` and `code_cache` folders like the fresh install's.
   `Android/data` and `obb` get the app's user with group `ext_data_rw` / `ext_obb_rw`.
7. **Swap.** Each live folder is renamed to `.<package>.old-<id>` and the restored one takes
   its place. If any step fails, every folder is put back as it was. If a folder can't be
   put back, the status line says so: look for `.<package>.old-<id>` folders. A folder the
   backup doesn't have (no `obb`, say) is left alone.
8. **Permissions** from `perms.txt` are granted again. One that can't be granted is logged
   and counted in the status line, but doesn't fail the restore.
9. **Finish.** With a `GAMEFILES skip` backup of GameHub Lite or GameNative, the game
   installs the backup left out are moved over from the app's current folders, so installed
   games stay installed. Then the old folders are deleted. If a game folder can't be moved,
   the old folders stay and the status line says so.

- **Sign in again.** Apps that keep their sign-in in Android's Keystore (many banking,
  messaging and Google sign-ins) can't use it after a reinstall: the keys stay with the old
  install. The app's other data comes back, but you may have to sign in again.
- **Storage size in Settings** may be wrong for the app after a restore: Android counts an
  app's `Android/data` and `obb` by a quota id that a restore can't set. It doesn't affect
  the app.
- **Your private data** goes back from shared storage, so restore only backups you made and
  kept safe.
- It writes its progress to `savescript_progress.txt` ([docs/progress.md](docs/progress.md)).
- When it's done, it writes `apprestore: <package> restored from <id> (pre-restore backup
  <id|none>)[; ...]` to the status file and exits 0. The line can end with
  `; <n> permissions could not be granted again`, `; kept <n> installed game folders` and
  `; some game files stayed in the .<package>.old-<id> folders`.
- When it fails, it writes `apprestore failed: <reason>` and exits 1. A bad request (ThorSM,
  say) or a backup that isn't there exits 2. A refused app, or another snapshot, restore or
  backup running, exits 3. A reason that starts with `signature-mismatch:` or
  `downgrade-refused:` means Android refused the backup's APK and nothing changed; it exits
  3. SaveScript never uninstalls an app to get around either.
- If the device restarts during a restore, the next restore of that app cleans up what was
  left. A moved-aside `.<package>.old-<id>` folder is put back only if the app is installed
  and its folder is missing; otherwise it is deleted (the backup taken before that restore
  has its data).

## Watcher

`start` copies the scripts and your config to `/data/local/tmp/savescript` and starts
`savescript_watch.sh` from there in the background. `savescript_status.txt` then says
`running (pid N)`. The watcher and the backups it starts only ever run those copies; the
SAVESCRIPT folder is read for `savescript.conf` and gets the status file, but no code from
it runs in the background. After updating SaveScript, run `start` again to install the new
scripts (the log says `watch: code updated`). `/data/local/tmp/savescript` belongs to root
with mode 700, so nothing else can change those copies. Every run and the watcher check
that; a wrong owner or mode is fixed and logged. If it can't be fixed (or the folder is a
link), nothing runs from it: a command says why in the status file, the watcher in the log.
See [Security](#security).

Only one watcher runs at a time. If one is already running (from this
folder or another copy of SaveScript), `start` stops it first and starts this folder's
watcher instead. It waits up to 30 seconds for a snapshot or restore in progress to finish
and never stops one halfway; if it is still running after that, `start` changes nothing and
the status file says to try again.

Every 5 seconds the watcher checks each enabled emulator. It counts an emulator as open
once Android has kept one of its processes in the foreground or visible on the second
screen (an `oom_score_adj` of `OPEN_ADJ` or less, default 100) on `OPEN_CHECKS` checks in a
row (default 2). Its processes are the app's own and any named `<package>:<name>`: Peanuts
Native, Banana Native and Asterwake run the game in `<package>:game` while the app's own
process waits in the background. An emulator woken in the background for a moment, for example
when the system file picker lists its folders, doesn't count. An open emulator stays open
while one of its processes has an `oom_score_adj` below `CLOSE_ADJ` (default 200), and
counts as closed once none has or they are gone. After
a close it waits `SETTLE` seconds and takes a snapshot (`reason=close`). While an emulator
stays open, it takes one every `INTERVAL` minutes (`reason=interval`). Unchanged saves are
skipped as usual. It leaves an emulator alone while a restore of it runs, and it re-reads
the config whenever you change it, even when an edit keeps the file's size and date.

`stop` ends the watcher (it is killed if it does not stop within 10 seconds).

A watcher that is killed outright (for example when the root service restarts, see
[Autostart](#autostart)) cannot clean up after itself, so the status file can still say
`running (pid N)`. The next command you run notices that no watcher has that pid, logs
`watch: ended unexpectedly (pid N)`, clears what it left behind, and the status file says
`watcher ended unexpectedly` before that command's result. `start` brings the watcher back.

### Autostart

`autostart on` adds one line to `/data/boot_start.sh`:

    sh /data/local/tmp/savescript/savescript_watch.sh >/dev/null 2>&1 & # savescript

The Thor's root service runs that file every time it starts: at every boot, and again
whenever the service restarts, which can happen when an app that uses it, like ThorSM, is
updated. A restart ends every script the service started, including the watcher, and only
the ones with autostart on come back. So with autostart on, the watcher comes back by
itself; with it off, run `savescript_run.sh` (or Start in ThorSM) again.

At boot the watcher waits until Android has finished starting and the storage that `DEST` is on
is mounted. `autostart off` removes the line.

AynRamScript uses the same file. SaveScript only adds or removes its own line and leaves
every other line, the file's permissions and its SELinux label as they are. AynRamScript
rewrites the file on every start and stop, so in rare cases our line can go missing; the
next `start` puts it back. Set `AUTOSTART=on` or `off` in the config to override that.

## Retention

After each new snapshot, and with `prune`, SaveScript keeps per emulator:

- the newest `KEEP` snapshots,
- the newest snapshot of each day for the last `KEEP_DAILY` days,
- every pre-restore and pre-move snapshot for 30 days,
- and always the newest snapshot of all.

Everything else is deleted, archive and `.meta` together. Imported snapshots (`-imported`)
are never deleted. Files and folders in the backup
folder whose names are not snapshot ids are never touched.

## Configuration

See `savescript.conf.example`. Emulators are listed as
`EMU_<id>="<package>|<saves>|<states>"`, and `docs/emulators.md` lists the default paths.

An `@name` spec is filled in by `savescript_resolve.sh` at backup time from the folder you
picked in the emulator. When two enabled emulators read the same folders (Azahar Plus and
Lime3DS can), `now` backs them up once, under the first one in `ENABLED`, and logs
`skip <emu> same folder as <other>` for the second. Only Azahar Plus is enabled by default.
An emulator with nothing to back up is logged as `missing <emu> not installed`,
`missing <emu> <path>` or `missing <emu> no save folder found`. For Azahar, Azahar Plus
and Lime3DS, only saves are kept by default: game saves and extdata, CTGP-7's saves, the
Mario Kart 64 port's save and the system saves. Installed games, homebrew, mods and
LayeredFS folders are left out (`docs/emulators.md` lists them). Set `AZAHAR_FULL_SDMC=1`
to back up their whole `sdmc` folder, installed games still excluded.

SaveScript only backs up and restores folders in internal storage (`/data/media/0`), on an
SD card (`/storage/<uuid>`) or in the emulator's own private folder (`/data/data/<package>`).
Links are followed before that check, and `.` or `..` in a path isn't allowed. Any other path
in an `EMU_` line or from a resolver is logged as `error <emu> path not allowed <path>` and
skipped, so a changed `savescript.conf` can't make root copy another app's data or write
outside the save folders.

To leave files out of an emulator's snapshots, add `EXCLUDE_<id>="<glob>,<glob>"`. Each glob
is relative to that emulator's folders; a matching folder is left out with everything in it,
and `*` matches any text, `/` included. Excluded files are never read and never count as a
change.

## Security

SaveScript runs as root, but the SAVESCRIPT folder, `savescript.conf`, the save folders and
the backups are all in shared storage, where any app with storage access can write. So
SaveScript treats shared storage as untrusted: it reads the config and snapshots from there
as data and checks them, and the watcher never runs code from there.

Code:

- The watcher, and every backup it starts, run only the copies in
  `/data/local/tmp/savescript`. `savescript_ctl.sh` loads its other scripts only from its
  own folder, so the watcher's copy never loads anything from shared storage.
- `start` is how new code gets in: it copies the scripts from the folder it runs from, and
  logs `watch: code updated` when they changed. Run it again after an update.
- `/data/local/tmp/savescript` belongs to root, has mode 700 and is never a link. Every
  command and the watcher check that before anything else; a wrong owner or mode is fixed
  and logged, and if it can't be fixed, nothing runs from it.
- ThorSM checks a version's files against what it installed before it runs any of them as
  root, and checks a downloaded zip against the release's SHA-256.

Paths:

- Backups and restores only touch internal storage (`/data/media/0`), SD cards
  (`/storage/<uuid>`) and the emulator's own private folder (`/data/data/<package>`). Links
  are followed first and must end up in one of those places, and `.` or `..` isn't allowed.
  Any other path is skipped and logged as `error <emu> path not allowed <path>`.

Restore (step by step under [Restore](#restore)):

- A snapshot is unpacked, or copied if it's a plain folder, into a private folder inside
  `/data/local/tmp/savescript`, and restored from there. Absolute paths, `..`, links and
  special files are refused, and every file must match the file list in the `.meta`. All of
  this happens before the emulator is stopped.
- A pre-restore snapshot of the current files is taken before anything is replaced.
- Right before each file is copied, SaveScript checks again that no folder on the way is a
  link. Each file is written to a temporary file and then renamed into place.

Known limits:

- `/data/local/tmp` itself belongs to the shell user, so someone with adb access could still
  swap the `savescript` folder between checks. Apps can't reach it.
- `savescript.conf` is data from shared storage, so an app could change which folders are
  backed up. That's why save paths are limited to the places above: a changed config can't
  point root at another app's private data or at system files.
- Commands you run with Run script as Root (the launchers) run the scripts in the SAVESCRIPT
  folder itself, and the firmware doesn't check them. ThorSM's buttons run the same files,
  after ThorSM has checked them.

## Tests

`python3 -m pytest` runs the shipped script against a fake device tree. Set
`SAVESCRIPT_SHELL=mksh` (Android's shell) or `dash` to pick the shell. CI runs both.

## License

MIT
