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
3. In the AYN settings, use **Run script as Root** on one of the launchers below.

Each launcher is a one-line file that finds `savescript_ctl.sh` in `Download/` (or up to
three folders deep in internal storage) and runs it, so the folder can be moved.

## Launchers

| File | What it does |
|---|---|
| `savescript_now.sh` | Back up every enabled emulator now |
| `savescript_report.sh` | Write `savescript_report.txt` (settings, tools, save folders, log) |
| `savescript_run.sh` | Start watching: back up each emulator after you close it (coming soon) |
| `savescript_stop.sh` | Stop watching (coming soon) |
| `savescript_autostart_on.sh` / `_off.sh` | Start watching at every boot, or stop that (coming soon) |
| `savescript_uninstall.sh` | Remove everything outside the folder. Backups are kept (coming soon) |

After every run, `savescript_status.txt` in the folder says what happened and shows the last
lines of the log.

## Commands

`sh savescript_ctl.sh <command>`

| Command | What it does |
|---|---|
| `now [emu\|all]` | Snapshot the enabled emulators (or one). Skips an emulator whose files did not change. If files change while they are being copied, it waits `SETTLE` seconds and tries once more, then keeps the previous snapshot. |
| `list [emu]` | Write `savescript_list.txt`, one line per snapshot: `SNAP <emu> <id> <unix-time> <bytes> <files> <emu-version> <has-states 0\|1>` |
| `report` | Write `savescript_report.txt` |
| `start`, `stop`, `restore <emu> <id>`, `prune`, `autostart on\|off`, `uninstall` | Coming in a later version |

## Where snapshots go

`DEST` (default `/sdcard/SaveBackups`, an SD card path works too) gets one folder per
emulator. Each snapshot is `<YYYY-MM-DD_HHMMSS>.tar.gz` plus a `.meta` file with the time,
size, file count, emulator version, whether states are included, and the list of files.
Owners, permissions and SELinux labels are kept inside the archive, so they survive an
exFAT SD card. When `tar` or `gzip` is missing, a snapshot is a plain folder instead.

## Configuration

See `savescript.conf.example`. Emulators are listed as
`EMU_<id>="<package>|<saves>|<states>"`, and `docs/emulators.md` lists the default paths.

An `@name` spec is filled in by `savescript_resolve.sh` at backup time from the folder you
picked in the emulator. For Azahar, Azahar Plus and Lime3DS, installed games are left out of
snapshots by default; only saves and extdata are kept.

To leave files out of an emulator's snapshots, add `EXCLUDE_<id>="<glob>,<glob>"`. Each glob
is relative to that emulator's folders; a matching folder is left out with everything in it,
and `*` matches any text, `/` included. Excluded files never count as a change.

## Tests

`python3 -m pytest` runs the shipped script against a fake device tree. Set
`SAVESCRIPT_SHELL=mksh` (Android's shell) or `dash` to pick the shell. CI runs both.

## License

MIT
