# Emulator save locations

SaveScript backs up the folders listed in the `EMU_<id>` lines of
`savescript.conf`. Each line is:

```
EMU_<id>="<package>|<saves>|<states>"
```

`<saves>` and `<states>` are `-` (nothing), an absolute path, or `@<name>`.
An `@<name>` spec reads the folder you picked inside the emulator (from its
settings files) at backup time, so it follows you if you move it. Paths use
the names root sees: internal storage (`/sdcard`) is `/data/media/0`, an SD
card is `/storage/<uuid>`. A save or state path must be in internal storage
(`/data/media/0/...`), on an SD card (`/storage/<uuid>/...`) or in that
emulator's own private folder (`/data/data/<package>/...`), after links are
followed; `.` and `..` aren't allowed. Anything else is logged as
`error <emu> path not allowed <path>` and is never backed up or restored to.
A folder that doesn't exist is logged as
`missing <emu> <path>` and skipped. When an emulator has nothing to back up,
the log says why: `missing <emu> not installed` when Android doesn't list its
package, or `missing <emu> no save folder found` when its `@<name>` spec found
no folder (for example, a folder was never picked in the app).

States are only backed up when `STATES=1`.

Default `ENABLED` list:

```
ENABLED=retroarch,ppsspp,ppssppduo,ppsspp_free,dolphin,duckstation,aethersx2,azahar,azaharplus,melonds,eden,eden_nightly,peanuts,bananative,gamehub_lite,gamenative,droiddeck
```

Asterwake (`asterwake`) has an `EMU_` line but is off by default: it isn't in `ENABLED`.
Add it to `ENABLED`, or turn it on in ThorSM's Watched emulators card. An empty `ENABLED`
means every `EMU_` line, so it is on there. An update that brings it (on a
`# new emulators off in <version>:` line) adds its `EMU_` line but leaves `ENABLED` alone.

## Defaults

