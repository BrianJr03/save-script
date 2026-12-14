# Progress

The long commands write their progress to `savescript_progress.txt`, next to
`savescript_ctl.sh` (in the same folder as the status file). It holds one line, written to
a temp file (`savescript_progress.txt.tmp`) and renamed, so a reader never sees half a line.
The code is in `savescript_progress.sh`.

These commands write it: `now`, `restore`, `move`, `export`, `import`, `appbackup` and
`apprestore`. A plan (`move ... plan`, `import ... plan`) writes none, and neither do the
watcher's own snapshots.

## The line

Tab separated, CR never used:

```
PROGRESS <time> <version> <pid> <command> <subject> <id> <phase> <done> <total> <unit> <part> <exit> [<message>]
```

| Field | What it is |
|---|---|
| `time` | Unix seconds when the line was written |
| `version` | SaveScript's version |
| `pid` | The run's process id. While `exit` is `-`, a run whose pid is gone ended without its last line (it was killed). |
| `command` | `now`, `restore`, `move`, `export`, `import`, `appbackup` or `apprestore` |
| `subject` | The emulator (`now`, `restore`, `export`, `import`: the emulator it goes to; `move`: the source emulator) or the app's package, or `-` until it is known |
| `id` | The snapshot or app backup id, or `-` until it is known. `now`: the new snapshot's id once it is written. `import`: the id in the file. |
| `phase` | What it is doing (below) |
| `done`, `total` | How far the phase is, in `unit`. `total` 0 means not known: show the phase without a bar. |
| `unit` | `bytes`, `files` or `-` (no count) |
| `part` | `<n>/<count>`: which emulator of how many (`now all`); `1/1` otherwise |
| `exit` | `-` while it runs; the exit code on the last line |
| `message` | Optional. On the last line, the status line (`savescript_status.txt`); during `prebackup`, the phase of the snapshot or backup taken first |

The message is everything after the 13th field (it never holds a tab or a newline). A
change to the fields before it would come with another first word than `PROGRESS`.

## The end of a run

The last line of every run has phase `done` (exit code `0`) or `failed` (any other code)
and the run's status line as the message. After `done`, `done` equals `total`. It is
written after the status file, so a reader that sees it knows the run ended even if it
reads the status file too early. A run stopped by a signal ends with `failed`, exit `1`
and message `stopped`. A run that fails before it starts (bad arguments, a missing
request file) ends with a `failed` line too.

Only the run that holds the snapshot lock writes the file, or any run while none holds
it. So a run refused because another snapshot, restore, copy, export, import or app
backup is in progress writes nothing, and the running one's line stays. That run's exit
code and status line say it was refused.

A reader that starts a command can tell its run from an earlier one by `command`,
`subject` and a `time` at or after the start.

## Phases

| Command | Phases, in order |
|---|---|
| `now` | for each emulator: `scan` (listing and checksumming the files), `pack` (bytes read into the archive), `compress` (bytes), `check` (reading the files again), `write`, `prune` (only after a new snapshot). An unchanged emulator shows only `scan`, and one with no games chosen may show nothing. Without tar and gzip, `copy` instead of `pack` and `compress`. |
| `restore` | `unpack`, `check` (against the snapshot's manifest), `stop` (closing the app), `prebackup` (the pre-restore snapshot; the message is its phase), `copy` (files), `owners` |
| `move` | `unpack`, `check`, `stop`, `prebackup` (the pre-move snapshot), `copy` (files), `owners` |
| `export` | `read` (bytes copied in), `write` (bytes written to the export file) |
| `import` | `read` (bytes), `unpack` (bytes), `check`, `rewrite` (only when paths change for this device), `pack` (only then), `write` (bytes) |
| `appbackup` | `stop`, `apk`, `data`, `ext`, `finish` (bytes read, before compression, out of everything the backup reads) |
| `apprestore` | `check`, `copy`, `unpack`, `prebackup` (the backup taken first; the message is its phase), `install`, `data`, `ext`, `perms`, `finish` (bytes) |

Every run then ends with `done` or `failed`.

## How often

A new phase, emulator or part is written at once. The same phase is written at most once
a second. Byte counts of a big step (16 MB or more) come from `/proc/<pid>/io` of the tool
doing it, read once a second; a smaller step shows only its start.

## Older versions

App backups wrote `savescript_app_progress.txt` (`APPPROGRESS` lines) during development
only; no release wrote it. Nothing writes that file now. Releases up to 0.1.7 write no
progress at all.
