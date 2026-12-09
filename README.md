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
| `restore <emu> <id>` | Put a snapshot back. See [Restore](#restore). |
| `prune [emu\|all]` | Delete old snapshots by the retention rules below. `now` also prunes an emulator after each new snapshot. |
| `start`, `stop`, `autostart on\|off`, `uninstall` | Coming in a later version |

## Where snapshots go

`DEST` (default `/sdcard/SaveBackups`, an SD card path works too) gets one folder per
emulator. Each snapshot is `<YYYY-MM-DD_HHMMSS>.tar.gz` plus a `.meta` file with the time,
size, file count, emulator version, whether states are included, and the list of files.
Owners, permissions and SELinux labels are recorded in the archive, but a restore does not
use them (see below). When `tar` or `gzip` is missing, a snapshot is a plain folder instead.

## Restore

`sh savescript_ctl.sh restore <emu> <snapshot-id>` puts a snapshot's files back. Files that
were added after the snapshot are left alone. It needs `savescript_restore.sh` next to
`savescript_ctl.sh`. Step by step:

1. The snapshot is unpacked into a private folder and checked. Every file must sit under
   one of the emulator's save folders (and state folders, if the snapshot has states).
   Absolute paths, `..`, links and special files are refused. If anything fails, the log
   says `error <emu> unsafe snapshot` and nothing changes.
2. The emulator is force-stopped. If it is still running after 10 seconds, nothing changes.
3. A pre-restore snapshot (id ending in `-prerestore`) is taken of the current files, even
   if nothing changed since the last one. If it fails, nothing changes.
4. The files are copied into place. New files and folders get the owner, permissions and
   SELinux label of the folder they go into (`chcon`, or `restorecon` when `chcon` is
   missing); replaced files keep their permissions. On an SD card (exFAT) there are no
   owners or labels, so this step is skipped.

The log line is `restore <emu> snap=<id> pre=<pre-restore id> warn=<none|version>`.
`warn=version` means the snapshot has save states and the installed emulator version
differs from the one that made them, so the states may not load. The saves still restore.
While a restore runs, the file `restoring.<emu>` in `/data/local/tmp/savescript` tells the
watcher to leave that emulator alone. To undo a restore, restore the pre-restore snapshot.

## Retention

After each new snapshot, and with `prune`, SaveScript keeps per emulator:

- the newest `KEEP` snapshots,
- the newest snapshot of each day for the last `KEEP_DAILY` days,
- every pre-restore snapshot for 30 days,
- and always the newest snapshot of all.

Everything else is deleted, archive and `.meta` together. Files and folders in the backup
folder whose names are not snapshot ids are never touched.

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