| id | package | saves | states | how it's found | status |
|---|---|---|---|---|---|
| retroarch | com.retroarch | `savefile_directory` | `savestate_directory` | Read from `Android/data/com.retroarch/files/retroarch.cfg`, else `RetroArch/retroarch.cfg`. `default`, empty, `:`, `~` or a missing folder fall back to `RetroArch/saves` and `RetroArch/states` (and the `Android/data/.../files` versions when they exist), like RetroArch does. | Verified: RetroArch source (configuration.c, platform_unix.c), cfg location on a Thor |
| ppsspp | org.ppsspp.ppssppgold | `<memstick>/PSP/SAVEDATA` | `<memstick>/PSP/PPSSPP_STATE` | Memory stick folder from `files/memstick_dir.txt` (folder picked in PPSSPP). No file: `/sdcard/PSP`, or the app's own folder if only that one exists. | Verified: PPSSPP source (NativeApp.cpp), file on a Thor |
| ppssppduo | org.ppsspp.ppssppduo | same as ppsspp | same as ppsspp | Same as ppsspp. Gold and Duo keep separate memory sticks. | Verified: file on a Thor |
| ppsspp_free | org.ppsspp.ppsspp | same as ppsspp | same as ppsspp | Same as ppsspp. | Verified: PPSSPP source |
| dolphin | org.dolphinemu.dolphinemu | `GC`, `Wii` | `StateSaves` | Under `Android/data/<package>/files`, or the old `/sdcard/dolphin-emu` folder if that's the only one. | Verified: Dolphin source (DirectoryInitialization.kt), folders on a Thor |
| duckstation | com.github.stenzek.duckstation | `.../files/memcards` | `.../files/savestates` | Fixed path under `Android/data/<package>`. | Verified: DuckStation source (android_strings.h, settings.cpp). Not tested on a device |
| aethersx2 | xyz.aethersx2.android | `.../files/memcards` | `.../files/sstates` | Fixed path. NetherSX2 uses the same package. | Verified: folders on a Thor |
| azahar | org.azahar_emu.azahar | the save parts of `<user dir>/sdmc` and `<user dir>/nand` (see [Azahar](#azahar-what-is-backed-up)) | `<user dir>/states` | User folder from the `CITRA_DIRECTORY` setting (older Lime3DS builds: `LIME3DS_DIRECTORY`). | Verified: Azahar source (PermissionsHandler.kt, common_paths.h, archive_source_sd_savedata.cpp, archive_extsavedata.cpp, archive_systemsavedata.cpp), folders on a Thor |
| azaharplus | io.github.azaharplus.android | same as azahar | same as azahar | Same as azahar. | Verified: AzaharPlus source, settings on a Thor |
| lime3ds | io.github.lime3ds.android | same as azahar | same as azahar | Same as azahar. Its lines are commented out and it's not in `ENABLED`, because it usually shares Azahar Plus's folder. | Verified: Lime3DS source, settings on a Thor |
| melonds | me.magnum.melonds | `.../files/saves`, plus the custom save folder | `.../files/savestates` | The custom save folder (`sram_dir`) is added when "save next to ROM" (`use_rom_dir`) is off. States are listed only when they're stored in the app folder (`save_state_location=internal_dir`); otherwise they sit with the saves. | Verified: melonDS source (SharedPreferencesSettingsRepository.kt), saves on a Thor |
| eden | dev.eden.eden_emulator | `.../files/nand/user/save` | none | Fixed path. Switch emulators have no save states. | Verified: Eden source (package) |
| eden_nightly | dev.eden.eden_emulator.nightly | `.../files/nand/user/save` | none | Fixed path. | Verified: Eden source, folders on a Thor |
| peanuts | dev.nxnative.android.peanuts | `.../files/saves` | none | Fixed path (`@nxnative_saves`). Peanuts Native runs Switch games recompiled for Android. A game runs in a second process, `dev.nxnative.android.peanuts:game`, while the app's own process waits in the background; the watcher counts both. One folder per game's title id, plus `<title id>_device` and the `.work` copies the app writes into and swaps in on a commit; the `.lock` files beside them are left out. The games (`.nup` files in `ROMs/switch`), the app's `packs` and other folders aren't saves and are never backed up. | Verified: folders, launch logs and processes on a Thor |
| gamehub_lite | gamehub.lite | save folders in each Wine prefix (see [PC games](#pc-games)) | none | `@wine_saves`: every `files/usr/home/containers/<n>/drive_c` and `files/usr/home/virtual_containers/<id>/drive_c`. `components/` holds templates and is never read. | Verified: folders on a Thor (GameHub Lite 5.1.4) |
| gamenative | app.gamenative | save folders in each Wine prefix (see [PC games](#pc-games)) | none | `@wine_saves`: every `files/imagefs_shared/home/<home>/.wine/drive_c` (`xuser-STEAM_<appid>`, `xuser-CUSTOM_GAME_<n>`). `files/imagefs/home` links there and isn't followed; `proton/*/base_prefix` and `components/` are templates and never read. | Verified: folders on a Thor (GameNative 1.4.0) |
| droiddeck | com.droiddeck.launcher | save folders in each Proton prefix and in the Linux home (see [PC games](#pc-games)) | none | `@wine_saves`: every `files/linuxfs/root/.local/share/Steam/steamapps/compatdata/<id>/pfx/drive_c` but `0` (internal Steam library only), Steam's `userdata/<id>/<appid>` with files, and native Linux games' folders in `files/linuxfs/root`. | Verified: folders on a Thor (DroidDeck 0.7.1) |
| bananative | dev.bananative.android | `.../files/saves` | none | Same as peanuts, for Banana Native's Switch 2 games (`.nup` files in `ROMs/switch2`), with its game in `dev.bananative.android:game`. | Verified: folders, launch logs and processes on a Thor; the `:game` process from its manifest |
| asterwake | dev.asterwake.android | `.../files/saves` | none | Same as bananative (Asterwake is built on Banana Native), for its Switch 2 games, with its game in `dev.asterwake.android:game`. Off by default (not in `ENABLED`). Its own folder, so the same game in Banana Native and Asterwake is two separate saves. Both keep the same files for a title id (`config.sav`, `caption.sav`, `0/progress.sav`, `0/emerush.sav` for DK Bananza), so an exported snapshot of one can be imported into the other with `as=` (Banana Native to Asterwake and back; the target's `.work` copies are rebuilt when it is restored). Peanuts Native (Switch 1) never maps to either. `move` (ThorSM's Copy save) stays PC only, so on one device a game goes between them by export and import. The `<title id>-work` folders in `ROMs/switch2` and the `readiness-<title id>.txt` files aren't saves. | Verified: folders, `pack.tsv` and the `:game` process from its manifest on a Thor (Asterwake 1.3.1); Banana Native's DK Bananza save, copied in with Asterwake's owner and label, loaded and saved in Asterwake 1.3.1 |

`...` is `/data/media/0/Android/data/<package>`.

## Games list

`games` (see the README) splits each emulator's folders into games, and `GAMES_<id>` picks
the ones a backup takes (README, "Choosing games"), by the keys below. Its scanners live in
`savescript_resolve.sh` as `sb_games_<name>`; the `<saves>` spec picks one (`@dolphin_saves`
uses `dolphin`, a fixed `.../memcards` path `memcards`, `.../nand/user/save` `switch`). Other
emulators are listed as one `_shared` entry per folder.

| Emulator | Key | Grouped under one key | Name | Shared (`_shared`) |
|---|---|---|---|---|
| Dolphin (GC) | game code + maker from the GCI file (`GM4E01`); raw cards (`MemoryCardA.USA.raw`) are `card` | every GCI file of the game, in any region folder | GCI comment (not Japanese saves) | `SRAM.raw` and the rest of `GC` |
| Dolphin (Wii) | game code its title id spells (`534d4e45` is `SMNE`) | `title/00010000`, `00010001` and `00010004` (Mario Kart Wii saves there) | save banner | system menu and channel data, `shared2`, `sys`, `ticket`; installed content is never listed |
| Dolphin states | the game's key (`SMNE01.s01` is `SMNE` when the game has a Wii save) | | | `lastState.sav` |
| Azahar, Azahar Plus, Lime3DS | title id (`0004000000055d00`), `CTGP-7`, `MK64` | the save, the extdata from the same id, the states | extdata icon | the rest of `sdmc` and `nand` (system saves) |
| PPSSPP | 9-character game id (`ULUS10041`) | its `SAVEDATA` folders (`DATA00`, `SYSDATA`, ...), its states | `PARAM.SFO` TITLE | files directly in `SAVEDATA` |
| RetroArch | path in the save folder without the extension (`mGBA/<name>`) | `.srm`, `.rtc` and other files of the game, its `.state*` files | the file name | a core's own folders |
| melonDS | file name without `.sav` | the `.sav` and its `.mlN` states | the file name | none; nothing else is listed (the custom save folder can hold ROMs) |
| NetherSX2, DuckStation | card file name (`Mcd001.ps2`), kind `card`; states by serial (`SCUS-97330`) | | | |
| Eden and other Switch emulators | title id (`01006A800016E000`) | the title's folder for every user | Peanuts Native's, Banana Native's or Asterwake's `packs/<title id>/pack.tsv`, then Peanuts' `ctl/library.json`, then a game file named `... [<title id>]...` in the game folders from Eden's `config/config.ini` (an update's `...800` id names its `...000` base game; folders outside internal storage and SD cards are skipped). Eden's own game list is private to the app and isn't read | the rest of `nand/user/save` |
| GameHub Lite, GameNative (kind `pc`) | `<container>:<folder in drive_c>` without `users/<Wine user>/` (`virtual_containers/7281:AppData/Roaming/Balatro`, `xuser-STEAM_2379780:Program Files (x86)/Steam/userdata/352814189/2379780`) | one save folder | the game's Steam name for app id folders (acf, Goldberg `configs.app.ini`, GameNative's game drive), the game folder in `RenPy`, `Godot/app_userdata`, `LocalLow/<company>`, `PlatinumGames` and `Respawn`, Super Smash Flash 2 for `com.mcleodgaming.ssf2`; otherwise the folder's name | none |
| DroidDeck (kind `pc`) | as above with `compatdata/<id>` containers (`compatdata/4689340:AppData/Roaming/Godot`), `steam:userdata/<id>/<appid>`, and `linux:<folder in the Linux home>` for native Linux games (`linux:.local/share/AntivirusSurvivors`) | one save folder | as above (a Steam game's appmanifest names every folder of its prefix); a Linux game's folder (or its Godot or Unity game) matched to an appmanifest's `installdir` or `name` | none |
| Peanuts Native, Banana Native, Asterwake | title id (`0100152000022000`, `0400C3F00006E000`) | `<title id>`, `<title id>_device` and their `.work` copies | the same Switch name lookup as Eden | anything else in `saves` (the `.lock` files are left out) |

## PC games

GameHub Lite and GameNative keep a Wine prefix (a fake Windows `C:` drive, `drive_c`) per
container or game. In each, only these folders are listed, one unit each (`<user>` is the Wine
user, `steamuser` in GameHub Lite and `xuser` in GameNative):

| Folder | Left out |
|---|---|
| `users/<user>/AppData/Roaming/<X>`, `AppData/Local/<X>`, `AppData/LocalLow/<X>` | `Microsoft`, `Temp`, `CEF`, `EasyAntiCheat`, `UnrealEngine`, `wine_gecko`, `wine_mono`, `GameAnalytics`, `nwjs`, `User Data`, `AppData/Local/Steam` |
| `users/<user>/Documents/<X>`, `Documents/My Games/<X>` (any case) | `Downloads`, `Music`, `Pictures`, `Templates`, `Videos` |
| `users/<user>/Saved Games/<X>`, `users/Public/Documents/<X>` | |
| `AppData/Roaming/GSE Saves/<appid>`, `AppData/Roaming/Goldberg*/<X>` | their `settings` folder |
| `<AppData or Documents folder>/Rockstar Games/<game>` (`GTA IV`, `GTA V`) | `Launcher`, `Social Club` and files directly in `Rockstar Games`; a `GAMES_` key for the whole `Rockstar Games` folder (chosen before #72) stands for each game folder in it |
| `Program Files (x86)/Steam/userdata/<id>/<appid>` (or `Program Files`) | appids 7, 760 and 241100 (Steam's own config, screenshots, controller configs) |

Files directly in those folders (`dd_vcredist*.txt` logs) aren't listed, nor any `<X>` with
`cache` or `crash` in its name. Inside a listed folder, links and folders named `*cache*`,
`CrashDumps`, `Crashes`, `Crash Reports` or `CrashReports` are left out. No link is followed
anywhere: a prefix's `dosdevices/z:` points at the whole device. A container whose name has a
`:` is skipped, and a folder whose name has a tab or newline is logged as an error and
skipped. `PC_MAX_MB` and `PC_STEAM_CLOUD` (README, "PC games") decide which chosen units a
backup takes.

DroidDeck's Proton prefixes (`compatdata/<id>/pfx/drive_c`, Wine user `steamuser`) use the
same table. Its native Linux games have no prefix; in its Linux home (`files/linuxfs/root`)
only these folders are listed, when they hold a file:

| Folder | Left out |
|---|---|
| `.local/share/<X>`, `.config/<X>` | `SBR_LINUX_DENY` in `savescript_resolve.sh` (`applications`, `icons`, `vulkan`, `pulse`, `fontconfig`, `dconf`, `gtk-*`, `mesa`, `dxvk`, `vkd3d`, `fex-emu`, `box64`, ...), Steam's own (`Steam`, its root, `steam-runtime`, `steamtinkerlaunch`, ...), names starting with `droiddeck` or `.` |
| `.config/unity3d/<company>` | files directly in `unity3d` |

A restore uses the same table, on each file's path in the snapshot (`sbr_wine_unit_of`), to
find the save folder it goes back to: the file's own container, never another one. A
container that is gone fails the restore before anything changes (README, "Restore").

## Not enabled (UNVERIFIED)

These lines ship commented out in `savescript.conf.example`. Remove the `#`
and add the id to `ENABLED` to try one, then run `report` to see whether the
folders exist.

| id | package | saves | states | why it's unverified |
|---|---|---|---|---|
| citron | org.citron.citron_emu | `.../files/nand/user/save` | none | Folder exists on a Thor, but the save layout wasn't checked against Citron's source. |
| sudachi | org.sudachi.sudachi_emu | `.../files/nand/user/save` | none | Package from source; layout assumed to match yuzu. |
| yuzu | org.yuzu.yuzu_emu | `.../files/nand/user/save` | none | Source is no longer published. |
| dolphinmmjr | org.dolphinemu.mmjr | as dolphin | as dolphin | These forks may keep their own folder on `/sdcard`. |
| mupen64plusfz | org.mupen64plusae.v3.fzurita.pro | `/data/data/<package>/files/GameData` | none (inside GameData) | From mupen64plus-ae source; the paid FZ build wasn't checked on a device. Slot and auto saves live in the same folder, so they're always included. |

## Known gaps

- Saves kept next to the ROMs (melonDS with "save next to ROM" on, RetroArch
  with "save files in content folder" on) aren't backed up. Pick a save folder
  in the emulator to have SaveScript cover it.
- RetroArch per-core or per-game overrides that change the save folder aren't
  read; only the main `retroarch.cfg` is.
- Other Azahar homebrew that keeps its save inside its own `sdmc/3ds` folder
  isn't covered by default (only the Mario Kart 64 port's is). Set
  `AZAHAR_FULL_SDMC=1`, or add an `EMU_` line for that folder with an
  `EXCLUDE_` line for its large files.
- Dolphin's custom memory card or NAND locations set in its own settings
  aren't read.

## Emulators that share a folder

Two emulators can read the same folders: Azahar Plus and Lime3DS usually
share one user folder. In one `now`, SaveScript backs up a set of folders
once, under the first emulator in `ENABLED` that has it; the next one logs
`skip <emu> same folder as <other>` and counts as unchanged. Each id keeps its
own snapshots, so `list <emu>` and `restore <emu> <id>` work as before; new
snapshots of the shared folder are under the first id, so restore them with
that id (close the other emulator first: a restore stops only the one you
name). Folders only count as the same when their `EXCLUDE_` lines match too.
The watcher backs up one emulator at a time (the one you just closed), so
there each id still gets its own snapshots. For that reason only Azahar Plus
is enabled by default; the Lime3DS lines ship commented out.

## Azahar: what is backed up

Azahar, Azahar Plus and Lime3DS keep a 3DS SD card (`sdmc`) and system memory
(`nand`) in the user folder. By default SaveScript backs up only the parts that
hold saves:

| Folder | What it holds | Backed up |
|---|---|---|
| `sdmc/Nintendo 3DS/<id0>/<id1>/title/<high>/<low>/data` | Game saves | Yes |
| `sdmc/Nintendo 3DS/<id0>/<id1>/extdata` | Extra save data | Yes |
| `sdmc/Nintendo 3DS/<id0>/<id1>/title/<high>/<low>/content` | Installed games | No (`EXCLUDE_` lines) |
| `sdmc/CTGP-7/savefs` | CTGP-7's own saves | Yes |
| `sdmc/CTGP-7savebak` | CTGP-7's copy of its saves | Yes |
| the rest of `sdmc/CTGP-7` | CTGP-7's tracks, karts and other files | No |
| `sdmc/3ds/MK64/eeprom.bin` | The Mario Kart 64 port's save | Yes |
| the rest of `sdmc/3ds` (including the port's ROM and assets, `mk64.z64` and `mk64.o2r`) | Homebrew | No |
| every other folder or file in `sdmc` (`luma`, `cias`, mod repos such as `sm64ds`, `Screenshots`) | Mods, LayeredFS files | No |
| `nand/data/<id0>/sysdata`, `nand/data/<id0>/extdata` | System saves, shared extra data (Play Coins) | Yes |
| `nand/<id0>/title/<high>/<low>/content` | Installed system titles | No (`EXCLUDE_` lines) |

Sources: Azahar's archive_source_sd_savedata.cpp, archive_extsavedata.cpp,
archive_systemsavedata.cpp and am.cpp; the CTGP-7 and Mario Kart 64 port files
as found on a Thor.
`report` lists each left-out path as `saves exclude <path>`.

Set `AZAHAR_FULL_SDMC=1` to back up all of `sdmc` (installed games stay out).
A snapshot that holds all of `sdmc` (made with that setting, or by SaveScript
0.1.2 or older) still restores with the default; it also puts back the mod
and homebrew files it holds, which the pre-restore snapshot doesn't cover.

On the Thor this cut an Azahar snapshot from 3682 files (956 MB, 835 MB
compressed) to 441 files (41 MB before compression).
