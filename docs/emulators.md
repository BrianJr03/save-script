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
card is `/storage/<uuid>`. A folder that doesn't exist is logged as
`missing <emu> <path>` and skipped. When an emulator has nothing to back up,
the log says why: `missing <emu> not installed` when Android doesn't list its
package, or `missing <emu> no save folder found` when its `@<name>` spec found
no folder (for example, a folder was never picked in the app).

States are only backed up when `STATES=1`.

Default `ENABLED` list:

```
ENABLED=retroarch,ppsspp,ppssppduo,ppsspp_free,dolphin,duckstation,aethersx2,azahar,azaharplus,melonds,eden,eden_nightly
```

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
| azahar | org.azahar_emu.azahar | `<user dir>/sdmc`, `<user dir>/nand` | `<user dir>/states` | User folder from the `CITRA_DIRECTORY` setting (older Lime3DS builds: `LIME3DS_DIRECTORY`). | Verified: Azahar source (PermissionsHandler.kt, common_paths.h) |
| azaharplus | io.github.azaharplus.android | same as azahar | same as azahar | Same as azahar. | Verified: AzaharPlus source, settings on a Thor |
| lime3ds | io.github.lime3ds.android | same as azahar | same as azahar | Same as azahar. Its lines are commented out and it's not in `ENABLED`, because it usually shares Azahar Plus's folder. | Verified: Lime3DS source, settings on a Thor |
| melonds | me.magnum.melonds | `.../files/saves`, plus the custom save folder | `.../files/savestates` | The custom save folder (`sram_dir`) is added when "save next to ROM" (`use_rom_dir`) is off. States are listed only when they're stored in the app folder (`save_state_location=internal_dir`); otherwise they sit with the saves. | Verified: melonDS source (SharedPreferencesSettingsRepository.kt), saves on a Thor |
| eden | dev.eden.eden_emulator | `.../files/nand/user/save` | none | Fixed path. Switch emulators have no save states. | Verified: Eden source (package) |
| eden_nightly | dev.eden.eden_emulator.nightly | `.../files/nand/user/save` | none | Fixed path. | Verified: Eden source, folders on a Thor |

`...` is `/data/media/0/Android/data/<package>`.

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
- Azahar's `sdmc` and `nand` folders also hold installed games. The default
  `EXCLUDE_azahar`, `EXCLUDE_azaharplus` and `EXCLUDE_lime3ds` lines leave each
  title's `content` folder out; saves and extdata are still backed up.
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
